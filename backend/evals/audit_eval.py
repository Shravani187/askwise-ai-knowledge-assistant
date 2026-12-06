"""Audit retrieval check with the real fastembed model (no LLM): TC20-TC28 questions against the controlled
"Askwise Test Business" documents. The fact each answer needs must be in the top-k passages.
Run: python -m evals.audit_eval"""
import os
import sys
import tempfile

os.environ.setdefault("QDRANT_PATH", ":memory:")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/audit.db")
from app import vectors  # noqa: E402
from app.ingest import chunk  # noqa: E402

DOCS = {  # one combined document (workspace 1) and the same facts split across three documents (workspace 2)
    1: {"askwise-test-business.txt": b"Company Name: Askwise Test Business\n\nBusiness Hours: Monday to Saturday, 9 AM to 6 PM\n"
        b"Sunday: Closed\n\nServices and prices\nWebsite Design: $150\nAI Chatbot Development: $500\n"
        b"Website Maintenance: $50 per month\n\nSupport Email: support@example.com\n"},
    2: {"pricing.txt": b"Askwise Test Business pricing. Website Design costs $150. AI Chatbot Development costs $500. Website Maintenance costs $50 per month.",
        "hours.txt": b"Askwise Test Business opening hours: Monday to Saturday 9 AM to 6 PM. Sunday closed. Contact support@example.com.",
        "services.txt": b"Askwise Test Business services: Website Design, AI Chatbot Development and Website Maintenance."},
}
CASES = [  # (tc, workspace, question, facts that must all appear in the top 3)
    ("TC20", 1, "What services do you offer?", ["Website Design", "AI Chatbot Development", "Website Maintenance"]),
    ("TC21", 1, "What is the price of website design?", ["$150"]),
    ("TC22", 1, "What are your business hours?", ["9 AM to 6 PM", "Sunday"]),
    ("TC23", 1, "What is your customer support email?", ["support@example.com"]),
    ("TC24", 2, "What does an AI chatbot cost, and when can I contact your business?", ["$500", "9 AM to 6 PM"]),
    ("TC27", 1, "website maintenance price", ["$50 per month"]),
    ("TC28", 1, "How much will a website cost?", ["$150"]),
    ("TC28", 1, "What do you charge for website design?", ["$150"]),
    ("TC20", 2, "What services do you offer?", ["AI Chatbot Development"]),
]

vectors.ensure_collection()
doc_id = 0
for ws, files in DOCS.items():
    for name, data in files.items():
        doc_id += 1
        vectors.upsert(ws, doc_id, chunk(name, data))

failed = 0
for tc, ws, q, facts in CASES:
    text = " ".join(h["text"] for h in vectors.search(ws, q, k=3, min_score=0.35))  # same threshold as agent.retrieve
    missing = [f for f in facts if f not in text]
    failed += bool(missing)
    print(f"{tc} {'PASS' if not missing else 'FAIL missing ' + str(missing)}: {q}")
print(f"{len(CASES) - failed}/{len(CASES)} retrieval checks passed")
sys.exit(1 if failed else 0)
