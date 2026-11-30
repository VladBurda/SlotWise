"""Durable booking notifications and customer waitlist offers."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "waitlist_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_key", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("service_kind", sa.String(12), nullable=False),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("preferences", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("offer_starts_at", sa.DateTime(timezone=True)),
        sa.Column("offer_employee_id", sa.Uuid()),
        sa.Column("offer_expires_at", sa.DateTime(timezone=True)),
        sa.Column("booking_id", sa.Uuid()),
        sa.UniqueConstraint("workspace_id", "id"),
        sa.UniqueConstraint(
            "workspace_id", "customer_id", "request_key", name="uq_waitlist_request"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "service_id", "service_kind"],
            ["catalog_items.workspace_id", "catalog_items.id", "catalog_items.kind"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "location_id"], ["locations.workspace_id", "locations.id"]
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "booking_id"], ["appointments.workspace_id", "appointments.id"]
        ),
        sa.CheckConstraint("service_kind = 'services'", name="waitlist_service_kind"),
        sa.CheckConstraint(
            "status IN ('waiting','offered','accepted','expired','withdrawn')",
            name="waitlist_status",
        ),
    )
    for column in ("workspace_id", "customer_id", "checked_at"):
        op.create_index(f"ix_waitlist_entries_{column}", "waitlist_entries", [column])
    op.create_table(
        "booking_notices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("appointment_id", sa.Uuid()),
        sa.Column("appointment_version", sa.Integer()),
        sa.Column("waitlist_id", sa.Uuid()),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("dedupe_key", sa.String(120), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("suppressed_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(50)),
        sa.UniqueConstraint("dedupe_key"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "appointment_id"], ["appointments.workspace_id", "appointments.id"]
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "waitlist_id"],
            ["waitlist_entries.workspace_id", "waitlist_entries.id"],
        ),
    )
    op.create_index("ix_booking_notices_due_at", "booking_notices", ["due_at"])


def downgrade() -> None:
    op.drop_table("booking_notices")
    op.drop_table("waitlist_entries")
