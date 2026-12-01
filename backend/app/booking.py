"""Booking tools the agent can call. Opening hours are fixed for the MVP: Mon-Sat, hourly slots 10:00-17:00."""
from datetime import date, datetime, timedelta

from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import Booking

OPEN_DAYS = range(0, 6)  # Monday=0 .. Saturday=5
SLOTS = range(10, 18)


def free_slots(db, workspace_id: int, day: date, now: datetime | None = None) -> list[str]:
    now = now or datetime.now()
    if day.weekday() not in OPEN_DAYS:
        return []
    taken = {b.start for b in db.scalars(select(Booking).where(Booking.workspace_id == workspace_id,
                                                                  Booking.start >= datetime.combine(day, datetime.min.time()),
                                                                  Booking.start < datetime.combine(day + timedelta(days=1), datetime.min.time())))}
    return [f"{h:02d}:00" for h in SLOTS
            if (s := datetime(day.year, day.month, day.day, h)) not in taken and s > now]


def book(db, workspace_id: int, name: str, contact: str, service: str, start: datetime, now: datetime | None = None) -> Booking:
    if f"{start:%H:%M}" not in free_slots(db, workspace_id, start.date(), now):
        raise ValueError(f"{start:%a %d %b %H:%M} is not available")
    if not name.strip() or not contact.strip():
        raise ValueError("name and contact are required")
    b = Booking(workspace_id=workspace_id, name=name.strip(), contact=contact.strip(), service=service.strip() or "General", start=start)
    db.add(b)
    try:
        db.commit()
    except IntegrityError:  # two customers raced for the same slot
        db.rollback()
        raise ValueError(f"{start:%a %d %b %H:%M} was just taken")
    return b


def make_tools(db, workspace_id: int, created: list):
    @tool
    def check_availability(day: str) -> str:
        """List free appointment times for a date given as YYYY-MM-DD."""
        try:
            d = date.fromisoformat(day)
        except ValueError:
            return "Use the date format YYYY-MM-DD."
        slots = free_slots(db, workspace_id, d)
        return f"Free on {d:%A %d %B}: {', '.join(slots)}" if slots else f"No free slots on {d:%A %d %B} (closed Sundays or fully booked)."

    @tool
    def create_booking(name: str, contact: str, service: str, start: str) -> str:
        """Book an appointment. start is 'YYYY-MM-DD HH:MM'. Only call after the customer confirmed the slot."""
        try:
            b = book(db, workspace_id, name, contact, service, datetime.strptime(start, "%Y-%m-%d %H:%M"))
        except ValueError as e:
            return f"Could not book: {e}. Offer other free times."
        created.append(b)
        return f"Booked #{b.id}: {b.service} for {b.name} on {b.start:%A %d %B at %H:%M}."

    return [check_availability, create_booking]
