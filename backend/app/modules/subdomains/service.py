from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import ReservationStatus, SubdomainStatus
from app.core.security import generate_reservation_token
from app.db.base import utc_now
from app.models.subdomain import ReservedSubdomain, Subdomain, SubdomainReservation
from app.models.user import Customer
from app.modules.subdomains.validator import build_fqdn, validate_subdomain_syntax


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def expire_stale_reservations(db: AsyncSession) -> int:
    now = utc_now()
    stmt = (
        update(SubdomainReservation)
        .where(
            SubdomainReservation.status == ReservationStatus.ACTIVE,
            SubdomainReservation.expires_at <= now,
        )
        .values(status=ReservationStatus.EXPIRED, released_at=now)
    )
    result = await db.execute(stmt)
    return int(result.rowcount or 0)


async def check_subdomain_availability(
    db: AsyncSession,
    raw_subdomain: str,
) -> tuple[bool, str, str, str | None]:
    valid, label, syntax_error = validate_subdomain_syntax(raw_subdomain)
    fqdn = build_fqdn(label) if label else settings.BASE_DOMAIN
    if not valid:
        return False, label, fqdn, syntax_error

    await expire_stale_reservations(db)

    # Check DB reserved/blocked words
    reserved_stmt = select(ReservedSubdomain).where(ReservedSubdomain.label == label)
    if (await db.execute(reserved_stmt)).scalar_one_or_none():
        return False, label, fqdn, "Este subdominio se encuentra reservado o bloqueado."

    # Check blocked word entries as substrings
    blocked_words_stmt = select(ReservedSubdomain.label).where(
        ReservedSubdomain.reason == "BLOCKED_WORD"
    )
    blocked_words = (await db.execute(blocked_words_stmt)).scalars().all()
    for bw in blocked_words:
        if bw and bw in label:
            return False, label, fqdn, "Este subdominio contiene una palabra bloqueada."

    # Check already owned/registered subdomains
    existing_sub_stmt = select(Subdomain).where(
        Subdomain.label == label,
        Subdomain.deleted_at.is_(None),
        Subdomain.status != SubdomainStatus.RELEASED,
    )
    if (await db.execute(existing_sub_stmt)).scalar_one_or_none():
        return False, label, fqdn, "Este subdominio ya está registrado."

    # Check active temporary reservation
    now = utc_now()
    active_res_stmt = select(SubdomainReservation).where(
        SubdomainReservation.label == label,
        SubdomainReservation.status == ReservationStatus.ACTIVE,
        SubdomainReservation.expires_at > now,
    )
    if (await db.execute(active_res_stmt)).scalar_one_or_none():
        return False, label, fqdn, "Este subdominio tiene una reserva temporal en curso."

    return True, label, fqdn, None


async def create_temporary_reservation(
    db: AsyncSession,
    raw_subdomain: str,
    customer: Customer | None = None,
) -> SubdomainReservation:
    available, label, fqdn, reason = await check_subdomain_availability(db, raw_subdomain)
    if not available:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=reason or "El subdominio no está disponible.",
        )

    now = utc_now()
    reservation = SubdomainReservation(
        label=label,
        fqdn=fqdn,
        reservation_token=generate_reservation_token(),
        customer_id=customer.id if customer else None,
        status=ReservationStatus.ACTIVE,
        expires_at=now + timedelta(minutes=settings.SUBDOMAIN_RESERVATION_TTL_MINUTES),
    )
    db.add(reservation)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El subdominio acaba de ser reservado por otro usuario.",
        )
    return reservation


async def validate_active_reservation_for_customer(
    db: AsyncSession,
    reservation_token: str,
    customer: Customer,
) -> SubdomainReservation:
    await expire_stale_reservations(db)
    stmt = select(SubdomainReservation).where(
        SubdomainReservation.reservation_token == reservation_token,
    )
    reservation = (await db.execute(stmt)).scalar_one_or_none()
    if not reservation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La reserva de subdominio no existe.",
        )
    if reservation.status != ReservationStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La reserva de subdominio no está activa (estado: {reservation.status.value}).",
        )
    if _as_utc(reservation.expires_at) <= utc_now():
        reservation.status = ReservationStatus.EXPIRED
        reservation.released_at = utc_now()
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La reserva temporal del subdominio ha expirado. Por favor, verifíquelo nuevamente.",
        )
    if reservation.customer_id is not None and reservation.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta reserva de subdominio pertenece a otro cliente.",
        )
    if reservation.order_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Esta reserva ya está asociada a un pedido.",
        )
    return reservation
