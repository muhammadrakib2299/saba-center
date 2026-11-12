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
  whether it answers only to this machine. All three are enforced by a dependency on the
  route, so they are read off the route itself — nothing here is a second copy of a rule
  that could drift from the door it describes.

Nothing in this module changes what any route does.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from .deps import require_claimed, require_local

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
Each operation also says what it needs: `x-permissions` (the permission keys; an API key needs
them as scopes, and an empty list means being signed in is enough), `x-person-only` (a signed-in
person only — never an API key) and `x-local-only` (answers only to this machine).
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


def _calls(dependant: Any) -> Iterator[Any]:
    """Every dependency a route runs, the nested ones included."""
    for inner in getattr(dependant, "dependencies", ()):
        yield inner.call
        yield from _calls(inner)


def needs(route: APIRoute) -> dict[str, Any]:
    """What a route's own dependencies demand of its caller.

    Read from the doors themselves: ``require_permission`` names its keys on the function it
    returns, and the other two are the dependencies by identity.
    """
    calls = list(_calls(route.dependant))
    return {
        "x-permissions": sorted(
            {key for call in calls for key in getattr(call, "permission_keys", ())}
        ),
        "x-person-only": any(call is require_claimed for call in calls),
        "x-local-only": any(call is require_local for call in calls),
    }


def describe(app: FastAPI, document: dict) -> dict:
    """Put the three things right, in place, on a document FastAPI has just written."""
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    problem = ProblemOut.model_json_schema(ref_template="#/components/schemas/{model}")
    problem["title"] = "Problem"
    schemas["Problem"] = problem

    facts = {
        (method.lower(), path): needs(route)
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
            operation.update(
                facts.get(
                    (method, path),
                    {"x-permissions": [], "x-person-only": False, "x-local-only": False},
                )
            )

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
