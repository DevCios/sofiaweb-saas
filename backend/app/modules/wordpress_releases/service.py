from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import (
    ServiceStatus,
    WpComponentType,
    WpReleaseChannel,
    WpRolloutStatus,
)
from app.db.base import utc_now
from app.integrations.wordpress import WordPressClient
from app.models.service import HostingService
from app.models.subdomain import Subdomain
from app.models.user import User
from app.models.wordpress_release import WpReleaseArtifact, WpRolloutJob
from app.modules.audit.service import record_audit


async def get_active_base_plugin_slugs(db: AsyncSession, channel: str) -> list[str]:
    col = (
        WpReleaseArtifact.is_active_canary
        if channel == WpReleaseChannel.CANARY.value
        else WpReleaseArtifact.is_active_stable
    )
    rows = (
        await db.execute(
            select(WpReleaseArtifact.slug)
            .where(
                WpReleaseArtifact.component_type == WpComponentType.PLUGIN,
                col.is_(True),
            )
            .order_by(WpReleaseArtifact.slug.asc())
        )
    ).scalars().all()
    return list(dict.fromkeys(rows))


async def get_active_core_version(db: AsyncSession, channel: str) -> str | None:
    col = (
        WpReleaseArtifact.is_active_canary
        if channel == WpReleaseChannel.CANARY.value
        else WpReleaseArtifact.is_active_stable
    )
    return (
        await db.execute(
            select(WpReleaseArtifact.version).where(
                WpReleaseArtifact.component_type == WpComponentType.CORE,
                WpReleaseArtifact.slug == "wordpress",
                col.is_(True),
            )
        )
    ).scalar_one_or_none()


async def stage_artifact(
    db: AsyncSession,
    *,
    wp_client: WordPressClient,
    component_type: WpComponentType,
    slug: str,
    display_name: str,
    version: str,
    locale: str = "es_MX",
    is_mandatory: bool = False,
    notes: str | None = None,
    actor: User | None = None,
    actor_ip: str | None = None,
) -> WpReleaseArtifact:
    if component_type == WpComponentType.CORE:
        await wp_client.stage_core_release(version=version, locale=locale)
    else:
        await wp_client.stage_plugin_release(slug=slug, version=version)

    existing = (
        await db.execute(
            select(WpReleaseArtifact).where(
                WpReleaseArtifact.component_type == component_type,
                WpReleaseArtifact.slug == slug,
                WpReleaseArtifact.version == version,
            )
        )
    ).scalar_one_or_none()

    now = utc_now()
    if existing:
        existing.display_name = display_name
        existing.is_mandatory = is_mandatory
        existing.notes = notes if notes is not None else existing.notes
        existing.status = "STAGED"
        existing.staged_at = now
        artifact = existing
    else:
        artifact = WpReleaseArtifact(
            component_type=component_type,
            slug=slug,
            display_name=display_name,
            version=version,
            is_mandatory=is_mandatory,
            is_active_canary=False,
            is_active_stable=False,
            status="STAGED",
            notes=notes,
            staged_at=now,
        )
        db.add(artifact)
        await db.flush()

    await record_audit(
        db,
        action="admin.wordpress.release.staged",
        resource_type="wp_release_artifact",
        resource_id=artifact.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "component_type": component_type.value,
            "slug": slug,
            "version": version,
            "is_mandatory": is_mandatory,
        },
    )
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def execute_rollout(
    db: AsyncSession,
    *,
    wp_client: WordPressClient,
    component_type: WpComponentType,
    slug: str,
    target_version: str,
    channel: WpReleaseChannel,
    activate_on_tenants: bool = False,
    actor: User | None = None,
    actor_ip: str | None = None,
) -> WpRolloutJob:
    """Promotes a single Core or Base Plugin version to a channel and syncs tenants in that channel."""
    target = (
        await db.execute(
            select(WpReleaseArtifact).where(
                WpReleaseArtifact.component_type == component_type,
                WpReleaseArtifact.slug == slug,
                WpReleaseArtifact.version == target_version,
            )
        )
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Release {component_type.value} {slug}@{target_version} no encontrado. Prepáralo primero.",
        )

    channel_col = (
        WpReleaseArtifact.is_active_canary
        if channel == WpReleaseChannel.CANARY
        else WpReleaseArtifact.is_active_stable
    )
    previous = (
        await db.execute(
            select(WpReleaseArtifact).where(
                WpReleaseArtifact.component_type == component_type,
                WpReleaseArtifact.slug == slug,
                channel_col.is_(True),
            )
        )
    ).scalar_one_or_none()
    prev_version = previous.version if previous else None

    job = WpRolloutJob(
        component_type=component_type,
        slug=slug,
        target_version=target_version,
        previous_version=prev_version,
        channel=channel,
        status=WpRolloutStatus.RUNNING,
        triggered_by_user_id=actor.id if actor else None,
        started_at=utc_now(),
    )
    db.add(job)
    await db.flush()

    # 1. Atomically promote shared read-only channel symlink on VPS 2
    try:
        if component_type == WpComponentType.CORE:
            await wp_client.promote_core_release(version=target_version, channel=channel.value)
        else:
            await wp_client.promote_plugin_release(
                slug=slug, version=target_version, channel=channel.value
            )
    except Exception as exc:
        job.status = WpRolloutStatus.FAILED
        job.finished_at = utc_now()
        job.details = {"error": f"Falló promoción de canal en VPS 2: {exc}"}
        await db.commit()
        await db.refresh(job)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error promoviendo release en VPS 2: {exc}",
        ) from exc

    # 2. Update active channel flags in DB
    all_versions = (
        await db.execute(
            select(WpReleaseArtifact).where(
                WpReleaseArtifact.component_type == component_type,
                WpReleaseArtifact.slug == slug,
            )
        )
    ).scalars().all()
    for art in all_versions:
        if channel == WpReleaseChannel.CANARY:
            art.is_active_canary = art.id == target.id
        else:
            art.is_active_stable = art.id == target.id
    target.status = "PROMOTED"
    # autoflush is off: persist the new channel flags before they are queried below.
    await db.flush()

    # 3. Sync / upgrade DB / verify all active shared-core tenants in this channel
    tenants = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(
                HostingService.deleted_at.is_(None),
                HostingService.status == ServiceStatus.ACTIVE,
                HostingService.wp_shared_core.is_(True),
                HostingService.wp_release_channel == channel.value,
            )
        )
    ).all()

    base_plugins = await get_active_base_plugin_slugs(db, channel.value)
    tenant_results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for hs, fqdn in tenants:
        sys_user = hs.cyberpanel_user or "gonpeuser"
        try:
            if component_type == WpComponentType.CORE:
                # Re-materialize shared core hardlinks into tenant docroot AND upgrade DB,
                # since tenant core entries live at real paths (not symlinks) for PHP __FILE__ resolution.
                await wp_client.sync_tenant_release(
                    domain_name=fqdn,
                    system_user=sys_user,
                    channel=channel.value,
                    base_plugins=base_plugins,
                    activate_plugins=[],
                    run_db_upgrade=True,
                )
                await wp_client.upgrade_tenant_db(
                    domain_name=fqdn, system_user=sys_user, flush_cache=True
                )
                hs.wp_core_version = target_version
            else:
                await wp_client.sync_tenant_release(
                    domain_name=fqdn,
                    system_user=sys_user,
                    channel=channel.value,
                    base_plugins=base_plugins,
                    activate_plugins=[slug] if (activate_on_tenants or target.is_mandatory) else [],
                    run_db_upgrade=False,
                )
            await wp_client.verify_web_access(domain_name=fqdn, system_user=sys_user)
            succeeded += 1
            tenant_results.append({"fqdn": fqdn, "ok": True})
        except Exception as exc:
            failed += 1
            tenant_results.append({"fqdn": fqdn, "ok": False, "error": str(exc)[:200]})

    job.total_tenants = len(tenants)
    job.succeeded_tenants = succeeded
    job.failed_tenants = failed
    job.status = WpRolloutStatus.COMPLETED if failed == 0 else WpRolloutStatus.FAILED
    job.finished_at = utc_now()
    job.details = {"tenants": tenant_results}

    await record_audit(
        db,
        action="admin.wordpress.rollout.executed",
        resource_type="wp_rollout_job",
        resource_id=job.id,
        actor=actor,
        actor_ip=actor_ip,
        before_state={"previous_version": prev_version, "channel": channel.value},
        after_state={
            "component_type": component_type.value,
            "slug": slug,
            "target_version": target_version,
            "channel": channel.value,
            "status": job.status.value,
            "succeeded": succeeded,
            "failed": failed,
        },
    )
    await db.commit()
    await db.refresh(job)
    return job


async def rollback_rollout(
    db: AsyncSession,
    *,
    wp_client: WordPressClient,
    rollout_id: UUID,
    actor: User | None = None,
    actor_ip: str | None = None,
) -> WpRolloutJob:
    original = (
        await db.execute(select(WpRolloutJob).where(WpRolloutJob.id == rollout_id))
    ).scalar_one_or_none()
    if not original:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rollout no encontrado.")
    if not original.previous_version:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este rollout no tiene una versión anterior registrada para rollback.",
        )

    rollback_job = await execute_rollout(
        db,
        wp_client=wp_client,
        component_type=original.component_type,
        slug=original.slug,
        target_version=original.previous_version,
        channel=original.channel,
        activate_on_tenants=False,
        actor=actor,
        actor_ip=actor_ip,
    )
    original.status = WpRolloutStatus.ROLLED_BACK
    await db.commit()
    await db.refresh(rollback_job)
    return rollback_job
