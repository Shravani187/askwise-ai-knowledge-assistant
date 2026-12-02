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
from .booking import book, free_slots
from .config import settings
from . import llm
from .db import Booking, ChatSession, Document, SessionLocal, Workspace, get_db, init_db
from .ingest import IngestError, ingest, kind_of

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed" / "bloom-dental"
DIST = ROOT.parent / "frontend" / "dist"


def seed_demo():
    with SessionLocal() as db:
        if db.scalar(select(Workspace).where(Workspace.slug == "bloom-dental")):
            return
        ws = Workspace(slug="bloom-dental", name="Bloom Dental Studio (demo)", email=settings.demo_email,
                       password_hash=hash_password(settings.demo_password),
                       greeting="Hi! I'm Bloom's assistant. Ask about treatments, prices, insurance or book a visit.",
                       profile="Fictional demo clinic. Open Mon-Sat 10:00-18:00, closed Sundays. Friendly, plain-English tone. Prices in INR.")
        db.add(ws)
        db.commit()
        for f in sorted(SEED.glob("*.md")):
            doc = Document(workspace_id=ws.id, filename=f.name, kind="text")
            db.add(doc)
            db.commit()
            doc.chunks = ingest(ws.id, doc.id, f.name, f.read_bytes())
            db.commit()


@asynccontextmanager
async def lifespan(_):
    init_db()
    vectors.ensure_collection()
    if settings.seed_demo:
        seed_demo()
    yield


app = FastAPI(title="Askwise API", version="1.0.0", lifespan=lifespan)
@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    return resp


app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])  # the widget is embedded on other sites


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


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(default=None, max_length=64)


def writable(ws: Workspace = Depends(current_workspace)) -> Workspace:
    """The public demo workspace is shared by every visitor, so it is read-only."""
    if ws.slug == "bloom-dental":
        raise HTTPException(403, "The demo workspace is read-only. Create your own free workspace to upload documents.")
    return ws


def ws_json(ws: Workspace):
    return {"id": ws.id, "slug": ws.slug, "name": ws.name, "email": ws.email, "greeting": ws.greeting, "profile": ws.profile}


@app.get("/api/health")
def health():
    return {"ok": True, "llm_error": llm.last_error, "llm": llm.model_name() if llm.configured() else None, "vector_store": "qdrant-cloud" if settings.qdrant_url else "qdrant-local"}


@app.post("/api/auth/register")
def register(body: Register, db: Session = Depends(get_db)):
    if db.scalar(select(Workspace).where(Workspace.email == body.email)):
        raise HTTPException(409, "An account with this email already exists.")
    base = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:40] or "workspace"
    slug, n = base, 1
    while db.scalar(select(Workspace).where(Workspace.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    ws = Workspace(slug=slug, name=body.name, email=body.email, password_hash=hash_password(body.password))
    db.add(ws)
    db.commit()
    return {"token": token_for(ws), "workspace": ws_json(ws)}


@app.post("/api/auth/login")
def login(body: Login, db: Session = Depends(get_db)):
    ws = db.scalar(select(Workspace).where(Workspace.email == body.email))
    if not ws or not verify_password(body.password, ws.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return {"token": token_for(ws), "workspace": ws_json(ws)}


@app.get("/api/workspace")
def get_workspace(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    count = lambda m: db.scalar(select(func.count()).select_from(m).where(m.workspace_id == ws.id))
    chats = db.scalar(select(func.count()).select_from(ChatSession).where(ChatSession.workspace_id == ws.id))
    return ws_json(ws) | {"stats": {"documents": count(Document), "bookings": count(Booking), "chats": chats}}


@app.put("/api/workspace")
def update_workspace(body: Profile, ws: Workspace = Depends(writable), db: Session = Depends(get_db)):
    ws = db.merge(ws)
    ws.name, ws.greeting, ws.profile = body.name, body.greeting, body.profile
    db.commit()
    return ws_json(ws)


@app.get("/api/documents")
def list_documents(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    docs = db.scalars(select(Document).where(Document.workspace_id == ws.id).order_by(Document.id.desc()))
    return [{"id": d.id, "filename": d.filename, "kind": d.kind, "chunks": d.chunks, "created": d.created.isoformat()} for d in docs]


@app.post("/api/documents")
async def upload(file: UploadFile = File(...), ws: Workspace = Depends(writable), db: Session = Depends(get_db)):
    data = await file.read()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Files must be under {settings.max_upload_mb:g} MB on the free demo.")
    if db.scalar(select(func.count()).select_from(Document).where(Document.workspace_id == ws.id)) >= settings.max_docs_per_workspace:
        raise HTTPException(400, f"The demo allows {settings.max_docs_per_workspace} documents per workspace. Delete one first.")
    name = Path(file.filename or "upload.txt").name[:200]
    try:
        kind = kind_of(name)
        doc = Document(workspace_id=ws.id, filename=name, kind=kind)
        db.add(doc)
        db.commit()
        doc.chunks = ingest(ws.id, doc.id, name, data)
        db.commit()
    except IngestError as e:
        if "doc" in locals() and doc.id:
            db.delete(doc)
            db.commit()
        raise HTTPException(400, str(e))
    return {"id": doc.id, "filename": doc.filename, "kind": doc.kind, "chunks": doc.chunks, "created": doc.created.isoformat()}


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int, ws: Workspace = Depends(writable), db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc or doc.workspace_id != ws.id:
        raise HTTPException(404, "Document not found.")
    vectors.delete_doc(ws.id, doc.id)
    db.delete(doc)
    db.commit()
    return {"ok": True}


@app.get("/api/bookings")
def list_bookings(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = db.scalars(select(Booking).where(Booking.workspace_id == ws.id).order_by(Booking.start))
    return [{"id": b.id, "name": b.name, "contact": b.contact, "service": b.service, "start": b.start.isoformat()} for b in rows]


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request):
    """shortcut: in-memory per-IP limit, resets on restart and isn't shared across instances; use Redis if scaled out."""
    ip, now = request.client.host if request.client else "?", time.time()
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= settings.chat_rate_per_min:
        raise HTTPException(429, "You're sending messages quickly. Please wait a minute.")
    q.append(now)


@app.get("/api/public/{slug}")
def public_info(slug: str, db: Session = Depends(get_db)):
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if not ws:
        raise HTTPException(404, "Assistant not found.")
    return {"name": ws.name, "greeting": ws.greeting, "ai": llm.configured()}


class BookIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    contact: str = Field(min_length=5, max_length=200)
    service: str = Field(min_length=2, max_length=120)
    start: datetime


def _ws_or_404(db, slug):
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if not ws:
        raise HTTPException(404, "Assistant not found.")
    return ws


@app.get("/api/slots/{slug}")
def slots(slug: str, day: date, db: Session = Depends(get_db)):
    return {"day": day.isoformat(), "slots": free_slots(db, _ws_or_404(db, slug).id, day)}


@app.post("/api/book/{slug}", dependencies=[Depends(rate_limit)])
def book_direct(slug: str, body: BookIn, db: Session = Depends(get_db)):
    try:
        b = book(db, _ws_or_404(db, slug).id, body.name, body.contact, body.service, body.start.replace(tzinfo=None, second=0, microsecond=0))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"id": b.id, "service": b.service, "start": b.start.isoformat(), "name": b.name}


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
