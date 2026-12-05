from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import httpx
from httpx import AsyncClient
from pydantic import ValidationError
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.pay_sofia import (
    PaySofiaClient,
    PaySofiaConfig,
    PaymentOrderCreate,
    RefundCreate,
)
from app.main import app
from app.models.operations import AuditLog
from app.models.subdomain import Subdomain, SubdomainReservation
from app.modules.payments.router import get_pay_sofia_client
from tests.conftest import register_customer


class FakePaySofiaServer:
    """In-memory mock of SOFIA PAY v0.1.0 honoring exact OpenAPI 3.1.0 contracts."""

    def __init__(self) -> None:
        self.orders: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict[str, str], dict | None]] = []
        self.counter = 0
        self.tamper_amount: str | None = None

    def make_client(self, webhook_secret: str = "test_events_secret_2026") -> PaySofiaClient:
        cfg = PaySofiaConfig(
            PAY_SOFIA_BASE_URL="https://pay.sofiaerp.test",
            PAY_SOFIA_API_TOKEN="spk_test_mock_only_never_real",
            PAY_SOFIA_WEBHOOK_SECRET=webhook_secret,
            PAY_SOFIA_ORGANIZATION_REF="GONPE",
            PAY_SOFIA_PRODUCT_CODE="GON_HOSTING",
            PAY_SOFIA_RETURN_URL_BASE="https://gon.pe/payment/result",
        )
        return PaySofiaClient(config=cfg, transport=httpx.MockTransport(self._handler))

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer spk_test_mock_only_never_real"
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        self.calls.append((request.method, request.url.path, dict(request.headers), body))

        if request.method == "POST" and request.url.path == "/v1/payment-orders":
            # Validate payload against real OpenAPI schema
            parsed = PaymentOrderCreate.model_validate(body)
            self.counter += 1
            po_id = f"po_mock_{self.counter:04d}"
            now = datetime.now(timezone.utc)
            order_obj = {
                "id": po_id,
                "status": "pending",
                "consumer_order_ref": parsed.consumer_order_ref,
                "product_code": parsed.product_code,
                "organization_ref": parsed.organization_ref,
                "concept": parsed.concept,
                "currency": parsed.currency,
                "amount": self.tamper_amount or parsed.amount,
                "amount_refunded": "0.00",
                "checkout_url": f"https://pay.sofiaerp.test/checkout/{po_id}",
                "expires_at": (now + timedelta(minutes=parsed.expires_in_minutes)).isoformat(),
                "provider": "mercadopago",
                "transactions": [],
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
            self.orders[po_id] = order_obj
            return httpx.Response(201, json=order_obj)

        if request.method == "GET" and request.url.path.startswith("/v1/payment-orders/"):
            po_id = request.url.path.split("/")[-1]
            order_obj = dict(self.orders[po_id])
            if self.tamper_amount is not None:
                order_obj["amount"] = self.tamper_amount
            return httpx.Response(200, json=order_obj)

        if request.method == "POST" and request.url.path.endswith("/attempts"):
            po_id = request.url.path.split("/")[-2]
            order_obj = self.orders[po_id]
            order_obj["status"] = "pending"
            order_obj["checkout_url"] = f"https://pay.sofiaerp.test/checkout/{po_id}?attempt={len(self.calls)}"
            order_obj["updated_at"] = self._now_iso()
            return httpx.Response(201, json=order_obj)

        if request.method == "POST" and request.url.path.endswith("/cancel"):
            po_id = request.url.path.split("/")[-2]
            order_obj = self.orders[po_id]
            order_obj["status"] = "cancelled"
            order_obj["updated_at"] = self._now_iso()
            return httpx.Response(200, json=order_obj)

        if request.method == "POST" and request.url.path.endswith("/refunds"):
            po_id = request.url.path.split("/")[-2]
            parsed_refund = RefundCreate.model_validate(body)
            order_obj = self.orders[po_id]
            total = float(order_obj["amount"])
            already = float(order_obj["amount_refunded"])
            req_amt = float(parsed_refund.amount) if parsed_refund.amount is not None else (total - already)
            new_refunded = already + req_amt
            order_obj["amount_refunded"] = f"{new_refunded:.2f}"
            if new_refunded >= total:
                order_obj["status"] = "refunded"
            else:
                # Partial refund keeps status == approved per PAY SOFIA v0.1.0 contract
                order_obj["status"] = "approved"
            order_obj["updated_at"] = self._now_iso()
            return httpx.Response(
                201,
                json={
                    "id": f"ref_mock_{len(self.calls)}",
                    "payment_order_id": po_id,
                    "amount": f"{req_amt:.2f}",
                    "status": "approved",
                    "created_at": self._now_iso(),
                },
            )

        return httpx.Response(404, json={"detail": "Not found"})


async def _create_order_for_customer(
    client: AsyncClient,
    headers: dict[str, str],
    subdomain: str,
    plan_code: str = "GON_NEGOCIO",
) -> dict:
    plans = (await client.get("/api/v1/plans")).json()
    plan = next(p for p in plans if p["code"] == plan_code)
    res = await client.post(
        "/api/v1/subdomains/reserve",
        headers=headers,
        json={"subdomain": subdomain},
    )
    assert res.status_code == 201
    ord_resp = await client.post(
        "/api/v1/orders",
        headers=headers,
        json={"plan_id": plan["id"], "reservation_token": res.json()["reservation_token"]},
    )
    assert ord_resp.status_code == 201
    return ord_resp.json()


def test_openapi_strict_schema_validation() -> None:
    # additionalProperties: false forbids extra fields
    with pytest.raises(ValidationError):
        PaymentOrderCreate(
            consumer_order_ref="GON-ORD-1",
            product_code="GON_HOSTING",
            organization_ref="GONPE",
            concept="Plan",
            currency="PEN",
            amount="44.90",
            return_url="https://gon.pe/payment/result",
            unexpected_extra_field="forbidden",  # type: ignore[call-arg]
        )

    # amount must have 2 decimals
    with pytest.raises(ValidationError):
        PaymentOrderCreate(
            consumer_order_ref="GON-ORD-1",
            product_code="GON_HOSTING",
            organization_ref="GONPE",
            concept="Plan",
            currency="PEN",
            amount="44.9",
            return_url="https://gon.pe/payment/result",
        )

    # RefundCreate reason min length 3
    with pytest.raises(ValidationError):
        RefundCreate(reason="no")


@pytest.mark.asyncio
async def test_pay_sofia_full_lifecycle_idempotency_retry_refund_and_anti_idor(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()

    try:
        c1 = await register_customer(client, "pagador@ejemplo.pe", full_name="Pagador Uno")
        c2 = await register_customer(client, "intruso@ejemplo.pe", full_name="Intruso Dos")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        h2 = {"Authorization": f"Bearer {c2['access_token']}"}

        order = await _create_order_for_customer(client, h1, "bodega-lima")
        order_id = order["id"]

        # Anti-IDOR: Customer B cannot initiate payment on Customer A's order
        assert (await client.post(f"/api/v1/orders/{order_id}/pay", headers=h2)).status_code == 404

        # 1. Initiate payment -> creates PAY SOFIA order with Idempotency-Key
        pay1 = await client.post(f"/api/v1/orders/{order_id}/pay", headers=h1)
        assert pay1.status_code == 200, pay1.text
        data1 = pay1.json()
        assert data1["order_status"] == "PENDING_PAYMENT"
        assert data1["wizard_enabled"] is False
        po_id = data1["payment"]["pay_sofia_order_id"]
        assert po_id == "po_mock_0001"
        assert data1["payment"]["checkout_url"].startswith("https://pay.sofiaerp.test/checkout/")

        # Re-calling /pay while pending is idempotent and does NOT create a second PAY SOFIA order
        pay1_again = await client.post(f"/api/v1/orders/{order_id}/pay", headers=h1)
        assert pay1_again.status_code == 200
        assert pay1_again.json()["payment"]["pay_sofia_order_id"] == po_id
        assert len(fake.orders) == 1

        # 2. Verify while still pending -> stays PENDING_PAYMENT, wizard stays locked
        st_pending = await client.get(f"/api/v1/orders/{order_id}/payment-status", headers=h1)
        assert st_pending.status_code == 200
        assert st_pending.json()["order_status"] == "PENDING_PAYMENT"
        assert st_pending.json()["wizard_enabled"] is False

        # 3. Simulate rejected payment -> customer retries via /attempts with fresh Idempotency-Key
        fake.orders[po_id]["status"] = "rejected"
        fake.orders[po_id]["transactions"] = [
            {
                "id": "tx_rej_1",
                "provider_payment_id": "mp_1001",
                "status": "rejected",
                "status_detail": "cc_rejected_insufficient_amount",
                "amount": "44.90",
                "amount_refunded": "0.00",
                "fee_amount": None,
                "net_amount": None,
                "payment_method": "visa",
                "approved_at": None,
            }
        ]
        st_rej = await client.get(f"/api/v1/orders/{order_id}/payment-status", headers=h1)
        assert st_rej.status_code == 200
        assert st_rej.json()["can_retry"] is True
        assert st_rej.json()["wizard_enabled"] is False

        retry_resp = await client.post(f"/api/v1/orders/{order_id}/payment-attempts", headers=h1)
        assert retry_resp.status_code == 200, retry_resp.text
        assert "attempt=" in retry_resp.json()["payment"]["checkout_url"]
        # Confirm distinct idempotency keys were sent for create vs attempt
        create_key = next(hdrs["idempotency-key"] for m, p, hdrs, _ in fake.calls if p == "/v1/payment-orders")
        attempt_key = next(hdrs["idempotency-key"] for m, p, hdrs, _ in fake.calls if p.endswith("/attempts"))
        assert create_key != attempt_key

        # 4. Simulate approved payment + transaction -> order PAID, wizard unlocked, subdomain owned
        fake.orders[po_id]["status"] = "approved"
        fake.orders[po_id]["transactions"].append(
            {
                "id": "tx_ok_2",
                "provider_payment_id": "mp_1002",
                "status": "approved",
                "status_detail": "accredited",
                "amount": "44.90",
                "amount_refunded": "0.00",
                "fee_amount": "1.80",
                "net_amount": "43.10",
                "payment_method": "yape",
                "approved_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        st_ok = await client.get(f"/api/v1/orders/{order_id}/payment-status", headers=h1)
        assert st_ok.status_code == 200
        body_ok = st_ok.json()
        assert body_ok["order_status"] == "PAID"
        assert body_ok["wizard_enabled"] is True
        assert len(body_ok["payment"]["transactions"]) == 2
        payment_id = body_ok["payment"]["id"]

        # Verify subdomain was converted & owned by Customer A (RESERVED, not ACTIVE before provisioning)
        sub_row = (
            await db_session.execute(select(Subdomain).where(Subdomain.label == "bodega-lima"))
        ).scalar_one()
        assert sub_row.fqdn == "bodega-lima.gon.pe"
        assert sub_row.status.value == "RESERVED"

        # 5. Customer cannot request refunds (RBAC 403)
        cust_ref = await client.post(
            f"/api/v1/admin/payments/{payment_id}/refund",
            headers=h1,
            json={"reason": "Intento no autorizado"},
        )
        assert cust_ref.status_code == 403

        # 6. Admin partial refund -> PAY SOFIA stays approved, amount_refunded=10.00, order stays PAID
        part_ref = await client.post(
            f"/api/v1/admin/payments/{payment_id}/refund",
            headers=admin_headers,
            json={"amount": "10.00", "reason": "Ajuste comercial parcial"},
        )
        assert part_ref.status_code == 200, part_ref.text
        assert part_ref.json()["payment"]["provider_status"] == "approved"
        assert part_ref.json()["payment"]["amount_refunded"] == "10.00"
        assert part_ref.json()["order_status"] == "PAID"

        # 7. Admin full remaining refund -> PAY SOFIA becomes refunded, order becomes REFUNDED, data preserved
        full_ref = await client.post(
            f"/api/v1/admin/payments/{payment_id}/refund",
            headers=admin_headers,
            json={"reason": "Devolución total autorizada por gerencia"},
        )
        assert full_ref.status_code == 200, full_ref.text
        assert full_ref.json()["payment"]["provider_status"] == "refunded"
        assert full_ref.json()["payment"]["amount_refunded"] == "44.90"
        assert full_ref.json()["order_status"] == "REFUNDED"

        # Subdomain was NOT auto-deleted on refund
        sub_still_exists = (
            await db_session.execute(select(Subdomain).where(Subdomain.label == "bodega-lima"))
        ).scalar_one_or_none()
        assert sub_still_exists is not None
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)


@pytest.mark.asyncio
async def test_webhook_signature_verification_and_amount_tamper_protection(
    client: AsyncClient,
) -> None:
    secret = "test_events_secret_2026"
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client(webhook_secret=secret)

    try:
        c1 = await register_customer(client, "webhook-user@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        order = await _create_order_for_customer(client, h1, "clinica-sur")
        pay = (await client.post(f"/api/v1/orders/{order['id']}/pay", headers=h1)).json()
        po_id = pay["payment"]["pay_sofia_order_id"]

        event_payload = json.dumps(
            {"type": "payment.approved", "data": {"payment_order_id": po_id}}
        ).encode("utf-8")

        # Invalid signature -> 401
        bad_wh = await client.post(
            "/api/v1/webhooks/pay-sofia",
            content=event_payload,
            headers={"Content-Type": "application/json", "X-Sofia-Signature": "sha256=deadbeef"},
        )
        assert bad_wh.status_code == 401

        # Tampered amount on remote response -> blocked with 502, order stays PENDING_PAYMENT
        fake.orders[po_id]["status"] = "approved"
        fake.tamper_amount = "1.00"
        valid_sig = hmac.new(secret.encode("utf-8"), event_payload, hashlib.sha256).hexdigest()
        tampered_wh = await client.post(
            "/api/v1/webhooks/pay-sofia",
            content=event_payload,
            headers={"Content-Type": "application/json", "X-Sofia-Signature": f"sha256={valid_sig}"},
        )
        assert tampered_wh.status_code == 502

        # Restore genuine amount -> valid webhook triggers live GET verification and marks PAID
        fake.tamper_amount = None
        ok_wh = await client.post(
            "/api/v1/webhooks/pay-sofia",
            content=event_payload,
            headers={"Content-Type": "application/json", "X-Sofia-Signature": f"sha256={valid_sig}"},
        )
        assert ok_wh.status_code == 200, ok_wh.text
        assert ok_wh.json()["verified"] is True
        assert ok_wh.json()["order_status"] == "PAID"
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)


@pytest.mark.asyncio
async def test_cancelled_or_expired_pay_sofia_order_releases_subdomain(
    client: AsyncClient,
) -> None:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()

    try:
        c1 = await register_customer(client, "cancel-user@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        order = await _create_order_for_customer(client, h1, "optica-norte")
        pay = (await client.post(f"/api/v1/orders/{order['id']}/pay", headers=h1)).json()
        po_id = pay["payment"]["pay_sofia_order_id"]

        # Simulate PAY SOFIA order expiring (status == "cancelled")
        fake.orders[po_id]["status"] = "cancelled"
        st = await client.get(f"/api/v1/orders/{order['id']}/payment-status", headers=h1)
        assert st.status_code == 200
        assert st.json()["order_status"] == "CANCELLED"
        assert st.json()["wizard_enabled"] is False

        # Subdomain reservation is automatically released and available again
        chk = await client.post("/api/v1/subdomains/check", json={"subdomain": "optica-norte"})
        assert chk.json()["available"] is True
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)


@pytest.mark.asyncio
async def test_order_cancel_also_cancels_pay_sofia_checkout(client: AsyncClient) -> None:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()

    try:
        c1 = await register_customer(client, "cancela-pedido@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {c1['access_token']}"}
        order = await _create_order_for_customer(client, h1, "libreria-este")
        pay = (await client.post(f"/api/v1/orders/{order['id']}/pay", headers=h1)).json()
        po_id = pay["payment"]["pay_sofia_order_id"]

        resp = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h1)

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "CANCELLED"
        assert fake.orders[po_id]["status"] == "cancelled"
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)


@pytest.mark.asyncio
async def test_late_approval_never_takes_subdomain_from_new_owner(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    fake = FakePaySofiaServer()
    app.dependency_overrides[get_pay_sofia_client] = lambda: fake.make_client()

    try:
        first = await register_customer(client, "tarde@ejemplo.pe")
        second = await register_customer(client, "puntual@ejemplo.pe")
        h1 = {"Authorization": f"Bearer {first['access_token']}"}
        h2 = {"Authorization": f"Bearer {second['access_token']}"}

        old = await _create_order_for_customer(client, h1, "panaderia-sol")
        old_po = (await client.post(f"/api/v1/orders/{old['id']}/pay", headers=h1)).json()
        old_po_id = old_po["payment"]["pay_sofia_order_id"]

        # The first reservation lapses and another customer buys the same name
        reservation = (
            await db_session.execute(
                select(SubdomainReservation).where(SubdomainReservation.label == "panaderia-sol")
            )
        ).scalar_one()
        reservation.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        await db_session.commit()

        new = await _create_order_for_customer(client, h2, "panaderia-sol")
        new_po = (await client.post(f"/api/v1/orders/{new['id']}/pay", headers=h2)).json()
        fake.orders[new_po["payment"]["pay_sofia_order_id"]]["status"] = "approved"
        paid = await client.get(f"/api/v1/orders/{new['id']}/payment-status", headers=h2)
        assert paid.json()["order_status"] == "PAID"
        owner_id = (
            await db_session.execute(
                select(Subdomain.customer_id).where(Subdomain.label == "panaderia-sol")
            )
        ).scalar_one()

        fake.orders[old_po_id]["status"] = "approved"
        late = await client.get(f"/api/v1/orders/{old['id']}/payment-status", headers=h1)

        assert late.status_code == 200, late.text
        assert late.json()["order_status"] == "CANCELLED"
        assert late.json()["wizard_enabled"] is False
        assert (
            await db_session.execute(
                select(Subdomain.customer_id).where(Subdomain.label == "panaderia-sol")
            )
        ).scalar_one() == owner_id
        flagged = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "payment.requires_refund")
            )
        ).scalars().all()
        assert len(flagged) == 1
    finally:
        app.dependency_overrides.pop(get_pay_sofia_client, None)
