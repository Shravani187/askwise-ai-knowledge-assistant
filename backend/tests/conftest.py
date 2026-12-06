import json
import os
import re
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.update(EMBED_BACKEND="hash", QDRANT_PATH=":memory:", DATABASE_URL=f"sqlite:///{_tmp}/test.db",
                  SEED_DEMO="true", JWT_SECRET="test", CHAT_RATE_PER_MIN="1000", AUTH_RATE_PER_MIN="1000")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.language_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402

from app import llm  # noqa: E402
from app.main import app  # noqa: E402


class FakeChat(BaseChatModel):
    """Scripted chat model: `rules(system_text, user_text, messages) -> AIMessage | str`."""
    rules: object

    @property
    def _llm_type(self):
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        sys = messages[0].content if messages else ""
        out = self.rules(sys, messages[-1].content if messages else "", messages)
        msg = out if isinstance(out, AIMessage) else AIMessage(out)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kw):
        return self


def default_rules(sys, user, messages):
    if sys.startswith("Classify"):
        return json.dumps({"route": "booking" if "book" in user.lower() else "question"})
    if sys.startswith("Rewrite"):
        return re.split(r"Latest message:\s*", user)[-1]
    if "which passages help" in sys:
        return '{"relevant": [1, 2]}'
    if sys.startswith("You are the assistant for"):
        return "In-clinic whitening costs ₹14,000 per session [1]."
    if sys.startswith("Does every factual claim"):
        return '{"supported": true}'
    if sys.startswith("Update the running summary"):
        return "Customer asked about whitening."
    return "Hello!"


@pytest.fixture(autouse=True)
def fresh_router(monkeypatch):
    """Each test starts with an empty response cache and router state; capability probes are stubbed."""
    llm.cache.data.clear()
    llm.cache.hits = llm.cache.misses = 0
    llm.router.state.clear()
    monkeypatch.setattr(llm.router, "probe", lambda m, need: True)


@pytest.fixture
def fake_llm(monkeypatch):
    def use(rules=default_rules):
        monkeypatch.setattr(llm, "get_chat", lambda *a, **k: FakeChat(rules=rules))
    use()
    return use


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner(client):
    import uuid
    r = client.post("/api/auth/register", json={"name": "Test Salon", "email": f"{uuid.uuid4().hex[:8]}@example.com", "password": "password123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["workspace"]
