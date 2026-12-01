from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_customer, get_current_user
from app.db.session import get_db
from app.models.user import Customer, User
from app.modules.wizard.catalog import AUTHORIZED_WP_TEMPLATES, BUSINESS_CATEGORIES
from app.modules.wizard.schemas import (
    EmailConfigIn,
    WizardCatalogOut,
    WizardConfirmRequest,
    WizardStateOut,
    WordPressConfigIn,
)
from app.modules.wizard.service import (
    confirm_wizard_and_queue_provisioning,
    get_wizard_state,
    save_email_step,
    save_wordpress_step,
)

router = APIRouter(tags=["Wizard de Configuración"])


@router.get("/wizard/catalog", response_model=WizardCatalogOut)
async def get_wizard_catalog() -> WizardCatalogOut:
    return WizardCatalogOut(
        templates=AUTHORIZED_WP_TEMPLATES,
        categories=BUSINESS_CATEGORIES,
    )


@router.get("/orders/{order_id}/wizard", response_model=WizardStateOut)
async def read_order_wizard(
    order_id: UUID,
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> WizardStateOut:
    return await get_wizard_state(db, order_id=order_id, customer=customer)


@router.put("/orders/{order_id}/wizard/wordpress", response_model=WizardStateOut)
async def update_wizard_wordpress(
    order_id: UUID,
    payload: WordPressConfigIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> WizardStateOut:
    return await save_wordpress_step(
        db,
        order_id=order_id,
        payload=payload,
        customer=customer,
        actor=current_user,
        actor_ip=get_client_ip(request),
    )


@router.put("/orders/{order_id}/wizard/email", response_model=WizardStateOut)
async def update_wizard_email(
    order_id: UUID,
    payload: EmailConfigIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> WizardStateOut:
    return await save_email_step(
        db,
        order_id=order_id,
        payload=payload,
        customer=customer,
        actor=current_user,
        actor_ip=get_client_ip(request),
    )


@router.post("/orders/{order_id}/wizard/confirm", response_model=WizardStateOut)
async def confirm_wizard(
    order_id: UUID,
    payload: WizardConfirmRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> WizardStateOut:
    return await confirm_wizard_and_queue_provisioning(
        db,
        order_id=order_id,
        confirm_installation=payload.confirm_installation,
        customer=customer,
        actor=current_user,
        actor_ip=get_client_ip(request),
    )
