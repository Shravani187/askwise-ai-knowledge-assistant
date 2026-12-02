"""Centralized deterministic booking engine.

All availability checks, slot generation and booking mutations go through this module.
The LLM is never trusted for date arithmetic — only the backend decides what slots exist.

Supports:
- Workspace-specific business hours (per-weekday open/close times)
- Timezone-aware calculations
- Holidays
- Service catalog with configurable durations
- Past date/time rejection
- Closing-time overlap validation
- Concurrency-safe booking via DB unique constraint
- Cancellation and rescheduling (A13)
- Unique booking references (A15)
- Correct weekday calculation (A07, A41)
"""
import json
import random
import re
import string
from datetime import date, datetime, timedelta, timezone

import pytz
from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import Booking, Workspace

# ---------------------------------------------------------------------------
# Default fallback settings (used when workspace has no structured hours)
# ---------------------------------------------------------------------------
_DEFAULT_HOURS = {
    "mon": {"open": "10:00", "close": "18:00"},
    "tue": {"open": "10:00", "close": "18:00"},
    "wed": {"open": "10:00", "close": "18:00"},
    "thu": {"open": "10:00", "close": "18:00"},
    "fri": {"open": "10:00", "close": "18:00"},
    "sat": {"open": "10:00", "close": "18:00"},
    # sun absent → closed
}
_DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _get_tz(ws: Workspace) -> timezone:
    """Return a tzinfo object for the workspace timezone."""
    try:
        return pytz.timezone(ws.timezone or "UTC")
    except Exception:
        return pytz.UTC


def _ws_hours(ws: Workspace) -> dict:
    """Return per-day hours dict for the workspace (falls back to defaults)."""
    if ws.hours_json:
        try:
            return json.loads(ws.hours_json)
        except Exception:
            pass
    return _DEFAULT_HOURS


def _ws_holidays(ws: Workspace) -> set:
    """Return set of holiday date strings 'YYYY-MM-DD'."""
    if ws.holidays_json:
        try:
            return set(json.loads(ws.holidays_json))
        except Exception:
            pass
    return set()


def _ws_services(ws: Workspace) -> list:
    """Return list of service dicts {name, duration_min, price}."""
    if ws.services_json:
        try:
            return json.loads(ws.services_json)
        except Exception:
            pass
    return []


def _service_duration(ws: Workspace, service_name: str) -> int:
    """Return appointment duration in minutes for the named service (default: ws.slot_duration_min)."""
    name_lower = service_name.lower().strip()
    for s in _ws_services(ws):
        if s.get("name", "").lower().strip() == name_lower:
            return int(s.get("duration_min") or ws.slot_duration_min or 60)
    return int(ws.slot_duration_min or 60)


def _service_valid(ws: Workspace, service_name: str) -> bool:
    """Return True if no service catalog is defined (open), or the service exists in it."""
    services = _ws_services(ws)
    if not services:
        return True  # no catalog → accept anything
    name_lower = service_name.lower().strip()
    return any(s.get("name", "").lower().strip() == name_lower for s in services)


def _now_local(ws: Workspace) -> datetime:
    """Current datetime in workspace local timezone (naive, matching DB storage)."""
    tz = _get_tz(ws)
    return datetime.now(tz).replace(tzinfo=None)


def _local_midnight(ws: Workspace, d: date) -> datetime:
    """Midnight of given date in workspace local timezone (naive)."""
    return datetime(d.year, d.month, d.day, 0, 0, 0)


def _parse_time(t: str) -> tuple[int, int]:
    """Parse 'HH:MM' → (hour, minute)."""
    h, m = t.split(":")
    return int(h), int(m)


def free_slots(db, workspace_id: int, day: date, now: datetime | None = None) -> list[str]:
    """Return list of free slot strings 'HH:MM' for the day.

    Uses workspace business hours, holidays, existing bookings, duration and 'now' cutoff.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return []

    now = now or _now_local(ws)

    # 1. Holiday check
    if day.isoformat() in _ws_holidays(ws):
        return []

    # 2. Day-of-week check
    dow_key = _DOW[day.weekday()]
    hours = _ws_hours(ws)
    day_hours = hours.get(dow_key)
    if not day_hours:
        return []

    open_h, open_m = _parse_time(day_hours["open"])
    close_h, close_m = _parse_time(day_hours["close"])

    slot_minutes = int(ws.slot_duration_min or 60)

    # 3. Existing bookings for this day
    day_start = datetime(day.year, day.month, day.day, 0, 0, 0)
    day_end = datetime(day.year, day.month, day.day, 23, 59, 59)
    taken_starts = {
        b.start
        for b in db.scalars(
            select(Booking).where(
                Booking.workspace_id == workspace_id,
                Booking.start >= day_start,
                Booking.start <= day_end,
                Booking.status != "cancelled",
            )
        )
    }

    slots = []
    current = datetime(day.year, day.month, day.day, open_h, open_m)
    close_dt = datetime(day.year, day.month, day.day, close_h, close_m)

    while current + timedelta(minutes=slot_minutes) <= close_dt:
        if current not in taken_starts and current > now:
            slots.append(f"{current.hour:02d}:{current.minute:02d}")
        current += timedelta(minutes=slot_minutes)

    return slots


def _generate_ref() -> str:
    """Generate a short unique booking reference like BK-X7K2."""
    chars = string.ascii_uppercase + string.digits
    return "BK-" + "".join(random.choices(chars, k=4))


def book(
    db,
    workspace_id: int,
    name: str,
    contact: str,
    service: str,
    start: datetime,
    now: datetime | None = None,
) -> Booking:
    """Create a booking, enforcing all business rules.

    Raises ValueError with a user-readable message on any violation.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ValueError("Workspace not found.")

    # Reject if booking disabled (A20)
    if not ws.booking_enabled:
        raise ValueError("Online booking is currently disabled for this business.")

    now = now or _now_local(ws)

    # Normalize start
    start = start.replace(tzinfo=None, second=0, microsecond=0)

    # Past date/time (A08, A11)
    if start <= now:
        raise ValueError(f"{start:%A %d %b %Y at %H:%M} is in the past.")

    # Day-of-week and holiday check
    day = start.date()
    if day.isoformat() in _ws_holidays(ws):
        raise ValueError(f"{start:%A %d %b %Y} is a holiday. We're closed that day.")

    dow_key = _DOW[day.weekday()]
    hours = _ws_hours(ws)
    day_hours = hours.get(dow_key)
    if not day_hours:
        raise ValueError(f"We're closed on {start:%A}s.")

    open_h, open_m = _parse_time(day_hours["open"])
    close_h, close_m = _parse_time(day_hours["close"])
    open_dt = datetime(day.year, day.month, day.day, open_h, open_m)
    close_dt = datetime(day.year, day.month, day.day, close_h, close_m)

    # Service validation (A10, A18)
    service_clean = service.strip() or "General"
    if not _service_valid(ws, service_clean):
        raise ValueError(
            f"'{service_clean}' is not a service we offer. "
            f"Available: {', '.join(s['name'] for s in _ws_services(ws))}."
        )

    # Duration-aware closing time check (A38, A42)
    duration = _service_duration(ws, service_clean)
    if start < open_dt:
        raise ValueError(f"We open at {day_hours['open']} on {start:%A}s.")
    if start + timedelta(minutes=duration) > close_dt:
        raise ValueError(
            f"A {duration}-minute appointment starting at {start:%H:%M} would run past our {day_hours['close']} closing time on {start:%A}s."
        )

    # Slot must appear in free_slots (overlap prevention, A43)
    slot_str = f"{start.hour:02d}:{start.minute:02d}"
    available = free_slots(db, workspace_id, day, now)
    if slot_str not in available:
        raise ValueError(
            f"{start:%A %d %b at %H:%M} is not available. "
            f"Next free times: {', '.join(available[:3]) or 'none today'}."
        )

    # Name and contact required
    if not name.strip():
        raise ValueError("Customer name is required.")
    if not contact.strip():
        raise ValueError("Customer contact (phone or email) is required.")

    # Unique booking reference (A15)
    ref = _generate_ref()

    b = Booking(
        workspace_id=workspace_id,
        name=name.strip(),
        contact=contact.strip(),
        service=service_clean,
        start=start,
        status="confirmed",
        reference=ref,
    )
    db.add(b)
    try:
        db.commit()
    except IntegrityError:  # concurrent booking for same slot (A33)
        db.rollback()
        raise ValueError(f"{start:%A %d %b at %H:%M} was just taken. Please choose another time.")
    return b


def cancel_booking(db, workspace_id: int, booking_id: int) -> Booking:
    """Cancel a confirmed booking (A13)."""
    b = db.get(Booking, booking_id)
    if not b or b.workspace_id != workspace_id:
        raise ValueError("Booking not found.")
    if b.status == "cancelled":
        raise ValueError("Booking is already cancelled.")
    b.status = "cancelled"
    db.commit()
    return b


def reschedule_booking(
    db,
    workspace_id: int,
    booking_id: int,
    new_start: datetime,
    now: datetime | None = None,
) -> Booking:
    """Reschedule a booking in-place: validate new slot, update start, keep same reference (A13, A36).

    The existing booking record is updated — same id, same BK-reference, status → "rescheduled".
    If the new slot is unavailable, raises ValueError without touching the original booking.
    """
    old = db.get(Booking, booking_id)
    if not old or old.workspace_id != workspace_id:
        raise ValueError("Booking not found.")
    if old.status == "cancelled":
        raise ValueError("Cannot reschedule a cancelled booking.")

    ws = db.get(Workspace, workspace_id)
    now = now or _now_local(ws)

    new_start = new_start.replace(tzinfo=None, second=0, microsecond=0)

    # Validate: same rules as book(), but skip the old slot's taken-check
    if new_start <= now:
        raise ValueError(f"{new_start:%A %d %b %Y at %H:%M} is in the past.")

    day = new_start.date()
    if day.isoformat() in _ws_holidays(ws):
        raise ValueError(f"{new_start:%A %d %b %Y} is a holiday. We're closed that day.")

    dow_key = _DOW[day.weekday()]
    hours = _ws_hours(ws)
    day_hours = hours.get(dow_key)
    if not day_hours:
        raise ValueError(f"We're closed on {new_start:%A}s.")

    open_h, open_m = _parse_time(day_hours["open"])
    close_h, close_m = _parse_time(day_hours["close"])
    open_dt = datetime(day.year, day.month, day.day, open_h, open_m)
    close_dt = datetime(day.year, day.month, day.day, close_h, close_m)

    duration = _service_duration(ws, old.service)
    if new_start < open_dt:
        raise ValueError(f"We open at {day_hours['open']} on {new_start:%A}s.")
    if new_start + timedelta(minutes=duration) > close_dt:
        raise ValueError(
            f"A {duration}-minute appointment at {new_start:%H:%M} would run past closing time {day_hours['close']}."
        )

    # Check the new slot is free (excluding the booking being rescheduled)
    day_start = datetime(day.year, day.month, day.day, 0, 0, 0)
    day_end = datetime(day.year, day.month, day.day, 23, 59, 59)
    conflict = db.scalars(
        select(Booking).where(
            Booking.workspace_id == workspace_id,
            Booking.start == new_start,
            Booking.status != "cancelled",
            Booking.id != booking_id,
        )
    ).first()
    if conflict:
        raise ValueError(
            f"{new_start:%A %d %b at %H:%M} is already taken. Please choose another time."
        )

    # Update in-place — keep same id and reference
    old.start = new_start
    old.status = "rescheduled"
    db.commit()
    return old


def make_tools(db, workspace_id: int, created: list):
    """LangGraph tool factories — these call the deterministic engine, never the LLM."""

    @tool
    def check_availability(day: str) -> str:
        """List free appointment times for a given date (YYYY-MM-DD).
        Returns available slots or explains why the day is unavailable.
        """
        try:
            d = date.fromisoformat(day)
        except ValueError:
            return "Use date format YYYY-MM-DD (e.g. 2026-12-07)."

        ws = db.get(Workspace, workspace_id)
        if ws is None:
            return "Workspace not found."

        now = _now_local(ws)

        # Reject past dates
        if d < now.date():
            return f"{d:%A %d %B %Y} is in the past. Please choose a future date."

        # Correct weekday (A07, A41)
        weekday_name = d.strftime("%A")

        if d.isoformat() in _ws_holidays(ws):
            return f"{weekday_name} {d:%d %B %Y} is a public holiday. We are closed."

        dow_key = _DOW[d.weekday()]
        day_hours = _ws_hours(ws).get(dow_key)
        if not day_hours:
            return f"We are closed on {weekday_name}s."

        slots = free_slots(db, workspace_id, d, now)
        if slots:
            return f"Free on {weekday_name} {d:%d %B %Y}: {', '.join(slots)}."
        else:
            return f"No free slots on {weekday_name} {d:%d %B %Y} (fully booked)."

    @tool
    def create_booking(name: str, contact: str, service: str, start: str) -> str:
        """Book an appointment. 'start' must be 'YYYY-MM-DD HH:MM'.
        Only call this after the customer has explicitly confirmed the slot, name and contact.
        """
        try:
            start_dt = datetime.strptime(start, "%Y-%m-%d %H:%M")
        except ValueError:
            return "Invalid date/time format. Use 'YYYY-MM-DD HH:MM' (e.g. '2026-12-07 10:00')."
        try:
            b = book(db, workspace_id, name, contact, service, start_dt)
        except ValueError as e:
            return f"Could not book: {e} Please offer alternative times."
        created.append(b)
        return (
            f"Booked! Reference: {b.reference}. "
            f"{b.service} for {b.name} on {b.start:%A %d %B %Y at %H:%M}. "
            f"Contact: {b.contact}."
        )

    return [check_availability, create_booking]
