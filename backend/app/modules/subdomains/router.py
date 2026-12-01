from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_client_ip,
    get_current_customer,
    get_current_user_optional,
    require_roles,
)
from app.core.enums import ReservationStatus, UserRole
from app.db.base import utc_now
from app.db.session import get_db
from app.models.subdomain import ReservedSubdomain, Subdomain, SubdomainReservation
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.subdomains.schemas import (
    MySubdomainsResponse,
    ReservedSubdomainCreate,
    ReservedSubdomainOut,
    SubdomainCheckRequest,
    SubdomainCheckResponse,
    SubdomainOut,
    SubdomainReservationOut,
    SubdomainReserveRequest,
)
from app.modules.subdomains.service import (
    check_subdomain_availability,
    create_temporary_reservation,
    expire_stale_reservations,
)
from app.modules.subdomains.validator import normalize_subdomain_input

router = APIRouter(tags=["Subdominios"])


@router.post("/subdomains/check", response_model=SubdomainCheckResponse)
async def check_subdomain(
    payload: SubdomainCheckRequest,
    db: AsyncSession = Depends(get_db),
) -> SubdomainCheckResponse:
    available, label, fqdn, reason = await check_subdomain_availability(db, payload.subdomain)
    await db.commit()
    return SubdomainCheckResponse(
        available=available,
        label=label,
        fqdn=fqdn,
        reason=reason,
    )


@router.post(
    "/subdomains/reserve",
    response_model=SubdomainReservationOut,
    status_code=status.HTTP_201_CREATED,
)
async def reserve_subdomain(
    payload: SubdomainReserveRequest,
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
) -> SubdomainReservationOut:
    customer = current_user.customer if current_user else None
    reservation = await create_temporary_reservation(db, payload.subdomain, customer=customer)
    await record_audit(
        db,
        action="subdomain.reserve_temp",
        resource_type="subdomain_reservation",
        resource_id=reservation.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        after_state={"fqdn": reservation.fqdn, "expires_at": reservation.expires_at.isoformat()},
    )
    await db.commit()
    await db.refresh(reservation)
    return SubdomainReservationOut.model_validate(reservation)


@router.post("/subdomains/reservations/{reservation_token}/release", status_code=status.HTTP_200_OK)
async def release_reservation(
    reservation_token: str,
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    stmt = select(SubdomainReservation).where(
        SubdomainReservation.reservation_token == reservation_token,
        SubdomainReservation.status == ReservationStatus.ACTIVE,
    )
    reservation = (await db.execute(stmt)).scalar_one_or_none()
    if not reservation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reserva activa no encontrada.",
        )
    if reservation.order_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No se puede liberar directamente una reserva asociada a un pedido. Cancele el pedido.",
        )
    if (
        reservation.customer_id is not None
        and (not current_user or not current_user.customer or current_user.customer.id != reservation.customer_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para liberar esta reserva.",
        )

    reservation.status = ReservationStatus.RELEASED
    reservation.released_at = utc_now()
    await record_audit(
        db,
        action="subdomain.release_temp",
        resource_type="subdomain_reservation",
        resource_id=reservation.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        after_state={"fqdn": reservation.fqdn, "status": "RELEASED"},
    )
    await db.commit()
    return {"status": "released", "fqdn": reservation.fqdn}


@router.get("/subdomains/me", response_model=MySubdomainsResponse)
async def my_subdomains(
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> MySubdomainsResponse:
    await expire_stale_reservations(db)
    await db.commit()

    sub_stmt = (
        select(Subdomain)
        .where(Subdomain.customer_id == customer.id, Subdomain.deleted_at.is_(None))
        .order_by(Subdomain.created_at.desc())
    )
    res_stmt = (
        select(SubdomainReservation)
        .where(
            SubdomainReservation.customer_id == customer.id,
            SubdomainReservation.status == ReservationStatus.ACTIVE,
        )
        .order_by(SubdomainReservation.created_at.desc())
    )
    subdomains = (await db.execute(sub_stmt)).scalars().all()
    reservations = (await db.execute(res_stmt)).scalars().all()

    return MySubdomainsResponse(
        subdomains=[SubdomainOut.model_validate(s) for s in subdomains],
        active_reservations=[SubdomainReservationOut.model_validate(r) for r in reservations],
    )


@router.get("/admin/subdomains", response_model=list[SubdomainOut])
async def admin_list_subdomains(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[SubdomainOut]:
    stmt = (
        select(Subdomain)
        .where(Subdomain.deleted_at.is_(None))
        .order_by(Subdomain.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [SubdomainOut.model_validate(r) for r in rows]


@router.get("/admin/reserved-subdomains", response_model=list[ReservedSubdomainOut])
async def admin_list_reserved_subdomains(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[ReservedSubdomainOut]:
    stmt = select(ReservedSubdomain).order_by(ReservedSubdomain.label.asc())
    rows = (await db.execute(stmt)).scalars().all()
    return [ReservedSubdomainOut.model_validate(r) for r in rows]


@router.post(
    "/admin/reserved-subdomains",
    response_model=ReservedSubdomainOut,
    status_code=status.HTTP_201_CREATED,
)
async def admin_add_reserved_subdomain(
    payload: ReservedSubdomainCreate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ReservedSubdomainOut:
    label = normalize_subdomain_input(payload.label)
    existing = await db.execute(select(ReservedSubdomain).where(ReservedSubdomain.label == label))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El término ya se encuentra en la lista de reservados/bloqueados.",
        )

    entry = ReservedSubdomain(label=label, reason=payload.reason.upper(), notes=payload.notes)
    db.add(entry)
    await db.flush()
    await record_audit(
        db,
        action="admin.reserved_subdomain.create",
        resource_type="reserved_subdomain",
        resource_id=entry.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        after_state={"label": entry.label, "reason": entry.reason},
    )
    await db.commit()
    await db.refresh(entry)
    return ReservedSubdomainOut.model_validate(entry)


@router.post("/admin/subdomains/expire-stale")
async def admin_expire_stale_reservations(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    expired_count = await expire_stale_reservations(db)
    await db.commit()
    return {"expired_reservations": expired_count}
