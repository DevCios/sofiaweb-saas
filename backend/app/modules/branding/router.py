from datetime import timezone
import mimetypes
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, require_roles
from app.core.config import settings
from app.core.enums import UserRole
from app.db.base import utc_now
from app.db.session import get_db
from app.models.branding import PlatformBranding
from app.models.user import User
from app.modules.audit.service import record_audit
from app.modules.branding.schemas import BrandingOut, BrandingUpdate

router = APIRouter(tags=["Marca de plataforma"])
MAX_LOGO_BYTES = 2 * 1024 * 1024
ALLOWED_LOGOS = {
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
}


async def _get_branding(db: AsyncSession) -> PlatformBranding:
    row = await db.get(PlatformBranding, "global")
    if row is None:
        row = PlatformBranding(key="global")
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


def _to_out(row: PlatformBranding) -> BrandingOut:
    updated = row.updated_at
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    logo_url = "/gonpe-logo.png"
    if row.logo_path:
        logo_url = f"/api/v1/branding/logo?v={int(updated.timestamp())}"
    return BrandingOut(
        brand_name=row.brand_name,
        tagline=row.tagline,
        primary_color=row.primary_color,
        accent_color=row.accent_color,
        support_email=row.support_email,
        support_url=row.support_url,
        footer_text=row.footer_text,
        logo_url=logo_url,
        updated_at=updated.isoformat(),
    )


def _logo_directory() -> Path:
    directory = Path(settings.BRANDING_STORAGE_PATH).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _safe_logo_path(stored_path: str) -> Path:
    directory = _logo_directory()
    candidate = (directory / Path(stored_path).name).resolve()
    if candidate.parent != directory or not candidate.is_file():
        raise HTTPException(status_code=404, detail="No se encontró el logo configurado.")
    return candidate


async def _save_branding_audit(
    db: AsyncSession,
    *,
    row: PlatformBranding,
    before: dict[str, object],
    admin: User,
    request: Request,
) -> None:
    after = {
        "brand_name": row.brand_name,
        "tagline": row.tagline,
        "primary_color": row.primary_color,
        "accent_color": row.accent_color,
        "support_email": row.support_email,
        "support_url": row.support_url,
        "footer_text": row.footer_text,
        "logo_configured": bool(row.logo_path),
    }
    await record_audit(
        db,
        action="admin.branding.update",
        resource_type="platform_branding",
        resource_id="global",
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state=before,
        after_state=after,
    )


@router.get("/branding", response_model=BrandingOut)
async def read_public_branding(db: AsyncSession = Depends(get_db)) -> BrandingOut:
    return _to_out(await _get_branding(db))


@router.get("/branding/logo")
async def read_branding_logo(
    v: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    row = await _get_branding(db)
    if not row.logo_path:
        return RedirectResponse(url="/gonpe-logo.png", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    path = _safe_logo_path(row.logo_path)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=content_type, headers={"Cache-Control": "public, max-age=300"})


@router.get("/admin/branding", response_model=BrandingOut)
async def read_admin_branding(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> BrandingOut:
    return _to_out(await _get_branding(db))


@router.put("/admin/branding", response_model=BrandingOut)
async def update_admin_branding(
    payload: BrandingUpdate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> BrandingOut:
    row = await _get_branding(db)
    before = {
        "brand_name": row.brand_name,
        "tagline": row.tagline,
        "primary_color": row.primary_color,
        "accent_color": row.accent_color,
        "support_email": row.support_email,
        "support_url": row.support_url,
        "footer_text": row.footer_text,
        "logo_configured": bool(row.logo_path),
    }
    row.brand_name = payload.brand_name
    row.tagline = payload.tagline
    row.primary_color = payload.primary_color.lower()
    row.accent_color = payload.accent_color.lower()
    row.support_email = str(payload.support_email) if payload.support_email else None
    row.support_url = str(payload.support_url) if payload.support_url else None
    row.footer_text = payload.footer_text
    row.updated_at = utc_now()
    await _save_branding_audit(db, row=row, before=before, admin=admin, request=request)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.post("/admin/branding/logo", response_model=BrandingOut)
async def upload_branding_logo(
    request: Request,
    file: UploadFile = File(...),
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> BrandingOut:
    content = await file.read(MAX_LOGO_BYTES + 1)
    if len(content) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=413, detail="El logo no puede superar 2 MB.")
    suffix = next(
        (ext for ext, (_, signature) in ALLOWED_LOGOS.items() if content.startswith(signature)),
        None,
    )
    if suffix is None or (suffix == "jpg" and not content.endswith(b"\xff\xd9")):
        raise HTTPException(
            status_code=415,
            detail="Formato de logo inválido. Sube una imagen PNG o JPEG válida (máximo 2 MB).",
        )

    row = await _get_branding(db)
    before = {
        "brand_name": row.brand_name,
        "logo_configured": bool(row.logo_path),
    }
    directory = _logo_directory()
    filename = f"logo-{uuid4().hex}.{suffix}"
    destination = directory / filename
    destination.write_bytes(content)
    old_path = row.logo_path
    row.logo_path = filename
    row.updated_at = utc_now()
    await _save_branding_audit(db, row=row, before=before, admin=admin, request=request)
    try:
        await db.commit()
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    await db.refresh(row)
    if old_path and old_path != filename:
        previous = (directory / Path(old_path).name).resolve()
        if previous.parent == directory:
            previous.unlink(missing_ok=True)
    return _to_out(row)


@router.delete("/admin/branding/logo", response_model=BrandingOut)
async def reset_branding_logo(
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> BrandingOut:
    row = await _get_branding(db)
    old_path = row.logo_path
    before = {"brand_name": row.brand_name, "logo_configured": bool(old_path)}
    row.logo_path = None
    row.updated_at = utc_now()
    await _save_branding_audit(db, row=row, before=before, admin=admin, request=request)
    await db.commit()
    await db.refresh(row)
    if old_path:
        directory = _logo_directory()
        previous = (directory / Path(old_path).name).resolve()
        if previous.parent == directory:
            previous.unlink(missing_ok=True)
    return _to_out(row)
