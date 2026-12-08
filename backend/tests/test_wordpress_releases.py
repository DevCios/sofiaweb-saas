import json
from uuid import UUID, uuid4

import httpx
from httpx import AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ServiceStatus, SubdomainStatus, SubscriptionStatus
from app.integrations.cyberpanel import CyberPanelClient, CyberPanelConfig
from app.integrations.mailu import MailuClient, MailuConfig
from app.integrations.powerdns import PowerDnsClient, PowerDnsConfig
from app.integrations.wordpress import WordPressClient, WordPressRunnerConfig
from app.main import app
from app.models.order import Order, Subscription
from app.models.plan import Plan
from app.models.service import HostingService
from app.models.subdomain import Subdomain
from app.models.user import Customer
from app.modules.provisioning.providers import ProvisioningProviders, get_provisioning_providers
from sqlalchemy import select
from tests.conftest import register_customer


def _make_mock_providers(
    recorded_calls: list[tuple[str, dict]],
    *,
    canary_ready: bool = True,
) -> ProvisioningProviders:
    def wp_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        recorded_calls.append((request.url.path, body))
        if request.url.path == "/wp/releases/status":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "channels": {
                        "stable": {"core_ready": True, "core_version": "7.1.5", "plugins": {}},
                        "canary": {
                            "core_ready": canary_ready,
                            "core_version": "7.1.5" if canary_ready else None,
                            "plugins": {},
                        },
                    },
                },
            )
        return httpx.Response(200, json={"ok": True, "http_status": 200, "detail": "OK"})

    wp_client = WordPressClient(
        config=WordPressRunnerConfig(
            WP_RUNNER_BASE_URL="http://wp.mock",
            WP_RUNNER_API_TOKEN="test_wp_token",
        ),
        transport=httpx.MockTransport(wp_handler),
    )
    dummy_transport = httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True}))
    return ProvisioningProviders(
        powerdns=PowerDnsClient(
            config=PowerDnsConfig(POWERDNS_API_URL="http://pdns.mock", POWERDNS_API_KEY="k"),
            transport=dummy_transport,
        ),
        cyberpanel=CyberPanelClient(
            config=CyberPanelConfig(
                CYBERPANEL_API_URL="http://cp.mock",
                CYBERPANEL_ADMIN_USER="admin",
                CYBERPANEL_ADMIN_PASS="pass",
            ),
            transport=dummy_transport,
        ),
        wordpress=wp_client,
        mailu=MailuClient(
            config=MailuConfig(MAILU_API_URL="http://mailu.mock", MAILU_API_TOKEN="t"),
            transport=dummy_transport,
        ),
    )


async def _create_active_hosting_tenant(
    db: AsyncSession,
    *,
    customer_id,
    label: str,
    channel: str = "stable",
) -> HostingService:
    plan = (await db.execute(select(Plan).where(Plan.code == "GON_WEB"))).scalar_one()
    sd = Subdomain(
        label=label,
        fqdn=f"{label}.gon.pe",
        customer_id=customer_id,
        status=SubdomainStatus.ACTIVE,
    )
    db.add(sd)
    await db.flush()

    order = Order(
        order_ref=f"ORD-{uuid4().hex[:8].upper()}",
        customer_id=customer_id,
        subdomain_id=sd.id,
        subdomain_fqdn=sd.fqdn,
        currency="PEN",
        subtotal_amount=plan.price_pen,
        total_amount=plan.price_pen,
    )
    db.add(order)
    await db.flush()

    sub = Subscription(
        customer_id=customer_id,
        plan_id=plan.id,
        order_id=order.id,
        subdomain_id=sd.id,
        status=SubscriptionStatus.ACTIVE,
    )
    db.add(sub)
    await db.flush()

    hs = HostingService(
        customer_id=customer_id,
        subscription_id=sub.id,
        subdomain_id=sd.id,
        status=ServiceStatus.ACTIVE,
        cyberpanel_user=f"gp_{label[:8]}",
        wp_release_channel=channel,
        wp_core_version="6.7.2",
        wp_shared_core=True,
        wp_theme="astra",
    )
    db.add(hs)
    await db.commit()
    await db.refresh(hs)
    return hs


@pytest.mark.asyncio
async def test_separate_core_and_plugin_rollouts_canary_stable_and_rollback(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    calls: list[tuple[str, dict]] = []
    providers = _make_mock_providers(calls)
    app.dependency_overrides[get_provisioning_providers] = lambda: providers

    try:
        # Register a customer and create 2 tenants: 1 canary, 1 stable
        cust_reg = await register_customer(client, "tenant-owner@example.com")
        cust_token = cust_reg["access_token"]
        customer = (
            await db_session.execute(
                select(Customer).where(Customer.user_id == UUID(cust_reg["user"]["id"]))
            )
        ).scalar_one()

        # RBAC: customer cannot access admin wordpress endpoints
        forbidden = await client.get(
            "/api/v1/admin/wordpress/overview",
            headers={"Authorization": f"Bearer {cust_token}"},
        )
        assert forbidden.status_code == 403

        canary_hs = await _create_active_hosting_tenant(
            db_session, customer_id=customer.id, label="piloto01", channel="canary"
        )
        stable_hs = await _create_active_hosting_tenant(
            db_session, customer_id=customer.id, label="tienda01", channel="stable"
        )

        # 1. Overview shows seeded WordPress Core & Base Plugins
        ov = await client.get("/api/v1/admin/wordpress/overview", headers=admin_headers)
        assert ov.status_code == 200, ov.text
        ov_data = ov.json()
        assert ov_data["core"]["stable_version"] == "7.1.5"
        assert ov_data["canary_tenants_count"] == 1
        assert ov_data["stable_tenants_count"] == 1
        assert len(ov_data["plugins"]) >= 3

        # 2. Stage new WordPress Core 7.2.0 independently
        stage_core = await client.post(
            "/api/v1/admin/wordpress/releases/core",
            headers=admin_headers,
            json={"version": "7.2.0", "locale": "es_MX", "notes": "Actualización de seguridad"},
        )
        assert stage_core.status_code == 201, stage_core.text
        assert calls[-1][0] == "/wp/releases/core/stage"

        # 3. Promote Core 7.2.0 ONLY to canary channel (only piloto01 synced + upgraded)
        calls.clear()
        rollout_core = await client.post(
            "/api/v1/admin/wordpress/rollouts",
            headers=admin_headers,
            json={
                "component_type": "CORE",
                "slug": "wordpress",
                "target_version": "7.2.0",
                "channel": "canary",
            },
        )
        assert rollout_core.status_code == 201, rollout_core.text
        r_data = rollout_core.json()
        assert r_data["status"] == "COMPLETED"
        assert r_data["total_tenants"] == 1
        assert r_data["succeeded_tenants"] == 1
        assert r_data["previous_version"] == "7.1.5"
        assert [c[0] for c in calls] == [
            "/wp/releases/core/promote",
            "/wp/tenants/sync",
            "/wp/tenants/upgrade-db",
            "/wp/verify",
        ]
        assert calls[1][1]["domain_name"] == "piloto01.gon.pe"

        # 4. Stage & promote a SINGLE base plugin independently (no core change)
        calls.clear()
        stage_plugin = await client.post(
            "/api/v1/admin/wordpress/releases/plugins",
            headers=admin_headers,
            json={
                "slug": "wordpress-seo",
                "display_name": "Yoast SEO",
                "version": "24.1.0",
                "is_mandatory": False,
                "notes": "Plugin SEO base opcional",
            },
        )
        assert stage_plugin.status_code == 201, stage_plugin.text
        assert calls[-1][0] == "/wp/releases/plugins/stage"

        calls.clear()
        rollout_plugin = await client.post(
            "/api/v1/admin/wordpress/rollouts",
            headers=admin_headers,
            json={
                "component_type": "PLUGIN",
                "slug": "wordpress-seo",
                "target_version": "24.1.0",
                "channel": "stable",
                "activate_on_tenants": True,
            },
        )
        assert rollout_plugin.status_code == 201, rollout_plugin.text
        rp_data = rollout_plugin.json()
        assert rp_data["status"] == "COMPLETED"
        assert rp_data["total_tenants"] == 1
        assert calls[0][0] == "/wp/releases/plugins/promote"
        assert calls[1][0] == "/wp/tenants/sync"
        assert calls[1][1]["domain_name"] == "tienda01.gon.pe"
        assert "wordpress-seo" in calls[1][1]["base_plugins"]
        assert calls[1][1]["activate_plugins"] == ["wordpress-seo"]

        # 5. Rollback Core canary from 7.2.0 back to 7.1.5
        calls.clear()
        rb = await client.post(
            f"/api/v1/admin/wordpress/rollouts/{r_data['id']}/rollback",
            headers=admin_headers,
        )
        assert rb.status_code == 200, rb.text
        assert rb.json()["target_version"] == "7.1.5"
        assert calls[0][0] == "/wp/releases/core/promote"
        assert calls[0][1]["version"] == "7.1.5"

        # 6. Move stable tenant to canary channel (verifies VPS 2 channel status first)
        calls.clear()
        ch = await client.patch(
            f"/api/v1/admin/wordpress/tenants/{stable_hs.id}/channel",
            headers=admin_headers,
            json={"channel": "canary", "sync_now": True},
        )
        assert ch.status_code == 200, ch.text
        assert ch.json()["wp_release_channel"] == "canary"
        assert [c[0] for c in calls] == ["/wp/releases/status", "/wp/tenants/sync"]

        # 7. Reject channel switch with 409 when target channel is not ready on VPS 2
        unready_providers = _make_mock_providers(calls, canary_ready=False)
        app.dependency_overrides[get_provisioning_providers] = lambda: unready_providers
        blocked = await client.patch(
            f"/api/v1/admin/wordpress/tenants/{stable_hs.id}/channel",
            headers=admin_headers,
            json={"channel": "canary", "sync_now": False},
        )
        assert blocked.status_code == 409, blocked.text

        # Verify tenants list endpoint
        tenants_resp = await client.get("/api/v1/admin/wordpress/tenants", headers=admin_headers)
        assert tenants_resp.status_code == 200
        assert len(tenants_resp.json()) == 2
        assert any(t["hosting_id"] == str(canary_hs.id) for t in tenants_resp.json())
    finally:
        app.dependency_overrides.pop(get_provisioning_providers, None)
