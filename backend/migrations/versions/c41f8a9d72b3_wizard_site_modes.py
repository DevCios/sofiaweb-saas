"""add WordPress and static custom site modes to wizard"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c41f8a9d72b3"
down_revision: Union[str, None] = "a9f3b81c4d2e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("hosting_services", sa.Column("site_mode", sa.String(length=16), nullable=False, server_default="WORDPRESS"))
    op.add_column("wizard_configurations", sa.Column("site_mode", sa.String(length=16), nullable=False, server_default="WORDPRESS"))
    op.add_column("wizard_configurations", sa.Column("static_site_meta", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("wizard_configurations", "static_site_meta")
    op.drop_column("wizard_configurations", "site_mode")
    op.drop_column("hosting_services", "site_mode")
