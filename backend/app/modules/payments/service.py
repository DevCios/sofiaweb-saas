from datetime import timedelta
from decimal import Decimal
import hashlib
import hmac
import secrets
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.enums import (
    ORDER_ALLOWED_TRANSITIONS,
    OrderStatus,
    OrderType,
    ReservationStatus,
    SiteDomainMode,
    SubdomainStatus,
    SubscriptionStatus,
)
from app.db.base import utc_now
from app.integrations.pay_sofia import (
    PaySofiaAPIError,
    PaySofiaClient,
    PaySofiaConfigError,
    PaySofiaNetworkError,
    PaySofiaOrderStatus,
    PaySofiaVerificationError,
    PaymentOrderCreate,
    PaymentOrderOut,
    RefundCreate,
    RefundOut,
)
from app.integrations.pay_sofia.attempts import create_payment_attempt
from app.integrations.pay_sofia.orders import (
    cancel_payment_order,
    create_payment_order,
    get_payment_order,
)
from app.integrations.pay_sofia.refunds import create_refund
from app.models.order import Order, Payment, PaymentTransaction, Subscription
from app.models.subdomain import Subdomain, SubdomainReservation
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.domains.service import mark_domain_cancelled, mark_domain_paid


def verify_pay_sofia_signature(
    raw_body: bytes,
    signature_header: str | None,
    secret: str,
) -> bool:
    """Constant-time HMAC-SHA256 verification for X-Sofia-Signature."""
    if not secret or not signature_header:
        return False
    sig = signature_header.strip()
    secret_bytes = secret.encode("utf-8")

    # Format 1: plain hex or "sha256=<hex>"
    candidate = sig[7:] if sig.lower().startswith("sha256=") else sig
    expected_raw = hmac.new(secret_bytes, raw_body, hashlib.sha256).hexdigest()
    if hmac.compare_digest(candidate.lower(), expected_raw.lower()):
        return True

    # Format 2: structured "t=<timestamp>,v1=<hex>"
    if "," in sig and "v1=" in sig:
        parts = dict(item.split("=", 1) for item in sig.split(",") if "=" in item)
        v1 = parts.get("v1", "").strip()
        ts = parts.get("t", "").strip()
        if v1:
            if ts:
                signed_payload = f"{ts}.".encode("utf-8") + raw_body
                expected_ts = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
                if hmac.compare_digest(v1.lower(), expected_ts.lower()):
                    return True
            if hmac.compare_digest(v1.lower(), expected_raw.lower()):
                return True

    return False


def _verify_remote_financial_integrity(
    order: Order,
    remote: PaymentOrderOut,
    expected_org_ref: str,
    existing_payment: Payment | None = None,
) -> None:
    if existing_payment and existing_payment.pay_sofia_order_id:
        if remote.id != existing_payment.pay_sofia_order_id:
            raise PaySofiaVerificationError(
                f"ID de orden PAY SOFIA no coincide ({remote.id} != {existing_payment.pay_sofia_order_id})."
            )
    if remote.consumer_order_ref != order.order_ref:
        raise PaySofiaVerificationError(
            f"Referencia externa no coincide ({remote.consumer_order_ref} != {order.order_ref})."
        )
    if remote.organization_ref != expected_org_ref:
        raise PaySofiaVerificationError(
            f"Organización no coincide ({remote.organization_ref} != {expected_org_ref})."
        )
    if remote.currency != order.currency or remote.currency != "PEN":
        raise PaySofiaVerificationError(
            f"Moneda inválida ({remote.currency} != {order.currency})."
        )
    if Decimal(remote.amount) != order.total_amount:
        raise PaySofiaVerificationError(
            f"Importe no coincide ({remote.amount} != {order.total_amount:.2f})."
        )


async def _upsert_transactions(
    db: AsyncSession,
    payment: Payment,
    remote: PaymentOrderOut,
) -> None:
    if not remote.transactions:
        return
    stmt = select(PaymentTransaction).where(PaymentTransaction.payment_id == payment.id)
    existing_rows = (await db.execute(stmt)).scalars().all()
    existing_by_tx_id = {tx.pay_sofia_tx_id: tx for tx in existing_rows}
    for rtx in remote.transactions:
        tx = existing_by_tx_id.get(rtx.id)
        if tx is None:
            tx = PaymentTransaction(
                payment_id=payment.id,
                pay_sofia_tx_id=rtx.id,
                provider_payment_id=rtx.provider_payment_id,
                status=rtx.status.value,
                status_detail=rtx.status_detail,
                amount=Decimal(rtx.amount),
                amount_refunded=Decimal(rtx.amount_refunded),
                fee_amount=Decimal(rtx.fee_amount) if rtx.fee_amount is not None else None,
                net_amount=Decimal(rtx.net_amount) if rtx.net_amount is not None else None,
                payment_method=rtx.payment_method,
                approved_at=rtx.approved_at,
            )
            db.add(tx)
        else:
            tx.provider_payment_id = rtx.provider_payment_id
            tx.status = rtx.status.value
            tx.status_detail = rtx.status_detail
            tx.amount = Decimal(rtx.amount)
            tx.amount_refunded = Decimal(rtx.amount_refunded)
            tx.fee_amount = Decimal(rtx.fee_amount) if rtx.fee_amount is not None else None
            tx.net_amount = Decimal(rtx.net_amount) if rtx.net_amount is not None else None
            tx.payment_method = rtx.payment_method
            tx.approved_at = rtx.approved_at


def _buys_domain(order: Order) -> bool:
    """The order pays for a domain registration (alone or with a plan)."""
    return order.order_type == OrderType.DOMAIN or order.domain_mode == SiteDomainMode.REGISTER_DOMAIN


async def _subdomain_taken_by_other(db: AsyncSession, order: Order) -> bool:
    """True if another customer owns the name or holds it with their own order."""
    if order.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
        site = (
            await db.execute(select(Subdomain).where(Subdomain.fqdn == order.subdomain_fqdn))
        ).scalar_one_or_none()
        return (
            site is not None
            and site.status != SubdomainStatus.RELEASED
            and site.customer_id not in (None, order.customer_id)
        )
    label = order.subdomain_fqdn.split(".")[0]
    subdomain = (
        await db.execute(select(Subdomain).where(Subdomain.label == label))
    ).scalar_one_or_none()
    if (
        subdomain is not None
        and subdomain.status != SubdomainStatus.RELEASED
        and subdomain.customer_id not in (None, order.customer_id)
    ):
        return True

    other_hold = select(SubdomainReservation.id).where(
        SubdomainReservation.label == label,
        SubdomainReservation.status == ReservationStatus.ACTIVE,
        SubdomainReservation.expires_at > utc_now(),
        SubdomainReservation.order_id.is_not(None),
        SubdomainReservation.order_id != order.id,
        SubdomainReservation.customer_id != order.customer_id,
    )
    return (await db.execute(other_hold)).first() is not None


async def _ensure_pending_subscription(db: AsyncSession, order: Order, site: Subdomain) -> None:
    """Initial PENDING subscription, activated after provisioning."""
    existing = select(Subscription).where(Subscription.order_id == order.id)
    if (await db.execute(existing)).scalar_one_or_none() is None and order.items:
        db.add(
            Subscription(
                customer_id=order.customer_id,
                plan_id=order.items[0].plan_id,
                order_id=order.id,
                subdomain_id=site.id,
                status=SubscriptionStatus.PENDING,
            )
        )


async def _apply_verified_payment_state(
    db: AsyncSession,
    *,
    order: Order,
    payment: Payment,
    remote: PaymentOrderOut,
    actor: User | None = None,
    actor_ip: str | None = None,
    source: str = "api_sync",
) -> None:
    """Apply verified PAY SOFIA status to GON.PE financial & commercial state machines.

    - Strictly separates financial state from provisioning/service state.
    - NEVER activates hosting/email services directly upon payment.
    - NEVER deletes customer data upon refund or dispute.
    """
    now = utc_now()
    previous_provider_status = payment.provider_status
    previous_order_status = order.status

    payment.pay_sofia_order_id = remote.id
    payment.provider = remote.provider
    payment.provider_status = remote.status.value
    payment.amount_refunded = Decimal(remote.amount_refunded)
    payment.checkout_url = remote.checkout_url
    payment.expires_at = remote.expires_at
    payment.last_synced_at = now
    payment.raw_last_response = remote.model_dump(mode="json")
    await _upsert_transactions(db, payment, remote)

    # 1. APPROVED -> confirm commercial order as PAID & convert subdomain reservation
    if remote.status == PaySofiaOrderStatus.APPROVED:
        # Money can arrive after the order was cancelled or the name went to someone else.
        is_domain_order = order.order_type == OrderType.DOMAIN
        refund_reason: str | None = None
        if order.status == OrderStatus.CANCELLED:
            refund_reason = "order_cancelled"
        elif (
            not is_domain_order
            and order.status == OrderStatus.PENDING_PAYMENT
            and await _subdomain_taken_by_other(db, order)
        ):
            refund_reason = "subdomain_taken"
            order.status = OrderStatus.CANCELLED
            order.cancelled_at = now

        if refund_reason and previous_provider_status != payment.provider_status:
            await record_audit(
                db,
                action="payment.requires_refund",
                resource_type="payment",
                resource_id=payment.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={
                    "source": source,
                    "order_ref": order.order_ref,
                    "reason": refund_reason,
                    "amount": str(payment.amount),
                },
            )

        if order.status == OrderStatus.PENDING_PAYMENT and is_domain_order:
            # Domain orders have no subdomain or subscription: the registration
            # worker picks the PAID domain up and registers it at Namecheap.
            order.status = OrderStatus.PAID
            order.paid_at = now
            await mark_domain_paid(db, order)

        elif order.status == OrderStatus.PENDING_PAYMENT and order.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
            # Plan on a full domain: the site row is the domain itself (no gon.pe label).
            order.status = OrderStatus.PAID
            order.paid_at = now
            site = (
                await db.execute(select(Subdomain).where(Subdomain.fqdn == order.subdomain_fqdn))
            ).scalar_one_or_none()
            if site is None:
                site = Subdomain(
                    label=None,
                    fqdn=order.subdomain_fqdn,
                    customer_id=order.customer_id,
                    status=SubdomainStatus.RESERVED,
                    domain_mode=order.domain_mode,
                )
                db.add(site)
                await db.flush()
            else:
                if site.status == SubdomainStatus.RELEASED:
                    # Released earlier: start over, delegation must be shown again.
                    site.status = SubdomainStatus.RESERVED
                    site.delegation_verified_at = None
                    site.delegation_checked_at = None
                    site.delegation_last_result = None
                site.customer_id = order.customer_id
                site.domain_mode = order.domain_mode
            order.subdomain_id = site.id
            await _ensure_pending_subscription(db, order, site)
            if order.domain_mode == SiteDomainMode.REGISTER_DOMAIN:
                await mark_domain_paid(db, order)

        elif order.status == OrderStatus.PENDING_PAYMENT:
            order.status = OrderStatus.PAID
            order.paid_at = now

            # Convert active reservation into customer-owned RESERVED subdomain
            res_stmt = select(SubdomainReservation).where(
                SubdomainReservation.order_id == order.id,
            )
            reservation = (await db.execute(res_stmt)).scalar_one_or_none()
            label = (
                reservation.label
                if reservation
                else order.subdomain_fqdn.split(".")[0]
            )
            if reservation and reservation.status == ReservationStatus.ACTIVE:
                reservation.status = ReservationStatus.CONVERTED

            sub_stmt = select(Subdomain).where(Subdomain.label == label)
            subdomain = (await db.execute(sub_stmt)).scalar_one_or_none()
            if subdomain is None:
                subdomain = Subdomain(
                    label=label,
                    fqdn=order.subdomain_fqdn,
                    customer_id=order.customer_id,
                    status=SubdomainStatus.RESERVED,
                )
                db.add(subdomain)
                await db.flush()
            else:
                subdomain.customer_id = order.customer_id
                if subdomain.status == SubdomainStatus.RELEASED:
                    subdomain.status = SubdomainStatus.RESERVED

            order.subdomain_id = subdomain.id

            # A paid order outranks temporary holds that have no order yet.
            holds_stmt = select(SubdomainReservation).where(
                SubdomainReservation.label == label,
                SubdomainReservation.status == ReservationStatus.ACTIVE,
                SubdomainReservation.order_id.is_(None),
            )
            for hold in (await db.execute(holds_stmt)).scalars().all():
                hold.status = ReservationStatus.RELEASED
                hold.released_at = now

            await _ensure_pending_subscription(db, order, subdomain)

        if Decimal(remote.amount_refunded) > Decimal("0.00"):
            await record_audit(
                db,
                action="payment.partially_refunded",
                resource_type="payment",
                resource_id=payment.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={
                    "source": source,
                    "provider_status": remote.status.value,
                    "amount_refunded": remote.amount_refunded,
                },
            )

    # 2. CANCELLED (manual cancel OR expired by expires_at) -> cancel pending order & release reservation
    elif remote.status == PaySofiaOrderStatus.CANCELLED:
        if order.status == OrderStatus.PENDING_PAYMENT:
            order.status = OrderStatus.CANCELLED
            order.cancelled_at = now
            res_stmt = select(SubdomainReservation).where(
                SubdomainReservation.order_id == order.id,
                SubdomainReservation.status == ReservationStatus.ACTIVE,
            )
            reservation = (await db.execute(res_stmt)).scalar_one_or_none()
            if reservation:
                reservation.status = ReservationStatus.RELEASED
                reservation.released_at = now
            if _buys_domain(order):
                await mark_domain_cancelled(db, order)

    # 3. REFUNDED (full refund approved) -> mark order REFUNDED, NEVER auto-delete customer data
    elif remote.status == PaySofiaOrderStatus.REFUNDED:
        if OrderStatus.REFUNDED in ORDER_ALLOWED_TRANSITIONS.get(order.status, set()):
            order.status = OrderStatus.REFUNDED
            if _buys_domain(order):
                # A paid domain not yet sent to Namecheap must not be registered.
                await mark_domain_cancelled(db, order)

    # 4. DISPUTED -> audit alert, preserve data
    elif remote.status == PaySofiaOrderStatus.DISPUTED:
        await record_audit(
            db,
            action="payment.disputed",
            resource_type="payment",
            resource_id=payment.id,
            actor=actor,
            actor_ip=actor_ip,
            after_state={
                "source": source,
                "order_ref": order.order_ref,
                "provider_status": remote.status.value,
            },
        )

    if (
        previous_provider_status != payment.provider_status
        or previous_order_status != order.status
    ):
        await record_audit(
            db,
            action="payment.status_synced",
            resource_type="payment",
            resource_id=payment.id,
            actor=actor,
            actor_ip=actor_ip,
            before_state={
                "provider_status": previous_provider_status,
                "order_status": previous_order_status.value,
            },
            after_state={
                "source": source,
                "provider_status": payment.provider_status,
                "order_status": order.status.value,
                "amount_refunded": str(payment.amount_refunded),
            },
        )


def _translate_pay_sofia_error(exc: Exception) -> HTTPException:
    if isinstance(exc, PaySofiaConfigError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, PaySofiaNetworkError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, PaySofiaVerificationError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, PaySofiaAPIError):
        upstream = status.HTTP_409_CONFLICT if exc.status_code == 409 else status.HTTP_502_BAD_GATEWAY
        return HTTPException(status_code=upstream, detail=str(exc))
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Error interno procesando el pago.",
    )


async def initiate_payment_for_order(
    db: AsyncSession,
    *,
    order_id: UUID,
    customer: Customer,
    actor: User,
    pay_client: PaySofiaClient,
    actor_ip: str | None = None,
) -> tuple[Order, Payment]:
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

    if order.status != OrderStatus.PENDING_PAYMENT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El pedido no está pendiente de pago (estado actual: {order.status.value}).",
        )

    # Idempotency: query payments directly so we never read a stale relationship cache
    existing_pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.order_id == order.id)
        .order_by(Payment.created_at.desc())
    )
    existing_payments = (await db.execute(existing_pay_stmt)).scalars().all()
    existing_payment = next(
        (
            p
            for p in existing_payments
            if p.provider_status == PaySofiaOrderStatus.PENDING.value and p.checkout_url
        ),
        None,
    )
    if existing_payment:
        return order, existing_payment

    plan_name = order.items[0].plan_name if order.items else "Servicio GON.PE"
    concept = f"{plan_name} ({order.subdomain_fqdn})"[:120]
    cfg = pay_client.config
    return_url = f"{cfg.PAY_SOFIA_RETURN_URL_BASE}?order_id={order.id}"

    idempotency_key = f"gonpe-order-{order.id}-v1"
    payload = PaymentOrderCreate(
        consumer_order_ref=order.order_ref,
        product_code=cfg.PAY_SOFIA_PRODUCT_CODE,
        organization_ref=cfg.PAY_SOFIA_ORGANIZATION_REF,
        customer_ref=customer.customer_ref,
        payer_email=actor.email,
        concept=concept,
        currency="PEN",
        amount=f"{order.total_amount:.2f}",
        return_url=return_url,
        expires_in_minutes=cfg.PAY_SOFIA_DEFAULT_EXPIRES_MINUTES,
        correlation_id=order.order_ref,
    )

    try:
        remote = await create_payment_order(pay_client, payload, idempotency_key=idempotency_key)
        _verify_remote_financial_integrity(order, remote, cfg.PAY_SOFIA_ORGANIZATION_REF)
    except Exception as exc:
        if isinstance(exc, PaySofiaVerificationError):
            await record_audit(
                db,
                action="payment.verification_mismatch",
                resource_type="order",
                resource_id=order.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={"error": str(exc)},
            )
            await db.commit()
        raise _translate_pay_sofia_error(exc)

    payment = Payment(
        order_id=order.id,
        pay_sofia_order_id=remote.id,
        idempotency_key=idempotency_key,
        consumer_order_ref=remote.consumer_order_ref,
        organization_ref=remote.organization_ref,
        product_code=remote.product_code,
        provider=remote.provider,
        provider_status=remote.status.value,
        currency=remote.currency,
        amount=Decimal(remote.amount),
        amount_refunded=Decimal(remote.amount_refunded),
        checkout_url=remote.checkout_url,
        expires_at=remote.expires_at,
        last_synced_at=utc_now(),
        raw_last_response=remote.model_dump(mode="json"),
    )
    db.add(payment)
    await db.flush()
    await _upsert_transactions(db, payment, remote)

    await record_audit(
        db,
        action="payment.order_created",
        resource_type="payment",
        resource_id=payment.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "order_ref": order.order_ref,
            "pay_sofia_order_id": payment.pay_sofia_order_id,
            "amount": str(payment.amount),
            "provider_status": payment.provider_status,
        },
    )
    await db.commit()

    refreshed_payment = (
        await db.execute(
            select(Payment)
            .options(selectinload(Payment.transactions))
            .where(Payment.id == payment.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return order, refreshed_payment


async def sync_payment_by_pay_sofia_id(
    db: AsyncSession,
    *,
    pay_sofia_order_id: str,
    pay_client: PaySofiaClient,
    actor: User | None = None,
    actor_ip: str | None = None,
    source: str = "api_sync",
) -> tuple[Order, Payment]:
    pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.pay_sofia_order_id == pay_sofia_order_id)
    )
    payment = (await db.execute(pay_stmt)).scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago no encontrado.")

    order_stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == payment.order_id, Order.deleted_at.is_(None))
    )
    order = (await db.execute(order_stmt)).scalar_one()

    try:
        remote = await get_payment_order(pay_client, pay_sofia_order_id)
        _verify_remote_financial_integrity(
            order,
            remote,
            payment.organization_ref,
            existing_payment=payment,
        )
    except Exception as exc:
        if isinstance(exc, PaySofiaVerificationError):
            await record_audit(
                db,
                action="payment.verification_mismatch",
                resource_type="payment",
                resource_id=payment.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={"source": source, "error": str(exc)},
            )
            await db.commit()
        raise _translate_pay_sofia_error(exc)

    await _apply_verified_payment_state(
        db,
        order=order,
        payment=payment,
        remote=remote,
        actor=actor,
        actor_ip=actor_ip,
        source=source,
    )
    await db.commit()

    refreshed_payment = (
        await db.execute(
            select(Payment)
            .options(selectinload(Payment.transactions))
            .where(Payment.id == payment.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    refreshed_order = (
        await db.execute(select(Order).options(selectinload(Order.items)).where(Order.id == order.id))
    ).scalar_one()
    return refreshed_order, refreshed_payment


async def retry_order_payment_attempt(
    db: AsyncSession,
    *,
    order_id: UUID,
    customer: Customer,
    actor: User,
    pay_client: PaySofiaClient,
    actor_ip: str | None = None,
) -> tuple[Order, Payment]:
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

    if order.status != OrderStatus.PENDING_PAYMENT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Solo se puede reintentar un pedido pendiente de pago (estado: {order.status.value}).",
        )

    pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.order_id == order.id)
        .order_by(Payment.created_at.desc())
        .limit(1)
    )
    payment = (await db.execute(pay_stmt)).scalar_one_or_none()
    if not payment or not payment.pay_sofia_order_id:
        return await initiate_payment_for_order(
            db,
            order_id=order_id,
            customer=customer,
            actor=actor,
            pay_client=pay_client,
            actor_ip=actor_ip,
        )

    if payment.provider_status in {
        PaySofiaOrderStatus.APPROVED.value,
        PaySofiaOrderStatus.CANCELLED.value,
        PaySofiaOrderStatus.REFUNDED.value,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede reintentar una orden de pago en estado {payment.provider_status}.",
        )

    # Fresh unique idempotency key per logical retry attempt
    attempt_key = f"gonpe-attempt-{payment.id}-{secrets.token_hex(6)}"
    try:
        remote = await create_payment_attempt(
            pay_client,
            payment.pay_sofia_order_id,
            idempotency_key=attempt_key,
        )
        _verify_remote_financial_integrity(
            order,
            remote,
            payment.organization_ref,
            existing_payment=payment,
        )
    except Exception as exc:
        raise _translate_pay_sofia_error(exc)

    await _apply_verified_payment_state(
        db,
        order=order,
        payment=payment,
        remote=remote,
        actor=actor,
        actor_ip=actor_ip,
        source="retry_attempt",
    )
    await record_audit(
        db,
        action="payment.attempt_created",
        resource_type="payment",
        resource_id=payment.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={"attempt_key": attempt_key, "provider_status": remote.status.value},
    )
    await db.commit()

    refreshed_payment = (
        await db.execute(
            select(Payment)
            .options(selectinload(Payment.transactions))
            .where(Payment.id == payment.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return order, refreshed_payment


async def cancel_order_with_pay_sofia(
    db: AsyncSession,
    *,
    order_id: UUID,
    customer: Customer,
    actor: User,
    pay_client: PaySofiaClient,
    actor_ip: str | None = None,
) -> tuple[Order, Payment | None]:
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

    if order.status != OrderStatus.PENDING_PAYMENT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede cancelar un pedido en estado {order.status.value}.",
        )

    pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.order_id == order.id)
        .order_by(Payment.created_at.desc())
        .limit(1)
    )
    payment = (await db.execute(pay_stmt)).scalar_one_or_none()
    if (
        payment
        and payment.pay_sofia_order_id
        and payment.provider_status != PaySofiaOrderStatus.CANCELLED.value
    ):
        try:
            remote = await cancel_payment_order(pay_client, payment.pay_sofia_order_id)
            _verify_remote_financial_integrity(
                order,
                remote,
                payment.organization_ref,
                existing_payment=payment,
            )
        except Exception as exc:
            raise _translate_pay_sofia_error(exc)

        await _apply_verified_payment_state(
            db,
            order=order,
            payment=payment,
            remote=remote,
            actor=actor,
            actor_ip=actor_ip,
            source="customer_cancel",
        )
    else:
        now = utc_now()
        order.status = OrderStatus.CANCELLED
        order.cancelled_at = now
        res_stmt = select(SubdomainReservation).where(
            SubdomainReservation.order_id == order.id,
            SubdomainReservation.status == ReservationStatus.ACTIVE,
        )
        reservation = (await db.execute(res_stmt)).scalar_one_or_none()
        if reservation:
            reservation.status = ReservationStatus.RELEASED
            reservation.released_at = now
        if _buys_domain(order):
            await mark_domain_cancelled(db, order)

    await db.commit()
    refreshed_order = (
        await db.execute(select(Order).options(selectinload(Order.items)).where(Order.id == order.id))
    ).scalar_one()
    refreshed_payment = None
    if payment:
        refreshed_payment = (
            await db.execute(
                select(Payment)
                .options(selectinload(Payment.transactions))
                .where(Payment.id == payment.id)
            )
        ).scalar_one()
    return refreshed_order, refreshed_payment


async def admin_refund_payment(
    db: AsyncSession,
    *,
    payment_id: UUID,
    amount: str | None,
    reason: str,
    admin: User,
    pay_client: PaySofiaClient,
    actor_ip: str | None = None,
) -> tuple[RefundOut, Payment, Order]:
    pay_stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.id == payment_id)
    )
    payment = (await db.execute(pay_stmt)).scalar_one_or_none()
    if not payment or not payment.pay_sofia_order_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago no encontrado.")

    if payment.provider_status != PaySofiaOrderStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Solo se pueden reembolsar pagos aprobados (estado actual: {payment.provider_status}).",
        )

    remaining = payment.amount - payment.amount_refunded
    if remaining <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El pago ya fue reembolsado en su totalidad.",
        )
    if amount is not None and Decimal(amount) > remaining:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"El monto de reembolso ({amount}) excede el saldo reembolsable ({remaining:.2f}).",
        )

    refund_key = f"gonpe-refund-{payment.id}-{secrets.token_hex(6)}"
    refund_payload = RefundCreate(amount=amount, reason=reason)
    try:
        refund_out = await create_refund(
            pay_client,
            payment.pay_sofia_order_id,
            refund_payload,
            idempotency_key=refund_key,
        )
    except Exception as exc:
        raise _translate_pay_sofia_error(exc)

    await record_audit(
        db,
        action="admin.payment.refund_requested",
        resource_type="payment",
        resource_id=payment.id,
        actor=admin,
        actor_ip=actor_ip,
        after_state={
            "refund_id": refund_out.id,
            "amount": refund_out.amount,
            "status": refund_out.status.value,
            "reason": reason,
        },
    )
    await db.commit()

    # Re-sync order state from PAY SOFIA to reflect updated amount_refunded & status
    order, refreshed_payment = await sync_payment_by_pay_sofia_id(
        db,
        pay_sofia_order_id=payment.pay_sofia_order_id,
        pay_client=pay_client,
        actor=admin,
        actor_ip=actor_ip,
        source="admin_refund",
    )
    return refund_out, refreshed_payment, order


async def sync_pending_payments_batch(
    db: AsyncSession,
    *,
    pay_client: PaySofiaClient,
    min_interval_seconds: int = 60,
    batch_limit: int = 25,
) -> dict[str, int]:
    """Controlled non-aggressive synchronization for pending PAY SOFIA orders."""
    cutoff = utc_now() - timedelta(seconds=min_interval_seconds)
    stmt = (
        select(Payment)
        .where(
            Payment.provider_status == PaySofiaOrderStatus.PENDING.value,
            Payment.pay_sofia_order_id.is_not(None),
            (Payment.last_synced_at.is_(None)) | (Payment.last_synced_at <= cutoff),
        )
        .order_by(Payment.last_synced_at.asc().nullsfirst())
        .limit(batch_limit)
    )
    payments = (await db.execute(stmt)).scalars().all()

    synced = 0
    errors = 0
    for pay in payments:
        if not pay.pay_sofia_order_id:
            continue
        try:
            await sync_payment_by_pay_sofia_id(
                db,
                pay_sofia_order_id=pay.pay_sofia_order_id,
                pay_client=pay_client,
                source="celery_poll",
            )
            synced += 1
        except Exception:
            errors += 1
    return {"checked": len(payments), "synced": synced, "errors": errors}
