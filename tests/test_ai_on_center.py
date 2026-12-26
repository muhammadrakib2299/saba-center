"""D221: AI on center.sabamobela.com -- the owner's keys sealed, read-only lookups with the asker's
permissions, limits, the brief on a schedule, and nothing of it on a PC.

No call leaves this machine: the providers are stood in for at two depths. The routes and the
assistant meet a stand-in *model* (`FakeModel`), which asks for a lookup the way a real one
does; the adapters (`Claude`, `Gemini`) meet stand-in *SDK clients*, which answer in the SDKs'
own shapes -- a tool call, then text -- so the loops, the budget and the refusals are proven.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.domain.errors import ValidationError
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AiMessage, AiUsage, AuditEvent, SettingRow
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import ai as ai_service
from app.server.services import api_keys, auth, notifications
from app.server.services import center as center_service
from app.server.services.ai import assistant, schedule, store, tools
from app.server.services.ai.providers import (
    NO_MORE_LOOKUPS,
    AiKeyRefused,
    AiProviderBusy,
    Answer,
    Claude,
    Gemini,
    ToolRun,
    ToolSpec,
)
from app.server.services.auth import Principal

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
MEMBER = "member@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "the-member-passw0rd"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"
GOOD_KEY = "sk-ant-api03-a-good-key-for-the-tests-0000-WXYZ"
BAD_KEY = "sk-ant-api03-a-key-the-provider-refuses-0000-NOPE"
#: A good key, at a moment when the provider has no room on the model (its 503).
BUSY_KEY = "sk-ant-api03-a-good-key-while-the-model-is-busy-BUSY"


# ------------------------------------------------------------------ stand-ins


class FakeModel:
    """A model as the assistant meets it: tests a key, lists models, and answers a question by
    asking for one lookup first."""

    made: list[FakeModel] = []

    def __init__(self, name: str, key: str, model: str) -> None:
        self.name, self.key, self.model = name, key, model
        self.offered: list[str] = []
        self.seen: list[tuple[str, bool, str]] = []
        self.history: list[Any] = []
        FakeModel.made.append(self)

    def test(self) -> None:
        if self.key == BAD_KEY:
            raise AiKeyRefused("Claude refused this key. Make a new one at console.anthropic.com.")
        if self.key == BUSY_KEY:
            raise AiProviderBusy("Google's gemini-4-hydrogen is overloaded right now.")

    def models(self) -> list[str]:
        return ["claude-opus-5-5", "claude-sonnet-5-5"]

    def run(self, *, system, history, question, tools, call_tool, max_lookups) -> Answer:
        self.offered = [tool.name for tool in tools]
        self.history = list(history)
        text, ok = call_tool("stock", {})
        self.seen.append(("stock", ok, text))
        return Answer(
            text="You have stock to sell.",
            provider=self.name,
            model=self.model,
            input_tokens=120,
            output_tokens=30,
            tools=[ToolRun("stock", ok, 4)],
        )


@pytest.fixture(autouse=True)
def _a_fresh_process(monkeypatch):
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    FakeModel.made = []
    monkeypatch.setattr(ai_service, "provider", FakeModel)
    monkeypatch.setattr(assistant, "provider", FakeModel)
    schedule._tries.clear()
    yield
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def people(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(MEMBER, THEIRS, display_name="Sam Member")
    return center_gateway


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()
    ensure_schema()


def _signed_in(people, email: str = OWNER, password: str = PASSWORD) -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    client.headers.update(HEADERS)
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": people.code(email)},
    )
    assert answer.status_code == 200, answer.text
    return client


def _with_a_key(owner: TestClient) -> None:
    answer = owner.put("/api/v1/ai/providers/claude", json={"key": GOOD_KEY})
    assert answer.status_code == 200, answer.text


# ------------------------------------------------------------------ the keys


def test_a_key_is_sealed_and_never_comes_back(server, people) -> None:
    owner = _signed_in(people)

    set_answer = owner.put("/api/v1/ai/providers/claude", json={"key": GOOD_KEY})
    settings = owner.get("/api/v1/ai/settings")

    assert set_answer.status_code == 200, set_answer.text
    assert set_answer.json()["provider"]["last4"] == "WXYZ"
    assert settings.json()["providers"][0]["set"] is True
    assert settings.json()["providers"][0]["model"] == "claude-opus-5-5"
    for said in (set_answer.text, settings.text):
        assert GOOD_KEY not in said
    with session_scope() as session:
        row = session.get(SettingRow, "ai.provider.claude")
        assert GOOD_KEY not in json.dumps(row.value)
        assert store.key_of(session, "claude") == (GOOD_KEY, "claude-opus-5-5")
        lines = session.scalars(select(AuditEvent).where(AuditEvent.action.like("ai.%"))).all()
        assert [line.action for line in lines] == ["ai.key_set"]
        assert GOOD_KEY not in json.dumps([line.after for line in lines])


def test_a_key_the_provider_refuses_is_not_kept(server, people) -> None:
    owner = _signed_in(people)

    answer = owner.put("/api/v1/ai/providers/claude", json={"key": BAD_KEY})

    assert answer.status_code == 422
    assert answer.json()["code"] == "ai.key_refused"
    assert owner.get("/api/v1/ai/settings").json()["providers"][0]["set"] is False


def test_a_good_key_is_kept_while_its_model_is_only_busy(server, people) -> None:
    """25 Nov 2026: a good Gemini key could not be saved, because the one small call that
    tested it met a model Google had no room on (503). The key is proven by what it may use;
    a busy model keeps the key and says its test is still owed."""
    owner = _signed_in(people)

    answer = owner.put("/api/v1/ai/providers/gemini", json={"key": BUSY_KEY})

    assert answer.status_code == 200, answer.text
    kept = answer.json()["provider"]
    assert (kept["set"], kept["test_ok"]) == (True, False)
    assert "overloaded" in kept["error"]
    assert BUSY_KEY not in answer.text
    again = owner.post("/api/v1/ai/providers/gemini/test").json()
    assert (again["ok"], "overloaded" in again["error"]) == (False, True)


def test_another_servers_pepper_opens_no_key(server, monkeypatch) -> None:
    sealed = store.seal("claude", GOOD_KEY)
    assert store.unseal("claude", sealed) == GOOD_KEY
    with pytest.raises(store.AiNotHere):
        store.unseal("gemini", sealed)  # sealed for another provider's row
    monkeypatch.setenv("TGSELL_PEPPER", "another-servers-pepper-made-elsewhere-000000000")
    get_settings.cache_clear()
    with pytest.raises(store.AiNotHere):
        store.unseal("claude", sealed)


def test_only_the_owner_manages_keys(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)
    member = _signed_in(people, MEMBER, THEIRS)

    assert member.put("/api/v1/ai/providers/claude", json={"key": GOOD_KEY}).status_code == 403
    assert member.get("/api/v1/ai/settings").status_code == 403
    assert member.delete("/api/v1/ai/providers/claude").status_code == 403


def test_the_model_is_changed_only_once_it_answers(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)

    changed = owner.put("/api/v1/ai/providers/claude", json={"model": "claude-sonnet-5-5"})

    assert changed.status_code == 200, changed.text
    assert changed.json()["provider"]["model"] == "claude-sonnet-5-5"
    assert FakeModel.made[-1].key == GOOD_KEY  # tested with the kept key
    assert owner.get("/api/v1/ai/providers/claude/models").json()["models"][0] == "claude-opus-5-5"


def test_no_key_can_be_minted_for_ai(server) -> None:
    with session_scope() as session, pytest.raises(ValidationError):
        api_keys.mint(session, name="ai via a key", scopes=["ai.use"])


# ------------------------------------------------------------------ asking


def test_a_question_is_answered_with_a_lookup_and_kept_for_the_asker(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)

    answer = owner.post("/api/v1/ai/ask", json={"question": "How much stock do I have?"})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["answer"]["text"] == "You have stock to sell."
    assert body["answer"]["tools"] == [{"name": "stock", "ok": True, "ms": 4}]
    model = FakeModel.made[-1]
    assert model.seen[0][1] is True
    assert "activity_log" in model.offered  # the owner may read the audit trail
    turns = owner.get(f"/api/v1/ai/threads/{body['thread']}").json()["turns"]
    assert [turn["role"] for turn in turns] == ["user", "assistant"]
    with session_scope() as session:
        usage = session.scalars(select(AiUsage).where(AiUsage.feature == "ask")).all()
        assert [(row.input_tokens, row.output_tokens) for row in usage] == [(120, 30)]
        line = session.scalars(select(AuditEvent).where(AuditEvent.action == "ai.asked")).one()
        assert "stock" not in json.dumps(line.after).lower()  # never the question
        assert line.after["provider"] == "claude"

    follow_up = owner.post(
        "/api/v1/ai/ask", json={"question": "And yesterday?", "thread": body["thread"]}
    )
    assert follow_up.status_code == 200
    assert [turn.role for turn in FakeModel.made[-1].history] == ["user", "assistant"]


def test_another_persons_conversation_is_not_theirs_to_read(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)
    thread = owner.post("/api/v1/ai/ask", json={"question": "Hello"}).json()["thread"]

    with session_scope() as session:
        assert session.scalars(select(AiMessage)).all()
    member = _signed_in(people, MEMBER, THEIRS)
    # A member holds no `ai.use` until it is granted.
    assert member.get(f"/api/v1/ai/threads/{thread}").status_code == 403
    assert member.post("/api/v1/ai/ask", json={"question": "Hello"}).status_code == 403


def test_a_day_has_a_limit(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)
    assert owner.put("/api/v1/ai/config", json={"per_day": 1}).status_code == 200

    assert owner.post("/api/v1/ai/ask", json={"question": "One"}).status_code == 200
    refused = owner.post("/api/v1/ai/ask", json={"question": "Two"})

    assert refused.status_code == 429
    assert refused.json()["code"] == "ai.limit_reached"


def test_without_a_key_the_assistant_says_how_to_set_it_up(server, people) -> None:
    owner = _signed_in(people)

    assert owner.get("/api/v1/ai/status").json()["ready"] is False
    answer = owner.post("/api/v1/ai/ask", json={"question": "Hello"})

    assert answer.status_code == 409
    assert "App settings" in answer.json()["detail"]


def test_on_a_pc_there_is_no_ai(center_gateway) -> None:
    center_gateway.member(OWNER, PASSWORD)
    ensure_schema()
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    client.headers.update(HEADERS)
    signed = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
    )
    assert signed.status_code == 200, signed.text

    for answer in (
        client.get("/api/v1/ai/status"),
        client.post("/api/v1/ai/ask", json={"question": "Hello"}),
    ):
        assert answer.status_code == 409
        assert "desktop app" in answer.json()["detail"]
    with pytest.raises(store.AiNotHere):
        store.seal("claude", GOOD_KEY)


# ------------------------------------------------------------------ the lookups


def _principal(*permissions: str) -> Principal:
    return Principal(
        kind="user",
        user_id=1,
        username="pat",
        role="admin",
        permissions=frozenset({"ai.use", *permissions}),
        session_id="s",
        token="t",
    )


def test_what_a_lookup_answers_is_cleaned_before_a_model_reads_it() -> None:
    cleaned = tools.clean(
        {
            "phone": "905376195445",
            "note": "call +8801712345678 or write to pat.owner@example.com",
            "api_hash": "0123456789abcdef",
            "Password": "hunter2",
            "nested": {"login_code": "12345", "kept": "yes"},
            "rows": list(range(100)),
        }
    )
    text = json.dumps(cleaned, ensure_ascii=False)
    assert "905376195445" not in text and "90537…445" in text
    assert "8801712345678" not in text
    assert "pat.owner@" not in text and "p…@example.com" in text
    for secret in ("0123456789abcdef", "hunter2", '12345"'):
        assert secret not in text
    assert cleaned["nested"] == {"kept": "yes"}
    assert len(cleaned["rows"]) == tools.MAX_LIST + 1
    assert len(tools.as_answer({"blob": "x" * 50_000})) <= tools.MAX_ANSWER_CHARS


def test_a_lookup_its_screen_would_refuse_is_not_offered_or_made(server) -> None:
    reader = _principal()
    offered = {tool.spec.name for tool in tools.offered(reader)}
    assert "activity_log" not in offered and "fleet" not in offered
    assert {"overview", "stock", "sales_summary"} <= offered
    with session_scope() as session:
        text, ok = tools.call(session, reader, "activity_log", {})
        assert ok is False and "may not" in text
        text, ok = tools.call(session, reader, "no_such_lookup", {})
        assert ok is False
        text, ok = tools.call(session, reader, "stock", {})
        assert ok is True and json.loads(text)


def test_an_account_is_looked_up_by_its_full_number_only(server) -> None:
    with session_scope() as session:
        text, ok = tools.call(session, _principal(), "account", {"phone": "90537…445"})
    assert ok is False and "full number" in text


# ------------------------------------------------------------------ the brief


def test_the_brief_is_written_once_a_day_after_its_hour(server, people) -> None:
    owner = _signed_in(people)
    _with_a_key(owner)
    assert owner.put("/api/v1/ai/config", json={"brief_at": "06:30"}).status_code == 200

    # Today's own date: the brief is stamped with the day it is really made on, so a date
    # written here passed only on that date (it was 24 Nov 2026, and failed from the 25th).
    today = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    early = schedule.scheduled_brief(today.replace(hour=6))
    made = schedule.scheduled_brief(today.replace(hour=6, minute=40))
    again = schedule.scheduled_brief(today.replace(hour=9))

    assert early == {"made": False, "reason": "not due"}
    assert made["made"] is True
    assert again == {"made": False, "reason": "not due"}
    kept = owner.get("/api/v1/ai/brief").json()["brief"]
    assert kept["text"] == "You have stock to sell." and kept["made_by"] == "schedule"
    with session_scope() as session:
        bell = notifications.news(session)
    assert any(notice.title == "Today's brief is ready" for notice in bell)


def test_no_hour_no_brief_and_no_brief_on_a_pc(server) -> None:
    assert schedule.due(None, None, datetime(2026, 11, 24, 12, 0, tzinfo=UTC)) is False
    assert schedule.due("07:00", "2026-11-24", datetime(2026, 11, 24, 12, 0, tzinfo=UTC)) is False
    assert schedule.due("07:00", "2026-11-23", datetime(2026, 11, 24, 12, 0, tzinfo=UTC)) is True
    assert schedule.scheduled_brief()["reason"] == "no key"


# ------------------------------------------------------------------ the adapters, against the SDKs' shapes

STOCK = ToolSpec("stock", "How much stock.", {"type": "object", "properties": {}, "required": []})


def _claude_turn(stop: str, *blocks: Any) -> Any:
    return SimpleNamespace(
        stop_reason=stop,
        content=list(blocks),
        model="claude-opus-5-5",
        usage=SimpleNamespace(
            input_tokens=10,
            output_tokens=5,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        ),
    )


class FakeAnthropic:
    def __init__(self, *turns: Any) -> None:
        self.turns = list(turns)
        self.sent: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.sent.append(kwargs)
        return self.turns.pop(0)


def test_claude_runs_a_lookup_and_answers_with_fallbacks_on() -> None:
    pytest.importorskip("anthropic")  # the server has it, a PC need not
    use = SimpleNamespace(type="tool_use", id="tu_1", name="stock", input={})
    client = FakeAnthropic(
        _claude_turn("tool_use", SimpleNamespace(type="thinking", thinking=""), use),
        _claude_turn("end_turn", SimpleNamespace(type="text", text="Twelve sellable.")),
    )
    called: list[str] = []

    answer = Claude("k", "claude-opus-5-5", client=client).run(
        system="S",
        history=[],
        question="Q",
        tools=[STOCK],
        call_tool=lambda name, args: (called.append(name) or '{"sellable": 12}', True),
        max_lookups=3,
    )

    assert answer.text == "Twelve sellable." and called == ["stock"]
    assert (answer.input_tokens, answer.output_tokens) == (20, 10)
    first = client.sent[0]
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert first["output_config"] == {"effort": "medium"}
    assert "thinking" not in first and "temperature" not in first
    # The assistant's turn went back as it came, thinking block and all; then the result.
    second = client.sent[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["content"][0].type == "thinking"
    assert second[-1]["content"][0]["tool_use_id"] == "tu_1"


def test_claude_is_told_to_answer_once_its_lookups_are_spent() -> None:
    pytest.importorskip("anthropic")  # the server has it, a PC need not
    use = SimpleNamespace(type="tool_use", id="tu_1", name="stock", input={})
    again = SimpleNamespace(type="tool_use", id="tu_2", name="stock", input={})
    client = FakeAnthropic(
        _claude_turn("tool_use", use),
        _claude_turn("tool_use", again),
        _claude_turn("end_turn", SimpleNamespace(type="text", text="Done.")),
    )

    answer = Claude("k", "m", client=client).run(
        system="S",
        history=[],
        question="Q",
        tools=[STOCK],
        call_tool=lambda name, args: ("{}", True),
        max_lookups=1,
    )

    assert answer.text == "Done." and len(answer.tools) == 1
    refused = client.sent[2]["messages"][-1]["content"][0]
    assert refused["is_error"] is True and refused["content"] == NO_MORE_LOOKUPS


def test_a_claude_refusal_is_said_not_shown_as_an_answer() -> None:
    pytest.importorskip("anthropic")  # the server has it, a PC need not
    client = FakeAnthropic(_claude_turn("refusal"))
    answer = Claude("k", "m", client=client).run(
        system="S",
        history=[],
        question="Q",
        tools=[],
        call_tool=lambda n, a: ("{}", True),
        max_lookups=1,
    )
    assert answer.stopped == "refusal" and "declined" in answer.text


class FakeGenai:
    def __init__(self, *turns: Any) -> None:
        self.turns = list(turns)
        self.sent: list[Any] = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, *, model: str, contents: list[Any], config: Any) -> Any:
        self.sent.append((model, list(contents), config))
        return self.turns.pop(0)


def _gemini_turn(*, calls: list[Any] | None = None, text: str | None = None) -> Any:
    content = SimpleNamespace(role="model", parts=["the model's own parts"])
    return SimpleNamespace(
        function_calls=calls,
        candidates=[SimpleNamespace(content=content, finish_reason=SimpleNamespace(name="STOP"))],
        text=text,
        usage_metadata=SimpleNamespace(
            prompt_token_count=7, candidates_token_count=3, thoughts_token_count=2
        ),
    )


def test_gemini_runs_a_lookup_and_answers() -> None:
    pytest.importorskip("google.genai")
    call = SimpleNamespace(id="fc_1", name="stock", args={})
    client = FakeGenai(_gemini_turn(calls=[call]), _gemini_turn(text="Twelve sellable."))

    answer = Gemini("k", "gemini-4-hydrogen", client=client).run(
        system="S",
        history=[],
        question="Q",
        tools=[STOCK],
        call_tool=lambda name, args: ('{"sellable": 12}', True),
        max_lookups=3,
    )

    assert answer.text == "Twelve sellable."
    assert (answer.input_tokens, answer.output_tokens) == (14, 10)
    _, contents, config = client.sent[1]
    assert config.automatic_function_calling.disable is True
    assert contents[-2].parts == ["the model's own parts"]  # its turn, unchanged
    reply = contents[-1].parts[0].function_response
    assert (reply.id, reply.name, reply.response) == ("fc_1", "stock", {"result": {"sellable": 12}})


def test_claude_fast_mode_caches_tools_and_runs_multiple_lookups_in_parallel() -> None:
    pytest.importorskip("anthropic")  # the server has it, a PC need not
    import threading
    import time

    tu_a = SimpleNamespace(type="tool_use", id="tu_1", name="stock", input={})
    tu_b = SimpleNamespace(type="tool_use", id="tu_2", name="stock", input={})
    client = FakeAnthropic(
        _claude_turn("tool_use", tu_a, tu_b),
        _claude_turn("end_turn", SimpleNamespace(type="text", text="Fast answer.")),
    )
    threads: set[int] = set()
    events: list[dict[str, Any]] = []

    def parallel_tool(name: str, args: dict[str, Any]) -> tuple[str, bool]:
        threads.add(threading.get_ident())
        time.sleep(0.05)
        return '{"ok": 1}', True

    answer = Claude("k", "claude-opus-5-5", client=client).run(
        system="S",
        history=[],
        question="Q",
        tools=[STOCK],
        call_tool=parallel_tool,
        max_lookups=4,
        mode="fast",
        on_event=events.append,
    )

    assert answer.text == "Fast answer."
    assert len(answer.tools) == 2
    assert len(threads) == 2  # executed in parallel threads
    first = client.sent[0]
    assert first["output_config"] == {"effort": "low"}
    assert first["max_tokens"] == 2048
    assert first["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert [ev["type"] for ev in events].count("tool_start") == 2
    assert [ev["type"] for ev in events].count("tool_done") == 2
    assert any(ev["type"] == "delta" and ev["text"] == "Fast answer." for ev in events)


def test_ask_stream_emits_sse_events_and_saves_turn(server, people, monkeypatch) -> None:
    class StreamingFake(FakeModel):
        def run(
            self,
            *,
            system,
            history,
            question,
            tools,
            call_tool,
            max_lookups,
            mode="fast",
            on_event=None,
        ) -> Answer:
            self.offered = [tool.name for tool in tools]
            self.mode = mode
            if on_event is not None:
                on_event({"type": "tool_start", "name": "stock"})
            _text, ok = call_tool("stock", {})
            if on_event is not None:
                on_event({"type": "tool_done", "name": "stock", "ok": ok, "ms": 3})
                on_event({"type": "delta", "text": "Twelve "})
                on_event({"type": "delta", "text": "sellable."})
            return Answer(
                text="Twelve sellable.",
                provider=self.name,
                model=self.model,
                input_tokens=80,
                output_tokens=20,
                tools=[ToolRun("stock", ok, 3)],
            )

    monkeypatch.setattr(assistant, "provider", StreamingFake)
    owner = _signed_in(people)
    _with_a_key(owner)

    resp = owner.post("/api/v1/ai/ask/stream", json={"question": "How is stock?", "mode": "fast"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    raw = resp.text
    assert "event: meta" in raw
    assert "event: tool_start" in raw
    assert "event: tool_done" in raw
    assert "event: delta" in raw
    assert "event: done" in raw
    assert "Twelve sellable." in raw

    # Saved cleanly without leaking [Live snapshot] into the stored user turn.
    threads_list = owner.get("/api/v1/ai/threads").json()["threads"]
    assert len(threads_list) == 1
    turns = owner.get(f"/api/v1/ai/threads/{threads_list[0]['thread']}").json()["turns"]
    assert turns[0]["text"] == "How is stock?"
    assert turns[1]["text"] == "Twelve sellable."
