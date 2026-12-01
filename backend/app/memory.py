"""Conversation memory: last turns verbatim + a rolling LLM summary of older turns."""
from sqlalchemy import func, select

from . import llm
from .db import ChatSession, Message

KEEP = 6  # recent messages kept verbatim


def load(db, session: ChatSession) -> str:
    recent = list(db.scalars(select(Message).where(Message.session_id == session.id).order_by(Message.id.desc()).limit(KEEP)))[::-1]
    lines = [f"{m.role}: {m.content[:500]}" for m in recent]
    return (f"(summary of earlier chat) {session.summary}\n" if session.summary else "") + "\n".join(lines)


def save(db, session: ChatSession, question: str, answer: str):
    db.add_all([Message(session_id=session.id, role="customer", content=question),
                Message(session_id=session.id, role="assistant", content=answer)])
    db.commit()
    total = db.scalar(select(func.count()).select_from(Message).where(Message.session_id == session.id))
    if total > KEEP and (total - KEEP) % 4 == 0:  # every 2 exchanges, fold the 4 messages that just aged out into the summary
        aged = db.scalars(select(Message).where(Message.session_id == session.id).order_by(Message.id).offset(total - KEEP - 4).limit(4))
        text = "\n".join(f"{m.role}: {m.content[:400]}" for m in aged)
        try:
            session.summary = llm.ask(llm.prompt("summarize"), f"Current summary: {session.summary or '-'}\n\nNew turns:\n{text}")[:800]
            db.commit()
        except Exception:
            pass
