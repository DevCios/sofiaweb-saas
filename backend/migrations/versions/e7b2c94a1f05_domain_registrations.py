"""domain registrations through Namecheap: order_type, nullable plan items, domains table"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7b2c94a1f05"
down_revision: Union[str, None] = "d12ab8ce4f91"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ORDER_TYPES = ("PLAN", "DOMAIN")
DOMAIN_STATUSES = (
    "PENDING_PAYMENT",
    "PAID",
    "REGISTERING",
    "ACTIVE",
    "FAILED",
    "CANCELLED",
    "EXPIRED",
)


def upgrade() -> None:
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "order_type",
                sa.Enum(*ORDER_TYPES, name="order_type", native_enum=False),
                nullable=False,
                server_default="PLAN",
            )
        )
        batch_op.create_index(batch_op.f("ix_orders_order_type"), ["order_type"], unique=False)

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.alter_column("plan_id", existing_type=sa.Uuid(), nullable=True)

    op.create_table(
        "domains",
        sa.Column("domain_name", sa.String(length=255), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(*DOMAIN_STATUSES, name="domain_status", native_enum=False),
            nullable=False,
        ),
        sa.Column("years", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("commission_rate", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("sale_price_usd", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("usd_to_pen_rate", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("price_pen", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("registrant_contact", sa.JSON(), nullable=False),
        sa.Column("namecheap_domain_id", sa.String(length=64), nullable=True),
        sa.Column("namecheap_order_id", sa.String(length=64), nullable=True),
        sa.Column("namecheap_transaction_id", sa.String(length=64), nullable=True),
        sa.Column("charged_amount_usd", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registration_attempts", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_domains_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_domains_order_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_domains")),
        sa.UniqueConstraint("order_id", name=op.f("uq_domains_order_id")),
    )
    with op.batch_alter_table("domains", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_domains_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_domains_domain_name"), ["domain_name"], unique=False)
        batch_op.create_index(batch_op.f("ix_domains_expires_at"), ["expires_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_domains_status"), ["status"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("domains", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_domains_status"))
        batch_op.drop_index(batch_op.f("ix_domains_expires_at"))
        batch_op.drop_index(batch_op.f("ix_domains_domain_name"))
        batch_op.drop_index(batch_op.f("ix_domains_customer_id"))
    op.drop_table("domains")

    # Fails on purpose if domain-order items (plan_id NULL) exist: they hold
    # payment history and must be handled manually, never deleted here.
    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.alter_column("plan_id", existing_type=sa.Uuid(), nullable=False)

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_orders_order_type"))
        batch_op.drop_column("order_type")
