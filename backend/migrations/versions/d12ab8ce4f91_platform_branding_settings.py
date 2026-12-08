"""add global per-installation platform branding settings"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d12ab8ce4f91"
down_revision: Union[str, None] = "c41f8a9d72b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "platform_branding",
        sa.Column("key", sa.String(length=32), primary_key=True),
        sa.Column("brand_name", sa.String(length=80), nullable=False, server_default="GON.PE"),
        sa.Column("tagline", sa.String(length=160), nullable=False, server_default="Dominio y hosting"),
        sa.Column("primary_color", sa.String(length=7), nullable=False, server_default="#4f39f6"),
        sa.Column("accent_color", sa.String(length=7), nullable=False, server_default="#111827"),
        sa.Column("support_email", sa.String(length=254), nullable=True),
        sa.Column("support_url", sa.String(length=500), nullable=True),
        sa.Column(
            "footer_text",
            sa.Text(),
            nullable=False,
            server_default="Plataforma SaaS de dominios, hosting web y correo empresarial.",
        ),
        sa.Column("logo_path", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute("INSERT INTO platform_branding (key) VALUES ('global')")


def downgrade() -> None:
    op.drop_table("platform_branding")
