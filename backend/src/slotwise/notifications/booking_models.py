from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from slotwise.auth.models import now
from slotwise.db.base import Base


class WaitlistEntry(Base):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "customer_id", "request_key", name="uq_waitlist_request"),
        ForeignKeyConstraint(
            ["workspace_id", "service_id", "service_kind"],
            ["catalog_items.workspace_id", "catalog_items.id", "catalog_items.kind"],
        ),
        ForeignKeyConstraint(
            ["workspace_id", "location_id"], ["locations.workspace_id", "locations.id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "booking_id"], ["appointments.workspace_id", "appointments.id"]
        ),
        CheckConstraint("service_kind = 'services'", name="waitlist_service_kind"),
        CheckConstraint(
            "status IN ('waiting','offered','accepted','expired','withdrawn')",
            name="waitlist_status",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[UUID]
    service_id: Mapped[UUID]
    service_kind: Mapped[str] = mapped_column(String(12), default="services")
    location_id: Mapped[UUID]
    preferences: Mapped[dict[str, object]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12), default="waiting")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    offer_starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offer_employee_id: Mapped[UUID | None]
    offer_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    booking_id: Mapped[UUID | None]


class BookingNotice(Base):
    __tablename__ = "booking_notices"
    __table_args__ = (
        UniqueConstraint("dedupe_key"),
        ForeignKeyConstraint(
            ["workspace_id", "appointment_id"], ["appointments.workspace_id", "appointments.id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "waitlist_id"],
            ["waitlist_entries.workspace_id", "waitlist_entries.id"],
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    appointment_id: Mapped[UUID | None]
    appointment_version: Mapped[int | None]
    waitlist_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(String(20))
    dedupe_key: Mapped[str] = mapped_column(String(120))
    payload: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suppressed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(50))
