"""A program's key changes something only through a route that asks for a permission.

Found on 2026-11-12, by writing what each route needs into the API document (review §7,
item 2). `docs/API.md` has said since **D75** that a key with no scopes is read-only
*"because every route that changes something names a permission and this key holds none"*.
The document showed the premise to be false: thirty-six routes that change something name
none. Some decide inside (a task's *Cancel* asks which kind of task it is), and some are
about the caller's own sign-in. The rest simply let anybody in who was authenticated — and
a key is authenticated. A key minted to **read prices** could type into the phone plugged
into this machine, point its ADB at another device, launch TG Lab, and open folder windows
on the operator's desktop.

The rule is now what the sentence always claimed, enforced at the one place a key becomes a
caller: a request that changes something, on a route whose own dependencies name no
permission, is refused for a key — whatever scopes it holds. A route that only *asks* with a
POST says so (`asks_only`), and a route whose permission depends on what it is pointed at
names the choices at its door (`require_any_permission`).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server import worker
from app.server.infra.db import session_scope
from app.server.main import create_app
from app.server.schema import ensure_schema

LOCAL = {"x-requested-with": "tg-sell"}


@pytest.fixture(scope="module")
def document() -> dict:
    ensure_schema()
    return create_app().openapi()


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name=f"k{len(scopes)}", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def _every_scope() -> list[str]:
    """Every permission a key may be given: the most a program can hold."""
    from app.server.services import api_keys, permissions

    return sorted(permissions.ALL - permissions.OWNER_ONLY - api_keys.NEVER_A_KEYS)


# ---------------------------------------------- what a read-only key could reach


@pytest.mark.parametrize(
    ("path", "what"),
    [
        ("/api/v1/tglab/clipboard", "put text on this machine's clipboard"),
        ("/api/v1/tglab/android/input-text", "type into the phone plugged into this machine"),
        ("/api/v1/tglab/android/connect", "point this machine's ADB at another device"),
        ("/api/v1/tglab/prepare/portable", "set up a Telegram client for a stock account"),
        ("/api/v1/imports/987654321/open-folder", "open a folder window on the desktop"),
    ],
)
def test_a_key_with_no_scopes_is_refused_what_changes_something(client, path, what) -> None:
    """It used to get as far as *your request is missing a field* — or *no such import* —
    which is the door open and only the furniture in the way."""
    answer = client.post(path, headers=_key(), json={})

    assert answer.status_code == 403, f"a read-only key could {what}: {answer.status_code}"
    assert "key" in answer.json()["detail"].lower()


def test_holding_every_scope_does_not_open_a_door_that_asks_for_none(client) -> None:
    """The scopes a key holds are answers to the questions routes ask. A route that asks
    nothing was never the key's to open."""
    answer = client.post("/api/v1/tglab/clipboard", headers=_key(*_every_scope()), json={})

    assert answer.status_code == 403


def test_every_such_route_refuses_a_key(document, client) -> None:
    """Asked of all of them, from the document's own list. The refusal is at the door, so
    nothing behind it runs."""
    person_only = [
        (method.upper(), path)
        for path, item in document["paths"].items()
        for method, operation in item.items()
        if operation["x-person-only"]
    ]
    assert len(person_only) > 20, "the document names almost none; the rule is not written"

    headers = _key()
    let_in = []
    for method, path in person_only:
        url = path.replace("{", "").replace("}", "")
        answer = client.request(method, url, headers=headers, json={})
        if answer.status_code != 403:
            let_in.append(f"{method} {path} → {answer.status_code}")
    assert let_in == []


# ---------------------------------------------- what a key keeps


def test_a_read_only_key_still_reads(client) -> None:
    headers = _key()

    assert client.get("/api/v1/state", headers=headers).status_code == 200
    assert client.get("/api/v1/accounts", headers=headers).status_code == 200


def test_a_question_asked_with_a_post_is_still_a_question(client) -> None:
    """The sell matrix takes a body and changes nothing; a read-only key may ask it."""
    answer = client.post("/api/v1/sell/overview", headers=_key(), json={})

    assert answer.status_code == 200, answer.text


def test_a_key_still_does_what_its_scope_names(client, tmp_path) -> None:
    """An importer's key stops and re-queues its own import, as it always could
    (`test_an_importer_may_stop_and_requeue_an_import`) — and nothing else's."""
    with session_scope() as session:
        task_id = worker.enqueue(session, "import_path", {"source_path": str(tmp_path)}).id
        scan_id = worker.enqueue(session, "conversation_scan", {"scan_id": 1}).id

    importer = _key("imports.run")
    assert client.post(f"/api/v1/tasks/{task_id}/cancel", headers=importer).status_code == 200
    assert client.post(f"/api/v1/tasks/{scan_id}/cancel", headers=importer).status_code == 403
    assert client.post(f"/api/v1/tasks/{task_id}/retry", headers=_key()).status_code == 403


def test_a_person_is_not_asked_the_keys_question(client) -> None:
    """Signed in, the same route gets as far as it always did: the body is what is wrong."""
    signed_in = client.post(
        "/api/v1/auth/setup",
        json={
            "passphrase": "a-vault-key-for-the-test",
            "username": "owner",
            "email": "owner@example.test",
            "phone": "+447911123456",
            "password": "Passw0rd-Test1",
            "pin": "24680",
        },
        headers=LOCAL,
    )
    assert signed_in.status_code == 200, signed_in.text
    if signed_in.json().get("screen_locked"):
        opened = client.post("/api/v1/auth/screen/unlock", json={"pin": "24680"}, headers=LOCAL)
        assert opened.status_code == 200, opened.text

    answer = client.post("/api/v1/tglab/clipboard", headers=LOCAL, json={})

    assert answer.status_code == 422


# ---------------------------------------------- and the document says all of it


def _operation(document: dict, method: str, path: str) -> dict:
    return document["paths"][path][method.lower()]


def test_the_document_says_a_key_cannot_call_them(document) -> None:
    clipboard = _operation(document, "POST", "/api/v1/tglab/clipboard")

    assert clipboard["x-permissions"] == []
    assert clipboard["x-person-only"] is True


def test_the_document_says_which_posts_only_ask(document) -> None:
    overview = _operation(document, "POST", "/api/v1/sell/overview")
    marker = _operation(document, "POST", "/api/v1/buyers/{key}/markers:test")
    verify = _operation(document, "POST", "/api/v1/sales/{sale_id}/verify")

    assert overview["x-asks-only"] is True and overview["x-person-only"] is False
    assert marker["x-asks-only"] is True
    assert verify["x-asks-only"] is False


def test_the_document_names_the_choices_where_one_of_several_will_do(document) -> None:
    cancel = _operation(document, "POST", "/api/v1/tasks/{task_id}/cancel")

    assert cancel["x-permissions"] == []
    assert cancel["x-permissions-any"] == ["imports.run", "inventory.write"]
    assert cancel["x-person-only"] is False


def test_a_route_with_no_sign_in_at_all_is_not_called_a_persons(document) -> None:
    """Signing in is not *person only*: it is how anybody becomes somebody."""
    assert _operation(document, "POST", "/api/v1/auth/login")["x-person-only"] is False
    assert _operation(document, "GET", "/api/v1/health")["x-person-only"] is False
