from app.integrations.pay_sofia.client import PaySofiaClient
from app.integrations.pay_sofia.schemas import RefundCreate, RefundOut


async def create_refund(
    client: PaySofiaClient,
    order_id: str,
    payload: RefundCreate,
    *,
    idempotency_key: str,
) -> RefundOut:
    """Request full or partial refund in PAY SOFIA (requires refunds:write permission)."""
    raw = await client.request(
        "POST",
        f"/v1/payment-orders/{order_id}/refunds",
        json_body=payload.model_dump(mode="json", exclude_none=True),
        idempotency_key=idempotency_key,
    )
    return RefundOut.model_validate(raw)
