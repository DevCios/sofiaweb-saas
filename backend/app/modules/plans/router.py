from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_client_ip, require_roles
from app.core.enums import UserRole
from app.db.base import utc_now
from app.db.session import get_db
from app.models.plan import Plan, PlanFeature
from app.models.user import User
from app.modules.audit.service import record_audit
from app.modules.plans.schemas import PlanCreate, PlanOut, PlanUpdate

router = APIRouter(tags=["Planes"])


@router.get("/plans", response_model=list[PlanOut])
async def list_public_plans(db: AsyncSession = Depends(get_db)) -> list[PlanOut]:
    stmt = (
        select(Plan)
        .options(selectinload(Plan.features))
        .where(Plan.is_active.is_(True), Plan.deleted_at.is_(None))
        .order_by(Plan.sort_order.asc(), Plan.price_pen.asc())
    )
    plans = (await db.execute(stmt)).scalars().all()
    return [PlanOut.model_validate(p) for p in plans]


@router.get("/plans/{plan_id}", response_model=PlanOut)
async def get_public_plan(plan_id: UUID, db: AsyncSession = Depends(get_db)) -> PlanOut:
    stmt = (
        select(Plan)
        .options(selectinload(Plan.features))
        .where(Plan.id == plan_id, Plan.is_active.is_(True), Plan.deleted_at.is_(None))
    )
    plan = (await db.execute(stmt)).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan no encontrado.")
    return PlanOut.model_validate(plan)


@router.get("/admin/plans", response_model=list[PlanOut])
async def admin_list_plans(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[PlanOut]:
    stmt = (
        select(Plan)
        .options(selectinload(Plan.features))
        .where(Plan.deleted_at.is_(None))
        .order_by(Plan.sort_order.asc(), Plan.created_at.asc())
    )
    plans = (await db.execute(stmt)).scalars().all()
    return [PlanOut.model_validate(p) for p in plans]


@router.post("/admin/plans", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def admin_create_plan(
    payload: PlanCreate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> PlanOut:
    existing = await db.execute(select(Plan).where(Plan.code == payload.code))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un plan con el código {payload.code}.",
        )

    plan = Plan(
        code=payload.code,
        name=payload.name.strip(),
        tagline=payload.tagline.strip() if payload.tagline else None,
        description=payload.description,
        plan_type=payload.plan_type,
        billing_cycle=payload.billing_cycle,
        currency="PEN",
        price_pen=payload.price_pen,
        includes_hosting=payload.includes_hosting,
        includes_email=payload.includes_email,
        is_featured=payload.is_featured,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    for idx, feat in enumerate(payload.features):
        plan.features.append(
            PlanFeature(
                feature_key=feat.feature_key.strip(),
                label=feat.label.strip(),
                value_int=feat.value_int,
                value_str=feat.value_str,
                value_bool=feat.value_bool,
                sort_order=feat.sort_order or idx,
            )
        )

    db.add(plan)
    await db.flush()
    await record_audit(
        db,
        action="admin.plan.create",
        resource_type="plan",
        resource_id=plan.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        after_state={"code": plan.code, "name": plan.name, "price_pen": str(plan.price_pen)},
    )
    await db.commit()

    stmt = select(Plan).options(selectinload(Plan.features)).where(Plan.id == plan.id)
    created = (await db.execute(stmt)).scalar_one()
    return PlanOut.model_validate(created)


@router.patch("/admin/plans/{plan_id}", response_model=PlanOut)
async def admin_update_plan(
    plan_id: UUID,
    payload: PlanUpdate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> PlanOut:
    stmt = (
        select(Plan)
        .options(selectinload(Plan.features))
        .where(Plan.id == plan_id, Plan.deleted_at.is_(None))
    )
    plan = (await db.execute(stmt)).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan no encontrado.")

    before = {
        "name": plan.name,
        "price_pen": str(plan.price_pen),
        "is_active": plan.is_active,
        "includes_hosting": plan.includes_hosting,
        "includes_email": plan.includes_email,
        "features": [
            {
                "feature_key": feature.feature_key,
                "label": feature.label,
                "value_int": feature.value_int,
                "value_str": feature.value_str,
                "value_bool": feature.value_bool,
            }
            for feature in plan.features
        ],
    }
    updates = payload.model_dump(exclude_unset=True, exclude={"features"})
    for field, value in updates.items():
        setattr(plan, field, value.strip() if isinstance(value, str) else value)

    if payload.features is not None:
        plan.features.clear()
        await db.flush()
        for idx, feat in enumerate(payload.features):
            plan.features.append(
                PlanFeature(
                    feature_key=feat.feature_key.strip(),
                    label=feat.label.strip(),
                    value_int=feat.value_int,
                    value_str=feat.value_str,
                    value_bool=feat.value_bool,
                    sort_order=feat.sort_order or idx,
                )
            )

    await record_audit(
        db,
        action="admin.plan.update",
        resource_type="plan",
        resource_id=plan.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state=before,
        after_state={
            "name": plan.name,
            "price_pen": str(plan.price_pen),
            "is_active": plan.is_active,
            "includes_hosting": plan.includes_hosting,
            "includes_email": plan.includes_email,
            "features": [
                {
                    "feature_key": feature.feature_key.strip(),
                    "label": feature.label.strip(),
                    "value_int": feature.value_int,
                    "value_str": feature.value_str,
                    "value_bool": feature.value_bool,
                }
                for feature in payload.features
            ] if payload.features is not None else before["features"],
        },
    )
    await db.commit()

    refreshed = (
        await db.execute(select(Plan).options(selectinload(Plan.features)).where(Plan.id == plan.id))
    ).scalar_one()
    return PlanOut.model_validate(refreshed)


@router.delete("/admin/plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_plan(
    plan_id: UUID,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> None:
    stmt = select(Plan).where(Plan.id == plan_id, Plan.deleted_at.is_(None))
    plan = (await db.execute(stmt)).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan no encontrado.")

    plan.is_active = False
    plan.deleted_at = utc_now()
    await record_audit(
        db,
        action="admin.plan.delete",
        resource_type="plan",
        resource_id=plan.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        after_state={"code": plan.code, "is_active": False},
    )
    await db.commit()
