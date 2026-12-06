# Askwise audit checkpoint

Updated: 2026-12-06. This is the persistent state of the comprehensive audit; read it first to resume.

## Repository
- Work clone: `C:\Users\Shravani\projects\askwise` (origin `Shravani187/askwise-ai-knowledge-assistant`, branch `main`).
- Second clone `C:\Users\Shravani\askwise-ai-knowledge-assistant` has only untracked debug files and no unpushed commits. Left untouched.
- Local branch `backup/router-scope-tweak` (c58b5f2) is older, unpushed router work. It is out of scope and not merged.

## Baseline (before fixes)
- HEAD and Render live: 7757e2a.
- Backend 71/71, frontend 9/9.
- The new audit scenario file failed 28 of its 71 checks on the unchanged code: 24 real bugs, plus 4 test-side issues (2 test-data mistakes, and 2 semantic-retrieval checks moved to `evals/audit_eval.py`).

## Fixes (all with regression tests in `backend/tests/test_audit_scenarios.py` unless noted)

| # | Bug | TC | Files |
|---|---|---|---|
| F1 | Email case-sensitivity: `A@x.com` and `a@x.com` could register twice, and login failed with different case | TC02, TC03 | main.py |
| F2 | No login/register abuse throttling | TC04, TC53 | main.py, config.py |
| F3 | Public demo bookings could be cancelled or rescheduled by anyone with the published demo password | TC08 | main.py, dashboard.js |
| F4 | Stale token after a Render data reset gave "Workspace not found." and left the dashboard stuck. This is the historical upload error | TC19 | auth.py, api.js, dashboard.js (api.test.js) |
| F5 | Answer prompt didn't tell the model to treat document passages as untrusted | TC32 | prompts/answer.md |
| F6 | A cancelled booking still blocked its slot, so re-booking failed with "just taken" | TC46 | db.py (partial unique index) |
| F7 | Rescheduling into a cancelled booking's slot crashed with an unhandled IntegrityError (HTTP 500) | TC45 | booking.py |
| F8 | Overlaps ignored service duration: a 2-hour booking at 10:00 left 11:00 bookable | TC41, TC45 | booking.py |
| F9 | Reschedule accepted off-grid times (13:30 on a 60-minute grid) and skipped overlap checks | TC45 | booking.py |
| F10 | Invalid emails and phone numbers were accepted as booking contact | TC44 | booking.py |
| F11 | Public slots were still listed while booking was disabled | TC47 | booking.py |
| F12 | Booking agent used the server's UTC date instead of the business's local date | TC39, TC43 | agent.py |
| F13 | "Speak to a human" requests depended on model routing; a contact question could be misrouted | A01 | agent.py |
| F14 | Settings accepted invalid timezones and malformed hours, holidays and services, which could 500 the public slots endpoint | TC50 | main.py |
| F15 | No CSP, and API responses had no `Cache-Control: no-store` | TC53 | main.py |
| F16 | Dashboard booking count included cancelled bookings | TC48, TC51 | main.py |
| F17 | Upload read the whole body before the size check | TC17 | main.py |
| F18 | Booking references could collide (random, not uniqueness-checked) | TC40 | booking.py |

## Final state (2026-12-06)
- Commits: 46cb46f (fixes), 1d2c9a8 (booking-form fix F19). Both CI green and both confirmed live on Render's events page.
- 1d44bf0 (TEST-REPORT, README, F20 `.doc` picker fix, browser end-to-end script): CI green; **Render events page: "Deploy live for 1d44bf0"**; live smoke on it 17/17.
- Later commits only touch these docs.
- Local: backend 140/140, retrieval eval 12/12, audit eval 9/9, frontend 11/11, browser end-to-end 26/26.
- Live: smoke 17/17 and audit 22/22 (on 46cb46f), browser end-to-end 26/26 (on 1d2c9a8).
- Report: `docs/TEST-REPORT.md`.

## Open items (not done)
- TC52: full contrast audit and before/after screenshots.
- TC10: live PDF upload.
- TC24: live combined answer (retrieval is verified).
- TC44: ambiguous dates and times in chat.
- TC45: concurrent-reschedule stress test.
- No server-side token revocation (stateless JWT); in-memory rate limits and booking lock.

## Next action
- None required. Re-run the commands in TEST-REPORT "How to re-run" after any change.
