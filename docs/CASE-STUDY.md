# Case study: Askwise, an agentic RAG assistant for small businesses

**Role:** solo full-stack and AI developer (personal portfolio project, built with AI assistance) · **Timeline:** Dec 2026 · **Stack:** FastAPI, LangGraph, LangChain, Qdrant, fastembed, SQLAlchemy, Vite, Sass, Three.js, GSAP

> Self-initiated project. "Bloom Dental Studio" is fictional and all of its data is sample data. There are no real customers or production metrics. The quality numbers below come from automated tests and a small retrieval eval.

## 1. Problem
Small businesses such as clinics, salons and studios answer the same questions all day: prices, opening hours, insurance, cancellations, "can I book for Tuesday?". Generic chatbots either can't use the business's own documents or confidently make things up. That's a real risk when the answer is a price or a policy.

**Goal:** an assistant that a non-technical owner can set up by uploading files, and that customers can trust. That means:
1. Every fact is traceable to a source.
2. It says "I'm not sure" rather than guessing.
3. It can take a booking without double-booking.
4. It keeps working, in a reduced form, when the AI model is unavailable.

## 2. Users and key flows
- **Owner:** create a workspace, upload PDFs or text, test the assistant, edit its notes and greeting, see bookings, copy the embed snippet.
- **Customer:** ask a question on the business's site, expand the sources, book a slot by chat or by form.

## 3. Architecture
- **API (FastAPI):** auth (JWT with PBKDF2 hashing), workspaces, documents, bookings, a public chat endpoint and a per-IP rate limit.
- **Ingestion:** PDF pages, text and CSV (or images, via a vision model) are split into 800-character passages that keep their source and page number. Passages are embedded locally with fastembed and stored in Qdrant, filtered by workspace so each business only searches its own data.
- **Agent (LangGraph state graph):**
  - A **router** sends each message down one of three paths: question, booking or small talk.
  - **Question path:**
    1. Rewrite the message into a standalone query using the conversation.
    2. Search the vector store.
    3. Have the model grade which passages are actually relevant.
    4. If none are, retry once with a broader rewrite; if that also fails, ask the customer to clarify.
    5. Write an answer that may only use the numbered passages and must cite them.
    6. Self-check the answer against the passages. If a claim isn't supported, show the source text instead.
  - **Booking path:** a tool-calling agent with `check_availability` and `create_booking`.
- **Memory:** the last 6 messages are kept word for word. Older turns are folded into a rolling summary, so long chats stay coherent without the prompt growing.
- **Frontend:** vanilla ES modules and Sass, with three entry points that share one chat component:
  - a landing page with a Three.js "knowledge orb" driven by GSAP ScrollTrigger
  - the owner dashboard
  - a Shadow-DOM widget, built as a separate 4 kB (gzipped) script

## 4. Key decisions
| Decision | Why |
|---|---|
| An agentic graph instead of a single "retrieve then answer" call | Grading and a single retry catch bad retrievals. The self-check catches answers that drift from the sources, which matters when the facts are prices and policies. |
| Local embeddings (fastembed, bge-small) | Free, no API key, fast on CPU, and no customer text leaves the server just to be embedded. |
| Any OpenAI-compatible LLM | Groq's free tier by default, with Gemini or OpenRouter as drop-in alternatives. Switching providers is a configuration change. |
| Degrading gracefully | If the model is missing, down or rate-limited, every model call falls back: keyword routing, top-ranked passages and cited excerpts. Bookings fall back to a form backed by the same validation. |
| A database unique constraint on (workspace, slot) | Prevents double bookings even if two customers submit at the same moment, beyond the application-level check. |
| Escaping all model output before formatting | Model text is untrusted. The renderer escapes HTML first, then adds bold, lists and citations, and a test covers it. |
| A read-only public demo workspace | Visitors share one demo, so uploads and deletes are blocked there and visitors can create their own workspace instead. |

## 5. Testing and evaluation
- **14 backend tests** use a scripted fake LLM, so every branch of the graph is tested without paid API calls. They cover:
  - cited answers
  - model-outage fallback
  - replacing an unsupported answer with sources
  - clarifying after a retry
  - the tool-calling booking agent and double-booking prevention
  - memory summaries
  - data isolation between workspaces
  - upload type and size limits
  - authentication
  - the read-only demo
- **Retrieval eval:** 12 golden questions with the real embedding model gave **hit@1 83%** and **hit@3 100%**.
- **Frontend:** Vitest checks the safe renderer.
- **GitHub Actions** runs everything on every push.

## 6. Results
- A working product: an owner can go from uploading a file to an embeddable assistant in a couple of minutes.
- Answers carry clickable sources. Questions outside the documents get a clear "I couldn't find that" plus a handoff.
- Runs entirely on free tiers: Groq free, local embeddings, and Render or Hugging Face for hosting.

## 7. What I'd do next
- Stream tokens to the chat (server-sent events) and add an evaluation set for answer quality, not just retrieval.
- Per-workspace opening hours, calendar sync, and owner notifications for new bookings and unanswered questions.
- Hybrid (keyword plus vector) search and a re-ranker for larger document sets.

## Screens
| | |
|---|---|
| ![Landing](screens/01-landing.png) | ![Cited answer](screens/03-cited-answer.png) |
| ![Booking form](screens/04-booking.png) | ![Dashboard](screens/05-dashboard.png) |
| ![Embed](screens/06-embed.png) | ![Widget on a client site](screens/07-widget.png) |
