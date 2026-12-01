from httpx import AsyncClient
import pytest

from tests.conftest import register_customer


@pytest.mark.asyncio
async def test_public_plans_returns_4_seeded_plans(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/plans")
    assert resp.status_code == 200
    plans = resp.json()
    assert len(plans) == 4
    codes = [p["code"] for p in plans]
    assert codes == ["GON_CORREO", "GON_WEB", "GON_NEGOCIO", "GON_EMPRESA"]
    for p in plans:
        assert p["currency"] == "PEN"
        assert len(p["features"]) >= 4


@pytest.mark.asyncio
async def test_admin_can_create_update_and_delete_plan(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    create_resp = await client.post(
        "/api/v1/admin/plans",
        headers=admin_headers,
        json={
            "code": "GON_PROMO",
            "name": "Plan Promocional",
            "tagline": "Edición limitada",
            "plan_type": "BUNDLE",
            "billing_cycle": "MONTHLY",
            "price_pen": "34.90",
            "includes_hosting": True,
            "includes_email": True,
            "sort_order": 10,
            "features": [
                {"feature_key": "max_mailboxes", "label": "3 buzones", "value_int": 3, "sort_order": 0}
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    plan_id = create_resp.json()["id"]

    # Update price & name
    upd_resp = await client.patch(
        f"/api/v1/admin/plans/{plan_id}",
        headers=admin_headers,
        json={"name": "Plan Promocional Plus", "price_pen": "36.50"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["name"] == "Plan Promocional Plus"
    assert upd_resp.json()["price_pen"] == "36.50"

    # Soft delete removes from public catalog
    del_resp = await client.delete(f"/api/v1/admin/plans/{plan_id}", headers=admin_headers)
    assert del_resp.status_code == 204

    pub_resp = await client.get("/api/v1/plans")
    assert len(pub_resp.json()) == 4


@pytest.mark.asyncio
async def test_customer_cannot_modify_plans(client: AsyncClient) -> None:
    reg = await register_customer(client, "plan-attacker@ejemplo.pe")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.post(
        "/api/v1/admin/plans",
        headers=headers,
        json={
            "code": "HACK_PLAN",
            "name": "Plan Gratis",
            "plan_type": "HOSTING",
            "price_pen": "0.10",
        },
    )
    assert resp.status_code == 403
