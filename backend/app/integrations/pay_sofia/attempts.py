from app.integrations.pay_sofia.client import PaySofiaClient
from app.integrations.pay_sofia.schemas import PaymentOrderOut


async def create_payment_attempt(
    client: PaySofiaClient,
    order_id: str,
    *,
    idempotency_key: str,
) -> PaymentOrderOut:
    """Create a new checkout attempt on an existing PAY SOFIA order (e.g., after rejected)."""
    raw = await client.request(
        "POST",
        f"/v1/payment-orders/{order_id}/attempts",
        idempotency_key=idempotency_key,
    )
    return PaymentOrderOut.model_validate(raw)
