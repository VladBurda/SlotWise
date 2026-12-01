"""Explicit attendance outcomes for truthful analytics."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_appointments_status"), "appointments", type_="check")
    op.create_check_constraint(
        "status", "appointments", "status IN ('confirmed','cancelled','completed','no_show')"
    )


def downgrade() -> None:
    # Do not silently relabel recorded attendance when rolling back.
    op.drop_constraint(op.f("ck_appointments_status"), "appointments", type_="check")
    op.create_check_constraint("status", "appointments", "status IN ('confirmed','cancelled')")
