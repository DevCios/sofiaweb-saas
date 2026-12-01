from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    get_client_ip,
    get_current_customer,
    require_roles,
)
from app.core.enums import UserRole
from app.db.session import get_db
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.customers.schemas import (
    AdminCustomerOut,
    AdminCustomerStatusUpdate,
    CustomerOut,
    CustomerUpdateRequest,
)

router = APIRouter(tags=["Clientes"])


@router.get("/customers/me", response_model=CustomerOut)
async def get_my_customer_profile(
    customer: Customer = Depends(get_current_customer),
) -> CustomerOut:
    return CustomerOut.model_validate(customer)


@router.patch("/customers/me", response_model=CustomerOut)
async def update_my_customer_profile(
    payload: CustomerUpdateRequest,
    request: Request,
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerOut:
    stmt = (
        select(Customer)
        .options(selectinload(Customer.user))
        .where(Customer.id == customer.id)
    )
    db_customer = (await db.execute(stmt)).scalar_one()

    before = {
        "business_name": db_customer.business_name,
        "phone": db_customer.phone,
        "document_type": db_customer.document_type,
        "document_number": db_customer.document_number,
        "address": db_customer.address,
    }
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(db_customer, field, value.strip() if isinstance(value, str) else value)

    await record_audit(
        db,
        action="customer.update_profile",
        resource_type="customer",
        resource_id=db_customer.id,
        actor=db_customer.user,
        actor_ip=get_client_ip(request),
        before_state=before,
        after_state=updates,
    )
    await db.commit()
    await db.refresh(db_customer)
    return CustomerOut.model_validate(db_customer)


@router.get("/admin/customers", response_model=list[AdminCustomerOut])
async def admin_list_customers(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[AdminCustomerOut]:
    stmt = (
        select(Customer)
        .options(selectinload(Customer.user))
        .where(Customer.deleted_at.is_(None))
        .order_by(Customer.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        AdminCustomerOut(
            id=c.id,
            user_id=c.user_id,
            customer_ref=c.customer_ref,
            business_name=c.business_name,
            document_type=c.document_type,
            document_number=c.document_number,
            phone=c.phone,
            address=c.address,
            status=c.status,
            created_at=c.created_at,
            updated_at=c.updated_at,
            email=c.user.email,
            full_name=c.user.full_name,
        )
        for c in rows
    ]


@router.patch("/admin/customers/{customer_id}/status", response_model=CustomerOut)
async def admin_update_customer_status(
    customer_id: UUID,
    payload: AdminCustomerStatusUpdate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> CustomerOut:
    stmt = select(Customer).where(Customer.id == customer_id, Customer.deleted_at.is_(None))
    customer = (await db.execute(stmt)).scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")

    previous_status = customer.status.value
    customer.status = payload.status
    await record_audit(
        db,
        action="admin.customer.update_status",
        resource_type="customer",
        resource_id=customer.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"status": previous_status},
        after_state={"status": payload.status.value},
    )
    await db.commit()
    await db.refresh(customer)
    return CustomerOut.model_validate(customer)
