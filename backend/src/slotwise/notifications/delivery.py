"""Transactional notices with short, recoverable delivery leases."""

import asyncio
import json
import smtplib
from datetime import datetime, timedelta
from uuid import uuid4

from cryptography.fernet import InvalidToken
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from slotwise.auth.models import User, now
from slotwise.core.config import Settings
from slotwise.notifications.booking_models import BookingNotice, WaitlistEntry
from slotwise.notifications.mail import cipher, send_mail
from slotwise.notifications.models import AuthMail
from slotwise.scheduling.models import Appointment
from slotwise.tenants.models import Workspace


def notice(
    db: AsyncSession,
    settings: Settings,
    recipient: str,
    subject: str,
    body: str,
    *,
    workspace: Workspace,
    kind: str,
    key: str,
    due: datetime,
    appointment: Appointment | None = None,
    waitlist: WaitlistEntry | None = None,
) -> None:
    payload = json.dumps({"to": recipient, "subject": subject, "body": body})
    db.add(
        BookingNotice(
            workspace_id=workspace.id,
            appointment_id=appointment.id if appointment else None,
            appointment_version=appointment.version if appointment else None,
            waitlist_id=waitlist.id if waitlist else None,
            kind=kind,
            dedupe_key=key,
            payload=cipher(settings).encrypt(payload.encode()).decode(),
            due_at=due,
        )
    )


async def booking_notices(
    db: AsyncSession, settings: Settings, workspace: Workspace, row: Appointment, action: str
) -> None:
    if row.customer_user_id is None:
        return
    customer = await db.get(User, row.customer_user_id)
    assert customer is not None
    label = {"create": "confirmed", "reschedule": "rescheduled", "cancel": "cancelled"}[action]
    body = (
        f"Your appointment at {workspace.name} is {label}.\n"
        f"Start: {row.starts_at.isoformat()}\nReference: {row.id}\n"
        f"Manage your appointment: {settings.public_url}/book/{workspace.slug}"
    )
    key = f"appointment:{row.id}:{row.version}"
    notice(
        db,
        settings,
        customer.email,
        f"Appointment {label}",
        body,
        workspace=workspace,
        kind=action,
        key=f"{key}:{action}",
        due=now(),
        appointment=row,
    )
    due = row.starts_at - timedelta(hours=24)
    if row.status == "confirmed" and due > now():
        notice(
            db,
            settings,
            customer.email,
            "Appointment reminder",
            body.replace(f"is {label}", "is coming up in 24 hours"),
            workspace=workspace,
            kind="reminder",
            key=f"{key}:reminder",
            due=due,
            appointment=row,
        )


async def deliver_notice(factory: async_sessionmaker[AsyncSession], settings: Settings) -> bool:
    token = uuid4()
    async with factory() as db, db.begin():
        row = await db.scalar(
            select(BookingNotice)
            .where(
                BookingNotice.delivered_at.is_(None),
                BookingNotice.suppressed_at.is_(None),
                BookingNotice.due_at <= now(),
                BookingNotice.attempts < 8,
                or_(BookingNotice.lease_until.is_(None), BookingNotice.lease_until <= now()),
            )
            .order_by(BookingNotice.due_at, BookingNotice.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if row is None:
            return False
        workspace = await db.get(Workspace, row.workspace_id)
        valid = workspace is not None and not workspace.suspended
        if row.appointment_id:
            appointment = await db.get(Appointment, row.appointment_id)
            valid = (
                valid and appointment is not None and appointment.version == row.appointment_version
            )
            if row.kind == "reminder":
                valid = (
                    valid
                    and appointment is not None
                    and appointment.status == "confirmed"
                    and appointment.starts_at > now()
                )
        if row.waitlist_id:
            entry = await db.get(WaitlistEntry, row.waitlist_id)
            valid = (
                valid
                and bool(workspace and workspace.public_booking_enabled)
                and entry is not None
                and entry.status == "offered"
                and entry.offer_expires_at is not None
                and entry.offer_expires_at > now()
            )
        if not valid:
            row.suppressed_at, row.payload = now(), ""
            return True
        row.attempts += 1
        row.lease_token, row.lease_until = token, now() + timedelta(seconds=120)
        mail = AuthMail(id=row.id, payload=row.payload)
        attempt = row.attempts
    error_name = None
    try:
        await asyncio.to_thread(send_mail, settings, mail)
    except (smtplib.SMTPException, OSError, InvalidToken, ValueError) as error:
        error_name = type(error).__name__
    async with factory() as db, db.begin():
        row = await db.scalar(
            select(BookingNotice)
            .where(
                BookingNotice.id == mail.id,
                BookingNotice.lease_token == token,
            )
            .with_for_update()
        )
        if row is not None:
            row.lease_token, row.lease_until = None, None
            row.last_error = error_name
            if error_name:
                row.due_at = now() + timedelta(seconds=min(3600, 10 * 2**attempt))
            else:
                row.delivered_at, row.payload = now(), ""
    return True
