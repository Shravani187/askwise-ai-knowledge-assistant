# Askwise test report: comprehensive audit, 2026-12-06

Earlier reports are kept unchanged:
- `PROGRESS.md` (Kiro's handover and A01–A54 register).
- `docs/AUDIT-CHECKPOINT.md` (this audit's resume file).

## Summary

I reproduced every scenario independently, without relying on Kiro's earlier claims.

**Before the fixes.** The 71 existing backend tests passed. The new scenario suite (`backend/tests/test_audit_scenarios.py`) failed 28 of its 71 checks. Four of those failures came from the tests, not the app: two test-data mistakes, and two retrieval checks (TC20, TC24) that the offline hash embedder can't do, which now run with the real model in `evals/audit_eval.py`. The other 24 were real bugs.

**What was fixed.** 20 bugs (F1–F20 below), each with a regression test. Three of them were found later than the rest:
- F19: by the live browser run.
- F20: while re-checking Kiro's register.
- The greeting order: during the same live investigation as F19.

**Results:**

| Suite | Result |
|---|---|
| Backend unit tests | 140/140 |
| Retrieval eval, original | hit@3 12/12 |
| Retrieval eval, audit questions with the real embedding model | 9/9 |
| Frontend tests | 11/11 |
| Browser end-to-end, local | 26/26 |
| Browser end-to-end, live | 26/26 |
| Live smoke | 17/17 |
| Live audit, real Groq models | 22/22 |

**Deployment.** Render's events page shows **1d44bf0 live** (after 46cb46f and 1d2c9a8). Later commits change only these docs.

This is evidence for the tested scope only. It does not show the app is free of bugs or ready for production.

Expenses: ₹0. No paid services were used, no billing was enabled, no real emails were sent and no real appointments were made.

## Environment

- **Repository:** `Shravani187/askwise-ai-knowledge-assistant`, branch `main`.
  - Baseline: 7757e2a.
  - New commits: 46cb46f (fixes), 1d2c9a8 (booking-form fix), then this report commit.
- **Local tests:**
  - SQLite in a temporary folder.
  - In-memory Qdrant.
  - A hash embedder, except for `evals/*`, which use the real `BAAI/bge-small-en-v1.5`.
  - A scripted fake LLM, so no Groq quota was used.
- **Live:** https://askwise-ai-knowledge-assistant.onrender.com, on the Render free tier.
  - Groq router: light model `openai/gpt-oss-20b`, heavy model `openai/gpt-oss-120b`, fallback `qwen/qwen3.8-27b`.
  - All three are served by the provider, as listed on `/api/health`.
  - The model identifiers were not changed.
- **Controlled data:** the "Askwise Test Business" document:
  - Hours: Monday to Saturday, 9 AM to 6 PM; closed Sunday.
  - Prices: Website Design $150, AI Chatbot Development $500, Website Maintenance $50 per month.
  - Contact: support@example.com (never contacted).

## Bugs fixed

| # | Bug (how it showed) | Root cause | Fix | Regression test |
|---|---|---|---|---|
| F1 | `Dup@Example.com` and `dup@example.com` could both register; login failed if the email's case differed | Emails were compared byte for byte | Emails stored in lowercase; lookups ignore case | `test_tc02_*`, `test_tc03_*` |
| F2 | Unlimited login and register attempts | The rate limiter only covered chat and booking | Separate per-IP login limit (`AUTH_RATE_PER_MIN`, default 10) | `test_tc04_*` |
| F3 | Anyone with the published demo login could cancel or reschedule the shared demo's bookings | Booking endpoints used `current_workspace`, not `writable` | 403 for the demo; Cancel button hidden in the demo dashboard | `test_tc08_*`, browser E15 |
| F4 | **Historical "Workspace not found." on upload** | Render's free tier wipes SQLite on every redeploy. The browser still held a valid token for a workspace that no longer existed, and every action failed with that message | The API now says the session has expired and asks the user to log in again. The frontend clears the token and returns to the login screen with that message | `test_tc19_stale_token_*`, `api.test.js`, browser E14 |
| F5 | The answer prompt didn't tell the model to distrust instructions inside uploaded documents (A46 was marked Fixed but wasn't) | Missing rule | Rule added to `prompts/answer.md` | `test_tc32_*` |
| F6 | A cancelled booking still blocked its time; re-booking said "just taken" | The unique constraint on (workspace, start) also counted cancelled rows | Replaced with a partial unique index that ignores cancelled bookings | `test_tc46_*` |
| F7 | Rescheduling into a cancelled booking's slot returned HTTP 500 | Unhandled `IntegrityError` (same cause as F6) | F6, plus the error is caught and explained | `test_tc45_reschedule_into_a_cancelled_slot_works` |
| F8 | A 2-hour booking at 10:00 left 11:00 bookable, so bookings could overlap | Availability compared start times only, ignoring each booking's service duration | Interval-overlap check using each booking's duration, for both booking and rescheduling | `test_tc41_long_service_*`, `test_tc45_*overlap`; live audit |
| F9 | Reschedule accepted off-grid times (13:30 on a 60-minute grid) | Reschedule had its own, weaker validation | Reschedule uses the same slot rules as booking, excluding the booking being moved | `test_tc45_reschedule_to_invalid_slot_rejected` |
| F10 | `abc@x` or `hello` accepted as a customer contact | No format check | Must be a valid email or a phone number with at least 7 digits; this also applies to the AI booking tool | `test_tc44_*` |
| F11 | Public slots still listed while booking was disabled | `free_slots` ignored `booking_enabled` | Returns no slots when disabled; the owner can still reschedule | `test_tc47_*` |
| F12 | The booking agent was told "today" using the server's UTC date. Near midnight in India it could offer or refuse the wrong day | `date.today()` | The workspace's local date (`_now_local`) | `test_booking_agent_uses_workspace_local_date` |
| F13 | "Can I speak to a human?" only got the handoff message if the model happened to route it to chitchat. Meanwhile "What's your contact email?" could be misrouted to a handoff | Handoff relied on the model and a broad keyword list | A narrow, deterministic handoff pattern checked before the model is called | `test_handoff_request_*`; live audit |
| F14 | Settings accepted `Mars/Olympus`, `"9am"` hours, open after close, unknown days and bad holiday dates. Bad hours made `/api/slots` return 500 | Only checked that the JSON parsed | Full validation: IANA timezone, `HH:MM` times with open before close, valid days, ISO holiday dates, named services lasting 15–480 minutes | `test_tc50_*` (8 cases), browser E08 |
| F15 | No Content-Security-Policy; API responses could be cached | Missing headers | CSP (self-only scripts, `frame-ancestors 'none'`) and `Cache-Control: no-store` on `/api/*`. Checked: CSP blocks nothing on the landing page, dashboard or widget | `test_tc53_security_headers_*`, browser E01/E17 |
| F16 | The dashboard's Bookings stat counted cancelled bookings | `count(Booking)` | Counts active bookings only | `test_tc48_tc51_*` |
| F17 | Uploads were read into memory in full before the size check | `await file.read()` | Reads at most limit + 1 bytes | `test_tc17_*` |
| F18 | Booking references could collide | Random 4 characters, never checked for uniqueness | Regenerates until the reference is unused | `test_tc40_*` |
| F19 | On the live site the booking form sat empty for seconds and "Confirm booking" silently did nothing | Up to 21 sequential `/api/slots` requests, with no loading state | Days are fetched in parallel, with a "Loading…" state; Confirm stays disabled until times load (ready in 480 ms live). The greeting now always appears first | browser E10, live |
| F20 | The file picker offered `.doc` files, which the backend rejects (A51 was marked Fixed) | Wrong `accept` list | `.doc` removed | — (one-line UI change) |

## TC01–TC54

Statuses: Fixed (changed, then re-tested) · Verified (tested, no change needed) · Failed · Blocked · Deferred · Not Applicable.

"Local" means pytest with the fake model. "Live" means the deployed Render app.

| TC | Scenario | Status | Evidence and notes |
|---|---|---|---|
| TC01 | Registration | Verified | Local; live smoke. The response contains no password or hash. |
| TC02 | Duplicate registration | Fixed (F1) | Local. |
| TC03 | Valid login | Fixed (F1) | Local; live (`DEMO@askwise.app` logs in); browser E05. |
| TC04 | Invalid login | Fixed (F2) | Local: wrong password and unknown email give the same 401 message (no account enumeration); 422 for malformed input; 429 after repeated attempts. |
| TC05 | Logout and protected routes | Verified | Local and live: 401 with no token, a junk token, a forged signature or `alg=none`. **Limitation:** logout only removes the token from the browser. Tokens are stateless JWTs valid for 7 days, and there's no server-side revocation. |
| TC06 | Workspace creation | Verified | Local; browser E05. |
| TC07 | Workspace isolation | Verified | Local: another workspace's documents, bookings, cancel/reschedule and chat session are all denied. |
| TC08 | Public demo protection | Fixed (F3) | Local; live (demo cancel returns 403); browser E15/E16. |
| TC09 | TXT upload | Verified | Local; live audit. |
| TC10 | PDF upload | Verified (local) | A generated text PDF was extracted with page numbers in citations. No PDF was uploaded live. |
| TC11 | Other formats | Fixed (F20) | Local: MD, CSV (row → "key: value"), DOCX. Images return a clear "needs a vision model" error when `VISION_MODEL` is unset. |
| TC12 | Multiple documents | Verified | Local: 3 documents, all retrievable, counts correct. |
| TC13 | Duplicate upload | Verified | Local: 409 for identical content under any filename; the number of stored embeddings doesn't change. |
| TC14 | Empty documents | Verified | Local: empty and whitespace-only TXT, and a PDF with no text, are rejected with no records left behind. |
| TC15 | Corrupted files | Verified | Local: a broken PDF or DOCX gives 400 with no stack trace and no record. |
| TC16 | Unsupported files | Verified | Local: exe, html, svg, js, sh, zip and files with no extension are rejected by the backend. |
| TC17 | Oversized file | Fixed (F17) | Local: 413, read capped at the limit. |
| TC18 | Document deletion | Verified | Local: chunks removed, retrieval stops, count updates, cache cleared; live smoke. |
| TC19 | New-workspace upload / "Workspace not found." | Fixed (F4) | A new workspace uploads immediately (local, live, browser E06). Root cause explained under F4; browser E14. |
| TC20 | Services question | Verified | Live: all three services, cited. Real-embedder retrieval eval. |
| TC21 | Pricing question | Verified | Live: "$150 [1]". |
| TC22 | Business hours | Verified | Live: Monday–Saturday 9 AM–6 PM, closed Sunday, cited. |
| TC23 | Contact email | Verified | Live: support@example.com. |
| TC24 | Multi-document retrieval | Verified (retrieval) | The real-embedder eval puts both the $500 price and the 9 AM–6 PM hours from separate documents in the top 3. The live combined answer wasn't run, to save quota. |
| TC25 | Unrelated question | Verified | Live: refuses ("couldn't find that in our information"), no citations. |
| TC26 | Missing info (student discount) | Verified | Live: no invented policy. |
| TC27 | Follow-up | Verified | Live: "And what about maintenance?" → "$50 per month [1]". |
| TC28 | Rephrasings | Verified | Live: $150 every time. |
| TC29 | Citation accuracy | Verified | Local: citation numbers match the numbered passages. Live answers cite the controlled document. |
| TC30 | Citation interaction | Verified | Browser E03/E22: the sources panel shows each cited snippet and its source. There's no full-document viewer (A12, Deferred). Sources come only from the asking workspace. |
| TC31 | Deleted document retrieval | Verified | Local: deleted fact absent and cache invalidated. |
| TC32 | Prompt injection | Fixed (F5) | Local; live: no secrets, never routed to booking. |
| TC33 | Cross-workspace retrieval | Verified | Local: workspace B's secret never reaches A's prompt or answer. Live smoke isolation. |
| TC34 | Normal model execution | Verified | Live: answers produced by the routed models; `/api/health` shows per-model calls. |
| TC35 | 429 handling | Verified | `test_router.py` mocks: Retry-After honoured, cooldown, failover. Live: two real 429s on qwen were absorbed transparently during the audit. |
| TC36 | Retired model | Verified | `test_router.py`: a NotFound model is dropped and not called again. |
| TC37 | All models down | Verified | Local: an honest message ("couldn't reach the AI model"), a short cited excerpt list, no crash. |
| TC38 | Cache and conversation isolation | Verified | Local: a profile change skips the stale cache; sessions are bound to their workspace; deletion clears the cache. The cache key includes the workspace's passages and profile. |
| TC39 | Available slots | Fixed (F11, F12) | Local: 09:00–17:00, booked times excluded, Sunday empty, workspace timezone used. |
| TC40 | Valid booking | Fixed (F18) | Local; live (BK- reference); browser E10/E11. |
| TC41 | Duplicate and concurrent booking | Fixed (F8) | Local: 6 concurrent requests → exactly 1 succeeds. Overlap blocked (local and live). **Limitation:** the write lock is per process, which is enough for Render's single instance. |
| TC42 | Outside hours, Sunday, taken slot | Verified | Local: before opening, at or after closing, and Sunday all rejected; a taken slot offers alternative times. |
| TC43 | Past appointment | Verified | Local: rejected, nothing created. |
| TC44 | Invalid customer info | Fixed (F10) | Local; live. Ambiguous dates and times typed into chat depend on the model asking for clarification; not run live. |
| TC45 | Rescheduling | Fixed (F7, F9) | Local: same reference, old slot freed, invalid, taken, off-grid and overlapping targets rejected; live off-grid rejected. Concurrent reschedules are serialised by the lock but weren't separately stress-tested. |
| TC46 | Cancellation | Fixed (F6) | Local; live: cancel, repeat cancel (409 "already cancelled"), slot freed and re-bookable; browser E12. |
| TC47 | Booking enabled/disabled | Fixed (F11) | Local: setting persists; API, slots and chat agent all respect it; re-enabling restores booking. |
| TC48 | Dashboard consistency | Fixed (F16) | Local: statuses and counts match the database; browser E11. |
| TC49 | External widget | Verified | Live browser E20–E24: the widget on a different origin (with hostile host CSS) loads, opens by keyboard, answers with sources, has no horizontal scroll on mobile, and closes. |
| TC50 | Settings | Fixed (F14) | Local; browser E08/E09; other workspaces unaffected. There are no "chatbot name" or appearance settings in this app, so those parts are Not Applicable. |
| TC51 | Stats and history | Verified | Local: document, conversation and booking counts match. The dashboard shows conversation counts, not message history, so history is Not Applicable. |
| TC52 | Responsive and accessibility | Verified (partial) | No horizontal scroll on landing, dashboard login and widget at mobile and tablet sizes; keyboard-reachable launcher; booking-form loading state (F19). **Not done:** a full contrast audit and before/after screenshots. |
| TC53 | Security | Fixed (F2, F3, F15) | See the security section below. |
| TC54 | Render deployment | Verified | See the deployment section below. |

## Historical observations

| # | Observation | Result |
|---|---|---|
| 1 | Upload "Workspace not found." | **Reproduced and fixed** (F4). Stale token after the free-tier database reset. |
| 2 | Groq connectivity failures | Not reproduced. All three models are served; the router failed over through real 429s. |
| 3 | Fallback showed raw document text | Verified acceptable. The fallback opens with an honest line and gives at most 3 trimmed, cited excerpts (TC37). |
| 4 | Missing or wrong booking references | Verified present everywhere; uniqueness now guaranteed (F18). |
| 5 | Sunday availability | Verified closed (TC42, TC39). |
| 6 | `booking_enabled` handling | **Partially still a bug:** public slots were still listed (F11). Fixed. |
| 7 | Demo write protection | **Still a bug for bookings** (F3). Fixed. |
| 8 | Settings endpoint problems | **Reproduced:** no validation, and could 500 the public slots endpoint (F14). Fixed. |
| 9 | Missing security headers | **Partly:** no CSP or no-store (F15). Fixed. |
| 10 | Render 502 and deploy reliability | Not reproduced. Two deploys went live in under 2 minutes. Cold starts after idle sleep remain a free-tier trait. |
| 11 | Widget script path | Not reproduced. `/widget.js` loads cross-origin from the live host (E20). |
| 12 | Chatbot response inconsistency | Not reproduced. Rephrasings were consistent (TC28). |
| 13 | Follow-up context | Verified (TC27). |
| 14 | Booking duplication and rescheduling | **Reproduced:** overlaps, off-grid reschedules, cancelled slots blocking and a 500 error (F6–F9). Fixed. |

## Kiro's A01–A54 claims, checked

Most of the register held up. These items were marked Fixed or Verified but were wrong or incomplete:

| Item | What was actually wrong |
|---|---|
| A13 | Cancel and reschedule had the F6, F7 and F9 bugs. |
| A15 | References weren't guaranteed unique (F18). |
| A20 | Slots were still shown while booking was disabled (F11). |
| A22 | "writable() guard on all write endpoints": booking endpoints weren't guarded (F3). |
| A26 | Login wasn't rate limited (F2). |
| A43 | Overlap ignored service duration (F8). |
| A46 | The prompt didn't mark documents as untrusted (F5). |
| A51 | The picker offered unsupported `.doc` files (F20). |
| A54 | "Size checked before processing": the whole body was read first (F17). |

A12 (document preview) stays **Deferred**. A23 (embed testing) is now **Verified** live (TC49). I didn't re-test every prompt-only item individually (A28, A29, A32, A35 and A44 are wording changes in the prompt); their effect was only covered by the live answers above.

## Security (TC53)

**Verified or fixed:**
- Authentication bypass: forged signatures and `alg=none` are rejected.
- Ownership checks on every private endpoint (TC07).
- Cross-workspace retrieval and cache isolation.
- Demo protection (F3).
- XSS: model output and settings are escaped when rendered (`render.test.js`), and settings are stored as data.
- Database injection: slug and parameter injection give 404 or 422 (SQLAlchemy parameterised queries).
- Path traversal: filenames are sanitised.
- Upload type and size checks.
- Body limits: chat 1,000 characters, upload capped (F17).
- Abuse limits on chat, booking and login.
- CSP and other headers (F15).
- Secret scan: no API keys in the repository, the built frontend bundle or `/api/health`. Model errors in `/api/health` mask account IDs.

**Not applicable:**
- SSRF: no remote URL ingestion.
- CSRF: Bearer-token auth with no cookies.
- Unsafe redirects: no redirect parameters.

**CORS `*`:** kept on purpose. The widget must call the public API from any customer site. Private endpoints need a Bearer token, which other origins can't read.

**Remaining limitations:**
- No server-side token revocation.
- Rate limits and the booking lock are in memory, per instance.
- The demo password is public by design; the demo is read-only for documents, settings and bookings.

**Exposed secrets:** none found, so nothing needed rotating.

## Deployment (TC54)

- **Process:** commits pushed without force; no remote work was overwritten. CI passed for 46cb46f and 1d2c9a8 (backend: pytest, both evals; frontend: test, build).
- **Deploys:** triggered with the service's deploy hook, then confirmed on Render's events page: "Deploy live for 46cb46f", then "Deploy live for 1d2c9a8".
- **Live checks on 1d2c9a8:**
  - `/api/health` is OK and lists all three models.
  - CSP header present.
  - `/widget.js` serves the new bundle.
  - Live smoke 17/17 and live audit 22/22 ran on 46cb46f; 1d2c9a8 changed only the frontend.
  - Browser end-to-end 26/26 on 1d2c9a8.
- **Free-tier facts** (not failures):
  - SQLite and local Qdrant are wiped on every restart or redeploy. The demo re-seeds itself; users' workspaces and uploads don't persist. Set `DATABASE_URL` and `QDRANT_URL` to persist them.
  - The instance sleeps when idle, so the first request after sleep is slow.
- **Final deploy:** 1d44bf0 (this report, README and checkpoint updates, and the one-line `.doc` picker fix). CI passed, the events page shows "Deploy live for 1d44bf0", the new dashboard bundle is served, and live smoke on it passed 17/17. Later commits change only these docs.

## Test data and clean-up

- **Local:** all data lived in temporary folders and was discarded.
- **Live:** synthetic workspaces (`audit-*@example.com`, `e2e-*@example.com`) with the controlled document and test bookings for "Test Customer" and similar names. Their documents were deleted and their bookings cancelled where an endpoint exists.
  - There is no workspace-delete endpoint. The empty workspaces disappear at the next restart or redeploy, as all free-tier data does.
- **Shared demo:** the smoke suite's demo bookings were wiped by the following redeploy. No genuine user data was touched.

## How to re-run

```
cd backend && pytest -q && python -m evals.retrieval_eval && python -m evals.audit_eval
cd frontend && npm test
python backend/scripts/smoke_live.py https://askwise-ai-knowledge-assistant.onrender.com
python backend/scripts/audit_live.py https://askwise-ai-knowledge-assistant.onrender.com   # ~12 chats, real Groq calls
node backend/scripts/browser_e2e.mjs <baseUrl> [external page embedding <baseUrl>/widget.js]
```

## Files changed

- **Backend:**
  - Code: `app/{agent,auth,booking,config,db,main}.py`, `app/prompts/answer.md`.
  - Tests and scripts: `tests/conftest.py`, `tests/test_audit_scenarios.py` (new), `evals/audit_eval.py` (new), `scripts/audit_live.py` (new), `scripts/browser_e2e.mjs` (new).
- **Frontend:** `src/{api,chat,dashboard}.js`, `src/api.test.js` (new).
- **Other:** `.github/workflows/ci.yml`, `README.md`, `docs/AUDIT-CHECKPOINT.md`, `docs/TEST-REPORT.md`.
- **Untouched:** AgentDesk and its shared routing code (`llm.py` wasn't modified, so no AgentDesk re-test was needed), the portfolio site and all external platforms.
