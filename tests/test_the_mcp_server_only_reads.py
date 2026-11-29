"""The MCP server gives an agent this app to read — and nothing to change it with.

Review §7, item 5 (`docs/REVIEW-2026-11-11.md`), the last piece of *the base for programs*:
*a local MCP server that calls `127.0.0.1` with an API key, so the loopback guard, the
permissions and the `key:<name>` audit all apply. Read tools first.*

It is a client of the app's own HTTP API and nothing more: it holds a key, it asks the same
doors every other program asks, and what it may do is what that key may do. So everything
this file holds it to is something an agent — or whoever configures one — would otherwise
have to take on trust:

* it talks to **this machine** and refuses to be pointed anywhere else;
* its tools are **reads**: every one is an operation the API document says changes nothing,
  that a key is allowed to call, and that answers something with a shape;
* the one exception is asked for by name — *ask a person for a live run* — and it starts
  nothing (**D109**);
* the key it carries is in no answer it gives, and goes to nothing but the door it was
  pointed at — not through a proxy, not after a redirect;
* one request it cannot answer is one error, never the end of the session.
"""

from __future__ import annotations

import contextlib
import http.server
import io
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import threading
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app.mcp import server as mcp
from app.server.infra.db import session_scope
from app.server.infra.models import Approval, Task
from app.server.main import create_app
from app.server.schema import ensure_schema

LOCAL = {"x-requested-with": "tg-sell"}


@pytest.fixture
def app():
    ensure_schema()
    return create_app()


@pytest.fixture
def token() -> str:
    from app.server.services import api_keys

    ensure_schema()
    with session_scope() as session:
        return api_keys.mint(session, name="an agent", scopes=[]).token


def _through(app, token: str):
    """An `Api` that asks the app in this process, as the real one asks it over HTTP."""
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    def ask(method: str, path: str, query: dict | None = None, body=None):
        answer = client.request(
            method,
            path,
            params=query or None,
            json=body,
            headers={**LOCAL, "x-api-key": token},
        )
        kind = answer.headers.get("content-type", "")
        return answer.status_code, kind, answer.content

    return ask


def _server(app, token: str, **options) -> mcp.Server:
    config = mcp.Config(url="http://127.0.0.1:8765", key=token, **options)
    return mcp.Server(config, ask=_through(app, token))


def _call(server: mcp.Server, name: str, **arguments) -> dict:
    answer = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    return answer["result"]


def _tools(server: mcp.Server) -> dict[str, dict]:
    listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return {tool["name"]: tool for tool in listed["result"]["tools"]}


def _operations(app) -> dict[str, tuple[str, str, dict]]:
    return {
        operation["operationId"]: (method, path, operation)
        for path, item in app.openapi()["paths"].items()
        for method, operation in item.items()
    }


# ------------------------------------------------------------------ where it will talk to


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://tgsell.example.com:8765",
        "http://192.168.1.20:8765",
        "",
        # Two ways of writing one address so that it reads as another.
        "http://127.0.0.1:8765@example.com",
        "http://example.com@127.0.0.1:8765",
    ],
)
def test_it_refuses_to_be_pointed_away_from_this_machine(url) -> None:
    """Its key is every read this app has. It is sent to this machine and nowhere else."""
    with pytest.raises(mcp.Refused):
        mcp.Config(url=url, key="tgs_abc_def")


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8765", "http://localhost:8765/", "http://[::1]:8765"]
)
def test_this_machine_is_this_machine_however_it_is_written(url) -> None:
    assert mcp.Config(url=url, key="tgs_abc_def").url.startswith("http://")


def test_it_does_not_start_without_a_key() -> None:
    with pytest.raises(mcp.Refused):
        mcp.Config(url="http://127.0.0.1:8765", key="")


# ------------------------------------------------------------------ what it offers


def test_the_first_tools_are_the_ones_worth_asking_first(app, token) -> None:
    tools = _tools(_server(app, token))

    assert {
        "system_state",
        "list_notifications",
        "list_accounts",
        "list_prices",
        "list_sales",
    } <= set(tools)
    assert len(tools) <= 40, "a tool list an agent has to read before it can do anything"
    for tool in tools.values():
        assert tool["description"] and tool["inputSchema"]["type"] == "object"


def test_every_tool_is_an_operation_the_api_document_names(app, token) -> None:
    operations = _operations(app)

    for name in _tools(_server(app, token, tools="all")):
        assert name in operations, f"{name} is not an operation of this API"


def test_no_tool_changes_anything(app, token) -> None:
    """Held to the document, for every read there is: a `GET`, or a `POST` that only asks."""
    operations = _operations(app)
    tools = _tools(_server(app, token, tools="all"))
    assert len(tools) > 60, "almost nothing is offered; the rule is not being tested"

    for name in tools:
        method, path, operation = operations[name]
        assert method == "get" or operation["x-asks-only"], f"{name}: {method.upper()} {path}"
        assert not operation["x-person-only"], f"{name} answers a person only"
        assert not operation["x-local-only"], f"{name} is the launcher's"


def test_a_tool_that_answers_a_file_is_not_offered(app, token) -> None:
    """An export, a picture, the live stream: nothing an agent can be handed as an answer."""
    tools = _tools(_server(app, token, tools="all"))

    for name in ("export_accounts_csv", "export_sales_csv", "events"):
        assert name not in tools


def test_asking_a_person_is_offered_only_when_it_is_asked_for(app, token) -> None:
    assert "ask_for_live_run" not in _tools(_server(app, token))
    assert "ask_for_live_run" not in _tools(_server(app, token, tools="all"))

    with_the_ask = _tools(_server(app, token, allow_ask=True))

    assert "ask_for_live_run" in with_the_ask
    assert "person" in with_the_ask["ask_for_live_run"]["description"].lower()


def test_a_tool_says_what_it_needs_to_be_given(app, token) -> None:
    tools = _tools(_server(app, token))

    account = tools["get_account"]["inputSchema"]
    assert account["required"] == ["phone"]
    assert "limit" in tools["list_requests"]["inputSchema"]["properties"]
    # A question asked with a body: the body is the argument.
    assert "body" in tools["overview"]["inputSchema"]["properties"]


def test_every_tool_has_a_name_a_client_will_take(app, token) -> None:
    """Letters, digits, `_` and `-`, sixty-four at most: what the applications that hold
    these tools accept. One name outside it and a client turns the whole list away."""
    for name in _tools(_server(app, token, tools="all", allow_ask=True)):
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name), name


# ------------------------------------------------------------------ what it answers


def test_a_read_comes_back_as_the_apps_own_answer(app, token) -> None:
    result = _call(_server(app, token), "system_state")

    assert result["isError"] is False
    state = json.loads(result["content"][0]["text"])
    assert state["schema_version"] == 1 and "stock" in state


def test_an_argument_goes_where_the_route_expects_it(app, token) -> None:
    with session_scope() as session:
        task = Task(kind="verify_account", payload={"phone": "1"})
        session.add(task)
        session.flush()
        task_id = task.id

    result = _call(_server(app, token), "get_task", task_id=task_id)

    assert result["isError"] is False
    assert json.loads(result["content"][0]["text"])["kind"] == "verify_account"


def test_a_refusal_is_an_error_with_the_apps_own_words(app, token) -> None:
    result = _call(_server(app, token), "get_task", task_id=987654321)

    assert result["isError"] is True
    said = result["content"][0]["text"]
    assert "resource.not_found" in said and "987654321" in said


def test_a_missing_argument_is_said_before_anything_is_asked(app, token) -> None:
    result = _call(_server(app, token), "get_account")

    assert result["isError"] is True
    assert "phone" in result["content"][0]["text"]


def test_an_answer_too_long_to_hand_over_is_cut_and_says_so(app, token) -> None:
    server = _server(app, token)
    server.most_text = 200

    result = _call(server, "system_state")

    text = result["content"][0]["text"]
    assert len(text) < 600 and "cut" in text.lower()


def test_a_tool_that_is_not_one_is_an_error_not_a_crash(app, token) -> None:
    answer = _server(app, token).handle(
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "start_run"}}
    )

    assert answer["id"] == 7
    assert "error" in answer or answer["result"]["isError"] is True


def test_the_ask_starts_nothing(app, token) -> None:
    """With the flag on and a key that may sell: a request is written down, and that is all."""
    from app.server.services import api_keys

    with session_scope() as session:
        seller = api_keys.mint(session, name="a selling agent", scopes=["sell.run"]).token
    server = _server(app, seller, allow_ask=True)

    result = _call(server, "ask_for_live_run", body={"buyer": "nobody", "phones": ["1"]})

    # No such buyer here: the door answered, as the app, and nothing was queued.
    assert result["isError"] is True
    with session_scope() as session:
        assert session.query(Approval).count() == 0
        assert session.query(Task).filter(Task.kind == "sell_run").count() == 0


# ------------------------------------------------------------------ the key stays where it is


def test_the_key_is_in_nothing_it_says(app, token) -> None:
    server = _server(app, token)
    said = [
        server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        ),
        server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        server.handle(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "system_state"}}
        ),
        server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_task", "arguments": {"task_id": 1}},
            }
        ),
    ]

    assert token not in json.dumps(said)
    # `tgs_<prefix>_<secret>`. The secret may have a `_` of its own, so it is what follows
    # the second one — not the last piece, which can be one character long.
    secret = token.split("_", 2)[2]
    assert len(secret) >= 40 and secret not in json.dumps(said)


@contextlib.contextmanager
def _listening(status: int = 200, headers: dict | None = None, body: bytes = b"{}"):
    """Something answering on this machine. It writes down who asked, and answers as told."""
    asked: list[dict] = []

    class Door(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append({"path": self.path, "key": self.headers.get("X-API-Key")})
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:  # not the test run's to print
            pass

    door = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Door)
    thread = threading.Thread(target=door.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{door.server_address[1]}", asked
    finally:
        door.shutdown()
        door.server_close()
        thread.join(timeout=5)


def test_it_asks_this_machine_itself_whatever_proxy_is_set(monkeypatch) -> None:
    """A machine with a proxy set — in the environment, or in Windows' own settings — sends
    an ordinary request through it. This one carries a key, and it is for this machine:
    through a proxy the key would be handed over and the app never reached."""
    with (
        _listening() as (proxy, through_the_proxy),
        _listening(body=b'{"ok": true}') as (here, asked_here),
    ):
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy)
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        # urllib keeps the first opener it builds. This must not be answered by one built
        # before the proxy was set.
        monkeypatch.setattr(urllib.request, "_opener", None)

        ask = mcp.over_http(mcp.Config(url=here, key="tgs_abc_def"))
        status, _kind, raw = ask("GET", "/api/v1/state")

    assert through_the_proxy == [], "the key was handed to the proxy"
    assert (status, json.loads(raw)) == (200, {"ok": True})
    assert [asking["key"] for asking in asked_here] == ["tgs_abc_def"]


def test_a_redirect_is_not_followed() -> None:
    """A redirect is how a request ends up somewhere it was not sent, and the key rides
    along. It was given for one door."""
    with (
        _listening() as (elsewhere, asked_elsewhere),
        _listening(status=307, headers={"Location": elsewhere + "/caught"}) as (here, asked_here),
    ):
        ask = mcp.over_http(mcp.Config(url=here, key="tgs_abc_def"))
        status, _kind, _raw = ask("GET", "/api/v1/state")

    assert [asking["key"] for asking in asked_here] == ["tgs_abc_def"]
    assert asked_elsewhere == [], "the key followed a redirect"
    assert status == 307


def test_a_redirect_is_an_error_not_an_answer(app, token) -> None:
    real = _through(app, token)

    def ask(method: str, path: str, query: dict | None = None, body=None):
        if path.endswith("/state"):
            return 307, "", b""
        return real(method, path, query, body)

    server = mcp.Server(mcp.Config(url="http://127.0.0.1:8765", key=token), ask=ask)

    result = _call(server, "system_state")

    assert result["isError"] is True
    assert "307" in result["content"][0]["text"]


# ------------------------------------------------------------------ when the app is not there


def _nobody_home(*_args, **_kwargs):
    raise mcp.Refused(
        "The app is not answering at http://127.0.0.1:8765. Start it, then try again."
    )


def test_while_the_app_is_down_each_question_gets_the_answer_its_asker_can_read() -> None:
    """A client checks what `tools/list` answers against the protocol: a list this server
    cannot have is the protocol's own error, with the sentence in it — not something
    shaped like a tool's answer. A tool that was called does answer as a tool: failed."""
    server = mcp.Server(
        mcp.Config(url="http://127.0.0.1:8765", key="tgs_abc_def"), ask=_nobody_home
    )

    started = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    called = server.handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "system_state"}}
    )

    assert "result" in started, "it starts; it says the app is down when it is asked something"
    assert "result" not in listed
    assert "Start it" in listed["error"]["message"]
    assert called["result"]["isError"] is True
    assert "Start it" in called["result"]["content"][0]["text"]


def test_it_asks_again_once_the_app_is_there(app, token) -> None:
    """Started before the app: it does not remember that nobody was home."""
    real = _through(app, token)
    home = {"up": False}

    def ask(*args, **kwargs):
        if not home["up"]:
            _nobody_home()
        return real(*args, **kwargs)

    server = mcp.Server(mcp.Config(url="http://127.0.0.1:8765", key=token), ask=ask)
    assert "error" in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})

    home["up"] = True

    assert "system_state" in _tools(server)


@pytest.mark.parametrize("answer", [b"<html>It works!</html>", b"[]", b'{"hello": "there"}'])
def test_what_answers_has_to_be_this_app(answer) -> None:
    """Another program on that port answers 200 to anything. It is not this app, and that is
    said — rather than a list of no tools, or a server that has stopped."""

    def ask(method: str, path: str, query: dict | None = None, body=None):
        return 200, "text/html", answer

    server = mcp.Server(mcp.Config(url="http://127.0.0.1:8765", key="tgs_abc_def"), ask=ask)

    listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})

    assert "not this app" in listed["error"]["message"]


# ------------------------------------------------------------------ the protocol


def test_it_speaks_the_version_it_is_asked_for_when_it_can(app, token) -> None:
    server = _server(app, token)

    known = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        }
    )
    unknown = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        }
    )

    assert known["result"]["protocolVersion"] == "2024-11-05"
    assert unknown["result"]["protocolVersion"] == mcp.PROTOCOL_VERSIONS[0]
    assert known["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert known["result"]["serverInfo"]["name"] == "tg-sell"


def test_a_notification_gets_no_answer_and_a_ping_gets_an_empty_one(app, token) -> None:
    server = _server(app, token)

    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 5, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 5,
        "result": {},
    }


@pytest.mark.parametrize("method", ["resources/list", "server/discover"])
def test_a_method_it_does_not_have_is_said_in_the_protocols_own_way(app, token, method) -> None:
    """`server/discover` is how a client of the newest revision looks for a server of its
    own kind. *No such method* is what sends it back to the handshake this one speaks —
    any other answer and it does not connect at all."""
    answer = _server(app, token).handle({"jsonrpc": "2.0", "id": 9, "method": method})

    assert answer["error"]["code"] == -32601


def test_over_the_wire_it_is_one_line_in_and_one_line_out(app, token) -> None:
    server = _server(app, token)
    sent = io.StringIO(
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                "this is not json",
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "system_state"},
                    }
                ),
            ]
        )
        + "\n"
    )
    received = io.StringIO()

    server.serve(sent, received)

    lines = received.getvalue().splitlines()
    assert len(lines) == 3, "one answer per request; none for the notification"
    answers = [json.loads(line) for line in lines]
    assert [answer.get("id") for answer in answers] == [1, None, 2]
    assert answers[1]["error"]["code"] == -32700


def _lines(*messages) -> io.StringIO:
    return io.StringIO("".join(json.dumps(message) + "\n" for message in messages))


def test_one_bad_message_does_not_end_the_session(app, token) -> None:
    """A session is long and a client is a program: arguments by position, a word where
    they go. Each gets the protocol's error, and the next line is still answered."""
    server = _server(app, token)
    received = io.StringIO()

    server.serve(
        _lines(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["system_state"]},
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": "2025-06-18"},
            [1, 2, 3],
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        ),
        received,
    )

    answers = [json.loads(line) for line in received.getvalue().splitlines()]
    assert [answer.get("id") for answer in answers] == [1, 2, None, 3]
    assert [answer.get("error", {}).get("code") for answer in answers] == [
        -32602,
        -32602,
        -32600,
        None,
    ]
    assert answers[3]["result"] == {}


def test_a_failure_of_its_own_is_one_answer_and_the_session_goes_on(app, token) -> None:
    """Something this server did not expect is still one error to one request — never the
    end of the session, and never the key."""
    real = _through(app, token)

    def ask(method: str, path: str, query: dict | None = None, body=None):
        if path.endswith("/state"):
            raise RuntimeError(f"something broke while sending {token}")
        return real(method, path, query, body)

    server = mcp.Server(mcp.Config(url="http://127.0.0.1:8765", key=token), ask=ask)
    received = io.StringIO()

    server.serve(
        _lines(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "system_state"},
            },
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ),
        received,
    )

    answers = [json.loads(line) for line in received.getvalue().splitlines()]
    assert answers[0]["id"] == 1 and answers[0]["error"]["code"] == -32603
    assert "RuntimeError" in answers[0]["error"]["message"]
    assert token not in received.getvalue()
    assert answers[1] == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_what_goes_over_the_wire_is_plain_ascii(app, token) -> None:
    """A console's code page is not this server's to guess. Every character outside ASCII is
    written as its escape, which every JSON reader turns back into the character."""
    server = _server(app, token)
    received = io.StringIO()

    server.serve(
        _lines({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "склад 📦"}}),
        received,
    )

    line = received.getvalue()
    assert line.isascii()
    assert "склад 📦" in json.loads(line)["result"]["content"][0]["text"]


# ------------------------------------------------------------------ as the program it is run as

REPO = pathlib.Path(__file__).resolve().parents[1]


def _a_port_nothing_listens_on() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _run(tmp_path, settings: dict[str, str], sent: bytes = b"") -> subprocess.CompletedProcess:
    """`python -m app.mcp`, started the way `docs/MCP.md` tells a client to start it: from
    whatever folder the client is in, told where this one is by ``PYTHONPATH``."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("TGSELL_") and key not in ("PYTHONPATH", "PYTHONIOENCODING")
    }
    env.update({"PYTHONPATH": str(REPO), **settings})
    return subprocess.run(
        [sys.executable, "-m", "app.mcp"],
        input=sent,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        timeout=120,
        check=False,
    )


def test_as_a_program_it_says_why_it_will_not_start(tmp_path) -> None:
    """Pointed away from this machine, it ends at once: the reason where a person reads it,
    in words that survive a console which cannot print them, and the key nowhere."""
    ran = _run(
        tmp_path,
        {
            "TGSELL_URL": "http://example.com",
            "TGSELL_API_KEY": "tgs_abc_def",
            "PYTHONIOENCODING": "ascii",  # a console code page with no dash in it
        },
    )

    assert ran.returncode == 2
    assert ran.stdout == b""
    said = ran.stderr.decode("utf-8")
    assert "must be this machine — http://127.0.0.1" in said
    assert "tgs_abc_def" not in said


def test_as_a_program_it_answers_on_its_own_stdin_and_stdout(tmp_path) -> None:
    """The whole of it, as a client runs it — with the app not running, which is how a
    client that starts with the machine will find it."""
    port = _a_port_nothing_listens_on()
    sent = b"".join(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18"},
                }
            ).encode()
            + b"\n",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode() + b"\n",
            b"\xff\xfe not text at all\n",
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode() + b"\n",
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}).encode() + b"\n",
        ]
    )

    ran = _run(
        tmp_path,
        {"TGSELL_URL": f"http://127.0.0.1:{port}", "TGSELL_API_KEY": "tgs_abc_def"},
        sent,
    )

    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    answers = [json.loads(line) for line in ran.stdout.decode("ascii").splitlines()]
    assert [answer.get("id") for answer in answers] == [1, None, 2, 3]
    assert answers[0]["result"]["protocolVersion"] == "2025-06-18"
    assert answers[1]["error"]["code"] == -32700
    assert "Start it" in answers[2]["error"]["message"]
    assert answers[3]["result"] == {}
    assert b"tgs_abc_def" not in ran.stdout + ran.stderr
