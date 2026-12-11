"""site domain modes: plans on a gon.pe subdomain, a domain bought with the plan, or the customer's own domain"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3c81d6a2b47"
down_revision: Union[str, None] = "e7b2c94a1f05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SITE_DOMAIN_MODES = ("GONPE_SUBDOMAIN", "REGISTER_DOMAIN", "EXTERNAL_DOMAIN")


def _mode_column() -> sa.Column:
    return sa.Column(
        "domain_mode",
        sa.Enum(*SITE_DOMAIN_MODES, name="site_domain_mode", native_enum=False),
        nullable=False,
        server_default="GONPE_SUBDOMAIN",
    )


def upgrade() -> None:
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(_mode_column())

    with op.batch_alter_table("subdomains", schema=None) as batch_op:
        batch_op.add_column(_mode_column())
        batch_op.add_column(sa.Column("delegation_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("delegation_checked_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("delegation_last_result", sa.String(length=255), nullable=True))
        # Full domains (minegocio.com) have no gon.pe label.
        batch_op.alter_column("label", existing_type=sa.String(length=63), nullable=True)


def downgrade() -> None:
    # Fails on purpose if full-domain sites (label NULL) exist: they back live
    # services and must be handled manually, never deleted here.
    with op.batch_alter_table("subdomains", schema=None) as batch_op:
        batch_op.alter_column("label", existing_type=sa.String(length=63), nullable=False)
        batch_op.drop_column("delegation_last_result")
        batch_op.drop_column("delegation_checked_at")
        batch_op.drop_column("delegation_verified_at")
        batch_op.drop_column("domain_mode")

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("domain_mode")
