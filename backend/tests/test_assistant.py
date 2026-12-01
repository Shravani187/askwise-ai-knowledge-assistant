from datetime import date, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

from app import vectors
from app.booking import book, free_slots
from app.db import Booking, SessionLocal, Workspace
from app.ingest import IngestError, chunk


def next_weekday(d=None, weekday=0):
    d = (d or date.today()) + timedelta(days=1)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def test_chunking_keeps_source_and_rejects_unknown_types():
    chunks = chunk("menu.md", ("## Prices\n" + "Haircut costs 500 rupees. " * 80).encode())
    assert len(chunks) > 1 and all(c["source"] == "menu.md" for c in chunks)
    with pytest.raises(IngestError):
        chunk("virus.exe", b"x")


def test_vector_search_is_isolated_per_workspace(client):
    vectors.upsert(901, 1, [{"text": "Pizza margherita costs 300", "source": "a.md", "page": None}])
    vectors.upsert(902, 2, [{"text": "Pizza margherita costs 999", "source": "b.md", "page": None}])
    hits = vectors.search(901, "pizza price")
    assert hits and {h["source"] for h in hits} == {"a.md"}


def test_question_returns_cited_answer(client, fake_llm):
    r = client.post("/api/chat/bloom-dental", json={"message": "How much is teeth whitening?"}).json()
    assert r["mode"] == "answer" and "[1]" in r["answer"]
    assert r["citations"] and r["citations"][0]["source"].endswith(".md")


def test_model_outage_falls_back_to_cited_excerpts(client, monkeypatch):
    from app import llm
    def down(*a, **k):
        raise ConnectionError("model down")
    monkeypatch.setattr(llm, "get_chat", down)
    r = client.post("/api/chat/bloom-dental", json={"message": "What are your opening hours on Saturday?"}).json()
    assert r["route"] == "question" and r["mode"] == "excerpts" and r["citations"]


def test_unsupported_answer_is_replaced_by_sources(client, fake_llm):
    from conftest import default_rules
    fake_llm(lambda s, u, m: '{"supported": false}' if s.startswith("Does every") else default_rules(s, u, m))
    r = client.post("/api/chat/bloom-dental", json={"message": "Do you accept UPI?"}).json()
    assert r["mode"] == "excerpts" and r["answer"].startswith("To be precise")


def test_no_relevant_passages_asks_to_clarify_after_one_retry(client, fake_llm):
    from conftest import default_rules
    queries = []
    def rules(s, u, m):
        if s.startswith("Rewrite"):
            queries.append(u)
        return '{"relevant": []}' if "which passages help" in s else default_rules(s, u, m)
    fake_llm(rules)
    r = client.post("/api/chat/bloom-dental", json={"message": "Do you sell car insurance?"}).json()
    assert r["mode"] == "clarify" and len(queries) == 2  # original + broadened rewrite


def test_booking_agent_uses_tools_and_blocks_double_booking(client, fake_llm):
    day = next_weekday()
    calls = iter([
        AIMessage("", tool_calls=[{"name": "check_availability", "args": {"day": day.isoformat()}, "id": "t1"}]),
        AIMessage("", tool_calls=[{"name": "create_booking", "args": {"name": "Asha", "contact": "asha@example.com",
                                                                        "service": "Check-up", "start": f"{day} 11:00"}, "id": "t2"}]),
        AIMessage("You're booked for a check-up at 11:00."),
    ])
    from conftest import default_rules
    fake_llm(lambda s, u, m: next(calls) if s.startswith("You book appointments") else default_rules(s, u, m))
    r = client.post("/api/chat/bloom-dental", json={"message": "I'd like to book a check-up"}).json()
    assert r["mode"] == "booking" and r["booking"]["start"].endswith("11:00:00")
    with SessionLocal() as db:
        ws = db.query(Workspace).filter_by(slug="bloom-dental").one()
        assert "11:00" not in free_slots(db, ws.id, day)
        with pytest.raises(ValueError):
            book(db, ws.id, "Ravi", "9999", "Cleaning", datetime.combine(day, datetime.min.time()).replace(hour=11))


def test_free_slots_skip_sundays_and_past_times(client):
    with SessionLocal() as db:
        assert free_slots(db, 1, next_weekday(weekday=6)) == []
        monday = next_weekday()
        assert free_slots(db, 1, monday, now=datetime.combine(monday, datetime.min.time()).replace(hour=15))[0] == "16:00"


def test_memory_summarises_long_chats(client, fake_llm):
    sid = None
    for i in range(6):
        r = client.post("/api/chat/bloom-dental", json={"message": f"Question {i} about whitening", "session_id": sid}).json()
        sid = r["session_id"]
    from app.db import ChatSession
    with SessionLocal() as db:
        assert db.get(ChatSession, sid).summary == "Customer asked about whitening."


def test_owner_can_manage_documents_and_data_is_private(client, owner, fake_llm):
    headers, ws = owner
    assert client.get("/api/documents").status_code == 401
    up = client.post("/api/documents", headers=headers, files={"file": ("menu.txt", b"Gel manicure costs 900 rupees.", "text/plain")})
    assert up.status_code == 200 and up.json()["chunks"] == 1
    assert client.post("/api/documents", headers=headers, files={"file": ("x.exe", b"1", "application/octet-stream")}).status_code == 400
    assert client.post("/api/documents", headers=headers, files={"file": ("big.txt", b"a" * 3_000_000, "text/plain")}).status_code == 413
    r = client.post(f"/api/chat/{ws['slug']}", json={"message": "How much is a gel manicure?"}).json()
    assert r["citations"][0]["source"] == "menu.txt"
    other = client.post("/api/auth/register", json={"name": "Other Shop", "email": "other@example.com", "password": "password123"}).json()
    assert client.delete(f"/api/documents/{up.json()['id']}", headers={"Authorization": f"Bearer {other['token']}"}).status_code == 404
    assert client.delete(f"/api/documents/{up.json()['id']}", headers=headers).status_code == 200
    assert client.get("/api/workspace", headers=headers).json()["stats"]["documents"] == 0


def test_login_rejects_wrong_password(client):
    assert client.post("/api/auth/login", json={"email": "demo@askwise.app", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "demo@askwise.app", "password": "demo1234"}).status_code == 200


def test_booking_form_works_without_ai(client):
    day = next_weekday(weekday=2)
    assert "14:00" in client.get(f"/api/slots/bloom-dental?day={day}").json()["slots"]
    body = {"name": "Meera", "contact": "meera@example.com", "service": "Cleaning", "start": f"{day}T14:00"}
    assert client.post("/api/book/bloom-dental", json=body).status_code == 200
    assert client.post("/api/book/bloom-dental", json=body).status_code == 409
    assert "14:00" not in client.get(f"/api/slots/bloom-dental?day={day}").json()["slots"]


def test_unconfigured_llm_skips_model_calls(client):
    r = client.post("/api/chat/bloom-dental", json={"message": "hi there"}).json()
    assert r["route"] == "chitchat", r
    r = client.post("/api/chat/bloom-dental", json={"message": "Can I book an appointment?"}).json()
    assert r["route"] == "booking" and "booking form" in r["answer"]


def test_demo_workspace_is_read_only(client):
    token = client.post("/api/auth/login", json={"email": "demo@askwise.app", "password": "demo1234"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/documents", headers=h).status_code == 200
    assert client.post("/api/documents", headers=h, files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 403
    assert client.delete("/api/documents/1", headers=h).status_code == 403


def test_retired_model_falls_back_to_an_available_one(monkeypatch):
    import httpx
    from app import llm
    class R:
        def json(self):
            return {"data": [{"id": "whisper-large-v3"}, {"id": "openai/gpt-oss-120b"}, {"id": "llama-guard-4"}]}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: R())
    llm.model_name.cache_clear()
    assert llm.model_name() == "openai/gpt-oss-120b"
    llm.model_name.cache_clear()
