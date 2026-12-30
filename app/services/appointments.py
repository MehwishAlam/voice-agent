"""Mock appointment scheduling: fixed weekday slots, real bookings."""

import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Appointment

SLOT_TIMES = (time(9, 0), time(10, 30), time(14, 0), time(15, 30))
DAYS_OFFERED = 5


class SlotUnavailable(Exception):
    pass


def open_slots(session: Session) -> list[datetime]:
    """Open slots over the next few weekdays, in clinic time, starting tomorrow."""
    zone = ZoneInfo(get_settings().clinic_timezone)
    day = datetime.now(zone).date()
    slots: list[datetime] = []
    while len(slots) < DAYS_OFFERED * len(SLOT_TIMES):
        day += timedelta(days=1)
        if day.weekday() < 5:
            slots += [datetime.combine(day, t, zone) for t in SLOT_TIMES]
    taken = set(
        session.scalars(select(Appointment.starts_at).where(Appointment.starts_at >= slots[0]))
    )
    return [slot for slot in slots if slot.astimezone(UTC) not in taken]


def slot_id(slot: datetime) -> str:
    return slot.strftime("%Y-%m-%dT%H:%M")


def spoken_time(slot: datetime) -> str:
    """Clinic-local time in words, such as "Monday, January 4 at 9:00 AM"."""
    local = slot.astimezone(ZoneInfo(get_settings().clinic_timezone))
    hour = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%A, %B')} {local.day} at {hour}"


def list_for_patient(session: Session, patient_id: uuid.UUID) -> list[Appointment]:
    query = select(Appointment).where(Appointment.patient_id == patient_id)
    return list(session.scalars(query.order_by(Appointment.starts_at)))


def book(session: Session, patient_id: uuid.UUID, requested: str) -> datetime:
    slot = next((s for s in open_slots(session) if slot_id(s) == requested), None)
    if slot is None:
        raise SlotUnavailable(requested)
    try:
        with session.begin_nested():
            session.add(Appointment(patient_id=patient_id, starts_at=slot))
    except IntegrityError as exc:  # Someone else took it between the check and the insert.
        raise SlotUnavailable(requested) from exc
    return slot
