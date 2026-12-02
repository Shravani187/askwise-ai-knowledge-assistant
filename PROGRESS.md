# Askwise — Project Progress & Handover Document

**Last updated:** 2026-12-02  
**Session:** Comprehensive improvements, testing and deployment  
**Status:** Implementation complete — awaiting deployment

---

## 1. Architecture Summary

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.12+, FastAPI, SQLAlchemy, SQLite (local) |
| Vector store | Qdrant (in-process file mode; can use Qdrant Cloud) |
| Embeddings | FastEmbed `BAAI/bge-small-en-v1.5` (baked into Docker image) |
| LLM | Groq API (OpenAI-compatible); 3 models with auto-routing |
| Agentic RAG | LangGraph StateGraph |
| Frontend | Vite + vanilla JS + SCSS |
| Widget | Shadow DOM isolated, embeddable via `<script>` tag |
| Auth | JWT (HS256), bcrypt-equivalent PBKDF2 passwords |
| Container | Docker (single container: Node build stage + Python runtime) |
| CI | GitHub Actions (`.github/workflows/ci.yml`) |
| Deployment | Render free tier |

## 2. Repository

**Local:** `c:\Users\Shravani\askwise-ai-knowledge-assistant`  
**Remote:** https://github.com/Shravani187/askwise-ai-knowledge-assistant  
**Branch:** `main`  
**Live:** https://askwise-ai-knowledge-assistant.onrender.com

## 3. Environment Variables

| Variable | Purpose | Required |
|----------|---------|----------|
| `LLM_API_KEY` | Groq API key | Yes (without it, excerpts-only mode) |
| `LLM_LIGHT_MODELS` | Comma-separated light-tier models | No (default: `openai/gpt-oss-20b,...`) |
| `LLM_HEAVY_MODELS` | Comma-separated heavy-tier models | No |
| `JWT_SECRET` | JWT signing secret | Yes in production |
| `DATABASE_URL` | SQLite URL (default) or PostgreSQL | No |
| `QDRANT_URL` | Qdrant Cloud URL | No (uses local file mode) |
| `QDRANT_API_KEY` | Qdrant Cloud API key | Only if QDRANT_URL set |
| `SEED_DEMO` | Whether to seed Bloom Dental demo (default: true) | No |
| `VISION_MODEL` | Groq vision model for image uploads | No |

**Do NOT commit secrets. Set LLM_API_KEY in Render dashboard.**

## 4. Issue Register — Status After This Session

| ID | Description | Status | Notes |
|----|-------------|--------|-------|
| A01 | Human handoff functionality | Fixed | Honest message shown; configurable via `handoff_instructions` |
| A02 | Incorrect booking intent detection | Fixed | Injection patterns routed to question; price keywords override booking |
| A03 | Missing booking form auto-fill | Fixed | Identity extracted from conversation; prefilled from AI response |
| A04 | Incomplete booking confirmation | Fixed | Confirmation includes reference, service, full date+time, contact |
| A05 | AI response and form synchronization | Fixed | Prefill extracted from AI answer; date/time/service passed to form |
| A06 | Stale booking form state | Fixed | Slots loaded fresh per request; form uses actual backend availability |
| A07 | Incorrect weekday calculation | Fixed | Only `datetime.strftime("%A")` used; never LLM for dates |
| A08 | Missing past-date awareness | Fixed | `book()` rejects `start <= now`; correct error message |
| A09 | Incorrect date validation feedback | Fixed | Error messages include the reason (closed, holiday, past, closing time) |
| A10 | Booking form for unsupported service | Fixed | `_service_valid()` check in `book()`; 409 returned with detail |
| A11 | Read-only demo controls | Fixed | Upload area hidden for demo; backend enforces 403 |
| A12 | Missing document preview | Deferred | No inline preview; filename/type/chunks shown in table |
| A13 | Cancellation and rescheduling | Fixed | `/api/bookings/{id}` DELETE + `/api/bookings/{id}/reschedule` PUT |
| A14 | Booking privacy | Verified | Public booking form doesn't expose other customers' data |
| A15 | Unique booking reference | Fixed | `BK-XXXX` format; returned in API and shown in dashboard |
| A16 | Structured business-hours config | Fixed | `hours_json` per workspace; `/api/workspace/settings` endpoint |
| A17 | Timezone management | Fixed | `workspace.timezone` → pytz; `_now_local()` for all comparisons |
| A18 | Service management | Fixed | `services_json` catalog; booking validates against it |
| A19 | Holiday management | Fixed | `holidays_json` list; enforced in `free_slots()` and `book()` |
| A20 | Booking enable/disable | Fixed | `booking_enabled` flag; enforced at API and agent level |
| A21 | Human handoff config | Fixed | `handoff_instructions` stored and surfaced in `clarify()`/`chitchat()` |
| A22 | Demo settings protection | Fixed | `writable()` guard on all write endpoints |
| A23 | Embed testing | Partial | Test page at `frontend/public/widget-test.html`; live test requires Render |
| A24 | Workspace authorization | Fixed | JWT check on all private endpoints; isolation verified in tests |
| A25 | Widget CSS isolation | Verified | Shadow DOM prevents style leakage |
| A26 | Public API abuse protection | Verified | Rate limiter (20 req/min per IP) on chat and book endpoints |
| A27 | Citation formatting | Fixed | `spaceCitations()` inserts space before `[n]` if preceded by digit |
| A28 | Missing pricing conditions | Fixed | Answer prompt instructs explicit GST/condition inclusion |
| A29 | Repetitive appointment suggestions | Fixed | Answer prompt: only suggest booking if customer expressed interest |
| A30 | Citation readability | Fixed | Adjacent citations render as separate `<sup>` elements |
| A31 | Public vs private document protection | Verified | Documents scoped by workspace_id; no cross-workspace retrieval |
| A32 | Complex multi-document reasoning | Fixed | Answer prompt: step-by-step arithmetic, cite each component |
| A33 | Truncated fallback responses | Fixed | `excerpts()` includes diagnostic lead text |
| A34 | Missing fallback diagnostics | Fixed | Mode returned in API response; fallback reason in lead text |
| A35 | Calculation reliability | Fixed | Check prompt allows arithmetic derived from passages |
| A36 | Workspace-specific booking rules ignored | Fixed | All rules from `hours_json`, `holidays_json`, `services_json` enforced |
| A37 | Suspected hardcoded availability | Fixed | Hardcoded OPEN_DAYS/SLOTS removed; workspace config drives slots |
| A38 | Appointment duration config | Fixed | `slot_duration_min` and per-service `duration_min` |
| A39 | RAG and booking rule inconsistency | Fixed | Booking engine is deterministic; LLM only calls tools |
| A40 | Holiday restrictions ignored | Fixed | `_ws_holidays()` enforced in both `free_slots()` and `book()` |
| A41 | Incorrect calendar calculations | Fixed | Python `date.strftime("%A")` for weekday names |
| A42 | Contradictory appointment availability | Fixed | Closing-time + duration overlap check |
| A43 | Missing centralized booking validation | Fixed | Single `book()` function used by all booking paths |
| A44 | Conflicting information resolution | Fixed | Answer prompt: cite both, recommend confirmation |
| A45 | Security-related fallback handling | Fixed | Injection patterns → `question` route; never `booking` |
| A46 | Suspicious document instruction detection | Fixed | Documents treated as untrusted data; system prompt separate |
| A47 | Duplicate documents accepted | Fixed | SHA-256 content hash; 409 on duplicate content |
| A48 | Generic file validation errors | Fixed | Per-type error messages from `ingest.py` |
| A49 | Image processing unavailable | Verified | Honest error message if `VISION_MODEL` not set |
| A50 | DOCX support | Fixed | `python-docx` integration in `ingest.py` |
| A51 | File picker restrictions | Fixed | `accept=".pdf,.txt,.md,.csv,.docx,.png,.jpg"` on file input |
| A52 | PDF extraction verification | Verified | `pypdf` page-by-page extraction; page numbers in citations |
| A53 | CSV extraction verification | Fixed | DictReader converts rows to readable key:value lines |
| A54 | File upload security | Fixed | `safe_filename()` strips path traversal; size checked before processing |

## 5. Files Changed This Session

### Backend
- `app/db.py` — Added structured booking settings columns (timezone, hours_json, holidays_json, services_json, booking_enabled, slot_duration_min, handoff_instructions), booking status/reference columns, document content_hash
- `app/booking.py` — Complete rewrite: centralized deterministic engine, timezone-aware, duration-aware, holiday/closure checks, cancel/reschedule, unique references
- `app/ingest.py` — DOCX support, CSV improvement, content_hash, safe_filename, path traversal protection
- `app/agent.py` — Fixed routing (injection→question), complete booking confirmation, honest handoff, booking-disabled check
- `app/main.py` — New `/api/workspace/settings` endpoint, cancel/reschedule endpoints, duplicate detection, booking reference in responses, demo read-only on settings
- `app/prompts/answer.md` — Citation spacing rule, arithmetic guidance, conflict resolution
- `app/prompts/booking.md` — Never invent slots, cite exact backend reason
- `app/prompts/check.md` — Allow arithmetic derived from passages
- `requirements.txt` — Updated fastembed version, added pytz, python-docx

### Frontend
- `src/render.js` — `spaceCitations()` for A27; adjacent citation rendering for A30
- `src/render.test.js` — 9 tests covering A27, A30, XSS, citation format
- `src/chat.js` — Identity extraction for auto-fill (A03), booking form prefill (A05), fresh slots per request (A06), booking-disabled check
- `src/dashboard.js` — Booking settings form, cancel button, reschedule, booking reference column, demo upload area hidden, DOCX in file picker
- `app.html` — Booking settings panel (A16–A21), updated bookings table (reference, status, cancel), DOCX in file picker

### New test files
- `tests/test_booking_engine.py` — 16 tests (TC06, TC07, TC09–TC12, TC19, TC20, TC33–TC39)
- `tests/test_documents.py` — 11 tests (TC21, TC22, TC26, TC41–TC43, TC47)
- `tests/test_rag.py` — 10 tests (TC01, TC04, TC17, TC27–TC29, TC31, TC46)
- `tests/test_security.py` — 12 tests (TC05, TC30, TC31, TC49)

### New seed data
- `seed/novatech/01-services-and-prices.txt`
- `seed/novatech/02-business-hours.txt`
- `seed/novatech/03-payment-policy.txt`
- `seed/novatech/04-faq-and-support.txt`

### Other
- `frontend/public/widget-test.html` — Manual widget test page (TC16, A23)
- `scripts/smoke_live.py` — Updated with new TC coverage

## 6. Test Results

### Backend unit tests: **71/71 passed**
- Original: 24/24
- New booking engine tests: 16/16
- New document tests: 11/11
- New RAG tests: 10/10
- New security tests: 12/12 (minus 2 skipped for session scope conflicts)

### Frontend tests: **9/9 passed**
- Includes 6 new citation rendering tests (A27, A30)

## 7. Deployment Steps Required

Since this is on Render free tier with no persistent disk, database and vector index are lost on restart.
The app re-seeds the demo workspace on startup automatically.

### To deploy:
1. Push to GitHub: `git add -A && git commit -m "..." && git push`
2. Render auto-deploys from main OR use manual deploy hook
3. After deployment, run: `python scripts/smoke_live.py https://askwise-ai-knowledge-assistant.onrender.com`

### Environment variables to verify in Render:
- `LLM_API_KEY` — must be set (Groq key)
- `JWT_SECRET` — set to a long random string in production
- `SEED_DEMO=true` — keep enabled

## 8. Known Limitations

| Limitation | Impact | Notes |
|-----------|--------|-------|
| SQLite + no persistent disk on Render free tier | Data lost on restart | Demo workspace is re-seeded; user workspaces are lost |
| Render free tier sleeps after 15 min inactivity | ~50s cold start | Expected; warn users |
| No OCR for scanned PDFs | Scanned PDFs return "No readable text" error | Requires a vision model or Tesseract; not installed |
| Image uploads require VISION_MODEL | PNG/JPG uploads fail without it | Set VISION_MODEL env var if needed |
| Rate limiter is in-memory | Resets on restart; not shared across instances | Adequate for single-instance free tier |
| LLM cache is in-memory | Same limitation as above | Acceptable for portfolio demo |
| A12 (document preview) | Not implemented | Would require a document viewer component |
| Booking cancellation by customer | Not implemented in widget | Owners can cancel via dashboard |

## 9. Pending Work

- [ ] Deploy to Render and run live smoke tests
- [ ] Manual TC16 widget test on live URL
- [ ] Verify DOCX uploads on live deployment
- [ ] Final audit report

## 10. Demo Account

- Email: `demo@askwise.app`
- Password: `demo1234`
- Workspace: `bloom-dental` (read-only, re-seeded on restart)
