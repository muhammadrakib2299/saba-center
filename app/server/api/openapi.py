"""The API document, made to say what the API does (review §7, item 2).

`GET /api/openapi.json` is what a program reads before it calls anything, and FastAPI writes
most of it from the routes. Three things it could not know, or got wrong, are put right here:

* **An operation's name.** FastAPI glues the function, the path and the verb together
  (`system_state_api_v1_state_get`), so a name changed whenever a route moved. The name is
  the function's own now (:func:`operation_id`) — a route can move without being renamed —
  and a test holds every one of them unique.
* **What a refusal looks like.** Every failure this API sends is one shape, a problem document
  (`api/errors.py`). The document described FastAPI's own validation error for 422 — a shape
  that is never sent, because `errors.install` replaces it — and no other failure at all.
  Each operation now carries the real one, for 422 and as its ``default``.
* **What a route needs.** Which permission, whether a program's key may call it at all, and
  whether it answers only to this machine. All of it is enforced by a dependency on the
  route, so it is read off the route itself (`deps.what_a_route_asks`, the same reading the
  rule about keys uses) — nothing here is a second copy of a rule that could drift from the
  door it describes.

Nothing in this module changes what any route does.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from .deps import is_remote_template_route, what_a_route_asks

PROBLEM_REF = "#/components/schemas/Problem"
PROBLEM_MEDIA = "application/problem+json"


class ProblemOut(BaseModel):
    """Every refusal and every failure of this API (RFC 9457, `application/problem+json`).

    **Switch on `code`.** It is stable: `account.flood_wait`, `request.invalid`,
    `auth.forbidden`. `title` and `detail` are sentences for a person and may be reworded.
    """

    type: str = Field(description="A URI for this kind of problem: the base plus `code`.")
    title: str = Field(description="What kind of problem this is, in a few words.")
    status: int = Field(description="The HTTP status, repeated.")
    code: str = Field(description="What to switch on. Stable across versions.")
    detail: str = Field(description="What happened and what to do, as a sentence.")
    instance: str = Field(description="The path that was asked.")
    errors: list[dict[str, Any]] = Field(
        description=(
            "For `request.invalid` (422): one `{field, code, message}` per field that was "
            "missing or wrong. For other codes: the problem's own details, or empty."
        )
    )
    correlation_id: str = Field(
        description="Names this failure in the app's log. Quote it when reporting one."
    )


#: What is written into the document's own description, so the conventions travel with it.
CONVENTIONS = """

**Reading this document.**
An operation's `operationId` is its function's name and does not change when its address does.
Every failure is a `Problem` (`application/problem+json`): switch on `code`.
Each operation also says what it needs: `x-permissions` (every one of these permission keys; an
API key needs them as scopes), `x-permissions-any` (at least one of these), `x-asks-only` (a
`POST` that asks a question and changes nothing), `x-person-only` (an API key is refused here,
whatever scopes it holds) and `x-local-only` (answers only to this machine).
**An API key changes something only through an operation that names a permission.** One that
changes something and names none is a person's, and says so with `x-person-only`.
**A change can be named.** Every operation that changes something behind a sign-in takes an
`Idempotency-Key` header; sent twice under one name, it is carried out once.
"""

_INVALID = {
    "description": (
        "The request was not accepted: something in it is missing or wrong. "
        "`code` is `request.invalid` and `errors` names each field."
    ),
    "content": {PROBLEM_MEDIA: {"schema": {"$ref": PROBLEM_REF}}},
}
_REFUSED = {
    "description": (
        "Any other refusal or failure — not signed in, not allowed, not found, not possible "
        "right now — in the same shape. Switch on `code`; `detail` is the sentence."
    ),
    "content": {PROBLEM_MEDIA: {"schema": {"$ref": PROBLEM_REF}}},
}
_METHODS = frozenset({"get", "put", "post", "delete", "patch", "options", "head"})

_IDEMPOTENCY_KEY = {
    "name": "Idempotency-Key",
    "in": "header",
    "required": False,
    "schema": {"type": "string", "minLength": 1, "maxLength": 200},
    "description": (
        "A name of the caller's choosing for this request — a UUID is the usual one. Sent "
        "again with the same name within a day, the request is **not carried out again**: "
        "the first answer comes back, with `Idempotency-Replayed: true`. The same name on a "
        "different request is refused (`idempotency.key_reused`); a request that failed "
        "leaves its name free; while the first copy is still running a second is told to "
        "wait (`idempotency.in_progress`). Names are the caller's own."
    ),
}


def operation_id(route: APIRoute) -> str:
    """An operation is named after its function, and nothing else."""
    return route.name


def api_routes(app: FastAPI) -> Iterator[tuple[str, APIRoute]]:
    """Every route with its whole path, through the routers the app includes.

    FastAPI keeps an included router whole (`original_router`) rather than copying its routes
    onto the app, so they are walked; a route placed on the app itself is taken as it is.
    """

    def walk(routes: list, prefix: str = "") -> Iterator[tuple[str, APIRoute]]:
        for route in routes:
            if isinstance(route, APIRoute):
                yield prefix + route.path, route
            elif (inner := getattr(route, "original_router", None)) is not None:
                context = getattr(route, "include_context", None)
                yield from walk(inner.routes, prefix + (getattr(context, "prefix", "") or ""))

    yield from walk(app.routes)


def needs(route: APIRoute, method: str, path: str = "") -> dict[str, Any]:
    """What a route's own dependencies demand of its caller, as the document carries it.

    The reading is `deps.what_a_route_asks` — the same one the rule that turns a key away
    uses — so the document cannot say one thing while the door does another.
    """
    asks = what_a_route_asks(route)
    return {
        "x-permissions": list(asks.permissions),
        "x-permissions-any": list(asks.any_of),
        "x-asks-only": asks.asks_only,
        "x-person-only": asks.refuses_a_key(method),
        "x-local-only": asks.local,
        "x-remote-key": is_remote_template_route(method, path),
    }


#: What an operation with no route behind it is taken to ask: nothing.
_NOTHING = {
    "x-permissions": [],
    "x-permissions-any": [],
    "x-asks-only": False,
    "x-person-only": False,
    "x-local-only": False,
    "x-remote-key": False,
}


def describe(app: FastAPI, document: dict) -> dict:
    """Put the three things right, in place, on a document FastAPI has just written."""
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    problem = ProblemOut.model_json_schema(ref_template="#/components/schemas/{model}")
    problem["title"] = "Problem"
    schemas["Problem"] = problem

    routes = {
        (method.lower(), path): route
        for path, route in api_routes(app)
        for method in (route.methods or ())
    }
    for path, item in document.get("paths", {}).items():
        for method, operation in item.items():
            if method not in _METHODS:
                continue
            responses = operation.setdefault("responses", {})
            if "422" in responses:
                responses["422"] = _INVALID
            responses["default"] = _REFUSED
            route = routes.get((method, path))
            operation.update(needs(route, method, path) if route is not None else _NOTHING)
            # A change behind a sign-in can be named, and then is carried out once
            # (`api.deps._a_named_request_is_done_once`). Offered exactly where it works.
            if (
                route is not None
                and method not in ("get", "head", "options")
                and what_a_route_asks(route).signs_in
            ):
                operation.setdefault("parameters", []).append(_IDEMPOTENCY_KEY)

    # FastAPI's own validation error: described, and never sent (`errors.install`). With every
    # 422 pointing at the real shape nothing refers to it any more.
    for unused in ("HTTPValidationError", "ValidationError"):
        if f"/schemas/{unused}" not in repr(document.get("paths", {})):
            schemas.pop(unused, None)

    info = document.setdefault("info", {})
    if CONVENTIONS.strip() not in (info.get("description") or ""):
        info["description"] = (info.get("description") or "").rstrip() + CONVENTIONS
    return document


def install(app: FastAPI) -> None:
    """Have ``app.openapi()`` answer the described document. Call once the routes are in."""
    write = app.openapi
    described: list[dict] = []

    def openapi() -> dict:
        document = write()
        # FastAPI builds the document once and hands the same object back. Described once,
        # too — and again if somebody clears the cache and it is written afresh.
        if not described or described[0] is not document:
            describe(app, document)
            described[:] = [document]
        return document

    app.openapi = openapi  # type: ignore[method-assign]
