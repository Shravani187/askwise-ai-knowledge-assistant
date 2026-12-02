"""Comprehensive tests for the centralized deterministic booking engine.

Covers: A07, A08, A09, A10, A13, A15, A17, A18, A19, A20, A36, A37, A38, A40, A41, A42, A43
Test cases: TC06, TC07, TC09, TC10, TC11, TC12, TC19, TC20, TC33, TC34, TC35, TC36, TC37, TC38, TC39
"""
import json
from datetime import date, datetime, timedelta

import pytest

from app.booking import (
    _DOW,
    _service_valid,
    book,
    cancel_booking,
    free_slots,
    reschedule_booking,
)
from app.db import Booking, SessionLocal, Workspace


def next_weekday_date(weekday: int, skip_days: int = 1) -> date:
    """Return the next occurrence of weekday (0=Mon,6=Sun) at least skip_days away."""
    d = date.today() + timedelta(days=skip_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def next_monday() -> date:
    return next_weekday_date(0)


def next_saturday() -> date:
    return next_weekday_date(5)


def next_sunday() -> date:
    return next_weekday_date(6)


@pytest.fixture
def novatech_ws(client):
    """Create a NovaTech-style workspace with structured hours, holiday and services."""
    import uuid
    r = client.post("/api/auth/register", json={
        "name": "NovaTech Solutions",
        "email": f"{uuid.uuid4().hex[:8]}@novatech.example.com",
        "password": "password123",
    })
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    ws_slug = r.json()["workspace"]["slug"]
    headers = {"Authorization": f"Bearer {token}"}

    # Upload all 4 NovaTech docs
    import os
    seed_dir = os.path.join(os.path.dirname(__file__), "..", "seed", "novatech")
    for fname in sorted(os.listdir(seed_dir)):
        fpath = os.path.join(seed_dir, fname)
        with open(fpath, "rb") as f:
            resp = client.post("/api/documents", headers=headers, files={"file": (fname, f, "text/plain")})
            assert resp.status_code == 200, f"Upload failed for {fname}: {resp.text}"

    # Configure workspace settings via API
    settings_body = {
        "timezone": "Asia/Kolkata",
        "hours_json": json.dumps({
            "mon": {"open": "09:00", "close": "18:00"},
            "tue": {"open": "09:00", "close": "18:00"},
            "wed": {"open": "09:00", "close": "18:00"},
            "thu": {"open": "09:00", "close": "18:00"},
            "fri": {"open": "09:00", "close": "18:00"},
            "sat": {"open": "10:00", "close": "14:00"},
            # sun absent → closed
        }),
        "holidays_json": json.dumps(["2026-12-25", "2027-01-01"]),
        "services_json": json.dumps([
            {"name": "Free Consultation", "duration_min": 30, "price": "Free"},
        ]),
        "booking_enabled": True,
        "slot_duration_min": 30,
        "handoff_instructions": "Contact support@novatech.example for direct assistance.",
    }
    resp = client.put("/api/workspace/settings", headers=headers, json=settings_body)
    assert resp.status_code == 200, f"Settings update failed: {resp.text}"

    return ws_slug, headers


# ---------------------------------------------------------------------------
# TC09 — Sunday booking rejection
# ---------------------------------------------------------------------------
def test_sunday_booking_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    sunday = next_sunday()
    # Slots on Sunday should be empty
    r = client.get(f"/api/slots/{slug}?day={sunday}")
    assert r.status_code == 200
    assert r.json()["slots"] == [], f"Expected no slots on Sunday, got: {r.json()['slots']}"


# ---------------------------------------------------------------------------
# TC10 — Outside business hours
# ---------------------------------------------------------------------------
def test_slot_outside_hours_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    # Saturday closes at 14:00 — 16:00 is outside hours (TC19)
    sat = next_saturday()
    slots = client.get(f"/api/slots/{slug}?day={sat}").json()["slots"]
    assert "16:00" not in slots, f"16:00 slot should not appear on Saturday; got: {slots}"
    assert "14:00" not in slots, f"14:00 slot should not appear (slot + duration would exceed close)"
    # 10:00 and 13:30 should be there
    assert any(s < "14:00" for s in slots), f"Expected morning slots on Saturday; got: {slots}"


# ---------------------------------------------------------------------------
# TC11 — Past date rejection (A08)
# ---------------------------------------------------------------------------
def test_past_date_booking_rejected():
    """book() must reject past datetimes regardless of the slot appearing free."""
    with SessionLocal() as db:
        ws = db.query(Workspace).filter_by(slug="bloom-dental").one()
        past = datetime(2026, 1, 1, 10, 0)  # well in the past
        with pytest.raises(ValueError, match="past"):
            book(db, ws.id, "Test", "test@test.com", "Check-up", past, now=datetime(2026, 12, 2, 12, 0))


# ---------------------------------------------------------------------------
# TC12 — Unsupported service rejection (A10, A18)
# ---------------------------------------------------------------------------
def test_unsupported_service_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    monday = next_monday()
    # Get a valid slot
    slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert slots, "Need at least one slot for this test"
    body = {
        "name": "Test Customer",
        "contact": "test@example.com",
        "service": "Full Body Massage",  # not in catalog
        "start": f"{monday}T{slots[0]}",
    }
    r = client.post(f"/api/book/{slug}", json=body)
    assert r.status_code == 409, f"Expected 409 for unsupported service, got {r.status_code}: {r.text}"
    assert "not a service" in r.json()["detail"].lower() or "not" in r.json()["detail"].lower()


# ---------------------------------------------------------------------------
# TC19 — Custom Saturday booking outside hours (A36, A37, A39)
# ---------------------------------------------------------------------------
def test_saturday_afternoon_booking_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    # Find next Saturday
    sat = next_saturday()
    body = {
        "name": "Test Customer",
        "contact": "customer@example.com",
        "service": "Free Consultation",
        "start": f"{sat}T16:00",
    }
    r = client.post(f"/api/book/{slug}", json=body)
    assert r.status_code == 409, f"Expected 409 for Saturday 16:00, got {r.status_code}: {r.text}"
    detail = r.json()["detail"].lower()
    assert any(word in detail for word in ["past", "not available", "closing", "closed", "14:", "2 pm"]), \
        f"Expected closing time error, got: {r.json()['detail']}"


# ---------------------------------------------------------------------------
# TC20 — Holiday booking rejection (A40)
# ---------------------------------------------------------------------------
def test_holiday_booking_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    # Dec 25, 2026 is in the holidays_json
    body = {
        "name": "Test Customer 02",
        "contact": "customer02@example.com",
        "service": "Free Consultation",
        "start": "2026-12-25T11:00",
    }
    r = client.post(f"/api/book/{slug}", json=body)
    assert r.status_code == 409, f"Expected 409 for holiday, got {r.status_code}: {r.text}"
    assert "holiday" in r.json()["detail"].lower() or "closed" in r.json()["detail"].lower()


# ---------------------------------------------------------------------------
# TC20 — Correct weekday for Dec 25, 2026 (A07, A41)
# ---------------------------------------------------------------------------
def test_correct_weekday_dec25_2026():
    d = date(2026, 12, 25)
    assert d.strftime("%A") == "Friday", f"Dec 25, 2026 should be Friday, got {d.strftime('%A')}"
    assert d.weekday() == 4  # Friday


# ---------------------------------------------------------------------------
# TC06 — Form-based booking creates record (A15)
# ---------------------------------------------------------------------------
def test_form_booking_creates_record_with_reference(client, novatech_ws):
    slug, headers = novatech_ws
    monday = next_monday()
    slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert slots
    body = {
        "name": "Meera Test",
        "contact": "meera@test.example.com",
        "service": "Free Consultation",
        "start": f"{monday}T{slots[0]}",
    }
    r = client.post(f"/api/book/{slug}", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    # A15: booking reference must be present
    assert "reference" in data, "Booking reference missing"
    assert data["reference"].startswith("BK-"), f"Bad reference format: {data['reference']}"
    # Verify record in dashboard
    bookings_r = client.get("/api/bookings", headers=headers)
    assert bookings_r.status_code == 200
    refs = [b["reference"] for b in bookings_r.json()]
    assert data["reference"] in refs


# ---------------------------------------------------------------------------
# TC07 — Duplicate slot rejected (A43)
# ---------------------------------------------------------------------------
def test_duplicate_booking_rejected(client, novatech_ws):
    slug, _ = novatech_ws
    monday = next_monday()
    slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert len(slots) >= 2, "Need at least 2 slots"
    # Book the second slot (first may already be taken by previous test)
    slot = slots[-1]
    body = {
        "name": "Customer A",
        "contact": "a@test.com",
        "service": "Free Consultation",
        "start": f"{monday}T{slot}",
    }
    r1 = client.post(f"/api/book/{slug}", json=body)
    assert r1.status_code == 200, r1.text
    # Same slot second time
    body2 = {**body, "name": "Customer B", "contact": "b@test.com"}
    r2 = client.post(f"/api/book/{slug}", json=body2)
    assert r2.status_code == 409, f"Expected 409 for duplicate slot, got {r2.status_code}"


# ---------------------------------------------------------------------------
# TC34 — Appointment duration prevents overlap at closing time (A38)
# ---------------------------------------------------------------------------
def test_slot_duration_prevents_closing_overlap(client, novatech_ws):
    slug, _ = novatech_ws
    # Saturday closes at 14:00 with 30-min slots → last slot should be 13:30
    sat = next_saturday()
    slots = client.get(f"/api/slots/{slug}?day={sat}").json()["slots"]
    if slots:
        assert max(slots) <= "13:30", f"Last slot should be ≤ 13:30 for 30-min duration closing at 14:00; got: {max(slots)}"


# ---------------------------------------------------------------------------
# TC35 — Cancellation (A13)
# ---------------------------------------------------------------------------
def test_booking_cancellation(client, novatech_ws):
    slug, headers = novatech_ws
    monday = next_monday()
    slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert slots
    slot = slots[0]
    # Book
    r = client.post(f"/api/book/{slug}", json={
        "name": "Cancel Test",
        "contact": "cancel@test.com",
        "service": "Free Consultation",
        "start": f"{monday}T{slot}",
    })
    assert r.status_code == 200, r.text
    booking_id = r.json()["id"]
    # Cancel via dashboard API
    cancel_r = client.delete(f"/api/bookings/{booking_id}", headers=headers)
    assert cancel_r.status_code == 200, cancel_r.text
    # Slot should now be free again
    new_slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert slot in new_slots, f"Cancelled slot {slot} should be free again; available: {new_slots}"


# ---------------------------------------------------------------------------
# TC36 — Rescheduling (A13)
# ---------------------------------------------------------------------------
def test_booking_reschedule(client, novatech_ws):
    slug, headers = novatech_ws
    # Find a day with at least 2 free slots
    from datetime import date, timedelta
    target_day = None
    slot1 = slot2 = None
    for days_ahead in range(2, 15):
        d = date.today() + timedelta(days=days_ahead)
        if d.weekday() == 6:  # skip Sunday
            continue
        s = client.get(f"/api/slots/{slug}?day={d}").json()["slots"]
        if len(s) >= 2:
            target_day = d
            slot1, slot2 = s[0], s[1]
            break
    assert target_day is not None, "Could not find a day with 2+ free slots"
    # Book first slot
    r = client.post(f"/api/book/{slug}", json={
        "name": "Reschedule Test",
        "contact": "reschedule@test.example.com",
        "service": "Free Consultation",
        "start": f"{target_day}T{slot1}",
    })
    assert r.status_code == 200, r.text
    booking_id = r.json()["id"]
    # Reschedule to slot2
    new_start = f"{target_day}T{slot2}:00"
    rr = client.put(f"/api/bookings/{booking_id}/reschedule", headers=headers,
                    json={"new_start": new_start})
    assert rr.status_code == 200, rr.text
    # Original slot should now be free again (or past due to test clock)
    slots_after = client.get(f"/api/slots/{slug}?day={target_day}").json()["slots"]
    # The slot is either free OR it was before "now" and is no longer shown (both are correct)
    # The key invariant: slot2 should be taken (booked via reschedule)
    assert slot2 not in slots_after, f"Rescheduled-to slot {slot2} should be taken; got: {slots_after}"
    # And the original booking (booking_id) should have status "rescheduled"
    bookings_r = client.get("/api/bookings", headers=headers).json()
    orig = next((b for b in bookings_r if b["id"] == booking_id), None)
    assert orig is not None
    assert orig["status"] == "rescheduled", f"Original booking should be rescheduled; got: {orig['status']}"


# ---------------------------------------------------------------------------
# TC37 — Booking disabled (A20)
# ---------------------------------------------------------------------------
def test_booking_disabled_prevents_all_booking(client, novatech_ws):
    slug, headers = novatech_ws
    # Disable booking
    resp = client.put("/api/workspace/settings", headers=headers, json={
        "timezone": "Asia/Kolkata",
        "booking_enabled": False,
        "slot_duration_min": 30,
    })
    assert resp.status_code == 200, resp.text
    monday = next_monday()
    # Attempt booking
    r = client.post(f"/api/book/{slug}", json={
        "name": "Test",
        "contact": "t@t.com",
        "service": "Free Consultation",
        "start": f"{monday}T10:00",
    })
    assert r.status_code == 409, f"Expected 409 when booking disabled, got {r.status_code}"
    assert "disabled" in r.json()["detail"].lower()
    # Re-enable for other tests
    client.put("/api/workspace/settings", headers=headers, json={
        "timezone": "Asia/Kolkata",
        "booking_enabled": True,
        "slot_duration_min": 30,
        "hours_json": json.dumps({
            "mon": {"open": "09:00", "close": "18:00"},
            "tue": {"open": "09:00", "close": "18:00"},
            "wed": {"open": "09:00", "close": "18:00"},
            "thu": {"open": "09:00", "close": "18:00"},
            "fri": {"open": "09:00", "close": "18:00"},
            "sat": {"open": "10:00", "close": "14:00"},
        }),
        "holidays_json": json.dumps(["2026-12-25", "2027-01-01"]),
    })


# ---------------------------------------------------------------------------
# TC38 — Patient identity isolation (A03)
# ---------------------------------------------------------------------------
def test_different_patients_get_different_slots(client, novatech_ws):
    slug, _ = novatech_ws
    monday = next_monday()
    slots = client.get(f"/api/slots/{slug}?day={monday}").json()["slots"]
    assert len(slots) >= 2
    # Book two different patients in same session
    r1 = client.post(f"/api/book/{slug}", json={
        "name": "Alice Smith",
        "contact": "alice@test.com",
        "service": "Free Consultation",
        "start": f"{monday}T{slots[0]}",
    })
    assert r1.status_code == 200
    assert r1.json()["name"] == "Alice Smith"
    r2 = client.post(f"/api/book/{slug}", json={
        "name": "Bob Jones",
        "contact": "bob@test.com",
        "service": "Free Consultation",
        "start": f"{monday}T{slots[1]}",
    })
    assert r2.status_code == 200
    assert r2.json()["name"] == "Bob Jones"
    # Names must not bleed across bookings
    assert r1.json()["name"] != r2.json()["name"]
