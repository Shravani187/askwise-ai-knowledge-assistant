import hashlib
import json

import pytz
import re
from datetime import date, datetime
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import agent, memory, vectors
from .auth import current_workspace, hash_password, token_for, verify_password
from .booking import book, cancel_booking, free_slots, reschedule_booking
from .config import settings
from . import llm
from .db import Booking, ChatSession, Document, SessionLocal, Workspace, get_db, init_db
from .ingest import IngestError, content_hash, ingest, kind_of, safe_filename

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed" / "bloom-dental"
DIST = ROOT.parent / "frontend" / "dist"


def seed_demo():
    with SessionLocal() as db:
        if db.scalar(select(Workspace).where(Workspace.slug == "bloom-dental")):
            return
        ws = Workspace(
            slug="bloom-dental",
            name="Bloom Dental Studio (demo)",
            email=settings.demo_email,
            password_hash=hash_password(settings.demo_password),
            greeting="Hi! I'm Bloom's assistant. Ask about treatments, prices, insurance or book a visit.",
            profile="Fictional demo clinic. Open Mon-Sat 10:00-18:00, closed Sundays. Friendly, plain-English tone. Prices in INR.",
            timezone="Asia/Kolkata",
            hours_json=json.dumps({
                "mon": {"open": "10:00", "close": "18:00"},
                "tue": {"open": "10:00", "close": "18:00"},
                "wed": {"open": "10:00", "close": "18:00"},
                "thu": {"open": "10:00", "close": "18:00"},
                "fri": {"open": "10:00", "close": "18:00"},
                "sat": {"open": "10:00", "close": "18:00"},
            }),
        )
        db.add(ws)
        db.commit()
        for f in sorted(SEED.glob("*.md")):
            data = f.read_bytes()
            doc = Document(
                workspace_id=ws.id,
                filename=f.name,
                kind="text",
                content_hash=content_hash(data),
            )
            db.add(doc)
            db.commit()
            doc.chunks = ingest(ws.id, doc.id, f.name, data)
            db.commit()


@asynccontextmanager
async def lifespan(_):
    init_db()
    vectors.ensure_collection()
    if settings.seed_demo:
        seed_demo()
    yield


app = FastAPI(title="Askwise API", version="1.1.0", lifespan=lifespan)


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-XSS-Protection", "1; mode=block")
    resp.headers.setdefault("Content-Security-Policy", CSP)
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class Register(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Login(BaseModel):
    email: EmailStr
    password: str


class Profile(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    greeting: str = Field(max_length=300)
    profile: str = Field(max_length=2000)


class WorkspaceSettings(BaseModel):
    """Structured workspace settings for booking engine (A16–A21)."""
    timezone: str = Field(default="UTC", max_length=60)
    hours_json: str | None = Field(default=None, description='JSON dict {"mon":{"open":"HH:MM","close":"HH:MM"},...}')
    holidays_json: str | None = Field(default=None, description='JSON list ["YYYY-MM-DD",...]')
    services_json: str | None = Field(default=None, description='JSON list [{"name":"...","duration_min":60,"price":"..."},...]')
    booking_enabled: bool = True
    slot_duration_min: int = Field(default=60, ge=15, le=480)
    handoff_instructions: str | None = Field(default=None, max_length=500)


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(default=None, max_length=64)


class BookIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    contact: str = Field(min_length=5, max_length=200)
    service: str = Field(min_length=2, max_length=120)
    start: datetime


class RescheduleIn(BaseModel):
    new_start: datetime


_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _json_field(raw: str | None, name: str, kind: type):
    if raw is None:
        return None
    try:
        v = json.loads(raw)
    except Exception:
        raise HTTPException(400, f"{name} must be valid JSON.")
    if not isinstance(v, kind):
        raise HTTPException(400, f"{name} must be a JSON {'object' if kind is dict else 'list'}.")
    return v


def validate_settings(body: "WorkspaceSettings"):
    if body.timezone not in pytz.all_timezones_set:
        raise HTTPException(400, f"Unknown timezone '{body.timezone}'. Use an IANA name such as Asia/Kolkata or Europe/London.")
    for day, h in (_json_field(body.hours_json, "hours_json", dict) or {}).items():
        if day not in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"):
            raise HTTPException(400, f"hours_json: unknown day '{day}'. Use mon, tue, wed, thu, fri, sat, sun.")
        if h is None:
            continue
        if not isinstance(h, dict) or not all(isinstance(h.get(k), str) and _HHMM.match(h[k]) for k in ("open", "close")):
            raise HTTPException(400, f"hours_json: {day} needs open and close times as HH:MM (24-hour), or null when closed.")
        if h["open"] >= h["close"]:
            raise HTTPException(400, f"hours_json: on {day} the opening time must be before the closing time.")
    for d in _json_field(body.holidays_json, "holidays_json", list) or []:
        try:
            date.fromisoformat(d)
        except (TypeError, ValueError):
            raise HTTPException(400, f"holidays_json: '{d}' is not a YYYY-MM-DD date.")
    for svc in _json_field(body.services_json, "services_json", list) or []:
        if not isinstance(svc, dict) or not str(svc.get("name") or "").strip():
            raise HTTPException(400, "services_json: every service needs a name.")
        dur = svc.get("duration_min", body.slot_duration_min)
        if not isinstance(dur, int) or not 15 <= dur <= 480:
            raise HTTPException(400, f"services_json: duration_min for '{svc['name']}' must be a whole number of minutes from 15 to 480.")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

_hits: dict[str, deque] = defaultdict(deque)


def _throttle(request: Request, bucket: str, limit: int, msg: str):
    """Sliding one-minute window per client IP and bucket (in-memory, single instance)."""
    q = _hits[f"{bucket}:{request.client.host if request.client else '?'}"]
    now = time.time()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, msg)
    q.append(now)


def rate_limit(request: Request):
    _throttle(request, "chat", settings.chat_rate_per_min, "You're sending messages quickly. Please wait a minute.")


def auth_rate_limit(request: Request):
    _throttle(request, "auth", settings.auth_rate_per_min, "Too many sign-in attempts. Please wait a minute and try again.")


def writable(ws: Workspace = Depends(current_workspace)) -> Workspace:
    """The public demo workspace is shared; it is read-only for all users (A11, A22)."""
    if ws.slug == "bloom-dental":
        raise HTTPException(
            403,
            "The demo workspace is read-only. Create your own free workspace to upload documents or change settings.",
        )
    return ws


def ws_json(ws: Workspace) -> dict:
    return {
        "id": ws.id,
        "slug": ws.slug,
        "name": ws.name,
        "email": ws.email,
        "greeting": ws.greeting,
        "profile": ws.profile,
        "booking_settings": {
            "timezone": ws.timezone,
            "hours_json": ws.hours_json,
            "holidays_json": ws.holidays_json,
            "services_json": ws.services_json,
            "booking_enabled": ws.booking_enabled,
            "slot_duration_min": ws.slot_duration_min,
            "handoff_instructions": ws.handoff_instructions,
        },
    }


# ---------------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {
        "ok": True,
        "llm_error": llm.last_error,
        "llm": llm.status() if llm.configured() else None,
        "vector_store": "qdrant-cloud" if settings.qdrant_url else "qdrant-local",
    }


def _by_email(db, email: str):
    return db.scalar(select(Workspace).where(func.lower(Workspace.email) == email.strip().lower()))


@app.post("/api/auth/register", dependencies=[Depends(auth_rate_limit)])
def register(body: Register, db: Session = Depends(get_db)):
    if _by_email(db, body.email):
        raise HTTPException(409, "An account with this email already exists.")
    base = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:40] or "workspace"
    slug, n = base, 1
    while db.scalar(select(Workspace).where(Workspace.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    ws = Workspace(slug=slug, name=body.name, email=body.email.strip().lower(), password_hash=hash_password(body.password))
    db.add(ws)
    db.commit()
    return {"token": token_for(ws), "workspace": ws_json(ws)}


@app.post("/api/auth/login", dependencies=[Depends(auth_rate_limit)])
def login(body: Login, db: Session = Depends(get_db)):
    ws = _by_email(db, body.email)
    if not ws or not verify_password(body.password, ws.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return {"token": token_for(ws), "workspace": ws_json(ws)}


# ---------------------------------------------------------------------------
# Workspace management
# ---------------------------------------------------------------------------

@app.get("/api/workspace")
def get_workspace(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    count = lambda m: db.scalar(select(func.count()).select_from(m).where(m.workspace_id == ws.id))
    chats = db.scalar(select(func.count()).select_from(ChatSession).where(ChatSession.workspace_id == ws.id))
    active = db.scalar(select(func.count()).select_from(Booking).where(Booking.workspace_id == ws.id, Booking.status != "cancelled"))
    return ws_json(ws) | {"stats": {"documents": count(Document), "bookings": active, "chats": chats}}


@app.put("/api/workspace")
def update_workspace(body: Profile, ws: Workspace = Depends(writable), db: Session = Depends(get_db)):
    ws = db.merge(ws)
    ws.name, ws.greeting, ws.profile = body.name, body.greeting, body.profile
    db.commit()
    return ws_json(ws)


@app.put("/api/workspace/settings")
def update_workspace_settings(
    body: WorkspaceSettings,
    ws: Workspace = Depends(writable),
    db: Session = Depends(get_db),
):
    """Update structured booking settings (A16–A21). Bad values are rejected here so the public booking
    endpoints never have to cope with them."""
    validate_settings(body)

    ws = db.merge(ws)
    ws.timezone = body.timezone
    ws.hours_json = body.hours_json
    ws.holidays_json = body.holidays_json
    ws.services_json = body.services_json
    ws.booking_enabled = body.booking_enabled
    ws.slot_duration_min = body.slot_duration_min
    ws.handoff_instructions = body.handoff_instructions
    db.commit()
    return ws_json(ws)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

@app.get("/api/documents")
def list_documents(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    docs = db.scalars(
        select(Document).where(Document.workspace_id == ws.id).order_by(Document.id.desc())
    )
    return [
        {
            "id": d.id,
            "filename": d.filename,
            "kind": d.kind,
            "chunks": d.chunks,
            "created": d.created.isoformat(),
            "content_hash": d.content_hash,
        }
        for d in docs
    ]


@app.post("/api/documents")
async def upload(
    file: UploadFile = File(...),
    ws: Workspace = Depends(writable),
    db: Session = Depends(get_db),
):
    limit = int(settings.max_upload_mb * 1024 * 1024)
    data = await file.read(limit + 1)  # never hold more than the limit in memory

    # File size check (A48, A54)
    if len(data) > limit:
        raise HTTPException(413, f"File must be under {settings.max_upload_mb:g} MB.")

    # Empty file check
    if not data:
        raise HTTPException(400, "The uploaded file is empty.")

    # Document count limit
    doc_count = db.scalar(
        select(func.count()).select_from(Document).where(Document.workspace_id == ws.id)
    )
    if doc_count >= settings.max_docs_per_workspace:
        raise HTTPException(
            400,
            f"Maximum {settings.max_docs_per_workspace} documents per workspace. Delete one first.",
        )

    # Safe filename (A54)
    name = safe_filename(file.filename or "upload.txt")

    # Content hash for duplicate detection (A47)
    chash = content_hash(data)
    existing = db.scalar(
        select(Document).where(
            Document.workspace_id == ws.id,
            Document.content_hash == chash,
        )
    )
    if existing:
        raise HTTPException(
            409,
            f"This file's content is identical to '{existing.filename}' already in your knowledge base. "
            "Delete the existing document first if you want to replace it.",
        )

    doc = None
    try:
        kind = kind_of(name)
        doc = Document(workspace_id=ws.id, filename=name, kind=kind, content_hash=chash)
        db.add(doc)
        db.commit()
        doc.chunks = ingest(ws.id, doc.id, name, data)
        db.commit()
    except IngestError as e:
        if doc and doc.id:
            db.delete(doc)
            db.commit()
        raise HTTPException(400, str(e))

    return {
        "id": doc.id,
        "filename": doc.filename,
        "kind": doc.kind,
        "chunks": doc.chunks,
        "created": doc.created.isoformat(),
        "content_hash": doc.content_hash,
    }


@app.delete("/api/documents/{doc_id}")
def delete_document(
    doc_id: int,
    ws: Workspace = Depends(writable),
    db: Session = Depends(get_db),
):
    doc = db.get(Document, doc_id)
    if not doc or doc.workspace_id != ws.id:
        raise HTTPException(404, "Document not found.")
    vectors.delete_doc(ws.id, doc.id)
    # Invalidate LLM cache entries that may reference this workspace (A42)
    llm.cache.data.clear()
    db.delete(doc)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Bookings (authenticated — owner view)
# ---------------------------------------------------------------------------

@app.get("/api/bookings")
def list_bookings(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Booking).where(Booking.workspace_id == ws.id).order_by(Booking.start)
    )
    return [
        {
            "id": b.id,
            "reference": b.reference,
            "name": b.name,
            "contact": b.contact,
            "service": b.service,
            "start": b.start.isoformat(),
            "status": b.status,
        }
        for b in rows
    ]


@app.delete("/api/bookings/{booking_id}")
def cancel_booking_endpoint(
    booking_id: int,
    ws: Workspace = Depends(writable),
    db: Session = Depends(get_db),
):
    """Cancel a booking (A13)."""
    try:
        b = cancel_booking(db, ws.id, booking_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "id": b.id, "status": b.status}


@app.put("/api/bookings/{booking_id}/reschedule")
def reschedule_booking_endpoint(
    booking_id: int,
    body: RescheduleIn,
    ws: Workspace = Depends(writable),
    db: Session = Depends(get_db),
):
    """Reschedule a booking to a new time (A13, A36)."""
    try:
        b = reschedule_booking(db, ws.id, booking_id, body.new_start)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {
        "id": b.id,
        "reference": b.reference,
        "service": b.service,
        "start": b.start.isoformat(),
        "status": b.status,
    }


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Public chatbot endpoints
# ---------------------------------------------------------------------------

def _ws_or_404(db, slug: str) -> Workspace:
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if not ws:
        raise HTTPException(404, "Assistant not found.")
    return ws


@app.get("/api/public/{slug}")
def public_info(slug: str, db: Session = Depends(get_db)):
    ws = _ws_or_404(db, slug)
    return {
        "name": ws.name,
        "greeting": ws.greeting,
        "ai": llm.configured(),
        "booking_enabled": ws.booking_enabled,
    }


@app.get("/api/slots/{slug}")
def slots(slug: str, day: date, db: Session = Depends(get_db)):
    ws = _ws_or_404(db, slug)
    return {"day": day.isoformat(), "slots": free_slots(db, ws.id, day)}


@app.post("/api/book/{slug}", dependencies=[Depends(rate_limit)])
def book_direct(slug: str, body: BookIn, db: Session = Depends(get_db)):
    ws = _ws_or_404(db, slug)
    try:
        b = book(
            db,
            ws.id,
            body.name,
            body.contact,
            body.service,
            body.start.replace(tzinfo=None, second=0, microsecond=0),
        )
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {
        "id": b.id,
        "reference": b.reference,
        "service": b.service,
        "start": b.start.isoformat(),
        "name": b.name,
    }


@app.post("/api/chat/{slug}", dependencies=[Depends(rate_limit)])
def chat(slug: str, body: Chat, db: Session = Depends(get_db)):
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if not ws:
        raise HTTPException(404, "Assistant not found.")
    sid = body.session_id or uuid.uuid4().hex
    session = db.get(ChatSession, sid)
    if session and session.workspace_id != ws.id:
        raise HTTPException(400, "Invalid session.")
    if not session:
        session = ChatSession(id=sid, workspace_id=ws.id)
        db.add(session)
        db.commit()
    result = agent.run(db, ws, body.message.strip(), memory.load(db, session))
    memory.save(db, session, body.message.strip(), result["answer"])
    return result | {"session_id": sid}


if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="site")
