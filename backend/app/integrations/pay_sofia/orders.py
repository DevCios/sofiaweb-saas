from app.integrations.pay_sofia.client import PaySofiaClient
from app.integrations.pay_sofia.schemas import PaymentOrderCreate, PaymentOrderOut


async def create_payment_order(
    client: PaySofiaClient,
    payload: PaymentOrderCreate,
    *,
    idempotency_key: str,
) -> PaymentOrderOut:
    raw = await client.request(
        "POST",
        "/v1/payment-orders",
        json_body=payload.model_dump(mode="json", exclude_none=True),
        idempotency_key=idempotency_key,
    )
    return PaymentOrderOut.model_validate(raw)


async def get_payment_order(
    client: PaySofiaClient,
    order_id: str,
) -> PaymentOrderOut:
    raw = await client.request("GET", f"/v1/payment-orders/{order_id}")
    return PaymentOrderOut.model_validate(raw)


async def cancel_payment_order(
    client: PaySofiaClient,
    order_id: str,
) -> PaymentOrderOut:
    raw = await client.request("POST", f"/v1/payment-orders/{order_id}/cancel")
    return PaymentOrderOut.model_validate(raw)
