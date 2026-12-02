r"""Agentic RAG graph (LangGraph).

route -> question: rewrite -> retrieve -> grade --(nothing relevant, 1 retry)--> rewrite (broader)
                                              \-> generate -> self-check --(unsupported)--> excerpts fallback
      -> booking:  tool-calling agent (check_availability / create_booking)
      -> chitchat: short reply
Every LLM step degrades gracefully: if the model is unreachable the customer still gets cited excerpts.
"""
import re
from datetime import date
from typing import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph

from . import llm, vectors
from .booking import make_tools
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


BOOK_WORDS = re.compile(r"\b(book|booking|appointment|schedule|reschedul|slot|available|availability)\b", re.I)
HI_WORDS = re.compile(r"^\s*(hi|hello|hey|thanks|thank you|ok|okay|good (morning|afternoon|evening))\b\W*(\w+\W*){0,3}$", re.I)


def route(s: State) -> State:
    # Skip the model when keywords already make the route obvious (saves a call per greeting/booking message)
    if HI_WORDS.match(s["question"]):
        return {"route": "chitchat", "attempts": 0}
    if BOOK_WORDS.search(s["question"]) and not re.search(r"(price|cost|how much|fee)", s["question"], re.I):
        return {"route": "booking", "attempts": 0}
    try:
        r = llm.ask_json(llm.prompt("route"), f"Conversation:\n{s['memory']}\n\nLatest message: {s['question']}")["route"]
        if r not in ("question", "booking", "chitchat"):
            raise ValueError(r)
    except Exception:  # model down or malformed JSON: keyword fallback
        r = "booking" if BOOK_WORDS.search(s["question"]) else "chitchat" if HI_WORDS.match(s["question"]) else "question"
    return {"route": r, "attempts": 0}


def rewrite(s: State) -> State:
    extra = "Make it broader and use synonyms; the previous query found nothing." if s.get("attempts") else ""
    if not s["memory"] and not s.get("query"):  # first message with no history is already standalone: no rewrite call needed
        return {"query": s["question"], "attempts": 0}
    try:
        q = llm.ask(llm.prompt("rewrite", extra=extra), f"Conversation:\n{s['memory']}\n\nLatest message: {s['question']}")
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
        keep = llm.ask_json(llm.prompt("grade"), f"Question: {s['query']}\n\nPassages:\n{listing}")["relevant"]
        kept = [docs[i - 1] for i in keep if isinstance(i, int) and 0 < i <= len(docs)]
    except Exception:
        kept = docs[:3]  # can't grade: trust the top vector hits
    return {"docs": kept}


def after_grade(s: State) -> str:
    if s["docs"]:
        return "generate"
    return "rewrite" if s.get("attempts", 0) < 1 else "clarify"


def _passages(docs):
    """Context engineering: number passages for citation and keep them within a character budget."""
    out, used = [], 0
    for i, d in enumerate(docs):
        block = f"[{i + 1}] (source: {d['source']}{', page ' + str(d['page']) if d.get('page') else ''})\n{d['text']}"
        if used + len(block) > settings.context_char_budget:
            break
        out.append(block)
        used += len(block)
    return "\n\n".join(out)


def _citations(docs):
    return [{"n": i + 1, "source": d["source"], "page": d.get("page"), "snippet": d["text"][:220]} for i, d in enumerate(docs)]


def _clip(text: str, n: int = 240) -> str:
    flat = " ".join(re.sub(r"^#+\s*|^\s*[-*]\s+", "", line) for line in text.splitlines() if line.strip())
    return flat if len(flat) <= n else flat[:n].rsplit(" ", 1)[0] + "…"


def excerpts(s: State, lead: str | None = None) -> State:
    docs = s["docs"][:3]
    lines = "\n".join(f"- {_clip(d['text'])} [{i + 1}]" for i, d in enumerate(docs))
    lead = lead or ("I couldn't reach the AI model just now, but here's" if llm.configured() else "Here's")
    return {"answer": f"{lead} what our documents say:\n{lines}",
            "citations": _citations(docs), "mode": "excerpts"}


def generate(s: State) -> State:
    ws = s["workspace"]
    sys = llm.prompt("answer", business=ws.name, profile=ws.profile or "-", memory=s["memory"] or "-", passages=_passages(s["docs"]))
    try:
        answer = llm.ask(sys, s["question"], 0.2, tier="heavy")
    except Exception:
        return excerpts(s)
    return {"answer": answer, "citations": _citations(s["docs"]), "mode": "answer"}


def check(s: State) -> State:
    if s.get("mode") != "answer":
        return {}
    try:
        ok = llm.ask_json(llm.prompt("check"), f"PASSAGES:\n{_passages(s['docs'])}\n\nANSWER:\n{s['answer']}")["supported"]
    except Exception:
        ok = True  # checker unavailable: keep the cited answer
    if ok:
        return {}
    return excerpts(s, lead="To be precise, here's")  # answer drifted from the sources: show the sources themselves


def clarify(s: State) -> State:
    return {"answer": "I couldn't find that in our information. Could you rephrase, or would you like me to pass your question to the team? I can also book an appointment for you.",
            "citations": [], "mode": "clarify"}


def chitchat(s: State) -> State:
    try:
        a = llm.ask(llm.prompt("chitchat", business=s["workspace"].name), s["question"], 0.5)
    except Exception:
        a = s["workspace"].greeting
    return {"answer": a, "citations": [], "mode": "chitchat"}


def booking_agent(s: State) -> State:
    ws, created = s["workspace"], []
    tools = {t.name: t for t in make_tools(s["db"], ws.id, created)}
    msgs = [SystemMessage(llm.prompt("booking", business=ws.name, today=f"{date.today():%A %Y-%m-%d}", profile=ws.profile or "-", memory=s["memory"] or "-")),
            HumanMessage(s["question"])]
    try:
        for _ in range(5):
            reply: AIMessage = llm.invoke_tools(msgs, list(tools.values()))  # routed to a model verified for tool calls
            msgs.append(reply)
            if not reply.tool_calls:
                break
            for call in reply.tool_calls:
                result = tools[call["name"]].invoke(call["args"]) if call["name"] in tools else "unknown tool"
                msgs.append(ToolMessage(result, tool_call_id=call["id"]))
        answer = reply.content or "Done."
    except Exception:
        answer = "I can book that for you. Pick a time in the booking form below."
    b = created[-1] if created else None
    return {"answer": answer, "citations": [], "mode": "booking",
            "booking": {"id": b.id, "service": b.service, "start": b.start.isoformat(), "name": b.name} if b else None}


def build():
    g = StateGraph(State)
    for name, fn in [("router", route), ("rewrite", rewrite), ("retrieve", retrieve), ("grade", grade), ("generate", generate),
                     ("check", check), ("clarify", clarify), ("chitchat", chitchat), ("book", booking_agent)]:
        g.add_node(name, fn)
    g.set_entry_point("router")
    g.add_conditional_edges("router", lambda s: {"question": "rewrite", "booking": "book"}.get(s["route"], s["route"]))
    g.add_edge("rewrite", "retrieve")
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", after_grade)
    g.add_edge("generate", "check")
    for end in ("check", "clarify", "chitchat", "book"):
        g.add_edge(end, END)
    return g.compile()


graph = build()


def run(db, workspace, question: str, memory: str) -> dict:
    out = graph.invoke({"db": db, "workspace": workspace, "question": question, "memory": memory, "booking": None})
    return {k: out.get(k) for k in ("answer", "citations", "route", "mode", "booking", "query")}
