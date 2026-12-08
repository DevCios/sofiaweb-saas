from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, require_roles
from app.core.enums import ServiceStatus, UserRole, WpComponentType, WpReleaseChannel
from app.db.session import get_db
from app.models.service import HostingService
from app.models.subdomain import Subdomain
from app.models.user import User
from app.models.wordpress_release import WpReleaseArtifact, WpRolloutJob
from app.modules.audit.service import record_audit
from app.modules.provisioning.providers import ProvisioningProviders, get_provisioning_providers
from app.modules.wordpress_releases.schemas import (
    StageCoreReleaseRequest,
    StagePluginReleaseRequest,
    TriggerRolloutRequest,
    UpdateTenantChannelRequest,
    WpComponentSummaryOut,
    WpReleaseArtifactOut,
    WpReleasesOverviewOut,
    WpRolloutJobOut,
    WpTenantOut,
)
from app.modules.wordpress_releases.service import (
    execute_rollout,
    get_active_base_plugin_slugs,
    get_active_core_version,
    rollback_rollout,
    stage_artifact,
)

router = APIRouter(prefix="/admin/wordpress", tags=["WordPress Releases & Plugins Base"])


@router.get("/overview", response_model=WpReleasesOverviewOut)
async def wordpress_releases_overview(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> WpReleasesOverviewOut:
    artifacts = (
        await db.execute(
            select(WpReleaseArtifact).order_by(
                WpReleaseArtifact.component_type.asc(),
                WpReleaseArtifact.slug.asc(),
                WpReleaseArtifact.created_at.desc(),
            )
        )
    ).scalars().all()

    grouped: dict[tuple[WpComponentType, str], list[WpReleaseArtifact]] = {}
    for art in artifacts:
        grouped.setdefault((art.component_type, art.slug), []).append(art)

    core_summary: WpComponentSummaryOut | None = None
    plugin_summaries: list[WpComponentSummaryOut] = []

    for (comp_type, slug), items in grouped.items():
        latest = items[0]
        canary_ver = next((i.version for i in items if i.is_active_canary), None)
        stable_ver = next((i.version for i in items if i.is_active_stable), None)
        summary = WpComponentSummaryOut(
            component_type=comp_type,
            slug=slug,
            display_name=latest.display_name,
            is_mandatory=any(i.is_mandatory for i in items),
            canary_version=canary_ver,
            stable_version=stable_ver,
            available_versions=[i.version for i in items],
        )
        if comp_type == WpComponentType.CORE:
            core_summary = summary
        elif comp_type == WpComponentType.PLUGIN:
            plugin_summaries.append(summary)

    hosting_rows = (
        await db.execute(
            select(HostingService.wp_release_channel).where(
                HostingService.deleted_at.is_(None),
                HostingService.status == ServiceStatus.ACTIVE,
            )
        )
    ).scalars().all()
    canary_count = sum(1 for c in hosting_rows if c == WpReleaseChannel.CANARY.value)
    stable_count = sum(1 for c in hosting_rows if c == WpReleaseChannel.STABLE.value)

    recent_rollouts = (
        await db.execute(select(WpRolloutJob).order_by(WpRolloutJob.created_at.desc()).limit(25))
    ).scalars().all()

    return WpReleasesOverviewOut(
        core=core_summary,
        plugins=plugin_summaries,
        canary_tenants_count=canary_count,
        stable_tenants_count=stable_count,
        recent_rollouts=[WpRolloutJobOut.model_validate(r) for r in recent_rollouts],
    )


@router.get("/releases", response_model=list[WpReleaseArtifactOut])
async def list_wordpress_releases(
    component_type: WpComponentType | None = Query(default=None),
    slug: str | None = Query(default=None),
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[WpReleaseArtifactOut]:
    stmt = select(WpReleaseArtifact).order_by(WpReleaseArtifact.created_at.desc())
    if component_type:
        stmt = stmt.where(WpReleaseArtifact.component_type == component_type)
    if slug:
        stmt = stmt.where(WpReleaseArtifact.slug == slug.strip().lower())
    rows = (await db.execute(stmt)).scalars().all()
    return [WpReleaseArtifactOut.model_validate(r) for r in rows]


@router.post("/releases/core", response_model=WpReleaseArtifactOut, status_code=status.HTTP_201_CREATED)
async def stage_wordpress_core_release(
    payload: StageCoreReleaseRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> WpReleaseArtifactOut:
    artifact = await stage_artifact(
        db,
        wp_client=providers.wordpress,
        component_type=WpComponentType.CORE,
        slug="wordpress",
        display_name="WordPress Core",
        version=payload.version,
        locale=payload.locale,
        is_mandatory=True,
        notes=payload.notes,
        actor=admin,
        actor_ip=get_client_ip(request),
    )
    return WpReleaseArtifactOut.model_validate(artifact)


@router.post("/releases/plugins", response_model=WpReleaseArtifactOut, status_code=status.HTTP_201_CREATED)
async def stage_wordpress_plugin_release(
    payload: StagePluginReleaseRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> WpReleaseArtifactOut:
    artifact = await stage_artifact(
        db,
        wp_client=providers.wordpress,
        component_type=WpComponentType.PLUGIN,
        slug=payload.slug,
        display_name=payload.display_name,
        version=payload.version,
        is_mandatory=payload.is_mandatory,
        notes=payload.notes,
        actor=admin,
        actor_ip=get_client_ip(request),
    )
    return WpReleaseArtifactOut.model_validate(artifact)


@router.post("/rollouts", response_model=WpRolloutJobOut, status_code=status.HTTP_201_CREATED)
async def trigger_wordpress_rollout(
    payload: TriggerRolloutRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> WpRolloutJobOut:
    slug = "wordpress" if payload.component_type == WpComponentType.CORE else payload.slug
    job = await execute_rollout(
        db,
        wp_client=providers.wordpress,
        component_type=payload.component_type,
        slug=slug,
        target_version=payload.target_version,
        channel=payload.channel,
        activate_on_tenants=payload.activate_on_tenants,
        actor=admin,
        actor_ip=get_client_ip(request),
    )
    return WpRolloutJobOut.model_validate(job)


@router.post("/rollouts/{rollout_id}/rollback", response_model=WpRolloutJobOut)
async def rollback_wordpress_rollout(
    rollout_id: UUID,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> WpRolloutJobOut:
    job = await rollback_rollout(
        db,
        wp_client=providers.wordpress,
        rollout_id=rollout_id,
        actor=admin,
        actor_ip=get_client_ip(request),
    )
    return WpRolloutJobOut.model_validate(job)


@router.get("/tenants", response_model=list[WpTenantOut])
async def list_wordpress_tenants(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[WpTenantOut]:
    rows = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(HostingService.deleted_at.is_(None))
            .order_by(Subdomain.fqdn.asc())
        )
    ).all()
    return [
        WpTenantOut(
            hosting_id=hs.id,
            subdomain_fqdn=fqdn,
            status=hs.status.value,
            wp_release_channel=hs.wp_release_channel,
            wp_core_version=hs.wp_core_version,
            wp_shared_core=hs.wp_shared_core,
            wp_theme=hs.wp_theme,
        )
        for hs, fqdn in rows
    ]


@router.patch("/tenants/{hosting_id}/channel", response_model=WpTenantOut)
async def update_tenant_channel(
    hosting_id: UUID,
    payload: UpdateTenantChannelRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> WpTenantOut:
    row = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(HostingService.id == hosting_id, HostingService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant WordPress no encontrado.")

    hs, fqdn = row
    prev_channel = hs.wp_release_channel

    # Verify target channel is actually installed on VPS 2 before switching any tenant
    # (prevents leaving PROVISIONING/FAILED tenants stuck on an uninitialized channel).
    try:
        rel_status = await providers.wordpress.get_releases_status()
        ch_info = (rel_status.get("channels") or {}).get(payload.channel.value) or {}
        if not ch_info.get("core_ready"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"El canal '{payload.channel.value}' no está inicializado en VPS 2. "
                    "Promueve primero una versión de WordPress Core a ese canal."
                ),
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"No se pudo verificar el estado del canal en VPS 2: {exc}",
        ) from exc

    hs.wp_release_channel = payload.channel.value

    if payload.sync_now and hs.status == ServiceStatus.ACTIVE:
        base_plugins = await get_active_base_plugin_slugs(db, payload.channel.value)
        await providers.wordpress.sync_tenant_release(
            domain_name=fqdn,
            system_user=hs.cyberpanel_user or "gonpeuser",
            channel=payload.channel.value,
            base_plugins=base_plugins,
            run_db_upgrade=True,
        )
        core_ver = await get_active_core_version(db, payload.channel.value)
        if core_ver:
            hs.wp_core_version = core_ver

    await record_audit(
        db,
        action="admin.wordpress.tenant.channel_updated",
        resource_type="hosting_service",
        resource_id=hs.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"wp_release_channel": prev_channel},
        after_state={"wp_release_channel": hs.wp_release_channel, "fqdn": fqdn},
    )
    await db.commit()
    await db.refresh(hs)
    return WpTenantOut(
        hosting_id=hs.id,
        subdomain_fqdn=fqdn,
        status=hs.status.value,
        wp_release_channel=hs.wp_release_channel,
        wp_core_version=hs.wp_core_version,
        wp_shared_core=hs.wp_shared_core,
        wp_theme=hs.wp_theme,
    )
