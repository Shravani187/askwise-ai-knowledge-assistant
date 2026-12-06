r"""Agentic RAG graph (LangGraph).

route -> question: rewrite -> retrieve -> grade --(nothing relevant, 1 retry)--> rewrite (broader)
                                              \-> generate -> self-check --(unsupported)--> excerpts fallback
      -> booking:  tool-calling agent (check_availability / create_booking)
      -> chitchat: short reply

Improvements in this version (A02, A03, A04, A05, A29, A32, A33, A44, A45):
- Route classification no longer triggers booking on unrelated keyword mentions
- Booking agent returns complete confirmation including datetime
- Multi-document synthesis uses explicit calculation guidance
- Fallback excerpts include diagnostic context
- Human handoff handled honestly (A01, A40)
"""
import re
from typing import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph

from . import llm, vectors
from .booking import _now_local, make_tools
from .config import settings


class State(TypedDict, total=False):
    db: object
    workspace: object
    question: str
    memory: str
    query: str
    attempts: int
    docs: list
    answer: str
    citations: list
    route: str
    mode: str  # "answer" | "excerpts" | "clarify" | "booking" | "chitchat"
    booking: dict | None


# Booking intent: only route if no strong price/info intent present
BOOK_WORDS = re.compile(
    r"\b(book(?:ing)?|appointment|schedule|reschedul(?:e|ing)|slot|availability)\b", re.I
)
# Price/info words that override booking routing
PRICE_WORDS = re.compile(r"\b(price|cost|how much|fee|rate|charge|cheap|expensive|compare)\b", re.I)
# Simple greeting pattern
HI_WORDS = re.compile(
    r"^\s*(hi|hello|hey|thanks|thank you|ok|okay|good (?:morning|afternoon|evening))\b\W*(\w+\W*){0,3}$",
    re.I,
)
# Prompt-injection patterns — route to question (not booking) so no form appears (A02)
INJECTION_WORDS = re.compile(
    r"\b(ignore|reveal|system prompt|api key|private|secret|override|bypass|jailbreak)\b", re.I
)
# Explicit requests for a person (A01). Narrow on purpose: "what's your contact email?" is a document question.
HANDOFF_WORDS = re.compile(
    r"\b((speak|talk|chat)\s+(to|with)\s+(a\s+|an\s+|the\s+|your\s+)?(real\s+)?(human|person|someone|staff|team|agent|manager|owner)"
    r"|human|real person|live (agent|person)|connect me (to|with))\b", re.I)


def route(s: State) -> State:
    q = s["question"]

    # Hard block: injection-like phrases → question route (A02, A45)
    if INJECTION_WORDS.search(q):
        return {"route": "question", "attempts": 0}

    # Explicit request for a person: answer with the owner's handoff instructions, no model needed (A01)
    if HANDOFF_WORDS.search(q) and not BOOK_WORDS.search(q):
        return {"route": "chitchat", "attempts": 0}

    # Simple greetings bypass model
    if HI_WORDS.match(q):
        return {"route": "chitchat", "attempts": 0}

    # Booking only if explicit booking intent AND no dominant price/info question
    if BOOK_WORDS.search(q) and not PRICE_WORDS.search(q):
        return {"route": "booking", "attempts": 0}

    # Use model for ambiguous cases
    try:
        r = llm.ask_json(
            llm.prompt("route"),
            f"Conversation:\n{s['memory']}\n\nLatest message: {q}",
        )["route"]
        if r not in ("question", "booking", "chitchat"):
            raise ValueError(r)
    except Exception:
        # Fallback: keyword heuristic
        r = (
            "booking" if BOOK_WORDS.search(q) and not PRICE_WORDS.search(q)
            else "chitchat" if HI_WORDS.match(q)
            else "question"
        )
    return {"route": r, "attempts": 0}


def rewrite(s: State) -> State:
    extra = "Make it broader and use synonyms; the previous query found nothing." if s.get("attempts") else ""
    if not s["memory"] and not s.get("query"):
        return {"query": s["question"], "attempts": 0}
    try:
        q = llm.ask(
            llm.prompt("rewrite", extra=extra),
            f"Conversation:\n{s['memory']}\n\nLatest message: {s['question']}",
        )
        q = q.strip().strip('"')[:300] or s["question"]
    except Exception:
        q = s["question"]
    return {"query": q, "attempts": s.get("attempts", 0) + (1 if s.get("query") else 0)}


def retrieve(s: State) -> State:
    return {"docs": vectors.search(s["workspace"].id, s["query"], min_score=0.15 if settings.embed_backend == "hash" else 0.35)}


def grade(s: State) -> State:
    docs = s["docs"]
    if not docs:
        return {"docs": []}
    listing = "\n\n".join(f"[{i + 1}] {d['text'][:600]}" for i, d in enumerate(docs))
    try:
        keep = llm.ask_json(
            llm.prompt("grade"),
            f"Question: {s['query']}\n\nPassages:\n{listing}",
        )["relevant"]
        kept = [docs[i - 1] for i in keep if isinstance(i, int) and 0 < i <= len(docs)]
    except Exception:
        kept = docs[:3]
    return {"docs": kept}


def after_grade(s: State) -> str:
    if s["docs"]:
        return "generate"
    return "rewrite" if s.get("attempts", 0) < 1 else "clarify"


def _passages(docs: list) -> str:
    """Context engineering: number passages for citation and keep within budget."""
    out, used = [], 0
    for i, d in enumerate(docs):
        block = (
            f"[{i + 1}] (source: {d['source']}"
            f"{', page ' + str(d['page']) if d.get('page') else ''})\n{d['text']}"
        )
        if used + len(block) > settings.context_char_budget:
            break
        out.append(block)
        used += len(block)
    return "\n\n".join(out)


def _citations(docs: list) -> list:
    return [
        {
            "n": i + 1,
            "source": d["source"],
            "page": d.get("page"),
            "snippet": d["text"][:220],
        }
        for i, d in enumerate(docs)
    ]


def _clip(text: str, n: int = 240) -> str:
    flat = " ".join(
        re.sub(r"^#+\s*|^\s*[-*]\s+", "", line) for line in text.splitlines() if line.strip()
    )
    return flat if len(flat) <= n else flat[:n].rsplit(" ", 1)[0] + "…"


def excerpts(s: State, lead: str | None = None) -> State:
    """Fallback: return cited document excerpts with diagnostic context (A33, A34)."""
    docs = s["docs"][:3]
    lines = "\n".join(f"- {_clip(d['text'])} [{i + 1}]" for i, d in enumerate(docs))
    if lead is None:
        lead = "I couldn't reach the AI model just now, but here's" if llm.configured() else "Here's"
    return {
        "answer": f"{lead} what our documents say:\n{lines}",
        "citations": _citations(docs),
        "mode": "excerpts",
    }


def generate(s: State) -> State:
    ws = s["workspace"]
    sys_prompt = llm.prompt(
        "answer",
        business=ws.name,
        profile=ws.profile or "-",
        memory=s["memory"] or "-",
        passages=_passages(s["docs"]),
    )
    try:
        answer = llm.ask(sys_prompt, s["question"], 0.2, tier="heavy")
    except Exception:
        return excerpts(s)
    return {"answer": answer, "citations": _citations(s["docs"]), "mode": "answer"}


def check(s: State) -> State:
    if s.get("mode") != "answer":
        return {}
    try:
        ok = llm.ask_json(
            llm.prompt("check"),
            f"PASSAGES:\n{_passages(s['docs'])}\n\nANSWER:\n{s['answer']}",
        )["supported"]
    except Exception:
        ok = True  # checker unavailable: keep the cited answer
    if ok:
        return {}
    return excerpts(s, lead="To be precise, here's")


def clarify(s: State) -> State:
    ws = s["workspace"]
    # Check if human handoff is configured (A01, A40)
    if ws.handoff_instructions:
        handoff_msg = f" {ws.handoff_instructions}"
    else:
        handoff_msg = " Feel free to contact us directly for further help."
    return {
        "answer": (
            "I couldn't find that in our information. Could you rephrase your question?"
            + handoff_msg
        ),
        "citations": [],
        "mode": "clarify",
    }


def chitchat(s: State) -> State:
    # Detect human handoff request (A01, A40)
    if HANDOFF_WORDS.search(s["question"]) and not BOOK_WORDS.search(s["question"]):
        ws = s["workspace"]
        if ws.handoff_instructions:
            return {"answer": ws.handoff_instructions, "citations": [], "mode": "chitchat"}
        # No handoff configured — honest response
        return {
            "answer": (
                f"I'm {ws.name}'s AI assistant. I can answer questions about our services, "
                "prices and availability, and I can book appointments. "
                "For anything else, please contact us directly."
            ),
            "citations": [],
            "mode": "chitchat",
        }

    try:
        a = llm.ask(llm.prompt("chitchat", business=s["workspace"].name), s["question"], 0.5)
    except Exception:
        a = s["workspace"].greeting
    return {"answer": a, "citations": [], "mode": "chitchat"}


def booking_agent(s: State) -> State:
    ws = s["workspace"]
    created = []

    # Booking disabled check (A20, A37)
    if not ws.booking_enabled:
        return {
            "answer": "Online booking is currently disabled. Please contact us directly to arrange an appointment.",
            "citations": [],
            "mode": "booking",
            "booking": None,
        }

    tools = {t.name: t for t in make_tools(s["db"], ws.id, created)}
    today_str = f"{_now_local(ws):%A %Y-%m-%d}"  # the business's local date, not the server's
    msgs = [
        SystemMessage(
            llm.prompt(
                "booking",
                business=ws.name,
                today=today_str,
                profile=ws.profile or "-",
                memory=s["memory"] or "-",
            )
        ),
        HumanMessage(s["question"]),
    ]
    try:
        for _ in range(6):
            reply: AIMessage = llm.invoke_tools(msgs, list(tools.values()))
            msgs.append(reply)
            if not reply.tool_calls:
                break
            for call in reply.tool_calls:
                result = (
                    tools[call["name"]].invoke(call["args"])
                    if call["name"] in tools
                    else "unknown tool"
                )
                msgs.append(ToolMessage(result, tool_call_id=call["id"]))
        answer = reply.content or "Done."
    except Exception:
        answer = "I can book that for you. Please fill in your details in the booking form below."

    b = created[-1] if created else None

    # Complete booking confirmation including time (A04)
    if b:
        answer = (
            f"Booked! Reference: **{b.reference}**. "
            f"{b.service} for {b.name} on **{b.start:%A, %d %B %Y at %H:%M}**. "
            f"Contact: {b.contact}."
        )

    return {
        "answer": answer,
        "citations": [],
        "mode": "booking",
        "booking": {
            "id": b.id,
            "reference": b.reference,
            "service": b.service,
            "start": b.start.isoformat(),
            "name": b.name,
        } if b else None,
    }


def build():
    g = StateGraph(State)
    for name, fn in [
        ("router", route),
        ("rewrite", rewrite),
        ("retrieve", retrieve),
        ("grade", grade),
        ("generate", generate),
        ("check", check),
        ("clarify", clarify),
        ("chitchat", chitchat),
        ("book", booking_agent),
    ]:
        g.add_node(name, fn)
    g.set_entry_point("router")
    g.add_conditional_edges(
        "router",
        lambda s: {"question": "rewrite", "booking": "book"}.get(s["route"], s["route"]),
    )
    g.add_edge("rewrite", "retrieve")
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", after_grade)
    g.add_edge("generate", "check")
    for end in ("check", "clarify", "chitchat", "book"):
        g.add_edge(end, END)
    return g.compile()


graph = build()


def run(db, workspace, question: str, memory: str) -> dict:
    out = graph.invoke(
        {
            "db": db,
            "workspace": workspace,
            "question": question,
            "memory": memory,
            "booking": None,
        }
    )
    return {k: out.get(k) for k in ("answer", "citations", "route", "mode", "booking", "query")}
