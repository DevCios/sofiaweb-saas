"""Plans on a full domain: bought with the plan, or the customer's own domain."""

from datetime import timedelta
from decimal import Decimal
import json

import httpx
from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.linode_dns import LinodeDNSClient
from app.integrations.linode_dns.config import LinodeDNSConfig
from app.main import app
from app.models.domain import Domain
from app.models.order import Order
from app.models.subdomain import Subdomain
from app.modules.domains.service import process_domain_registrations
from app.modules.provisioning.providers import get_dns_client, get_provisioning_providers
from app.modules.site_domains import router as site_domains_router
from app.modules.site_domains.router import get_nameserver_resolver
from app.modules.site_domains.service import (
    delegation_matches,
    normalize_external_domain,
    process_pending_delegations,
)
from tests.test_domains import CONTACT, FakeNamecheap, _customer, fake_nc, fake_pay  # noqa: F401
from tests.test_pay_sofia_and_payments import FakePaySofiaServer
from tests.test_provisioning import FakeVps2Infra

OUR_NS = {"ns1.gon.pe.", "ns2.gon.pe."}


class FakeZonedVps2(FakeVps2Infra):
    """VPS 2 simulator whose PowerDNS keeps one zone per domain."""

    def __init__(self) -> None:
        super().__init__()
        self.zones: dict[str, dict[tuple[str, str], dict]] = {"gon.pe.": {}}
        self.created_zones: list[dict] = []

    def _pdns_handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "pdns_mock_key"
        parts = request.url.path.split("/zones")
        if request.method == "POST" and parts[1] == "":
            body = json.loads(request.content.decode())
            if body["name"] in self.zones:
                return httpx.Response(409)
            self.zones[body["name"]] = {}
            self.created_zones.append(body)
            return httpx.Response(201, json={"name": body["name"]})
        zone = parts[1].lstrip("/").split("/")[0]
        if zone not in self.zones:
            return httpx.Response(404, json={"error": "Could not find domain"})
        if request.method == "PUT":  # notify
            return httpx.Response(200)
        if request.method == "PATCH":
            for rr in json.loads(request.content.decode()).get("rrsets", []):
                assert rr["name"].endswith(zone), f"{rr['name']} fuera de {zone}"
                key = (rr["name"].lower(), rr["type"].upper())
                self.zones[zone][key] = rr
                self.dns_rrsets[key] = rr
            return httpx.Response(204)
        if request.method == "GET":
            return httpx.Response(200, json={"name": zone, "rrsets": list(self.zones[zone].values())})
        return httpx.Response(404)


class FakeResolver:
    def __init__(self) -> None:
        self.answer: set[str] | None = None
        self.calls: list[str] = []

    async def __call__(self, domain: str) -> set[str] | None:
        self.calls.append(domain)
        return self.answer


@pytest.fixture
def vps2() -> FakeZonedVps2:
    fake = FakeZonedVps2()
    app.dependency_overrides[get_provisioning_providers] = lambda: fake.build_providers()
    app.dependency_overrides[get_dns_client] = lambda: fake.build_providers().powerdns
    yield fake
    app.dependency_overrides.pop(get_provisioning_providers, None)
    app.dependency_overrides.pop(get_dns_client, None)


@pytest.fixture
def resolver() -> FakeResolver:
    fake = FakeResolver()
    app.dependency_overrides[get_nameserver_resolver] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_nameserver_resolver, None)


async def _plan(client: AsyncClient, code: str = "GON_NEGOCIO") -> dict:
    plans = (await client.get("/api/v1/plans")).json()
    return next(p for p in plans if p["code"] == code)


async def _pay(client: AsyncClient, fake_pay: FakePaySofiaServer, headers: dict, order_id: str) -> dict:
    pay = await client.post(f"/api/v1/orders/{order_id}/pay", headers=headers)
    assert pay.status_code == 200, pay.text
    fake_pay.orders[pay.json()["payment"]["pay_sofia_order_id"]]["status"] = "approved"
    st = await client.get(f"/api/v1/orders/{order_id}/payment-status", headers=headers)
    assert st.status_code == 200, st.text
    return st.json()


async def _configure_and_confirm(client: AsyncClient, headers: dict, order_id: str, fqdn: str) -> str:
    wp = await client.put(
        f"/api/v1/orders/{order_id}/wizard/wordpress",
        headers=headers,
        json={
            "site_title": "Bodega Central",
            "business_name": "Bodega Central SAC",
            "description": "Abarrotes",
            "business_category": "comercio",
            "template_slug": "kadence-corporativo",
            "contact_email": f"contacto@{fqdn}",
            "wp_admin_user": "gestor_bodega",
            "wp_admin_password": "WpPassword2026!",
        },
    )
    assert wp.status_code == 200, wp.text
    em = await client.put(
        f"/api/v1/orders/{order_id}/wizard/email",
        headers=headers,
        json={
            "mailboxes": [
                {"local_part": "ventas", "display_name": "Ventas", "quota_mb": 1024, "password": "MailPassword2026!"}
            ],
            "aliases": [],
        },
    )
    assert em.status_code == 200, em.text
    conf = await client.post(
        f"/api/v1/orders/{order_id}/wizard/confirm", headers=headers, json={"confirm_installation": True}
    )
    assert conf.status_code == 200, conf.text
    return conf.json()["provisioning_job_id"]


# --- Validation ----------------------------------------------------------------


def test_normalize_external_domain() -> None:
    assert normalize_external_domain(" https://www.MiBodega.PE/contacto ") == "mibodega.pe"
    assert normalize_external_domain("tienda.com.pe") == "tienda.com.pe"
    for bad in ["gon.pe", "tienda.gon.pe", "sin-tld", "xn--bcher-kva.com", "-malo.com", "a..com"]:
        with pytest.raises(Exception):
            normalize_external_domain(bad)


def test_delegation_matches_requires_only_platform_nameservers() -> None:
    expected = ["ns1.gon.pe.", "ns2.gon.pe."]
    assert delegation_matches({"ns1.gon.pe.", "ns2.gon.pe."}, expected)
    assert delegation_matches({"ns1.gon.pe."}, expected)  # a subset still resolves only to us
    assert not delegation_matches({"ns1.gon.pe.", "dns1.registrar-servers.com."}, expected)
    assert not delegation_matches(set(), expected)
    assert not delegation_matches(None, expected)


@pytest.mark.asyncio
async def test_order_payload_must_match_domain_mode(client: AsyncClient, fake_nc: FakeNamecheap) -> None:
    headers = await _customer(client, "modo-invalido@ejemplo.pe")
    plan = await _plan(client)
    cases = [
        {"domain_mode": "GONPE_SUBDOMAIN"},  # no reservation
        {"domain_mode": "EXTERNAL_DOMAIN"},  # no domain
        {"domain_mode": "REGISTER_DOMAIN", "domain": "nuevo.com"},  # no contact
        {"domain_mode": "EXTERNAL_DOMAIN", "domain": "mio.com", "registrant_contact": CONTACT},
        {"domain_mode": "EXTERNAL_DOMAIN", "domain": "tienda.gon.pe"},
    ]
    for extra in cases:
        resp = await client.post("/api/v1/orders", headers=headers, json={"plan_id": plan["id"], **extra})
        assert resp.status_code == 422, (extra, resp.text)


# --- Option 3: the customer's own domain ------------------------------------------


@pytest.mark.asyncio
async def test_external_domain_waits_for_delegation_then_provisions_in_own_zone(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
    enqueued_jobs: list[str],
    monkeypatch,
) -> None:
    owner = await _customer(client, "duena-bodega@ejemplo.pe")
    other = await _customer(client, "otro-bodega@ejemplo.pe")
    plan = await _plan(client)

    resp = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={"plan_id": plan["id"], "domain_mode": "EXTERNAL_DOMAIN", "domain": "https://www.MiBodega.pe/"},
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["subdomain_fqdn"] == "mibodega.pe"
    assert order["domain_mode"] == "EXTERNAL_DOMAIN"
    assert Decimal(order["total_amount"]) == Decimal(plan["price_pen"])
    assert len(order["items"]) == 1

    # Another customer cannot order the same domain while this order is open.
    dup = await client.post(
        "/api/v1/orders",
        headers=other,
        json={"plan_id": plan["id"], "domain_mode": "EXTERNAL_DOMAIN", "domain": "mibodega.pe"},
    )
    assert dup.status_code == 409

    status_body = await _pay(client, fake_pay, owner, order["id"])
    assert status_body["order_status"] == "PAID"
    assert status_body["wizard_enabled"] is True

    site = (await db_session.execute(select(Subdomain).where(Subdomain.fqdn == "mibodega.pe"))).scalar_one()
    assert site.label is None
    assert site.domain_mode.value == "EXTERNAL_DOMAIN"

    mine = (await client.get("/api/v1/site-domains/me", headers=owner)).json()
    assert [d["fqdn"] for d in mine] == ["mibodega.pe"]
    assert mine[0]["expected_nameservers"] == ["ns1.gon.pe", "ns2.gon.pe"]
    assert mine[0]["delegation_verified_at"] is None
    assert (await client.get("/api/v1/site-domains/me", headers=other)).json() == []

    # Confirming the wizard creates the job but does not start it: DNS is not delegated yet.
    job_id = await _configure_and_confirm(client, owner, order["id"], "mibodega.pe")
    assert job_id not in enqueued_jobs

    # Anti-IDOR on the manual check.
    assert (await client.post(f"/api/v1/site-domains/{site.id}/check", headers=other)).status_code == 404

    # Still on the old registrar's nameservers.
    resolver.answer = {"dns1.registrar-servers.com.", "dns2.registrar-servers.com."}
    chk = (await client.post(f"/api/v1/site-domains/{site.id}/check", headers=owner)).json()
    assert chk["delegation_verified_at"] is None
    assert "registrar-servers.com" in chk["delegation_last_result"]
    assert "mibodega.pe." in vps2.zones  # zone exists before delegation, so ns1/ns2 can answer
    assert vps2.created_zones[0]["nameservers"] == ["ns1.gon.pe.", "ns2.gon.pe."]

    # Checks are throttled: an immediate retry does not query DNS again.
    calls = len(resolver.calls)
    await client.post(f"/api/v1/site-domains/{site.id}/check", headers=owner)
    assert len(resolver.calls) == calls

    # An admin run before delegation is refused, nothing is created on VPS 2.
    early = (await client.post(f"/api/v1/admin/provisioning-jobs/{job_id}/run", headers=admin_headers)).json()
    assert early["status"] == "FAILED"
    assert "ns1.gon.pe" in early["error_summary"]
    assert vps2.cyberpanel_calls == []

    # The customer switches the nameservers: the check verifies and starts the job.
    monkeypatch.setattr(site_domains_router, "MANUAL_CHECK_INTERVAL", timedelta(0))
    resolver.answer = set(OUR_NS)
    chk = (await client.post(f"/api/v1/site-domains/{site.id}/check", headers=owner)).json()
    assert chk["delegation_verified_at"] is not None
    # The early admin run already used the job's first attempt, so it is resumed by hand here.
    run = (await client.post(f"/api/v1/admin/provisioning-jobs/{job_id}/run", headers=admin_headers)).json()
    assert run["status"] == "COMPLETED", run

    zone = vps2.zones["mibodega.pe."]
    for key in [
        ("mibodega.pe.", "A"),
        ("www.mibodega.pe.", "A"),
        ("mibodega.pe.", "MX"),
        ("mibodega.pe.", "TXT"),
        ("_dmarc.mibodega.pe.", "TXT"),
        ("dkim._domainkey.mibodega.pe.", "TXT"),
    ]:
        assert key in zone, key
    assert vps2.zones["gon.pe."] == {}  # nothing written to the gon.pe zone

    db_session.expire_all()
    final = (await db_session.execute(select(Order).where(Order.subdomain_fqdn == "mibodega.pe"))).scalar_one()
    assert final.status.value == "ACTIVE"
    site = (await db_session.execute(select(Subdomain).where(Subdomain.fqdn == "mibodega.pe"))).scalar_one()
    assert site.status.value == "ACTIVE"


@pytest.mark.asyncio
async def test_verified_delegation_dispatches_waiting_job(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
    enqueued_jobs: list[str],
) -> None:
    owner = await _customer(client, "dispatch-dominio@ejemplo.pe")
    plan = await _plan(client)
    order = (
        await client.post(
            "/api/v1/orders",
            headers=owner,
            json={"plan_id": plan["id"], "domain_mode": "EXTERNAL_DOMAIN", "domain": "ferreteria.com.pe"},
        )
    ).json()
    await _pay(client, fake_pay, owner, order["id"])
    job_id = await _configure_and_confirm(client, owner, order["id"], "ferreteria.com.pe")
    assert job_id not in enqueued_jobs

    dispatched: list[str] = []

    async def _dispatch(job) -> None:
        dispatched.append(str(job.id))

    resolver.answer = {"ns2.gon.pe."}
    counts = await process_pending_delegations(
        db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver, dispatch=_dispatch
    )
    assert counts["verified"] == 1
    assert dispatched == [job_id]


@pytest.mark.asyncio
async def test_manual_check_that_verifies_starts_the_waiting_job(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
    enqueued_jobs: list[str],
) -> None:
    owner = await _customer(client, "boton-verificar@ejemplo.pe")
    plan = await _plan(client)
    order = (
        await client.post(
            "/api/v1/orders",
            headers=owner,
            json={"plan_id": plan["id"], "domain_mode": "EXTERNAL_DOMAIN", "domain": "panaderia.pe"},
        )
    ).json()
    await _pay(client, fake_pay, owner, order["id"])
    job_id = await _configure_and_confirm(client, owner, order["id"], "panaderia.pe")
    assert job_id not in enqueued_jobs

    site = (await db_session.execute(select(Subdomain).where(Subdomain.fqdn == "panaderia.pe"))).scalar_one()
    resolver.answer = set(OUR_NS)
    chk = await client.post(f"/api/v1/site-domains/{site.id}/check", headers=owner)
    assert chk.status_code == 200, chk.text
    assert chk.json()["delegation_verified_at"] is not None
    assert job_id in enqueued_jobs


# --- Option 2: a new domain bought with the plan ----------------------------------


@pytest.mark.asyncio
async def test_plan_with_new_domain_charges_both_and_registers_on_platform_nameservers(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.domains import service as domains_service

    monkeypatch.setattr(domains_service, "get_dns_client", lambda: vps2.build_providers().powerdns)
    owner = await _customer(client, "plan-dominio@ejemplo.pe")
    plan = await _plan(client)

    taken = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={
            "plan_id": plan["id"],
            "domain_mode": "REGISTER_DOMAIN",
            "domain": "ocupado.com",
            "registrant_contact": CONTACT,
        },
    )
    assert taken.status_code == 409

    resp = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={
            "plan_id": plan["id"],
            "domain_mode": "REGISTER_DOMAIN",
            "domain": "MiTienda.com",
            "registrant_contact": CONTACT,
        },
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["subdomain_fqdn"] == "mitienda.com"
    # Plan first (the wizard reads items[0]), then the domain at 49.05 PEN.
    assert [i["service_type"] for i in order["items"]][1] == "DOMAIN"
    assert order["items"][0]["plan_id"] == plan["id"]
    assert Decimal(order["total_amount"]) == Decimal(plan["price_pen"]) + Decimal("49.05")

    status_body = await _pay(client, fake_pay, owner, order["id"])
    assert status_body["order_status"] == "PAID"
    assert status_body["wizard_enabled"] is True
    record = (await db_session.execute(select(Domain).where(Domain.domain_name == "mitienda.com"))).scalar_one()
    assert record.status.value == "PAID"

    # Nothing to delegate until the registration completes.
    resolver.answer = set(OUR_NS)
    counts = await process_pending_delegations(db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver)
    assert counts["checked"] == 0

    result = await process_domain_registrations(db_session, client=fake_nc.make_client())
    assert result["active"] == 1
    create = fake_nc.commands("namecheap.domains.create")[0]
    assert create["Nameservers"] == "ns1.gon.pe,ns2.gon.pe"

    db_session.expire_all()
    plan_order = (await db_session.execute(select(Order).where(Order.subdomain_fqdn == "mitienda.com"))).scalar_one()
    # The plan order becomes ACTIVE only after the site is provisioned.
    assert plan_order.status.value == "PAID"

    counts = await process_pending_delegations(db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver)
    assert counts["verified"] == 1


@pytest.mark.asyncio
async def test_cancelling_plan_with_new_domain_cancels_the_domain(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
) -> None:
    owner = await _customer(client, "cancela-plan-dominio@ejemplo.pe")
    plan = await _plan(client)
    order = (
        await client.post(
            "/api/v1/orders",
            headers=owner,
            json={
                "plan_id": plan["id"],
                "domain_mode": "REGISTER_DOMAIN",
                "domain": "cancelado.com",
                "registrant_contact": CONTACT,
            },
        )
    ).json()
    cancel = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=owner)
    assert cancel.status_code == 200, cancel.text
    record = (await db_session.execute(select(Domain).where(Domain.domain_name == "cancelado.com"))).scalar_one()
    assert record.status.value == "CANCELLED"


# --- Linode DNS (production provider) -----------------------------------------------


@pytest.mark.asyncio
async def test_linode_client_creates_customer_zone_and_writes_relative_records() -> None:
    domains = [{"id": 10, "domain": "gon.pe"}]
    records: dict[int, list[dict]] = {10: []}
    posted: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.replace("/v4", "")
        body = json.loads(request.content.decode()) if request.content else {}
        if request.method == "GET" and path == "/domains":
            return httpx.Response(200, json={"data": domains, "pages": 1})
        if request.method == "POST" and path == "/domains":
            new = {"id": 20 + len(domains), "domain": body["domain"]}
            domains.append(new)
            records[new["id"]] = []
            posted.append((path, body))
            return httpx.Response(200, json=new)
        if path.endswith("/records") and request.method == "GET":
            zone_id = int(path.split("/")[2])
            return httpx.Response(200, json={"data": records[zone_id], "pages": 1})
        if path.endswith("/records") and request.method == "POST":
            zone_id = int(path.split("/")[2])
            records[zone_id].append(body)
            return httpx.Response(200, json=body)
        return httpx.Response(404)

    dns = LinodeDNSClient(
        config=LinodeDNSConfig(LINODE_API_TOKEN="linode_test_token", LINODE_API_URL="https://api.linode.test/v4"),
        transport=httpx.MockTransport(handler),
    )
    assert await dns.ensure_zone("mibodega.pe.") is True
    assert await dns.ensure_zone("mibodega.pe") is False
    assert posted[0][1]["domain"] == "mibodega.pe" and posted[0][1]["type"] == "master"

    await dns.upsert_records(
        [
            {"name": "mibodega.pe", "record_type": "A", "content": "198.51.100.20"},
            {"name": "www.mibodega.pe", "record_type": "A", "content": "198.51.100.20"},
        ],
        zone="mibodega.pe.",
    )
    zone_id = next(d["id"] for d in domains if d["domain"] == "mibodega.pe")
    assert sorted(r["name"] for r in records[zone_id]) == ["", "www"]
    assert records[10] == []  # gon.pe untouched
    check = await dns.verify_records_exist([("www.mibodega.pe", "A")], zone="mibodega.pe.")
    assert check["verified"] is True
    assert dns.config.platform_nameservers[0] == "ns1.linode.com."
    assert await dns.wait_for_public_a_record(fqdn="mibodega.pe", expected_ip="198.51.100.20") is True
