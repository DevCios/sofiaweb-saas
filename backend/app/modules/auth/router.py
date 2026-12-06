import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_client_ip, get_current_user
from app.core.enums import CustomerStatus, UserRole
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.integrations.turnstile.client import (
    TurnstileRejected,
    TurnstileUnavailable,
    verify_turnstile_token,
)
from app.db.base import utc_now
from app.db.session import get_db
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.auth.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["Autenticación"])


def _generate_customer_ref() -> str:
    return f"CUS-{secrets.token_hex(4).upper()}"


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    try:
        await verify_turnstile_token(payload.turnstile_token)
    except TurnstileRejected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se pudo validar la verificación anti-bots. Inténtalo nuevamente.",
        )
    except TurnstileUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La verificación de seguridad no está disponible. Inténtalo en unos momentos.",
        )

    email_normalized = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == email_normalized))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe una cuenta registrada con este correo electrónico.",
        )

    user = User(
        email=email_normalized,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=UserRole.CUSTOMER,
        is_active=True,
        last_login_at=utc_now(),
    )
    db.add(user)
    await db.flush()

    customer = Customer(
        user_id=user.id,
        customer_ref=_generate_customer_ref(),
        business_name=payload.business_name.strip() if payload.business_name else None,
        phone=payload.phone.strip() if payload.phone else None,
        document_type=payload.document_type.strip().upper() if payload.document_type else None,
        document_number=payload.document_number.strip() if payload.document_number else None,
        status=CustomerStatus.ACTIVE,
    )
    db.add(customer)
    await db.flush()

    await record_audit(
        db,
        action="auth.register",
        resource_type="user",
        resource_id=user.id,
        actor=user,
        actor_ip=get_client_ip(request),
        after_state={"email": user.email, "customer_ref": customer.customer_ref},
    )
    await db.commit()

    stmt = select(User).options(selectinload(User.customer)).where(User.id == user.id)
    loaded_user = (await db.execute(stmt)).scalar_one()

    return TokenResponse(
        access_token=create_access_token(loaded_user.id, loaded_user.role.value),
        refresh_token=create_refresh_token(loaded_user.id, loaded_user.role.value),
        user=UserOut.model_validate(loaded_user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    email_normalized = payload.email.strip().lower()
    stmt = (
        select(User)
        .options(selectinload(User.customer))
        .where(User.email == email_normalized, User.deleted_at.is_(None))
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta se encuentra deshabilitada.",
        )
    if (
        user.role == UserRole.CUSTOMER
        and user.customer
        and user.customer.status != CustomerStatus.ACTIVE
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta de cliente está suspendida o cerrada. Contacta a soporte.",
        )

    user.last_login_at = utc_now()
    await record_audit(
        db,
        action="auth.login",
        resource_type="user",
        resource_id=user.id,
        actor=user,
        actor_ip=get_client_ip(request),
    )
    await db.commit()

    return TokenResponse(
        access_token=create_access_token(user.id, user.role.value),
        refresh_token=create_refresh_token(user.id, user.role.value),
        user=UserOut.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    payload: RefreshRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    try:
        decoded = decode_token(payload.refresh_token)
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token inválido o expirado.",
        )
    if decoded.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tipo de token inválido.",
        )

    try:
        user_id = UUID(str(decoded.get("sub")))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido.")

    stmt = (
        select(User)
        .options(selectinload(User.customer))
        .where(User.id == user_id, User.deleted_at.is_(None), User.is_active.is_(True))
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario no disponible.")
    if (
        user.role == UserRole.CUSTOMER
        and user.customer
        and user.customer.status != CustomerStatus.ACTIVE
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta de cliente está suspendida o cerrada. Contacta a soporte.",
        )

    return TokenResponse(
        access_token=create_access_token(user.id, user.role.value),
        refresh_token=create_refresh_token(user.id, user.role.value),
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user)
