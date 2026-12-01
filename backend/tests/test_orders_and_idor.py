from httpx import AsyncClient
import pytest

from tests.conftest import register_customer


@pytest.mark.asyncio
async def test_order_creation_cancellation_and_anti_idor(client: AsyncClient) -> None:
    # Fetch plans
    plans = (await client.get("/api/v1/plans")).json()
    business_plan = next(p for p in plans if p["code"] == "GON_NEGOCIO")

    # Register two distinct customers
    c1 = await register_customer(client, "cliente-a@ejemplo.pe", full_name="Cliente A")
    c2 = await register_customer(client, "cliente-b@ejemplo.pe", full_name="Cliente B")
    h1 = {"Authorization": f"Bearer {c1['access_token']}"}
    h2 = {"Authorization": f"Bearer {c2['access_token']}"}

    # Customer A reserves a subdomain
    res = await client.post(
        "/api/v1/subdomains/reserve",
        headers=h1,
        json={"subdomain": "restaurante-sol"},
    )
    assert res.status_code == 201
    token = res.json()["reservation_token"]

    # Anti-IDOR: Customer B CANNOT hijack Customer A's bound reservation
    hijack = await client.post(
        "/api/v1/orders",
        headers=h2,
        json={"plan_id": business_plan["id"], "reservation_token": token},
    )
    assert hijack.status_code == 403

    # Customer A creates order -> PENDING_PAYMENT
    ord_resp = await client.post(
        "/api/v1/orders",
        headers=h1,
        json={"plan_id": business_plan["id"], "reservation_token": token},
    )
    assert ord_resp.status_code == 201, ord_resp.text
    order = ord_resp.json()
    assert order["status"] == "PENDING_PAYMENT"
    assert order["subdomain_fqdn"] == "restaurante-sol.gon.pe"
    assert order["currency"] == "PEN"
    assert order["total_amount"] == "44.90"
    assert len(order["items"]) == 1
    assert order["items"][0]["plan_snapshot"]["code"] == "GON_NEGOCIO"

    # Reusing the same reservation token fails
    reuse = await client.post(
        "/api/v1/orders",
        headers=h1,
        json={"plan_id": business_plan["id"], "reservation_token": token},
    )
    assert reuse.status_code == 409

    # Anti-IDOR: Customer B CANNOT view or cancel Customer A's order
    b_get = await client.get(f"/api/v1/orders/{order['id']}", headers=h2)
    assert b_get.status_code == 404
    b_cancel = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h2)
    assert b_cancel.status_code == 404
    b_list = await client.get("/api/v1/orders", headers=h2)
    assert b_list.status_code == 200
    assert b_list.json() == []

    # Customer A cancels PENDING_PAYMENT order -> releases subdomain reservation
    cancel_resp = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h1)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    # Cannot cancel twice (state machine guard)
    cancel_again = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h1)
    assert cancel_again.status_code == 409

    # Subdomain is available again after cancellation
    chk = await client.post("/api/v1/subdomains/check", json={"subdomain": "restaurante-sol"})
    assert chk.json()["available"] is True
