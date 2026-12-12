import json
from uuid import UUID

import httpx
from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.cyberpanel import CyberPanelClient, CyberPanelConfig
from app.integrations.mailu import MailuClient, MailuConfig
from app.integrations.powerdns import PowerDnsClient, PowerDnsConfig
from app.integrations.wordpress import WordPressClient, WordPressRunnerConfig
from app.main import app
from app.models.order import Order, WizardConfiguration
from app.models.service import HostingService
from app.modules.provisioning.providers import ProvisioningProviders, get_provisioning_providers
from tests.conftest import register_customer
from tests.test_wizard import _create_paid_order


class FakeVps2Infra:
    """In-memory simulator for PowerDNS, CyberPanel, WP-CLI runner, and Mailu (zero real servers)."""

    def __init__(self) -> None:
        self.dns_rrsets: dict[tuple[str, str], dict] = {}
        self.cyberpanel_calls: list[str] = []
        self.wp_calls: list[str] = []
        self.mailu_calls: list[tuple[str, str]] = []
        self.mailu_users: dict[str, dict] = {}
        self.fail_mailu_domain: bool = False
        self.fail_web_verify: bool = False

    def build_providers(self) -> ProvisioningProviders:
        pdns = PowerDnsClient(
            config=PowerDnsConfig(
                POWERDNS_API_URL="http://pdns.test/api/v1",
                POWERDNS_API_KEY="pdns_mock_key",
                VPS2_PUBLIC_IPV4="198.51.100.20",
            ),
            transport=httpx.MockTransport(self._pdns_handler),
        )
        cp = CyberPanelClient(
            config=CyberPanelConfig(
                CYBERPANEL_API_URL="https://cp.test:8090",
                CYBERPANEL_ADMIN_USER="admin",
                CYBERPANEL_ADMIN_PASS="cp_mock_pass",
                CYBERPANEL_API_TOKEN="cp_mock_token",
            ),
            transport=httpx.MockTransport(self._cp_handler),
        )
        wp = WordPressClient(
            config=WordPressRunnerConfig(
                WP_RUNNER_API_URL="http://wp.test:8450",
                WP_RUNNER_API_TOKEN="wp_mock_token",
            ),
            transport=httpx.MockTransport(self._wp_handler),
        )
        mailu = MailuClient(
            config=MailuConfig(
                MAILU_API_URL="http://mailu.test:8444/api/v1",
                MAILU_API_TOKEN="mailu_mock_token",
            ),
            transport=httpx.MockTransport(self._mailu_handler),
        )
        return ProvisioningProviders(powerdns=pdns, cyberpanel=cp, wordpress=wp, mailu=mailu)

    def _pdns_handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "pdns_mock_key"
        if request.method == "PATCH":
            body = json.loads(request.content.decode("utf-8"))
            for rr in body.get("rrsets", []):
                key = (rr["name"].lower(), rr["type"].upper())
                if rr["changetype"] == "DELETE":
                    self.dns_rrsets.pop(key, None)
                else:
                    self.dns_rrsets[key] = rr
            return httpx.Response(204)
        if request.method == "GET":
            return httpx.Response(200, json={"name": "gon.pe.", "rrsets": list(self.dns_rrsets.values())})
        return httpx.Response(404)

    def _cp_handler(self, request: httpx.Request) -> httpx.Response:
        self.cyberpanel_calls.append(request.url.path)
        if request.url.path == "/api/createWebsite":
            return httpx.Response(200, json={"createWebSiteStatus": 1})
        if request.url.path == "/cloudAPI/":
            body = json.loads(request.content.decode("utf-8"))
            controller = body.get("controller")
            if controller == "submitDBCreation":
                return httpx.Response(200, json={"createDBStatus": 1})
            if controller == "issueSSL":
                return httpx.Response(200, json={"SSL": 1, "status": 1})
            if controller == "submitChangePHP":
                return httpx.Response(200, json={"changePHP": 1, "status": 1})
            return httpx.Response(200, json={"status": 1})
        if request.url.path == "/dataBases/submitDBCreation":
            return httpx.Response(200, json={"createDBStatus": 1})
        if request.url.path == "/api/issueSSL":
            return httpx.Response(200, json={"SSL": 1})
        return httpx.Response(200, json={"status": 1})

    def _wp_handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer wp_mock_token"
        self.wp_calls.append(request.url.path)
        if request.url.path == "/wp/verify":
            if self.fail_web_verify:
                return httpx.Response(200, json={"ok": False, "detail": "HTTP 502 Bad Gateway"})
            return httpx.Response(200, json={"ok": True, "http_status": 200, "tls_valid": True})
        return httpx.Response(200, json={"ok": True})

    def _mailu_handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "mailu_mock_token"
        self.mailu_calls.append((request.method, request.url.path))
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if request.method == "POST" and request.url.path == "/api/v1/domain":
            if self.fail_mailu_domain:
                return httpx.Response(503, json={"message": "Mailu temporarily unreachable"})
            assert body["max_users"] > 0 and body["max_quota_bytes"] > 0
            return httpx.Response(201, json={"name": body["name"]})

        if request.method == "POST" and request.url.path.endswith("/dkim"):
            return httpx.Response(200, json={"ok": True})

        if request.method == "GET" and request.url.path.startswith("/api/v1/domain/"):
            dom = request.url.path.split("/")[-1]
            return httpx.Response(
                200,
                json={
                    "name": dom,
                    "dns_dkim": (
                        f'dkim._domainkey.{dom}. 600 IN TXT '
                        '"v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMOCKKEY"'
                    ),
                },
            )

        if request.method == "POST" and request.url.path == "/api/v1/user":
            self.mailu_users[body["email"]] = {**body, "enabled": True}
            return httpx.Response(201, json=self.mailu_users[body["email"]])

        if request.method == "PATCH" and request.url.path.startswith("/api/v1/user/"):
            email = request.url.path.split("/api/v1/user/", 1)[1]
            if email in self.mailu_users:
                self.mailu_users[email].update(body)
            return httpx.Response(200, json={"email": email, "updated": True})

        if request.method == "GET" and request.url.path.startswith("/api/v1/user/"):
            email = request.url.path.split("/api/v1/user/", 1)[1]
            return httpx.Response(200, json=self.mailu_users.get(email, {"email": email, "enabled": True}))

        if request.method == "DELETE" and request.url.path.startswith("/api/v1/user/"):
            email = request.url.path.split("/api/v1/user/", 1)[1]
            if self.mailu_users.pop(email, None) is None:
                return httpx.Response(404, json={"message": "not found"})
            return httpx.Response(200, json={"deleted": email})

        if request.method == "POST" and request.url.path == "/api/v1/alias":
            return httpx.Response(201, json=body)

        return httpx.Response(404)


async def _prepare_confirmed_bundle_order(
    client: AsyncClient,
    headers: dict[str, str],
    subdomain: str,
) -> tuple[dict, str]:
    order = await _create_paid_order(client, headers, subdomain, plan_code="GON_NEGOCIO")
    oid = order["id"]
    fqdn = order["subdomain_fqdn"]

    wp = await client.put(
        f"/api/v1/orders/{oid}/wizard/wordpress",
        headers=headers,
        json={
            "site_title": "Consultorio Vida",
            "business_name": "Consultorio Vida SAC",
            "description": "Atención médica integral",
            "business_category": "salud",
            "template_slug": "kadence-corporativo",
            "contact_email": f"contacto@{fqdn}",
            "wp_admin_user": "gestor_vida",
            "wp_admin_password": "WpPassword2026!",
        },
    )
    assert wp.status_code == 200, wp.text

    em = await client.put(
        f"/api/v1/orders/{oid}/wizard/email",
        headers=headers,
        json={
            "mailboxes": [
                {"local_part": "contacto", "display_name": "Contacto", "quota_mb": 2048, "password": "MailPassword2026!"},
                {"local_part": "citas", "display_name": "Citas", "quota_mb": 1024, "password": "MailPassword2026!"},
            ],
            "aliases": [
                {"source_local_part": "hola", "destinations": [f"contacto@{fqdn}"]},
            ],
        },
    )
    assert em.status_code == 200, em.text

    conf = await client.post(
        f"/api/v1/orders/{oid}/wizard/confirm",
        headers=headers,
        json={"confirm_installation": True},
    )
    assert conf.status_code == 200, conf.text
    return order, conf.json()["provisioning_job_id"]


@pytest.mark.asyncio
async def test_provisioning_failure_resume_idempotency_purge_and_anti_idor(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    fake_vps2 = FakeVps2Infra()
    app.dependency_overrides[get_provisioning_providers] = lambda: fake_vps2.build_providers()

    try:
        c1 = await register_customer(client, "prov-owner@ejemplo.pe")
        c2 = await register_customer(client, "prov-other@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        h2 = {"Authorization": f"Bearer {c2['access_token']}"}

        order, job_id = await _prepare_confirmed_bundle_order(client, h1, "consultorio-vida")

        # 1. Simulate failure mid-way at Mailu domain creation (step 8)
        fake_vps2.fail_mailu_domain = True
        run1 = await client.post(
            f"/api/v1/admin/provisioning-jobs/{job_id}/run",
            headers=admin_headers,
        )
        assert run1.status_code == 200, run1.text
        j1 = run1.json()
        assert j1["status"] == "FAILED"
        assert "create_mailu_domain" in (j1["error_summary"] or "")

        # Order is PROVISIONING_FAILED and hosting service is NOT ACTIVE
        ord_after_fail = (
            await db_session.execute(select(Order).where(Order.id == UUID(order["id"])))
        ).scalar_one()
        assert ord_after_fail.status.value == "PROVISIONING_FAILED"
        hs_after_fail = (await db_session.execute(select(HostingService))).scalar_one()
        assert hs_after_fail.status.value == "PROVISIONING"

        cp_calls_before_resume = list(fake_vps2.cyberpanel_calls)
        wp_calls_before_resume = list(fake_vps2.wp_calls)
        assert "/api/createWebsite" in cp_calls_before_resume
        assert "/wp/install" in wp_calls_before_resume

        # 2. Recover Mailu and resume same job -> steps 1..7 MUST BE SKIPPED (no duplicates!)
        fake_vps2.fail_mailu_domain = False
        run2 = await client.post(
            f"/api/v1/admin/provisioning-jobs/{job_id}/run",
            headers=admin_headers,
        )
        assert run2.status_code == 200, run2.text
        j2 = run2.json()
        assert j2["status"] == "COMPLETED"
        assert all(s["status"] == "COMPLETED" for s in j2["steps"])

        # Verify createWebsite and wp/install were NOT called a second time
        assert fake_vps2.cyberpanel_calls.count("/api/createWebsite") == 1
        assert fake_vps2.wp_calls.count("/wp/install") == 1
        assert "/cloudAPI/" in fake_vps2.cyberpanel_calls
        assert "/wp/verify" in fake_vps2.wp_calls

        # Verify explicit DNS records (A, MX, SPF TXT, DMARC TXT, DKIM TXT) exist in PowerDNS
        assert ("consultorio-vida.gon.pe.", "A") in fake_vps2.dns_rrsets
        assert ("consultorio-vida.gon.pe.", "MX") in fake_vps2.dns_rrsets
        assert ("consultorio-vida.gon.pe.", "TXT") in fake_vps2.dns_rrsets
        assert ("_dmarc.consultorio-vida.gon.pe.", "TXT") in fake_vps2.dns_rrsets
        assert ("dkim._domainkey.consultorio-vida.gon.pe.", "TXT") in fake_vps2.dns_rrsets

        # Verify wizard temporary credentials were purged after completion
        wiz = (
            await db_session.execute(
                select(WizardConfiguration).where(WizardConfiguration.order_id == UUID(order["id"]))
            )
        ).scalar_one()
        assert wiz.encrypted_secrets is None

        # 3. Customer A sees ACTIVE hosting & email services + mailboxes
        svcs = (await client.get("/api/v1/services/me", headers=h1)).json()
        assert len(svcs["hosting_services"]) == 1
        assert svcs["hosting_services"][0]["status"] == "ACTIVE"
        assert svcs["hosting_services"][0]["ssl_status"] == "ACTIVE"
        assert len(svcs["email_services"]) == 1
        assert svcs["email_services"][0]["status"] == "ACTIVE"
        assert svcs["email_services"][0]["dkim_verified"] is True
        assert len(svcs["email_services"][0]["mailboxes"]) == 2

        mailbox_id = svcs["email_services"][0]["mailboxes"][0]["id"]

        # 4. Anti-IDOR: Customer B cannot read Customer A's job or change Customer A's mailbox password
        assert (await client.get(f"/api/v1/orders/{order['id']}/provisioning", headers=h2)).status_code == 404
        b_pw = await client.post(
            f"/api/v1/mailboxes/{mailbox_id}/password",
            headers=h2,
            json={"new_password": "HackerPassword2026!"},
        )
        assert b_pw.status_code == 404

        # Customer A changes their own mailbox password cleanly via Mailu backend API
        a_pw = await client.post(
            f"/api/v1/mailboxes/{mailbox_id}/password",
            headers=h1,
            json={"new_password": "NuevaClaveSegura2026!"},
        )
        assert a_pw.status_code == 200
        assert any(m == "PATCH" and p.startswith("/api/v1/user/") for m, p in fake_vps2.mailu_calls)
    finally:
        app.dependency_overrides.pop(get_provisioning_providers, None)


@pytest.mark.asyncio
async def test_failed_verification_never_marks_service_active(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    fake_vps2 = FakeVps2Infra()
    fake_vps2.fail_web_verify = True
    app.dependency_overrides[get_provisioning_providers] = lambda: fake_vps2.build_providers()

    try:
        c1 = await register_customer(client, "prov-verify-fail@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        _order, job_id = await _prepare_confirmed_bundle_order(client, h1, "fallo-web")

        run = await client.post(
            f"/api/v1/admin/provisioning-jobs/{job_id}/run",
            headers=admin_headers,
        )
        assert run.status_code == 200
        assert run.json()["status"] == "FAILED"
        assert "verify_web_access" in (run.json()["error_summary"] or "")

        # Hosting service MUST NOT be ACTIVE because verification failed
        svcs = (await client.get("/api/v1/services/me", headers=h1)).json()
        assert svcs["hosting_services"][0]["status"] != "ACTIVE"
        assert svcs["email_services"][0]["status"] != "ACTIVE"
    finally:
        app.dependency_overrides.pop(get_provisioning_providers, None)


def test_normalize_mailu_dkim_txt_handles_zone_line_and_raw_key() -> None:
    from app.modules.provisioning.orchestrator import _normalize_mailu_dkim_txt

    zone_line = (
        'dkim._domainkey.minegocio.gon.pe. 600 IN TXT '
        '"v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMOCKKEY"'
    )
    assert (
        _normalize_mailu_dkim_txt(zone_line)
        == "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMOCKKEY"
    )

    chunked_zone_line = (
        'dkim._domainkey.minegocio.gon.pe. 600 IN TXT '
        '"v=DKIM1; k=rsa; p=PART1" "PART2"'
    )
    assert _normalize_mailu_dkim_txt(chunked_zone_line) == "v=DKIM1; k=rsa; p=PART1PART2"

    assert (
        _normalize_mailu_dkim_txt("v=DKIM1; k=rsa; p=ALREADYCLEAN")
        == "v=DKIM1; k=rsa; p=ALREADYCLEAN"
    )
    assert (
        _normalize_mailu_dkim_txt("MIIBIjANRAWBASE64")
        == "v=DKIM1; k=rsa; p=MIIBIjANRAWBASE64"
    )
