"""wordpress_shared_releases_and_rollouts

Revision ID: a9f3b81c4d2e
Revises: 1652975cebbc
Create Date: 2026-12-01 19:32:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a9f3b81c4d2e"
down_revision: Union[str, None] = "1652975cebbc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "hosting_services",
        sa.Column("wp_release_channel", sa.String(length=16), nullable=False, server_default="stable"),
    )
    op.add_column(
        "hosting_services",
        sa.Column("wp_core_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "hosting_services",
        sa.Column("wp_shared_core", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index(
        op.f("ix_hosting_services_wp_release_channel"),
        "hosting_services",
        ["wp_release_channel"],
        unique=False,
    )

    op.create_table(
        "wp_release_artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "component_type",
            sa.Enum("CORE", "PLUGIN", "MU_PLUGIN", name="wp_component_type", native_enum=False),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active_canary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active_stable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="STAGED"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("staged_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("component_type", "slug", "version", name="uq_wp_release_component_slug_ver"),
    )
    op.create_index(
        op.f("ix_wp_release_artifacts_component_type"),
        "wp_release_artifacts",
        ["component_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_wp_release_artifacts_slug"),
        "wp_release_artifacts",
        ["slug"],
        unique=False,
    )
    op.create_index(
        op.f("ix_wp_release_artifacts_is_active_canary"),
        "wp_release_artifacts",
        ["is_active_canary"],
        unique=False,
    )
    op.create_index(
        op.f("ix_wp_release_artifacts_is_active_stable"),
        "wp_release_artifacts",
        ["is_active_stable"],
        unique=False,
    )

    op.create_table(
        "wp_rollout_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "component_type",
            sa.Enum("CORE", "PLUGIN", "MU_PLUGIN", name="wp_rollout_component_type", native_enum=False),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("target_version", sa.String(length=40), nullable=False),
        sa.Column("previous_version", sa.String(length=40), nullable=True),
        sa.Column(
            "channel",
            sa.Enum("CANARY", "STABLE", name="wp_release_channel", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("PENDING", "RUNNING", "COMPLETED", "FAILED", "ROLLED_BACK", name="wp_rollout_status", native_enum=False),
            nullable=False,
        ),
        sa.Column("total_tenants", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_tenants", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_tenants", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("triggered_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["triggered_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wp_rollout_jobs_component_type"), "wp_rollout_jobs", ["component_type"], unique=False)
    op.create_index(op.f("ix_wp_rollout_jobs_slug"), "wp_rollout_jobs", ["slug"], unique=False)
    op.create_index(op.f("ix_wp_rollout_jobs_channel"), "wp_rollout_jobs", ["channel"], unique=False)
    op.create_index(op.f("ix_wp_rollout_jobs_status"), "wp_rollout_jobs", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_wp_rollout_jobs_status"), table_name="wp_rollout_jobs")
    op.drop_index(op.f("ix_wp_rollout_jobs_channel"), table_name="wp_rollout_jobs")
    op.drop_index(op.f("ix_wp_rollout_jobs_slug"), table_name="wp_rollout_jobs")
    op.drop_index(op.f("ix_wp_rollout_jobs_component_type"), table_name="wp_rollout_jobs")
    op.drop_table("wp_rollout_jobs")

    op.drop_index(op.f("ix_wp_release_artifacts_is_active_stable"), table_name="wp_release_artifacts")
    op.drop_index(op.f("ix_wp_release_artifacts_is_active_canary"), table_name="wp_release_artifacts")
    op.drop_index(op.f("ix_wp_release_artifacts_slug"), table_name="wp_release_artifacts")
    op.drop_index(op.f("ix_wp_release_artifacts_component_type"), table_name="wp_release_artifacts")
    op.drop_table("wp_release_artifacts")

    op.drop_index(op.f("ix_hosting_services_wp_release_channel"), table_name="hosting_services")
    op.drop_column("hosting_services", "wp_shared_core")
    op.drop_column("hosting_services", "wp_core_version")
    op.drop_column("hosting_services", "wp_release_channel")
