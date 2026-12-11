"""Domain sales through Namecheap.

Money flow: the customer pays the full sale price (cost + commission, in PEN)
through PAY SOFIA; only after PAY SOFIA confirms the payment does the worker
register the domain, and Namecheap debits only the cost from the prepaid
account balance.
"""

from dataclasses import dataclass
from datetime import timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
import secrets
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.enums import DomainStatus, OrderStatus, OrderType
from app.db.base import utc_now
from app.integrations.namecheap import (
    DomainContact,
    NamecheapAPIError,
    NamecheapClient,
    NamecheapConfigError,
    NamecheapError,
    NamecheapNetworkError,
    split_domain,
)
from app.models.domain import Domain
from app.models.order import Order, OrderItem
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.domains.pricing import calculate_domain_price, usd_to_pen
from app.modules.domains.schemas import DomainContactIn
from app.modules.provisioning.providers import get_dns_client

# Phase 1 sells 1-year registrations only.
REGISTRATION_YEARS = 1

_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z]{2,24}$")

# A domain in one of these states cannot be sold again.
_BLOCKING_STATUSES = {DomainStatus.PAID, DomainStatus.REGISTERING, DomainStatus.ACTIVE}

# Paid orders whose domain may still be registered (a plan order can be in its wizard).
_REGISTRABLE_ORDER_STATUSES = {OrderStatus.PAID, OrderStatus.CONFIGURING, OrderStatus.PROVISIONING}

# How long a REGISTERING row waits before the worker re-checks it with getInfo.
_REGISTERING_RECHECK = timedelta(minutes=5)


@dataclass(frozen=True)
class DomainQuote:
    domain: str
    available: bool
    reason: str | None = None
    cost_usd: Decimal | None = None
    commission_rate: Decimal | None = None
    sale_price_usd: Decimal | None = None
    usd_to_pen_rate: Decimal | None = None
    price_pen: Decimal | None = None


def normalize_domain(raw: str) -> str:
    domain = raw.strip().lower().rstrip(".")
    if domain.startswith(("http://", "https://")):
        domain = domain.split("://", 1)[1]
    if domain.startswith("www."):
        domain = domain[4:]
    if not _DOMAIN_RE.match(domain) or "xn--" in domain:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nombre de dominio inválido. Usa solo letras, números y guiones (ej. miempresa.com).",
        )
    _sld, tld = split_domain(domain)
    if tld not in settings.domain_allowed_tlds:
        allowed = ", ".join(f".{t}" for t in sorted(settings.domain_allowed_tlds))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"La extensión .{tld} no está disponible. Extensiones disponibles: {allowed}.",
        )
    return domain


def get_usd_to_pen_rate() -> Decimal:
    raw = settings.DOMAIN_USD_TO_PEN_RATE.strip()
    try:
        rate = Decimal(raw) if raw else Decimal("0")
    except InvalidOperation:
        rate = Decimal("0")
    if rate <= 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La venta de dominios no está habilitada (falta el tipo de cambio).",
        )
    return rate


def _translate_namecheap_error(exc: NamecheapError) -> HTTPException:
    if isinstance(exc, NamecheapConfigError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La venta de dominios no está disponible en este momento.",
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="No se pudo consultar el registrador de dominios. Intenta nuevamente.",
    )


async def quote_domain(client: NamecheapClient, domain: str) -> DomainQuote:
    """Availability + sale price in PEN. `domain` must be normalized already."""
    rate = get_usd_to_pen_rate()
    try:
        checks = await client.check_domains([domain])
        result = next((c for c in checks if c.domain == domain), None)
        if result is None or not result.available:
            return DomainQuote(domain=domain, available=False, reason="Dominio no disponible.")
        if result.is_premium:
            return DomainQuote(
                domain=domain,
                available=False,
                reason="Es un dominio premium; por ahora no se vende en la plataforma.",
            )
        _sld, tld = split_domain(domain)
        base_price = await client.get_register_price(tld, REGISTRATION_YEARS)
    except NamecheapError as exc:
        raise _translate_namecheap_error(exc) from None

    if base_price is None:
        return DomainQuote(domain=domain, available=False, reason="Extensión sin precio disponible.")

    cost = base_price + result.icann_fee
    price = calculate_domain_price(cost)
    return DomainQuote(
        domain=domain,
        available=True,
        cost_usd=price.cost_usd,
        commission_rate=price.commission_rate,
        sale_price_usd=price.sale_price_usd,
        usd_to_pen_rate=rate,
        price_pen=usd_to_pen(price.sale_price_usd, rate),
    )


async def _domain_taken_in_platform(db: AsyncSession, domain: str) -> bool:
    blocking = select(Domain.id).where(
        Domain.domain_name == domain,
        Domain.status.in_(_BLOCKING_STATUSES),
    )
    if (await db.execute(blocking)).first() is not None:
        return True
    # An unpaid order holds the name only until it expires.
    pending = (
        select(Domain.id)
        .join(Order, Order.id == Domain.order_id)
        .where(
            Domain.domain_name == domain,
            Domain.status == DomainStatus.PENDING_PAYMENT,
            Order.status == OrderStatus.PENDING_PAYMENT,
            Order.expires_at > utc_now(),
        )
    )
    return (await db.execute(pending)).first() is not None


async def quote_domain_for_sale(db: AsyncSession, client: NamecheapClient, raw_domain: str) -> DomainQuote:
    """Normalize, check the platform and the registrar; 409 if it cannot be sold."""
    domain = normalize_domain(raw_domain)
    if await _domain_taken_in_platform(db, domain):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este dominio ya tiene un pedido en curso.",
        )
    quote = await quote_domain(client, domain)
    if not quote.available or quote.price_pen is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=quote.reason or "Dominio no disponible.",
        )
    return quote


def build_domain_item(quote: DomainQuote) -> OrderItem:
    return OrderItem(
        plan_id=None,
        plan_code="DOMAIN_REGISTER",
        plan_name=f"Dominio {quote.domain}",
        service_type="DOMAIN",
        quantity=1,
        unit_price=quote.price_pen,
        total_price=quote.price_pen,
        plan_snapshot={"domain": quote.domain, "years": REGISTRATION_YEARS},
    )


def build_domain_record(
    *, order: Order, customer: Customer, quote: DomainQuote, contact: DomainContactIn
) -> Domain:
    return Domain(
        domain_name=quote.domain,
        customer_id=customer.id,
        order_id=order.id,
        status=DomainStatus.PENDING_PAYMENT,
        years=REGISTRATION_YEARS,
        cost_usd=quote.cost_usd,
        commission_rate=quote.commission_rate,
        sale_price_usd=quote.sale_price_usd,
        usd_to_pen_rate=quote.usd_to_pen_rate,
        price_pen=quote.price_pen,
        registrant_contact=contact.model_dump(mode="json"),
        registration_attempts=0,
    )


async def create_domain_order(
    db: AsyncSession,
    *,
    client: NamecheapClient,
    customer: Customer,
    actor: User,
    raw_domain: str,
    contact: DomainContactIn,
    actor_ip: str | None = None,
) -> tuple[Order, Domain]:
    quote = await quote_domain_for_sale(db, client, raw_domain)
    domain = quote.domain

    now = utc_now()
    order = Order(
        order_ref=f"GON-DOM-{secrets.token_hex(4).upper()}",
        order_type=OrderType.DOMAIN,
        customer_id=customer.id,
        subdomain_fqdn=domain,
        status=OrderStatus.PENDING_PAYMENT,
        currency="PEN",
        subtotal_amount=quote.price_pen,
        total_amount=quote.price_pen,
        expires_at=now + timedelta(minutes=settings.ORDER_EXPIRES_MINUTES),
    )
    order.items.append(build_domain_item(quote))
    db.add(order)
    await db.flush()

    record = build_domain_record(order=order, customer=customer, quote=quote, contact=contact)
    db.add(record)
    await db.flush()

    await record_audit(
        db,
        action="domain.order_create",
        resource_type="order",
        resource_id=order.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "order_ref": order.order_ref,
            "domain": domain,
            "cost_usd": str(quote.cost_usd),
            "commission_rate": str(quote.commission_rate),
            "price_pen": str(quote.price_pen),
        },
    )
    await db.commit()

    order = (
        await db.execute(select(Order).options(selectinload(Order.items)).where(Order.id == order.id))
    ).scalar_one()
    return order, record


# --- Payment state hooks (called from payments.service) ---------------------


async def _domain_for_order(db: AsyncSession, order: Order) -> Domain | None:
    return (await db.execute(select(Domain).where(Domain.order_id == order.id))).scalar_one_or_none()


async def mark_domain_paid(db: AsyncSession, order: Order) -> None:
    record = await _domain_for_order(db, order)
    if record is not None and record.status == DomainStatus.PENDING_PAYMENT:
        record.status = DomainStatus.PAID


async def mark_domain_cancelled(db: AsyncSession, order: Order) -> None:
    record = await _domain_for_order(db, order)
    if record is not None and record.status in {DomainStatus.PENDING_PAYMENT, DomainStatus.PAID}:
        record.status = DomainStatus.CANCELLED


# --- Registration worker ----------------------------------------------------


def _contact_from_record(record: Domain) -> DomainContact:
    c: dict[str, Any] = record.registrant_contact
    return DomainContact(
        first_name=c["first_name"],
        last_name=c["last_name"],
        organization=c.get("organization"),
        address1=c["address1"],
        address2=c.get("address2"),
        city=c["city"],
        state_province=c["state_province"],
        postal_code=c["postal_code"],
        country=c["country"].upper(),
        phone=c["phone"],
        email=c["email"],
    )


def _set_order_status(order: Order, new_status: OrderStatus) -> None:
    if order.status == new_status:
        return
    order.status = new_status


async def _mark_active(record: Domain, order: Order, *, expires_at=None) -> None:
    now = utc_now()
    record.status = DomainStatus.ACTIVE
    record.last_error = None
    record.registered_at = record.registered_at or now
    if expires_at is not None:
        record.expires_at = expires_at.replace(tzinfo=timezone.utc) if expires_at.tzinfo is None else expires_at
    elif record.expires_at is None:
        record.expires_at = now + timedelta(days=365 * record.years)
    # A domain bought with a plan: the order becomes ACTIVE only when the site is provisioned.
    if order.order_type == OrderType.DOMAIN:
        _set_order_status(order, OrderStatus.ACTIVE)


async def _mark_failed(db: AsyncSession, record: Domain, order: Order, reason: str) -> None:
    record.status = DomainStatus.FAILED
    record.last_error = reason[:1000]
    _set_order_status(order, OrderStatus.PROVISIONING_FAILED)
    # Same signal the payments flow uses when money must go back to the customer.
    await record_audit(
        db,
        action="payment.requires_refund",
        resource_type="order",
        resource_id=order.id,
        after_state={
            "source": "domain_registration",
            "order_ref": order.order_ref,
            "domain": record.domain_name,
            "reason": reason[:300],
            "amount": str(order.total_amount),
        },
    )


def _nameservers_for(order: Order, client: NamecheapClient) -> list[str] | None:
    """A domain bought with a plan points straight at the platform nameservers."""
    if order.order_type == OrderType.PLAN:
        return [ns.rstrip(".") for ns in get_dns_client().config.platform_nameservers]
    return client.config.nameservers or None


async def _register(db: AsyncSession, client: NamecheapClient, record: Domain, order: Order) -> str:
    record.status = DomainStatus.REGISTERING
    record.registration_attempts += 1
    record.last_attempt_at = utc_now()
    if order.order_type == OrderType.DOMAIN and order.status == OrderStatus.PAID:
        _set_order_status(order, OrderStatus.PROVISIONING)
    # Persist REGISTERING before calling Namecheap: if the worker dies mid-call,
    # the next run checks getInfo instead of registering twice.
    await db.commit()

    try:
        result = await client.create_domain(
            record.domain_name,
            years=record.years,
            contact=_contact_from_record(record),
            nameservers=_nameservers_for(order, client),
        )
    except NamecheapAPIError as exc:
        if exc.domain_unavailable:
            await _mark_failed(db, record, order, f"Dominio no disponible al registrar: {exc}")
            return "failed"
        record.last_error = str(exc)[:1000]
        if record.registration_attempts >= settings.DOMAIN_MAX_REGISTRATION_ATTEMPTS:
            await _mark_failed(db, record, order, str(exc))
            return "failed"
        return "pending"
    except (NamecheapNetworkError, NamecheapConfigError) as exc:
        # Outcome unknown: stay REGISTERING and confirm with getInfo later.
        record.last_error = str(exc)[:1000]
        return "pending"

    record.namecheap_domain_id = result.domain_id
    record.namecheap_order_id = result.order_id
    record.namecheap_transaction_id = result.transaction_id
    record.charged_amount_usd = result.charged_amount
    if result.registered:
        await _mark_active(record, order)
        await record_audit(
            db,
            action="domain.registered",
            resource_type="domain",
            resource_id=record.id,
            after_state={
                "domain": record.domain_name,
                "namecheap_order_id": result.order_id,
                "charged_amount_usd": str(result.charged_amount),
            },
        )
        return "active"
    # Non real-time registration: confirmed later with getInfo.
    return "pending"


async def _recheck(db: AsyncSession, client: NamecheapClient, record: Domain, order: Order) -> str:
    try:
        info = await client.get_domain_info(record.domain_name)
    except NamecheapAPIError:
        info = None
    except (NamecheapNetworkError, NamecheapConfigError) as exc:
        record.last_error = str(exc)[:1000]
        return "pending"

    if info is not None and info.is_owner:
        record.namecheap_domain_id = record.namecheap_domain_id or info.domain_id
        await _mark_active(record, order, expires_at=info.expires_at)
        return "active"

    # Not in our account: the previous attempt did not register it.
    if record.registration_attempts >= settings.DOMAIN_MAX_REGISTRATION_ATTEMPTS:
        await _mark_failed(db, record, order, record.last_error or "No se pudo registrar el dominio.")
        return "failed"
    return await _register(db, client, record, order)


async def process_domain_registrations(
    db: AsyncSession,
    *,
    client: NamecheapClient,
    batch_limit: int = 10,
) -> dict[str, int]:
    """Registers paid domains and re-checks pending ones. Safe to run repeatedly."""
    counts = {"checked": 0, "active": 0, "pending": 0, "failed": 0}
    recheck_before = utc_now() - _REGISTERING_RECHECK
    skipped: list[Any] = []
    # One record per transaction: _register commits REGISTERING (the claim) before calling
    # Namecheap, and that commit releases every row lock taken by the SELECT. Locking a whole
    # batch would leave the rest unprotected, so an overlapping run could register a domain
    # twice and then flag the real registration as failed.
    for _ in range(batch_limit):
        stmt = (
            select(Domain)
            .where(
                (Domain.status == DomainStatus.PAID)
                | (
                    (Domain.status == DomainStatus.REGISTERING)
                    & ((Domain.last_attempt_at.is_(None)) | (Domain.last_attempt_at <= recheck_before))
                )
            )
            .order_by(Domain.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if skipped:
            stmt = stmt.where(Domain.id.not_in(skipped))
        record = (await db.execute(stmt)).scalar_one_or_none()
        if record is None:
            break
        order = (await db.execute(select(Order).where(Order.id == record.order_id))).scalar_one()
        if order.status not in _REGISTRABLE_ORDER_STATUSES:
            # Refunded or otherwise closed while waiting: never register.
            skipped.append(record.id)
            await db.commit()
            continue
        counts["checked"] += 1
        if record.status == DomainStatus.PAID:
            outcome = await _register(db, client, record, order)
        else:
            outcome = await _recheck(db, client, record, order)
        counts[outcome] += 1
        await db.commit()
    return counts
