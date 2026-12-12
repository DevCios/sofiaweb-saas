from datetime import timedelta
from decimal import Decimal
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    get_client_ip,
    get_current_customer,
    get_current_user,
    require_roles,
)
from app.core.config import settings
from app.core.enums import (
    ORDER_ALLOWED_TRANSITIONS,
    DomainStatus,
    OrderStatus,
    ReservationStatus,
    SiteDomainMode,
    SubdomainStatus,
    UserRole,
)
from app.integrations.namecheap import NamecheapClient
from app.db.base import utc_now
from app.db.session import get_db
from app.integrations.pay_sofia import PaySofiaClient
from app.models.domain import Domain
from app.models.operations import AuditLog
from app.models.order import Order, OrderItem
from app.models.plan import Plan
from app.models.subdomain import Subdomain, SubdomainReservation
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.domains.router import get_namecheap_client
from app.modules.domains.service import (
    DomainQuote,
    build_domain_item,
    build_domain_record,
    quote_domain_for_sale,
)
from app.modules.orders.schemas import AdminDashboardOut, OrderCreateRequest, OrderOut
from app.modules.payments.router import get_pay_sofia_client
from app.modules.payments.service import cancel_order_with_pay_sofia
from app.modules.site_domains.service import full_domain_in_use, normalize_external_domain
from app.modules.subdomains.service import (
    expire_stale_reservations,
    validate_active_reservation_for_customer,
)

router = APIRouter(tags=["Pedidos"])


def _generate_order_ref() -> str:
    return f"GON-ORD-{secrets.token_hex(4).upper()}"


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: OrderCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    namecheap: NamecheapClient = Depends(get_namecheap_client),
    db: AsyncSession = Depends(get_db),
) -> OrderOut:
    # 1. Where the site will live: a reserved gon.pe subdomain or a full domain
    reservation: SubdomainReservation | None = None
    domain_quote: DomainQuote | None = None
    domain_mode = payload.domain_mode
    if payload.domain_mode == SiteDomainMode.GONPE_SUBDOMAIN:
        reservation = await validate_active_reservation_for_customer(
            db, payload.reservation_token or "", customer
        )
        site_fqdn = reservation.fqdn
    else:
        if payload.domain_mode == SiteDomainMode.REGISTER_DOMAIN:
            domain_quote = await quote_domain_for_sale(db, namecheap, payload.domain or "")
            site_fqdn = domain_quote.domain
        else:
            site_fqdn = normalize_external_domain(payload.domain or "")
        reason = await full_domain_in_use(db, site_fqdn, customer_id=customer.id)
        if reason:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)

    # 2. Validate active plan + load features for immutable snapshot
    plan_stmt = (
        select(Plan)
        .options(selectinload(Plan.features))
        .where(Plan.id == payload.plan_id, Plan.is_active.is_(True), Plan.deleted_at.is_(None))
    )
    plan = (await db.execute(plan_stmt)).scalar_one_or_none()
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El plan seleccionado no existe o no está disponible.",
        )

    if domain_mode == SiteDomainMode.EXTERNAL_EMAIL:
        # Keeping their own DNS only works for email: a website would need our A records too.
        if plan.includes_hosting or not plan.includes_email:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Para conservar los DNS de tu dominio elige un plan solo de correo.",
            )
        # A domain bought here has no DNS the customer can edit: we host its zone instead
        # and switch its nameservers ourselves.
        bought_here = (
            await db.execute(
                select(Domain.id).where(
                    Domain.domain_name == site_fqdn,
                    Domain.customer_id == customer.id,
                    Domain.status == DomainStatus.ACTIVE,
                )
            )
        ).first()
        if bought_here is not None:
            domain_mode = SiteDomainMode.EXTERNAL_DOMAIN

    now = utc_now()
    order_expires_at = now + timedelta(minutes=settings.ORDER_EXPIRES_MINUTES)

    total = plan.price_pen + (domain_quote.price_pen if domain_quote else Decimal("0"))
    order = Order(
        order_ref=_generate_order_ref(),
        customer_id=customer.id,
        domain_mode=domain_mode,
        subdomain_fqdn=site_fqdn,
        status=OrderStatus.PENDING_PAYMENT,
        currency=plan.currency,
        subtotal_amount=total,
        total_amount=total,
        expires_at=order_expires_at,
        notes=payload.notes,
    )
    snapshot = {
        "code": plan.code,
        "name": plan.name,
        "plan_type": plan.plan_type.value,
        "billing_cycle": plan.billing_cycle.value,
        "price_pen": str(plan.price_pen),
        "includes_hosting": plan.includes_hosting,
        "includes_email": plan.includes_email,
        "features": [
            {
                "key": f.feature_key,
                "label": f.label,
                "value_int": f.value_int,
                "value_str": f.value_str,
                "value_bool": f.value_bool,
            }
            for f in plan.features
        ],
    }
    # The plan item must stay first: the wizard and subscription read items[0].
    order.items.append(
        OrderItem(
            plan_id=plan.id,
            plan_code=plan.code,
            plan_name=plan.name,
            service_type=plan.plan_type.value,
            quantity=1,
            unit_price=plan.price_pen,
            total_price=plan.price_pen,
            plan_snapshot=snapshot,
        )
    )
    if domain_quote is not None:
        order.items.append(build_domain_item(domain_quote))
    db.add(order)
    await db.flush()

    if reservation is not None:
        # Bind reservation to customer & order and hold it until payment order expiry
        reservation.customer_id = customer.id
        reservation.order_id = order.id
        reservation.expires_at = order_expires_at
    if domain_quote is not None and payload.registrant_contact is not None:
        db.add(
            build_domain_record(
                order=order, customer=customer, quote=domain_quote, contact=payload.registrant_contact
            )
        )

    await record_audit(
        db,
        action="order.create",
        resource_type="order",
        resource_id=order.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        after_state={
            "order_ref": order.order_ref,
            "subdomain_fqdn": order.subdomain_fqdn,
            "domain_mode": order.domain_mode.value,
            "plan_code": plan.code,
            "total_amount": str(order.total_amount),
            "status": order.status.value,
        },
    )
    await db.commit()

    stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order.id)
    created = (await db.execute(stmt)).scalar_one()
    return OrderOut.model_validate(created)


@router.get("/orders", response_model=list[OrderOut])
async def list_my_orders(
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> list[OrderOut]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.customer_id == customer.id, Order.deleted_at.is_(None))
        .order_by(Order.created_at.desc())
    )
    orders = (await db.execute(stmt)).scalars().all()
    return [OrderOut.model_validate(o) for o in orders]


@router.get("/orders/{order_id}", response_model=OrderOut)
async def get_my_order(
    order_id: UUID,
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> OrderOut:
    # Anti-IDOR: strictly filter by authenticated customer_id
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.customer_id == customer.id,
            Order.deleted_at.is_(None),
        )
    )
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")
    return OrderOut.model_validate(order)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
async def cancel_my_order(
    order_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    pay_client: PaySofiaClient = Depends(get_pay_sofia_client),
    db: AsyncSession = Depends(get_db),
) -> OrderOut:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.customer_id == customer.id,
            Order.deleted_at.is_(None),
        )
    )
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")

    if OrderStatus.CANCELLED not in ORDER_ALLOWED_TRANSITIONS.get(order.status, set()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede cancelar un pedido en estado {order.status.value}.",
        )

    previous_status = order.status.value
    # Cancels at PAY SOFIA first, so the checkout link stops accepting money.
    # If PAY SOFIA cannot confirm it, the order is left untouched.
    refreshed, _payment = await cancel_order_with_pay_sofia(
        db,
        order_id=order.id,
        customer=customer,
        actor=current_user,
        pay_client=pay_client,
        actor_ip=get_client_ip(request),
    )
    if refreshed.status != OrderStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"PAY SOFIA no confirmó la cancelación (estado del pedido: {refreshed.status.value}).",
        )

    await record_audit(
        db,
        action="order.cancel",
        resource_type="order",
        resource_id=order.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        before_state={"status": previous_status},
        after_state={"status": OrderStatus.CANCELLED.value},
    )
    await db.commit()
    return OrderOut.model_validate(refreshed)


@router.get("/admin/orders", response_model=list[OrderOut])
async def admin_list_orders(
    status_filter: OrderStatus | None = None,
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[OrderOut]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.deleted_at.is_(None))
        .order_by(Order.created_at.desc())
    )
    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter)
    orders = (await db.execute(stmt)).scalars().all()
    return [OrderOut.model_validate(o) for o in orders]


@router.get("/admin/dashboard", response_model=AdminDashboardOut)
async def admin_dashboard(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> AdminDashboardOut:
    await expire_stale_reservations(db)
    await db.commit()

    total_customers = (
        await db.execute(select(func.count(Customer.id)).where(Customer.deleted_at.is_(None)))
    ).scalar_one()
    active_plans = (
        await db.execute(
            select(func.count(Plan.id)).where(Plan.is_active.is_(True), Plan.deleted_at.is_(None))
        )
    ).scalar_one()
    total_orders = (
        await db.execute(select(func.count(Order.id)).where(Order.deleted_at.is_(None)))
    ).scalar_one()
    pending_orders = (
        await db.execute(
            select(func.count(Order.id)).where(
                Order.status == OrderStatus.PENDING_PAYMENT, Order.deleted_at.is_(None)
            )
        )
    ).scalar_one()
    active_subdomains = (
        await db.execute(
            select(func.count(Subdomain.id)).where(
                Subdomain.status == SubdomainStatus.ACTIVE, Subdomain.deleted_at.is_(None)
            )
        )
    ).scalar_one()
    active_reservations = (
        await db.execute(
            select(func.count(SubdomainReservation.id)).where(
                SubdomainReservation.status == ReservationStatus.ACTIVE
            )
        )
    ).scalar_one()
    recent_audit_count = (await db.execute(select(func.count(AuditLog.id)))).scalar_one()

    return AdminDashboardOut(
        total_customers=int(total_customers),
        active_plans=int(active_plans),
        total_orders=int(total_orders),
        pending_payment_orders=int(pending_orders),
        active_subdomains=int(active_subdomains),
        active_reservations=int(active_reservations),
        recent_audit_count=int(recent_audit_count),
    )
