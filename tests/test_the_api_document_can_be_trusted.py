"""The API document says what the API does, so a program can be written against it.

Review §7, item 2 (`docs/REVIEW-2026-11-11.md`), the second piece of *the base for programs*.
`GET /api/openapi.json` described 262 operations and could not be trusted on three points:

* **An operation's name moved with its address.** `system_state_api_v1_state_get` is the
  function, the path and the verb glued together; a program that calls operations by name
  breaks when a route is moved, though nothing about what it does has changed.
* **A refusal was described as something this API never sends.** Every failure here is one
  shape — a problem document with a `code` to switch on (`api/errors.py`). The document
  described FastAPI's own validation error for 422 and no other failure at all.
* **Nothing said what a route needs.** Which permission, whether a program's key may call it
  at all, whether it answers only to this machine: all enforced, none written down.

And one thing that is *not* fixed here and is held where it is: 56 operations answer an
object with no described shape, and 18 answer a file, a picture or a stream that the document
still calls JSON. They are listed below, and the list can only get shorter.
"""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.server.api import reference
from app.server.infra.db import session_scope
from app.server.main import create_app
from app.server.schema import ensure_schema

LOCAL = {"x-requested-with": "tg-sell"}
PROBLEM = "#/components/schemas/Problem"


@pytest.fixture(scope="module")
def app():
    ensure_schema()
    return create_app()


@pytest.fixture(scope="module")
def document(app) -> dict:
    return app.openapi()


@pytest.fixture
def client(app) -> TestClient:
    ensure_schema()
    return TestClient(app, base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name=f"key-{len(scopes)}", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def _operations(document: dict) -> list[tuple[str, str, dict]]:
    return [
        (method.upper(), path, operation)
        for path, item in document["paths"].items()
        for method, operation in item.items()
    ]


def _operation(document: dict, method: str, path: str) -> dict:
    return document["paths"][path][method.lower()]


# ------------------------------------------------------------------ names


def test_every_operation_has_a_name_of_its_own(document) -> None:
    names = [operation["operationId"] for _m, _p, operation in _operations(document)]

    assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)


def test_an_operation_is_named_for_what_it_does_not_where_it_lives(document) -> None:
    """The function's own name. Moving a route to another address does not rename it."""
    assert _operation(document, "GET", "/api/v1/state")["operationId"] == "system_state"
    assert _operation(document, "GET", "/api/v1/health")["operationId"] == "health"
    for _method, path, operation in _operations(document):
        assert "api_v1" not in operation["operationId"], f"{path}: named after its address"


def test_two_exports_are_two_names(document) -> None:
    """Both were `export_csv`, in two files. One name for two operations is no name."""
    accounts = _operation(document, "GET", "/api/v1/accounts/export.csv")["operationId"]
    sales = _operation(document, "GET", "/api/v1/sales/export.csv")["operationId"]

    assert (accounts, sales) == ("export_accounts_csv", "export_sales_csv")


# ------------------------------------------------------------------ refusals


def test_the_document_describes_the_refusal_this_api_sends(document, client) -> None:
    """Asked of the API itself: a real refusal has exactly the described keys."""
    described = set(document["components"]["schemas"]["Problem"]["properties"])

    missing = client.get("/api/v1/tasks/987654321", headers=_key())
    invalid = client.get("/api/v1/tasks/not-a-number", headers=_key())

    assert (missing.status_code, invalid.status_code) == (404, 422)
    for answer in (missing, invalid):
        assert answer.headers["content-type"].startswith("application/problem+json")
        assert set(answer.json()) == described, answer.json()
    assert invalid.json()["errors"][0].keys() == {"field", "code", "message"}


def test_every_operation_says_what_a_failure_looks_like(document) -> None:
    for method, path, operation in _operations(document):
        responses = operation["responses"]
        assert "default" in responses, f"{method} {path}: no failure described"
        for status in ("default", "422"):
            if status not in responses:
                continue
            content = responses[status]["content"]
            assert list(content) == ["application/problem+json"], f"{method} {path} {status}"
            assert content["application/problem+json"]["schema"] == {"$ref": PROBLEM}


def test_the_shape_this_api_never_sends_is_gone(document) -> None:
    schemas = document["components"]["schemas"]

    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas


# ------------------------------------------------------------------ what a route needs


def test_an_operation_names_the_permission_it_needs(document) -> None:
    verify = _operation(document, "POST", "/api/v1/sales/{sale_id}/verify")
    state = _operation(document, "GET", "/api/v1/state")

    assert verify["x-permissions"] == ["sales.manage"]
    assert state["x-permissions"] == [], "signed in is enough; it says so with an empty list"


def test_what_the_document_says_about_a_permission_is_what_the_door_does(client) -> None:
    """Without the scope the key is refused; with it, the door opens — and finds no sale."""
    without = client.post("/api/v1/sales/987654321/verify", headers=_key())
    with_it = client.post("/api/v1/sales/987654321/verify", headers=_key("sales.manage"))

    assert without.status_code == 403
    assert with_it.status_code == 404


def test_every_operation_carries_the_three_facts(document) -> None:
    for method, path, operation in _operations(document):
        for fact in ("x-permissions", "x-person-only", "x-local-only"):
            assert fact in operation, f"{method} {path}: no {fact}"


def test_what_only_a_person_may_do_says_so(document, client) -> None:
    """Making a key is a person's action: a program's key cannot mint another."""
    mint = _operation(document, "POST", "/api/v1/api-keys")
    read = _operation(document, "GET", "/api/v1/state")

    assert mint["x-person-only"] is True
    assert read["x-person-only"] is False
    # Holding the permission the route names is not enough for a key: it is not a person.
    assert mint["x-permissions"] == ["settings.manage"]
    refused = client.post(
        "/api/v1/api-keys", headers=_key("settings.manage"), json={"name": "x", "scopes": []}
    )
    assert refused.status_code == 403
    assert "API key" in refused.json()["detail"]


def test_what_only_this_machine_may_ask_says_so(document) -> None:
    assert _operation(document, "POST", "/api/v1/system/window/open")["x-local-only"] is True
    assert _operation(document, "GET", "/api/v1/state")["x-local-only"] is False


def test_the_permissions_named_are_real_ones(document) -> None:
    from app.server.services import permissions

    named = {
        key for _m, _p, operation in _operations(document) for key in operation["x-permissions"]
    }

    assert named, "no operation names a permission"
    assert named <= set(permissions.BY_KEY), sorted(named - set(permissions.BY_KEY))


def test_the_reference_page_says_it_too(document) -> None:
    """Help → API reference is drawn from the same document."""
    page = reference.render(document)

    assert "sales.manage" in page
    assert "a person only" in page.lower()


def test_the_partner_panel_lists_what_a_key_reaches_and_nothing_else(document) -> None:
    """D214: the panel for a partner is drawn from the same marks the door applies, so it lists
    every operation a key may call from another machine, and no other."""
    import re

    page = reference.render(document)
    panel = page.split('<div class="panel" id="partners">', 1)[1].split("</div>", 1)[0]
    listed = set(re.findall(r'<a class="mono" href="#[^"]+">([^<]+)</a>', panel))
    remote = {
        path
        for path, item in document["paths"].items()
        for method in reference.METHODS
        if (item.get(method) or {}).get("x-remote-key")
    }

    assert remote, "no operation is marked for a remote key"
    assert listed == remote
    assert "/api/v1/prices/realtime" in listed and "/api/v1/imports/upload" in listed
    assert "imports.run" in panel and "prices.read" in panel
    # It never prints a key: a placeholder only.
    assert "$SABA_KEY" in panel
    assert not re.search(r"tgs_[0-9a-f]{12}_", page)
    assert 'href="#partners"' in page


# ------------------------------------------------------------------ what is not described yet

#: Operations that answer a file, a picture or a stream — or nothing with a shape — and that
#: the document still calls JSON. Not fixed here. **Take a line out when its route says what
#: it sends; never add one.**
NOT_JSON_AND_CALLED_JSON = frozenset(
    {
        "GET /api/v1/accounts/export.csv",
        "GET /api/v1/accounts/{phone}/conversations/export.csv",
        "GET /api/v1/accounts/{phone}/photo",
        "DELETE /api/v1/api-keys/{key_id}",
        "GET /api/v1/events",
        "POST /api/v1/imports/push",
        "POST /api/v1/imports/upload",
        "GET /api/v1/imports/{import_id}/report.csv",
        "GET /api/v1/me/avatar",
        "GET /api/v1/sales/export.csv",
        "GET /api/v1/sellers/{phone}/conversations/export.csv",
        "GET /api/v1/sellers/{phone}/conversations/export.json",
        "GET /api/v1/sellers/{phone}/conversations/export.xlsx",
        "GET /api/v1/sellers/{phone}/conversations/{conversation_id}/export.json",
        "GET /api/v1/sellers/{phone}/conversations/{conversation_id}/export.txt",
        "GET /api/v1/sellers/{phone}/photo",
        "POST /api/v1/system/window/open",
        "GET /api/v1/users/{user_id}/avatar",
    }
)

#: Operations that answer an object whose keys the document does not name. A program can
#: call them and cannot know what comes back. **Take a line out when its route gets a
#: response model; never add one** — a new route says what it answers.
ANSWERS_AN_UNDESCRIBED_OBJECT = frozenset(
    {
        "POST /api/v1/accounts/bulk",
        "POST /api/v1/accounts/reproxy:unreachable",
        "POST /api/v1/accounts/unreachable:mark-dead",
        "POST /api/v1/archive/{phone}/restore",
        "DELETE /api/v1/buyers/{key}",
        "DELETE /api/v1/buyers/{key}/markers/{marker_id}",
        "POST /api/v1/buyers/{key}/prices",
        "DELETE /api/v1/imports/incoming/{delivery_id}",
        "POST /api/v1/imports/incoming/{delivery_id}/accept",
        "POST /api/v1/imports/{import_id}/open-folder",
        "POST /api/v1/imports/{import_id}/rescan",
        "POST /api/v1/offers/{offer_id}/review",
        "GET /api/v1/offers/{offer_id}/transcript",
        "POST /api/v1/prices/alerts/{alert_id}/ack",
        "POST /api/v1/prices/alerts:ack",
        "GET /api/v1/proxy-provider/accounts",
        "POST /api/v1/proxy-provider/{provider}/check",
        "GET /api/v1/reports/dashboard",
        "GET /api/v1/reports/decay",
        "POST /api/v1/sales/{sale_id}/adjust",
        "GET /api/v1/sales/{sale_id}/receipt",
        "POST /api/v1/sales/{sale_id}/unverify",
        "POST /api/v1/sales/{sale_id}/verify",
        "POST /api/v1/sellers/login/{login_id}/cancel",
        "POST /api/v1/sellers/{phone}/attach",
        "POST /api/v1/sellers/{phone}/disconnect",
        "GET /api/v1/system/code",
        "GET /api/v1/system/network/info",
        "PUT /api/v1/system/network/tunnel",
        "DELETE /api/v1/system/network/tunnel",
        "POST /api/v1/system/network/tunnel/test",
        "GET /api/v1/system/permissions",
        "POST /api/v1/system/permissions",
        "POST /api/v1/system/permissions/elevate",
        "POST /api/v1/system/permissions/reset",
        "POST /api/v1/system/permissions/verify",
        "GET /api/v1/system/permissions/workstation",
        "POST /api/v1/system/window/close",
        "POST /api/v1/system/window/maximize",
        "POST /api/v1/system/window/minimize",
        "POST /api/v1/system/window/stop",
        "POST /api/v1/system/window/strip-frame",
        "POST /api/v1/tglab/android/connect",
        "GET /api/v1/tglab/android/devices",
        "POST /api/v1/tglab/android/input-text",
        "POST /api/v1/tglab/android/install-apk",
        "POST /api/v1/tglab/android/scrcpy",
        "GET /api/v1/tglab/clients/{phone}",
        "POST /api/v1/tglab/clipboard",
        "POST /api/v1/tglab/close",
        "POST /api/v1/tglab/launch/apk",
        "POST /api/v1/tglab/open-folder",
        "POST /api/v1/tglab/open-profile-folder",
        "POST /api/v1/tglab/prepare/android",
        "POST /api/v1/tglab/prepare/portable",
        "GET /api/v1/tglab/softwares",
    }
)


def _undescribed(document: dict) -> tuple[set[str], set[str]]:
    """(no shape at all, an object with no named keys) among the answers that succeed."""
    shapeless: set[str] = set()
    bare_objects: set[str] = set()
    for method, path, operation in _operations(document):
        for status, response in operation["responses"].items():
            if not status.startswith("2"):
                continue
            schema = (response.get("content") or {}).get("application/json", {}).get("schema")
            if schema is None:
                continue
            extra = schema.get("additionalProperties")
            described = (
                "$ref" in schema
                or schema.get("items")
                or schema.get("anyOf")
                or schema.get("properties")
                or schema.get("type") not in (None, "object")
                or (isinstance(extra, dict) and extra)
            )
            if not described:
                (bare_objects if schema.get("type") else shapeless).add(f"{method} {path}")
    return shapeless, bare_objects


def test_no_new_route_answers_something_the_document_cannot_describe(document) -> None:
    shapeless, bare_objects = _undescribed(document)

    assert shapeless - NOT_JSON_AND_CALLED_JSON == set()
    assert bare_objects - ANSWERS_AN_UNDESCRIBED_OBJECT == set()


def test_the_two_lists_are_what_is_still_true(document) -> None:
    """A route that has been given a shape comes off its list, so the lists stay honest and
    only ever shrink."""
    shapeless, bare_objects = _undescribed(document)

    assert NOT_JSON_AND_CALLED_JSON - shapeless == set()
    assert ANSWERS_AN_UNDESCRIBED_OBJECT - bare_objects == set()


def test_every_route_is_in_the_document_under_its_own_function(app, document) -> None:
    """The name in the document is the function a person finds in the code."""

    def walk(routes, prefix: str = ""):
        for route in routes:
            if isinstance(route, APIRoute):
                yield prefix + route.path, route
            elif (inner := getattr(route, "original_router", None)) is not None:
                context = getattr(route, "include_context", None)
                yield from walk(inner.routes, prefix + (getattr(context, "prefix", "") or ""))

    checked = 0
    for path, route in walk(app.routes):
        if not route.include_in_schema:
            continue
        for method in route.methods or ():
            operation = document["paths"][path].get(method.lower())
            if operation is None:
                continue
            assert operation["operationId"] == route.endpoint.__name__, path
            checked += 1
    assert checked > 250
