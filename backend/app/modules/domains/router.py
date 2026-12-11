from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_customer, get_current_user, require_roles
from app.core.enums import DomainStatus, UserRole
from app.db.session import get_db
from app.integrations.namecheap import NamecheapClient
from app.models.domain import Domain
from app.models.user import Customer, User
from app.modules.domains.schemas import (
    DomainAdminOut,
    DomainCheckRequest,
    DomainOrderCreate,
    DomainOrderOut,
    DomainOut,
    DomainQuoteOut,
)
from app.modules.domains.service import (
    REGISTRATION_YEARS,
    create_domain_order,
    normalize_domain,
    quote_domain,
)
from app.modules.orders.schemas import OrderOut

router = APIRouter(tags=["Dominios"])


def get_namecheap_client() -> NamecheapClient:
    return NamecheapClient()


@router.post("/domains/check", response_model=DomainQuoteOut)
async def check_domain(
    payload: DomainCheckRequest,
    client: NamecheapClient = Depends(get_namecheap_client),
) -> DomainQuoteOut:
    domain = normalize_domain(payload.domain)
    quote = await quote_domain(client, domain)
    return DomainQuoteOut(
        domain=quote.domain,
        available=quote.available,
        years=REGISTRATION_YEARS,
        price_pen=quote.price_pen,
        reason=quote.reason,
    )


@router.post("/domains/orders", response_model=DomainOrderOut, status_code=status.HTTP_201_CREATED)
async def order_domain(
    payload: DomainOrderCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    client: NamecheapClient = Depends(get_namecheap_client),
    db: AsyncSession = Depends(get_db),
) -> DomainOrderOut:
    order, record = await create_domain_order(
        db,
        client=client,
        customer=customer,
        actor=current_user,
        raw_domain=payload.domain,
        contact=payload.contact,
        actor_ip=get_client_ip(request),
    )
    return DomainOrderOut(order=OrderOut.model_validate(order), domain=DomainOut.model_validate(record))


@router.get("/domains/me", response_model=list[DomainOut])
async def my_domains(
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> list[DomainOut]:
    stmt = (
        select(Domain)
        .where(Domain.customer_id == customer.id, Domain.status != DomainStatus.CANCELLED)
        .order_by(Domain.created_at.desc())
    )
    return [DomainOut.model_validate(d) for d in (await db.execute(stmt)).scalars().all()]


@router.get("/admin/domains", response_model=list[DomainAdminOut])
async def admin_domains(
    status_filter: DomainStatus | None = None,
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[DomainAdminOut]:
    stmt = select(Domain).order_by(Domain.created_at.desc())
    if status_filter is not None:
        stmt = stmt.where(Domain.status == status_filter)
    return [DomainAdminOut.model_validate(d) for d in (await db.execute(stmt)).scalars().all()]
