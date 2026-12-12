"""Business email on any domain: email-only domains, auto nameservers, mailbox management."""

from datetime import timedelta
from uuid import UUID

from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models.domain import Domain
from app.models.order import Order
from app.models.service import EmailService
from app.modules.domains.service import process_domain_registrations
from app.modules.email import router as email_router
from app.modules.email.router import get_record_resolver
from app.modules.site_domains.service import process_pending_delegations
from tests.conftest import register_customer
from tests.test_domains import FakeNamecheap, _customer, _order_and_pay, fake_nc, fake_pay  # noqa: F401
from tests.test_pay_sofia_and_payments import FakePaySofiaServer
from tests.test_provisioning import FakeVps2Infra, _prepare_confirmed_bundle_order
from tests.test_site_domains import FakeResolver, FakeZonedVps2, _pay, _plan, resolver, vps2  # noqa: F401

MAIL_HOST = "mail.gon.pe."
VPS2_IP = "198.51.100.20"  # FakeVps2Infra's PowerDNS config
DKIM_KEY = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMOCKKEY"


class FakeRecords:
    """Public DNS answers by (name, type)."""

    def __init__(self) -> None:
        self.answers: dict[tuple[str, str], list[str]] = {}

    async def __call__(self, name: str, record_type: str) -> list[str] | None:
        return self.answers.get((name, record_type), [])


@pytest.fixture
def records() -> FakeRecords:
    fake = FakeRecords()
    app.dependency_overrides[get_record_resolver] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_record_resolver, None)


async def _confirm_email_only(client: AsyncClient, headers: dict, order_id: str) -> str:
    em = await client.put(
        f"/api/v1/orders/{order_id}/wizard/email",
        headers=headers,
        json={
            "mailboxes": [
                {"local_part": "ventas", "display_name": "Ventas", "quota_mb": 2048, "password": "MailPassword2026!"}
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


# --- Email only, the customer keeps their DNS ------------------------------------------


@pytest.mark.asyncio
async def test_email_only_domain_keeps_customer_dns_and_checks_public_records(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
    records: FakeRecords,
    enqueued_jobs: list[str],
    monkeypatch,
) -> None:
    owner = await _customer(client, "solo-correo@ejemplo.pe")
    other = await _customer(client, "otro-correo@ejemplo.pe")

    # A plan with a website cannot keep the customer's DNS.
    bundle = await _plan(client, "GON_NEGOCIO")
    refused = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={"plan_id": bundle["id"], "domain_mode": "EXTERNAL_EMAIL", "domain": "estudio.pe"},
    )
    assert refused.status_code == 422, refused.text

    email_plan = await _plan(client, "GON_CORREO")
    resp = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={"plan_id": email_plan["id"], "domain_mode": "EXTERNAL_EMAIL", "domain": "www.Estudio.pe"},
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["domain_mode"] == "EXTERNAL_EMAIL"
    assert order["subdomain_fqdn"] == "estudio.pe"

    await _pay(client, fake_pay, owner, order["id"])
    # Not a delegated domain: it does not show in the nameserver list.
    assert (await client.get("/api/v1/site-domains/me", headers=owner)).json() == []

    # Nothing waits for delegation: the job starts right after confirming.
    job_id = await _confirm_email_only(client, owner, order["id"])
    assert job_id in enqueued_jobs
    run = (await client.post(f"/api/v1/admin/provisioning-jobs/{job_id}/run", headers=admin_headers)).json()
    assert run["status"] == "COMPLETED", run
    assert resolver.calls == []
    assert "estudio.pe." not in vps2.zones  # no zone of ours for a domain whose DNS we do not host
    assert vps2.created_zones == []

    svcs = (await client.get("/api/v1/services/me", headers=owner)).json()
    es = svcs["email_services"][0]
    assert es["status"] == "ACTIVE"
    assert es["dns_managed"] is False
    assert es["mx_verified"] is False and es["dkim_verified"] is False

    # Records to copy, with the DKIM key Mailu generated.
    dns = (await client.get(f"/api/v1/email-services/{es['id']}/dns", headers=owner)).json()
    assert dns["managed"] is False
    by_key = {r["key"]: r for r in dns["records"]}
    assert by_key["MX"] == {
        "key": "MX",
        "record_type": "MX",
        "host": "@",
        "name": "estudio.pe",
        "value": "mail.gon.pe",
        "priority": 10,
        "verified": False,
    }
    assert by_key["SPF"]["value"] == f"v=spf1 mx ip4:{VPS2_IP} -all"
    assert by_key["DKIM"]["host"] == "dkim._domainkey"
    assert DKIM_KEY in by_key["DKIM"]["value"]
    assert by_key["DMARC"]["host"] == "_dmarc"

    # Anti-IDOR.
    assert (await client.get(f"/api/v1/email-services/{es['id']}/dns", headers=other)).status_code == 404
    assert (await client.post(f"/api/v1/email-services/{es['id']}/dns/check", headers=other)).status_code == 404

    # The customer adds MX, DKIM and DMARC but keeps an SPF that does not allow us.
    records.answers = {
        ("estudio.pe", "MX"): [f"10 {MAIL_HOST}"],
        ("estudio.pe", "TXT"): ["v=spf1 include:_spf.google.com ~all", "google-site-verification=abc"],
        ("dkim._domainkey.estudio.pe", "TXT"): [f"v=DKIM1; k=rsa; p={DKIM_KEY}"],
        ("_dmarc.estudio.pe", "TXT"): ["v=DMARC1; p=none"],
    }
    chk = (await client.post(f"/api/v1/email-services/{es['id']}/dns/check", headers=owner)).json()
    state = {r["key"]: r["verified"] for r in chk["records"]}
    assert state == {"MX": True, "SPF": False, "DKIM": True, "DMARC": True}
    assert chk["all_verified"] is False

    # Checks are throttled.
    records.answers[("estudio.pe", "TXT")] = [f"v=spf1 include:_spf.google.com ip4:{VPS2_IP} ~all"]
    again = (await client.post(f"/api/v1/email-services/{es['id']}/dns/check", headers=owner)).json()
    assert again["all_verified"] is False

    monkeypatch.setattr(email_router, "MANUAL_CHECK_INTERVAL", timedelta(0))
    fixed = (await client.post(f"/api/v1/email-services/{es['id']}/dns/check", headers=owner)).json()
    assert fixed["all_verified"] is True
    assert fixed["dns_checked_at"] is not None


@pytest.mark.asyncio
async def test_spf_with_mx_only_counts_when_mx_points_to_us() -> None:
    from app.modules.email.service import _spf_allows_us

    assert _spf_allows_us(["v=spf1 mx -all"], ip=VPS2_IP, mail_host="mail.gon.pe", mx_ok=True)
    assert not _spf_allows_us(["v=spf1 mx -all"], ip=VPS2_IP, mail_host="mail.gon.pe", mx_ok=False)
    assert _spf_allows_us(["v=spf1 a:mail.gon.pe ~all"], ip=VPS2_IP, mail_host="mail.gon.pe", mx_ok=False)
    assert not _spf_allows_us(["spf1 ip4:198.51.100.20"], ip=VPS2_IP, mail_host="mail.gon.pe", mx_ok=True)


# --- A domain bought here, later used for email -----------------------------------------


@pytest.mark.asyncio
async def test_domain_bought_here_gets_platform_nameservers_switched_once(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
) -> None:
    owner = await _customer(client, "compro-aqui@ejemplo.pe")
    await _order_and_pay(client, fake_pay, owner, "mitaller.com")
    assert (await process_domain_registrations(db_session, client=fake_nc.make_client()))["active"] == 1

    # Asking to keep its DNS makes no sense: the DNS is in our Namecheap account.
    email_plan = await _plan(client, "GON_CORREO")
    resp = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={"plan_id": email_plan["id"], "domain_mode": "EXTERNAL_EMAIL", "domain": "mitaller.com"},
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["domain_mode"] == "EXTERNAL_DOMAIN"
    await _pay(client, fake_pay, owner, order["id"])

    resolver.answer = {"dns1.registrar-servers.com.", "dns2.registrar-servers.com."}
    counts = await process_pending_delegations(
        db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver, namecheap=fake_nc.make_client()
    )
    assert counts["checked"] == 1 and counts["errors"] == 0
    sent = fake_nc.commands("namecheap.domains.dns.setCustom")
    assert len(sent) == 1
    assert sent[0]["SLD"] == "mitaller" and sent[0]["TLD"] == "com"
    assert sent[0]["Nameservers"] == "ns1.gon.pe,ns2.gon.pe"
    assert "mitaller.com." in vps2.zones  # zone ready before the registry points at us

    db_session.expire_all()
    record = (await db_session.execute(select(Domain).where(Domain.domain_name == "mitaller.com"))).scalar_one()
    assert record.nameservers_set_at is not None

    # Only once, even while public DNS still shows the old nameservers.
    await process_pending_delegations(
        db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver, namecheap=fake_nc.make_client()
    )
    assert len(fake_nc.commands("namecheap.domains.dns.setCustom")) == 1


@pytest.mark.asyncio
async def test_external_domain_from_elsewhere_never_touches_namecheap(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_nc: FakeNamecheap,
    fake_pay: FakePaySofiaServer,
    vps2: FakeZonedVps2,
    resolver: FakeResolver,
) -> None:
    owner = await _customer(client, "dominio-fuera@ejemplo.pe")
    plan = await _plan(client)
    order = (
        await client.post(
            "/api/v1/orders",
            headers=owner,
            json={"plan_id": plan["id"], "domain_mode": "EXTERNAL_DOMAIN", "domain": "deotrolado.com"},
        )
    ).json()
    await _pay(client, fake_pay, owner, order["id"])
    resolver.answer = None
    await process_pending_delegations(
        db_session, powerdns=vps2.build_providers().powerdns, resolver=resolver, namecheap=fake_nc.make_client()
    )
    assert fake_nc.commands("namecheap.domains.dns.setCustom") == []


# --- Mailboxes after the initial setup ---------------------------------------------------


@pytest.mark.asyncio
async def test_customer_creates_and_deletes_mailboxes_within_plan_limits(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    fake = FakeVps2Infra()
    from app.modules.provisioning.providers import get_provisioning_providers

    app.dependency_overrides[get_provisioning_providers] = lambda: fake.build_providers()
    try:
        c1 = await register_customer(client, "buzones-owner@ejemplo.pe")
        c2 = await register_customer(client, "buzones-otro@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        h2 = {"Authorization": f"Bearer {c2['access_token']}"}

        # Not active yet: no new mailboxes.
        order, job_id = await _prepare_confirmed_bundle_order(client, h1, "oficina-legal")
        fqdn = order["subdomain_fqdn"]
        db_session.expire_all()
        pending = (await client.get("/api/v1/services/me", headers=h1)).json()["email_services"]
        if pending:
            early = await client.post(
                f"/api/v1/email-services/{pending[0]['id']}/mailboxes",
                headers=h1,
                json={"local_part": "temprano", "quota_mb": 512, "password": "MailPassword2026!"},
            )
            assert early.status_code == 409

        run = (await client.post(f"/api/v1/admin/provisioning-jobs/{job_id}/run", headers=admin_headers)).json()
        assert run["status"] == "COMPLETED", run
        es = (await client.get("/api/v1/services/me", headers=h1)).json()["email_services"][0]
        assert es["dns_managed"] is True and es["mx_verified"] is True
        # GON_NEGOCIO: 5 mailboxes, 2048 MB each, 10240 MB total; 2 exist (2048 + 1024 MB).
        url = f"/api/v1/email-services/{es['id']}/mailboxes"

        ok = await client.post(
            url, headers=h1, json={"local_part": "Pagos", "display_name": "Pagos", "quota_mb": 2048, "password": "MailPassword2026!"}
        )
        assert ok.status_code == 201, ok.text
        created = ok.json()
        assert created["email_address"] == f"pagos@{fqdn}"
        assert created["status"] == "ACTIVE"
        assert fake.mailu_users[f"pagos@{fqdn}"]["quota_bytes"] == 2048 * 1024 * 1024

        bad = [
            ({"local_part": "pagos", "quota_mb": 512, "password": "MailPassword2026!"}, 409),  # exists
            ({"local_part": "hola", "quota_mb": 512, "password": "MailPassword2026!"}, 409),  # alias
            ({"local_part": "grande", "quota_mb": 4096, "password": "MailPassword2026!"}, 422),  # per mailbox
            ({"local_part": "debil", "quota_mb": 512, "password": "corta"}, 422),
            ({"local_part": "postmaster", "quota_mb": 512, "password": "MailPassword2026!"}, 422),
        ]
        for body, code in bad:
            resp = await client.post(url, headers=h1, json=body)
            assert resp.status_code == code, (body, resp.text)

        # Other customers can neither create nor delete.
        assert (await client.post(url, headers=h2, json={"local_part": "intruso", "quota_mb": 512, "password": "MailPassword2026!"})).status_code == 404
        assert (await client.delete(f"/api/v1/mailboxes/{created['id']}", headers=h2)).status_code == 404

        # 5120 MB used: one more of 2048 fits (7168). With a total of 8192 MB, 2048 more does not.
        assert (await client.post(url, headers=h1, json={"local_part": "rrhh", "quota_mb": 2048, "password": "MailPassword2026!"})).status_code == 201
        service = (await db_session.execute(select(EmailService).where(EmailService.id == UUID(es["id"])))).scalar_one()
        service.total_quota_mb = 8192
        await db_session.commit()
        over = await client.post(url, headers=h1, json={"local_part": "extra", "quota_mb": 2048, "password": "MailPassword2026!"})
        assert over.status_code == 422 and "1024 MB" in over.json()["detail"]
        assert (await client.post(url, headers=h1, json={"local_part": "extra", "quota_mb": 1024, "password": "MailPassword2026!"})).status_code == 201
        # Now 5 mailboxes: the plan limit.
        full = await client.post(url, headers=h1, json={"local_part": "sexto", "quota_mb": 128, "password": "MailPassword2026!"})
        assert full.status_code == 409 and "5 buzones" in full.json()["detail"]

        # Space used comes from Mailu.
        fake.mailu_users[f"pagos@{fqdn}"]["quota_bytes_used"] = 5 * 1024 * 1024
        usage = (await client.post(f"/api/v1/email-services/{es['id']}/usage", headers=h1)).json()
        assert next(m for m in usage if m["email_address"] == f"pagos@{fqdn}")["used_mb"] == 5

        # Deleting frees the address and the slot.
        gone = await client.delete(f"/api/v1/mailboxes/{created['id']}", headers=h1)
        assert gone.status_code == 204
        assert ("DELETE", f"/api/v1/user/pagos@{fqdn}") in fake.mailu_calls
        assert f"pagos@{fqdn}" not in fake.mailu_users
        again = await client.post(url, headers=h1, json={"local_part": "pagos", "quota_mb": 1024, "password": "MailPassword2026!"})
        assert again.status_code == 201, again.text
        assert (await client.delete(f"/api/v1/mailboxes/{created['id']}", headers=h1)).status_code == 404
    finally:
        app.dependency_overrides.pop(get_provisioning_providers, None)


@pytest.mark.asyncio
async def test_email_only_order_takes_no_registrant_contact(
    client: AsyncClient, db_session: AsyncSession, fake_pay: FakePaySofiaServer
) -> None:
    """EXTERNAL_EMAIL without contact data is valid; with contact data it is not."""
    owner = await _customer(client, "modo-correo@ejemplo.pe")
    email_plan = await _plan(client, "GON_CORREO")
    from tests.test_domains import CONTACT

    bad = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={
            "plan_id": email_plan["id"],
            "domain_mode": "EXTERNAL_EMAIL",
            "domain": "contacto.pe",
            "registrant_contact": CONTACT,
        },
    )
    assert bad.status_code == 422
    good = await client.post(
        "/api/v1/orders",
        headers=owner,
        json={"plan_id": email_plan["id"], "domain_mode": "EXTERNAL_EMAIL", "domain": "contacto.pe"},
    )
    assert good.status_code == 201
    saved = (await db_session.execute(select(Order).where(Order.subdomain_fqdn == "contacto.pe"))).scalar_one()
    assert saved.domain_mode.value == "EXTERNAL_EMAIL"
