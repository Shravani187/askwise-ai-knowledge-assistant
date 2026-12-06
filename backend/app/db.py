from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, create_engine, Boolean, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import settings


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    profile: Mapped[str] = mapped_column(Text, default="")  # tone, hours, booking rules: injected into the system prompt
    greeting: Mapped[str] = mapped_column(String(300), default="Hi! Ask me anything about our services.")
    created: Mapped[datetime] = mapped_column(DateTime, default=now)

    # Structured booking settings (A16–A21, A36–A40)
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    # hours: JSON dict {"mon":{"open":"10:00","close":"18:00"},...} or null for closed
    # keys: mon/tue/wed/thu/fri/sat/sun
    hours_json: Mapped[str | None] = mapped_column(Text, default=None)
    # holidays: JSON list of "YYYY-MM-DD" strings
    holidays_json: Mapped[str | None] = mapped_column(Text, default=None)
    # services: JSON list of {"name":str, "duration_min":int, "price":str}
    services_json: Mapped[str | None] = mapped_column(Text, default=None)
    booking_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # slot_duration_min: default appointment slot size when no service selected
    slot_duration_min: Mapped[int] = mapped_column(Integer, default=60)
    # handoff_instructions: shown when customer asks for human
    handoff_instructions: Mapped[str | None] = mapped_column(Text, default=None)
    # content_hash for duplicate doc detection
    # (stored per Document, not Workspace)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    filename: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    chunks: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[datetime] = mapped_column(DateTime, default=now)
    content_hash: Mapped[str | None] = mapped_column(String(64), default=None)  # sha256 hex; A47


class Booking(Base):
    __tablename__ = "bookings"
    # One active booking per start time; cancelled bookings no longer hold the slot.
    __table_args__ = (Index("one_active_booking_per_slot", "workspace_id", "start", unique=True,
                            sqlite_where=text("status != 'cancelled'"), postgresql_where=text("status != 'cancelled'")),)
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    contact: Mapped[str] = mapped_column(String(200))
    service: Mapped[str] = mapped_column(String(120))
    start: Mapped[datetime] = mapped_column(DateTime)
    created: Mapped[datetime] = mapped_column(DateTime, default=now)
    # Booking lifecycle (A13, A15)
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # confirmed / cancelled / rescheduled
    reference: Mapped[str | None] = mapped_column(String(16), default=None)  # unique booking ref A15


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    summary: Mapped[str] = mapped_column(Text, default="")  # rolling summary of older turns


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id"), index=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(DateTime, default=now)


if settings.database_url.startswith("sqlite:///./"):
    Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db():
    Base.metadata.create_all(engine)


def get_db():
    with SessionLocal() as s:
        yield s
