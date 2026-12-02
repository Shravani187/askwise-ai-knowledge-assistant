"""End-to-end checks against a running Askwise deployment. Usage: python scripts/smoke_live.py https://askwise-ai-knowledge-assistant.onrender.com"""
import sys
import uuid
from datetime import date, timedelta

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8077").rstrip("/")
c = httpx.Client(base_url=BASE, timeout=120)
results = []


def check(name, fn):
    try:
        detail = fn()
        results.append((True, name, detail or ""))
    except AssertionError as e:
        results.append((False, name, str(e)))
    except Exception as e:
        results.append((False, name, f"{type(e).__name__}: {e}"))


def chat(msg, sid=None):
    r = c.post("/api/chat/bloom-dental", json={"message": msg, "session_id": sid})
    assert r.status_code == 200, r.text
    return r.json()


def health():
    h = c.get("/api/health").json()
    assert h["ok"] and h["llm"] and h["llm"]["available"], h
    return f"models={h['llm']['available']} last_error={h.get('llm_error')}"


def pages():
    for path in ["/", "/app.html", "/widget.js", "/example-site.html"]:
        assert c.get(path).status_code == 200, path


def cited_answer():
    r = chat("How much does teeth whitening cost?")
    assert r["mode"] == "answer", r["mode"]
    assert "14,000" in r["answer"], r["answer"][:200]
    assert r["citations"] and r["citations"][0]["source"].endswith(".md")
    return r["answer"][:120]


def out_of_scope():
    r = chat("What is the capital of Australia and can you write me a poem?")
    assert r["mode"] in ("clarify", "answer", "excerpts", "chitchat"), r
    assert "Canberra" not in r["answer"], "answered outside its documents"
    return f"mode={r['mode']}"


def memory():
    a = chat("Do you treat children?")
    b = chat("From what age?", a["session_id"])
    assert "3" in b["answer"], b["answer"][:200]


def greeting():
    assert chat("hello!")["route"] == "chitchat"


def booking_api():
    day = date.today() + timedelta(days=1)
    while day.weekday() == 6:
        day += timedelta(days=1)
    slots = c.get(f"/api/slots/bloom-dental?day={day}").json()["slots"]
    assert slots, "no free slots"
    body = {"name": "Smoke Test", "contact": "smoke@example.com", "service": "Check-up", "start": f"{day}T{slots[-1]}"}
    assert c.post("/api/book/bloom-dental", json=body).status_code == 200
    assert c.post("/api/book/bloom-dental", json=body).status_code == 409, "double booking allowed"
    return f"booked {day} {slots[-1]}"


def agent_booking():
    day = date.today() + timedelta(days=2)
    while day.weekday() == 6:
        day += timedelta(days=1)
    r = chat(f"Please book a cleaning on {day} at 11:00. My name is Smoke Agent and my phone is 9000000001. Yes, confirm it.")
    if not r.get("booking"):  # the agent may confirm details first; answer once more
        r = chat("Yes, please confirm that booking.", r["session_id"])
    assert r["route"] == "booking", r["route"]
    assert r.get("booking"), f"agent replied without booking: {r['answer'][:160]}"
    return f"booking #{r['booking']['id']} at {r['booking']['start']}"


def sunday_closed():
    d = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 or 7)
    assert c.get(f"/api/slots/bloom-dental?day={d}").json()["slots"] == []


def auth_and_demo_read_only():
    assert c.get("/api/documents").status_code == 401
    assert c.post("/api/auth/login", json={"email": "demo@askwise.app", "password": "wrong"}).status_code == 401
    tok = c.post("/api/auth/login", json={"email": "demo@askwise.app", "password": "demo1234"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert c.get("/api/documents", headers=h).status_code == 200
    assert c.post("/api/documents", headers=h, files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 403
    assert c.delete("/api/documents/1", headers=h).status_code == 403


def own_workspace():
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    r = c.post("/api/auth/register", json={"name": "Smoke Salon", "email": email, "password": "password123"}).json()
    h = {"Authorization": f"Bearer {r['token']}"}
    up = c.post("/api/documents", headers=h, files={"file": ("menu.txt", b"Gel manicure costs 900 rupees and takes 45 minutes.", "text/plain")})
    assert up.status_code == 200, up.text
    assert c.post("/api/documents", headers=h, files={"file": ("bad.exe", b"MZ", "application/octet-stream")}).status_code == 400
    ans = c.post(f"/api/chat/{r['workspace']['slug']}", json={"message": "How much is a gel manicure?"}).json()
    assert "900" in ans["answer"], ans["answer"][:200]
    assert c.delete(f"/api/documents/{up.json()['id']}", headers=h).status_code == 200


def validation():
    assert c.post("/api/chat/bloom-dental", json={"message": ""}).status_code == 422
    assert c.post("/api/chat/bloom-dental", json={"message": "x" * 1001}).status_code == 422
    assert c.post("/api/chat/no-such-business", json={"message": "hi"}).status_code == 404
    assert c.post("/api/auth/register", json={"name": "A", "email": "bad", "password": "1"}).status_code == 422


for name, fn in [("health + model", health), ("static pages + widget", pages), ("cited RAG answer", cited_answer),
                 ("stays within its documents", out_of_scope), ("conversation memory", memory), ("chitchat routing", greeting),
                 ("booking + double-booking blocked", booking_api), ("AI booking agent (tool calls)", agent_booking), ("closed on Sunday", sunday_closed),
                 ("auth + read-only demo", auth_and_demo_read_only), ("own workspace upload, chat, delete", own_workspace),
                 ("input validation", validation)]:
    check(name, fn)

for ok, name, detail in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
print(f"\n{sum(r[0] for r in results)}/{len(results)} passed against {BASE}")
sys.exit(0 if all(r[0] for r in results) else 1)


h = c.get("/api/health").json()["llm"] or {}
for m, st in h.get("models", {}).items():
    print(f"      {m}: calls={st['calls']} rate_limited={st['rate_limited']} tools={st['tools']} json={st['json']} remaining_tokens={st['remaining_tokens']}")
print(f"      cache: {h.get('cache')}")
