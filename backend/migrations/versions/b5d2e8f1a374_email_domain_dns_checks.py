"""email for any domain: MX/DNS check state, auto nameservers for domains bought here"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b5d2e8f1a374"
down_revision: Union[str, None] = "f3c81d6a2b47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_EMAIL_TAGLINE = "Identidad profesional con tu propio subdominio gon.pe"
NEW_EMAIL_TAGLINE = "Correo profesional con tu propio dominio o uno .gon.pe"


def upgrade() -> None:
    with op.batch_alter_table("email_domains", schema=None) as batch_op:
        batch_op.add_column(sa.Column("mx_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("dns_checked_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("domains", schema=None) as batch_op:
        batch_op.add_column(sa.Column("nameservers_set_at", sa.DateTime(timezone=True), nullable=True))

    # Domains provisioned so far had their MX verified together with SPF in our own zones.
    op.execute("UPDATE email_domains SET mx_verified = spf_verified")
    # Only touches the email plan if its tagline was never edited.
    plans = sa.table("plans", sa.column("code", sa.String), sa.column("tagline", sa.String))
    op.execute(
        plans.update()
        .where(plans.c.code == "GON_CORREO", plans.c.tagline == OLD_EMAIL_TAGLINE)
        .values(tagline=NEW_EMAIL_TAGLINE)
    )


def downgrade() -> None:
    plans = sa.table("plans", sa.column("code", sa.String), sa.column("tagline", sa.String))
    op.execute(
        plans.update()
        .where(plans.c.code == "GON_CORREO", plans.c.tagline == NEW_EMAIL_TAGLINE)
        .values(tagline=OLD_EMAIL_TAGLINE)
    )
    with op.batch_alter_table("domains", schema=None) as batch_op:
        batch_op.drop_column("nameservers_set_at")

    with op.batch_alter_table("email_domains", schema=None) as batch_op:
        batch_op.drop_column("dns_checked_at")
        batch_op.drop_column("mx_verified")
