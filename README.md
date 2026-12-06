# Askwise: AI knowledge assistant for small businesses

**Upload price lists, policies and FAQs. Askwise answers customers on your website with a cited source for every fact, says "I'm not sure" instead of guessing, and books appointments.**

**Live demo:** https://askwise-ai-knowledge-assistant.onrender.com · **Demo dashboard:** https://askwise-ai-knowledge-assistant.onrender.com/app.html (`demo@askwise.app` / `demo1234`, read-only) · **[Demo video](docs/askwise-demo.mp4)**

![Askwise landing page with the 3D knowledge orb](docs/screens/01-landing.png)

> **Transparency:** a personal portfolio project, built with AI assistance (code suggestions and copy drafts). The design, architecture and review are mine. "Bloom Dental Studio" is a fictional business, and all of its data is sample data. There are no real customers.

## What it does

| For the business owner | For their customers |
|---|---|
| Creates a workspace and uploads PDF, Markdown, text or CSV files | Chats in a widget on the business's site |
| Sees passages, bookings and conversation counts | Gets answers with numbered citations and expandable sources |
| Tests the assistant, edits its tone and notes | Books an appointment through the agent, or through a form when the AI model is unavailable |
| Copies a one-line `<script>` embed | Gets a clear "I couldn't find that" instead of a made-up answer |

## How the agent works (LangGraph)

```mermaid
flowchart LR
  Q[Customer message] --> R{Router}
  R -- question --> W[Rewrite into a<br/>standalone query]
  W --> V[(Qdrant vector search)]
  V --> G{Grade passages}
  G -- none relevant, first try --> W
  G -- none relevant again --> C[Ask to clarify / hand off]
  G -- relevant --> A[Answer with citations]
  A --> S{Self-check:<br/>supported by sources?}
  S -- no --> E[Show cited excerpts]
  S -- yes --> OUT[Reply]
  R -- booking --> B[Tool-calling agent:<br/>check_availability / create_booking]
  R -- chitchat --> H[Short reply]
```

- **Agentic RAG.** A router picks the path. The query is rewritten using the conversation. Retrieved passages are graded, and if none are relevant the agent retries once with a broader query before asking the customer to clarify.
- **Grounding.** Answers may only use numbered passages. A second model call checks the answer against them, and if a claim isn't supported, the customer sees the source text instead.
- **Tools.** The booking agent calls `check_availability` and `create_booking`. A database unique constraint stops double bookings, even when two people race for the same slot.
- **Context engineering.** Recent turns are kept word for word, and older ones are folded into a rolling LLM summary. Passages are numbered and fitted to a character budget, and the owner's business notes are injected into the system prompt.
- **Graceful degradation.** If the model is down, rate-limited or not configured, the assistant still returns cited excerpts and the booking form still works.

## Tech stack

| Layer | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy (SQLite, or Postgres via `DATABASE_URL`), JWT auth with PBKDF2 password hashing |
| AI | LangGraph, LangChain (OpenAI-compatible client, text splitters), any OpenAI-compatible LLM (Groq free tier by default; Gemini and OpenRouter also work), optional vision model for images |
| Retrieval | fastembed `BAAI/bge-small-en-v1.5` (runs locally, free), Qdrant (local file mode, or Qdrant Cloud via `QDRANT_URL`) |
| Frontend | Vanilla JavaScript (ES modules), Sass, Vite, Three.js (3D hero), GSAP ScrollTrigger |
| Embed | A self-contained widget (`widget.js`, about 4 kB gzipped) rendered in a Shadow DOM so the host site's CSS can't interfere |
| Quality | pytest (140 tests, including a scripted fake LLM), Vitest, two retrieval evals, browser end-to-end checks and GitHub Actions CI ([test report](docs/TEST-REPORT.md)) |

## Results

The retrieval eval (`python -m evals.retrieval_eval`) runs 12 golden questions over the demo documents with the real embedding model:

- **hit@1:** 10/12 (83%)
- **hit@3:** 12/12 (100%)

The backend tests cover cited answers, model-outage fallback, unsupported-answer fallback, clarification after a failed retry, the tool-calling booking agent, double-booking prevention, memory summaries, per-workspace data isolation, upload limits, authentication and the read-only demo.

## Run locally

```bash
# backend
cd backend
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
set LLM_API_KEY=your_free_groq_key               # optional; without it you get cited excerpts
uvicorn app.main:app --port 8077

# frontend (dev server proxies /api to :8077)
cd ../frontend && npm install && npm run dev
```

Tests: `cd backend && pytest -q`, `python -m evals.retrieval_eval`, `python -m evals.audit_eval`, and `cd frontend && npm test`. Live checks: `python scripts/smoke_live.py <url>` and `python scripts/audit_live.py <url>`. See [docs/TEST-REPORT.md](docs/TEST-REPORT.md).

### Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `LLM_API_KEY` | *(empty)* | Key for the LLM provider. Without it, the assistant gives excerpts only. |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | Any OpenAI-compatible API |
| `LLM_MODEL` | `llama-3.3-70b-versatile` | The chat model |
| `VISION_MODEL` | *(empty)* | Enables image uploads, for example a Llama 4 Scout model on Groq |
| `QDRANT_URL` / `QDRANT_API_KEY` | local file mode | Use Qdrant Cloud's free tier for persistent vectors |
| `DATABASE_URL` | `sqlite:///./data/askwise.db` | Use a free Postgres database (Neon or Supabase) for persistence |
| `JWT_SECRET` | dev value | **Set a long random value in production** |

## Deploy (free)

The `Dockerfile` builds the frontend and serves everything from one container on port 7860 (or `$PORT`).

- **Live:** https://askwise-ai-knowledge-assistant.onrender.com (Render free tier, so the first request after idle takes about 50 s)
- **Hugging Face Spaces:** create a Docker Space, push this repo, and add `LLM_API_KEY` and `JWT_SECRET` as secrets.
- **Render:** create a new Web Service from this repo and choose the Docker runtime.

Free hosts reset their disk on restart. The demo re-seeds itself, but uploaded files need `QDRANT_URL` and `DATABASE_URL` to persist.

## Limitations and next steps

- Rate limiting is in memory and per instance. Use Redis to scale out.
- Opening hours are fixed (Monday to Saturday, 10:00 to 18:00). Next: per-workspace hours and calendar sync.
- Scanned PDFs need OCR. Image uploads need a vision model.
- Next: streaming responses, owner handoff by email, and analytics on unanswered questions.

---
Built by **Shravani Kadam**: [portfolio](https://shravani187.github.io) · [GitHub](https://github.com/Shravani187) · [Behance](https://www.behance.net/shravanikadam16)
