import json
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    get_client_ip,
    get_current_customer,
    get_current_user,
    require_roles,
)
from app.core.enums import OrderStatus, OrderType, UserRole
from app.db.session import get_db
from app.integrations.pay_sofia import (
    PaySofiaClient,
    PaySofiaOrderStatus,
    get_pay_sofia_config,
)
from app.models.order import Order, Payment
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.payments.schemas import (
    AdminRefundRequest,
    AdminRefundResponse,
    OrderPaymentStatusOut,
    PaymentOut,
    WebhookAckResponse,
)
from app.modules.payments.service import (
    admin_refund_payment,
    cancel_order_with_pay_sofia,
    initiate_payment_for_order,
    retry_order_payment_attempt,
    sync_payment_by_pay_sofia_id,
    verify_pay_sofia_signature,
)

router = APIRouter(tags=["Pagos (PAY SOFIA)"])


def get_pay_sofia_client() -> PaySofiaClient:
    return PaySofiaClient(config=get_pay_sofia_config())


def _build_order_payment_status(order: Order, payment: Payment | None) -> OrderPaymentStatusOut:
    wizard_enabled = order.order_type == OrderType.PLAN and order.status in {
        OrderStatus.PAID,
        OrderStatus.CONFIGURING,
    }
    can_retry = (
        order.status == OrderStatus.PENDING_PAYMENT
        and payment is not None
        and payment.provider_status == PaySofiaOrderStatus.REJECTED.value
    )
    return OrderPaymentStatusOut(
        order_id=order.id,
        order_ref=order.order_ref,
        order_type=order.order_type,
        order_status=order.status,
        subdomain_fqdn=order.subdomain_fqdn,
        wizard_enabled=wizard_enabled,
        can_retry=can_retry,
        payment=PaymentOut.model_validate(payment) if payment else None,
    )


@router.post("/orders/{order_id}/pay", response_model=OrderPaymentStatusOut)
async def pay_order(
    order_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderPaymentStatusOut:
    order, payment = await initiate_payment_for_order(
        db,
        order_id=order_id,
        customer=customer,
        actor=current_user,
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
    )
    return _build_order_payment_status(order, payment)


@router.get("/orders/{order_id}/payment-status", response_model=OrderPaymentStatusOut)
async def verify_order_payment_status(
    order_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderPaymentStatusOut:
    """Server-to-server verification against GET /v1/payment-orders/{id}.

    Browser return NEVER confirms payment on its own.
    """
    stmt = (
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.payments).selectinload(Payment.transactions),
        )
        .where(
            Order.id == order_id,
            Order.customer_id == customer.id,
            Order.deleted_at.is_(None),
        )
    )
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")

    pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.order_id == order.id)
        .order_by(Payment.created_at.desc())
        .limit(1)
    )
    latest_payment = (await db.execute(pay_stmt)).scalar_one_or_none()
    if not latest_payment or not latest_payment.pay_sofia_order_id:
        return _build_order_payment_status(order, latest_payment)

    synced_order, synced_payment = await sync_payment_by_pay_sofia_id(
        db,
        pay_sofia_order_id=latest_payment.pay_sofia_order_id,
        pay_client=pay_client,
        actor=current_user,
        actor_ip=get_client_ip(request),
        source="customer_status_check",
    )
    return _build_order_payment_status(synced_order, synced_payment)


@router.post("/orders/{order_id}/payment-attempts", response_model=OrderPaymentStatusOut)
async def retry_order_payment(
    order_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderPaymentStatusOut:
    order, payment = await retry_order_payment_attempt(
        db,
        order_id=order_id,
        customer=customer,
        actor=current_user,
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
    )
    return _build_order_payment_status(order, payment)


@router.post("/orders/{order_id}/payment-cancel", response_model=OrderPaymentStatusOut)
async def cancel_order_payment(
    order_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderPaymentStatusOut:
    order, payment = await cancel_order_with_pay_sofia(
        db,
        order_id=order_id,
        customer=customer,
        actor=current_user,
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
    )
    return _build_order_payment_status(order, payment)


@router.get("/payments/me", response_model=list[PaymentOut])
async def list_my_payments(
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> list[PaymentOut]:
    stmt = (
        select(Payment)
        .join(Order, Order.id == Payment.order_id)
        .options(selectinload(Payment.transactions))
        .where(Order.customer_id == customer.id, Order.deleted_at.is_(None))
        .order_by(Payment.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [PaymentOut.model_validate(p) for p in rows]


@router.post("/webhooks/pay-sofia", response_model=WebhookAckResponse)
async def receive_pay_sofia_webhook(
    request: Request,
    x_sofia_signature: str | None = Header(default=None, alias="X-Sofia-Signature"),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> WebhookAckResponse:
    """Receive signed PAY SOFIA webhook events (X-Sofia-Signature).

    Verifies HMAC signature AND re-verifies order state server-to-server via GET /v1/payment-orders/{id}.
    """
    secret = pay_client.config.PAY_SOFIA_WEBHOOK_SECRET.strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook secret de PAY SOFIA no configurado.",
        )

    raw_body = await request.body()
    if not verify_pay_sofia_signature(raw_body, x_sofia_signature, secret):
        await record_audit(
            db,
            action="webhook.pay_sofia.invalid_signature",
            resource_type="webhook",
            actor_ip=get_client_ip(request),
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firma X-Sofia-Signature inválida.",
        )

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="JSON inválido.")

    data = event.get("data") if isinstance(event, dict) else None
    payment_order_id = None
    if isinstance(event, dict):
        payment_order_id = event.get("payment_order_id")
        if not payment_order_id and isinstance(data, dict):
            payment_order_id = data.get("payment_order_id") or data.get("order_id") or data.get("id")

    if not payment_order_id:
        return WebhookAckResponse(received=True, verified=False)

    order, _payment = await sync_payment_by_pay_sofia_id(
        db,
        pay_sofia_order_id=str(payment_order_id),
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
        source=f"webhook:{event.get('type', 'unknown')}",
    )
    return WebhookAckResponse(
        received=True,
        verified=True,
        payment_order_id=str(payment_order_id),
        order_status=order.status,
    )


@router.get("/admin/payments", response_model=list[PaymentOut])
async def admin_list_payments(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[PaymentOut]:
    stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .order_by(Payment.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [PaymentOut.model_validate(p) for p in rows]


@router.post("/admin/payments/{payment_id}/sync", response_model=OrderPaymentStatusOut)
async def admin_sync_payment(
    payment_id: UUID,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderPaymentStatusOut:
    payment = (await db.execute(select(Payment).where(Payment.id == payment_id))).scalar_one_or_none()
    if not payment or not payment.pay_sofia_order_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago no encontrado.")

    order, synced = await sync_payment_by_pay_sofia_id(
        db,
        pay_sofia_order_id=payment.pay_sofia_order_id,
        pay_client=pay_client,
        actor=admin,
        actor_ip=get_client_ip(request),
        source="admin_manual_sync",
    )
    return _build_order_payment_status(order, synced)


@router.post("/admin/payments/{payment_id}/refund", response_model=AdminRefundResponse)
async def admin_create_refund(
    payment_id: UUID,
    payload: AdminRefundRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> AdminRefundResponse:
    refund_out, payment, order = await admin_refund_payment(
        db,
        payment_id=payment_id,
        amount=payload.amount,
        reason=payload.reason,
        admin=admin,
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
    )
    return AdminRefundResponse(
        refund_id=refund_out.id,
        payment_order_id=refund_out.payment_order_id,
        amount=refund_out.amount,
        status=refund_out.status,
        created_at=refund_out.created_at,
        payment=PaymentOut.model_validate(payment),
        order_status=order.status,
    )
