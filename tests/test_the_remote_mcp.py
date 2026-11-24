"""H-50: the remote MCP server on center.sabamobela.com (D233; D194's first stage).

An agent connects with an API key of the site and gets the assistant's read-only lookups that
its key's permissions open -- nothing more; a browser's sign-in is not a key; a request from
another site's page is refused; a PC has no remote MCP.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import api_keys

PUBLIC = "https://center.sabamobela.test"
PROXY = "172.28.0.10"
MCP = "/api/v1/mcp"


def _server(monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", "p" * 48)
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()
    ensure_schema()


def _key(*scopes: str) -> str:
    with session_scope() as session:
        return api_keys.mint(session, name="agent", scopes=list(scopes)).token


def _client() -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = "203.0.113.9"
    return client


def rpc(client: TestClient, key: str | None, method: str, params: dict | None = None, **headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return client.post(MCP, json=body, headers=headers)


@pytest.fixture
def site(monkeypatch):
    _server(monkeypatch)
    yield
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()


def test_an_agent_with_a_key_is_offered_what_its_key_opens_and_nothing_else(site) -> None:
    client = _client()
    narrow = _key()
    wide = _key("audit.read", "hub.read")

    started = rpc(client, narrow, "initialize", {"protocolVersion": "2025-06-18"})
    assert started.status_code == 200, started.text
    result = started.json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"] == {"tools": {"listChanged": False}}

    few = {tool["name"] for tool in rpc(client, narrow, "tools/list").json()["result"]["tools"]}
    many = {tool["name"] for tool in rpc(client, wide, "tools/list").json()["result"]["tools"]}
    assert few < many
    assert all(
        tool["annotations"]["readOnlyHint"]
        for tool in rpc(client, wide, "tools/list").json()["result"]["tools"]
    )


def test_a_tool_is_called_and_answers_text(site) -> None:
    client = _client()
    key = _key("audit.read")
    listed = rpc(client, key, "tools/list").json()["result"]["tools"]
    name = listed[0]["name"]

    answer = rpc(client, key, "tools/call", {"name": name, "arguments": {}})

    assert answer.status_code == 200, answer.text
    content = answer.json()["result"]["content"]
    assert content[0]["type"] == "text" and content[0]["text"]
    missing = rpc(client, key, "tools/call", {"name": "no_such_tool", "arguments": {}})
    assert missing.json()["error"]["code"] == -32602


def test_what_is_not_a_key_or_not_from_here_is_refused(site) -> None:
    client = _client()
    key = _key("audit.read")

    assert rpc(client, None, "tools/list").status_code in (401, 403)
    foreign = rpc(client, key, "tools/list", Origin="https://evil.example")
    assert foreign.status_code == 403
    own = rpc(client, key, "tools/list", Origin=PUBLIC)
    assert own.status_code == 200
    assert client.get(MCP, headers={"Authorization": f"Bearer {key}"}).status_code == 405


def test_notifications_and_odd_messages(site) -> None:
    client = _client()
    key = _key("audit.read")
    note = client.post(
        MCP,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert note.status_code == 202
    assert rpc(client, key, "ping").json()["result"] == {}
    assert rpc(client, key, "resources/list").json()["error"]["code"] == -32601
    broken = client.post(
        MCP,
        content=b"{",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    assert broken.status_code == 400


def test_a_pc_has_no_remote_mcp() -> None:
    ensure_schema()
    with session_scope() as session:
        key = api_keys.mint(session, name="agent", scopes=["audit.read"]).token
    client = TestClient(create_app())
    answer = client.post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert answer.status_code in (403, 409, 503)
