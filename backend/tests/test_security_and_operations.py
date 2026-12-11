from httpx import AsyncClient
import pytest

from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.main import app
from app.modules.operations.dnsbl import check_ip_dnsbl
from app.modules.provisioning.providers import get_provisioning_providers
from tests.conftest import register_customer
from tests.test_provisioning import FakeVps2Infra, _prepare_confirmed_bundle_order


@pytest.mark.asyncio
async def test_security_headers_and_rate_limiting(client: AsyncClient) -> None:
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert health.headers.get("x-correlation-id")

    # Temporarily tighten auth limit to test 429 cleanly
    original_limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
    settings.RATE_LIMIT_AUTH_PER_MINUTE = 3
    rate_limiter.clear()
    try:
        for _ in range(3):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@gon.pe", "password": "wrong"},
            )
            assert r.status_code == 401
        blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@gon.pe", "password": "wrong"},
        )
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
    finally:
        settings.RATE_LIMIT_AUTH_PER_MINUTE = original_limit
        rate_limiter.clear()


@pytest.mark.asyncio
async def test_rate_limit_ignores_spoofed_forwarded_for(client: AsyncClient) -> None:
    """nginx sets X-Real-IP; a client-chosen first X-Forwarded-For entry must not reset the limit."""
    original_limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
    settings.RATE_LIMIT_AUTH_PER_MINUTE = 2
    rate_limiter.clear()
    try:
        statuses = []
        for i in range(3):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@gon.pe", "password": "wrong"},
                headers={"X-Forwarded-For": f"10.0.0.{i}, 198.51.100.7", "X-Real-IP": "198.51.100.7"},
            )
            statuses.append(r.status_code)
        assert statuses == [401, 401, 429]
    finally:
        settings.RATE_LIMIT_AUTH_PER_MINUTE = original_limit
        rate_limiter.clear()


@pytest.mark.asyncio
async def test_suspensions_mail_abuse_auto_block_dnsbl_servers_backups_and_audit(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    fake_vps2 = FakeVps2Infra()
    app.dependency_overrides[get_provisioning_providers] = lambda: fake_vps2.build_providers()

    try:
        # Provision an active Bundle service first
        c1 = await register_customer(client, "ops-cliente@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        _order, job_id = await _prepare_confirmed_bundle_order(client, h1, "empresa-ops")
        run = await client.post(f"/api/v1/admin/provisioning-jobs/{job_id}/run", headers=admin_headers)
        assert run.status_code == 200 and run.json()["status"] == "COMPLETED"

        svcs = (await client.get("/api/v1/services/me", headers=h1)).json()
        hosting_id = svcs["hosting_services"][0]["id"]
        email_id = svcs["email_services"][0]["id"]
        mailbox_id = svcs["email_services"][0]["mailboxes"][0]["id"]

        # 1. Manual suspend & reactivate Hosting via CyberPanel
        susp_h = await client.post(
            f"/api/v1/admin/services/hosting/{hosting_id}/suspend",
            headers=admin_headers,
            json={"reason": "Mantenimiento o mora de prueba"},
        )
        assert susp_h.status_code == 200
        assert susp_h.json()["status"] == "SUSPENDED"
        assert "/api/submitWebsiteStatus" in fake_vps2.cyberpanel_calls

        react_h = await client.post(
            f"/api/v1/admin/services/hosting/{hosting_id}/reactivate",
            headers=admin_headers,
            json={"reason": "Pago regularizado"},
        )
        assert react_h.status_code == 200
        assert react_h.json()["status"] == "ACTIVE"

        # 2. Automatic email abuse protection: high bounce rate + hourly breach auto-suspends mailbox
        abuse = await client.post(
            f"/api/v1/admin/email-services/{email_id}/report-abuse",
            headers=admin_headers,
            json={
                "mailbox_id": mailbox_id,
                "bounce_rate_pct": 18.5,
                "sent_last_hour": 140,
                "invalid_recipients_count": 32,
                "spam_complaints": 1,
                "notes": "Pico anómalo detectado por Rspamd",
            },
        )
        assert abuse.status_code == 200, abuse.text
        ab_body = abuse.json()
        assert ab_body["action_taken"] == "MAILBOX_AUTO_SUSPENDED"
        assert ab_body["reputation_status"] == "RESTRICTED"
        assert len(ab_body["suspended_mailboxes"]) == 1
        assert len(ab_body["triggered_rules"]) == 3

        # 3. Admin can reactivate email service cleanly
        react_e = await client.post(
            f"/api/v1/admin/services/email/{email_id}/reactivate",
            headers=admin_headers,
            json={"reason": "Credenciales rotadas por el cliente"},
        )
        assert react_e.status_code == 200
        assert react_e.json()["status"] == "ACTIVE"

        # 4. Server heartbeat triggers CRITICAL alert on high disk + DNSBL listing, supports 2nd mail IP
        hb = await client.post(
            "/api/v1/admin/servers/VPS2_HOSTING/heartbeat",
            headers=admin_headers,
            json={
                "cpu_pct": 55.0,
                "ram_pct": 70.0,
                "disk_pct": 93.5,
                "mail_queue_depth": 150,
                "dnsbl_listed": ["zen.spamhaus.org"],
                "public_ipv4": "198.51.100.20",
                "mail_outbound_ipv4": "198.51.100.21",
            },
        )
        assert hb.status_code == 200, hb.text
        srv = hb.json()
        assert srv["health_status"] == "CRITICAL"
        assert srv["mail_outbound_ipv4"] == "198.51.100.21"
        codes = {a["code"] for a in srv["alerts"]}
        assert {"HIGH_DISK", "MAIL_QUEUE_SPIKE", "IP_DNSBL_LISTED"}.issubset(codes)

        # 5. Record encrypted backup & verify audit logs (and customer 403)
        bk = await client.post(
            "/api/v1/admin/backups/record",
            headers=admin_headers,
            json={
                "server_code": "VPS1_APP",
                "target_type": "PLATFORM_DB",
                "storage_path": "/var/backups/gonpe/vps1/gonpe_pg_test.sql.gz.enc",
                "size_bytes": 409600,
                "checksum_sha256": "a" * 64,
                "retention_days": 30,
            },
        )
        assert bk.status_code == 201
        assert (await client.get("/api/v1/admin/backups", headers=h1)).status_code == 403
        assert (await client.get("/api/v1/admin/audit-logs", headers=h1)).status_code == 403

        logs = await client.get("/api/v1/admin/audit-logs?action=email.abuse.auto_suspended", headers=admin_headers)
        assert logs.status_code == 200
        assert len(logs.json()) == 1
    finally:
        app.dependency_overrides.pop(get_provisioning_providers, None)


@pytest.mark.asyncio
async def test_dnsbl_checker_mocked_resolver() -> None:
    async def mock_resolver(hostname: str) -> bool:
        return hostname.endswith("zen.spamhaus.org")

    res = await check_ip_dnsbl("198.51.100.20", resolver=mock_resolver)
    assert res["clean"] is False
    assert res["listed_on"] == ["zen.spamhaus.org"]
