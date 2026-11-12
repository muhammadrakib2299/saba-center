"""Every route is a screen's, or says whose. Every call has a caller. Every field is typed.

Asked on 2026-11-12, twice: *"frontend backend fully align each of them? if frontend … have
any gap then update"*, and again the same day: *"Backend + Frontend all updated??"*. The
first reading (5c-1) fixed what the bell got wrong. This is the rest of it, and it is a gate
rather than a reading, because a reading is true on the day it is made:

* **A route no screen reaches.** 263 routes, and for some forty of them nothing in `app/web`
  ever asked. Some are meant that way — `start.bat` asks `/system/code`, a script with a key
  reads `/state`, the upload page has its own — and some were work nobody could reach: a
  sale's receipt, the recovery pass, the weekly clean-up, two reports. Both read the same from
  the outside. Now each is one or the other, by name (`app/server/api/callers.py`).
* **A client method nothing calls.** Twenty-two. Each was a button that came off a page and
  left its half of `client.ts` behind, so the file described an interface that did not exist.
* **A field one side has and the other does not.** `delisted_at` and `seller_account_id` were
  sent and typed nowhere; `provider` and `balance_cents` were typed and never sent — and a
  picker branched on the first of those for ever without once being true.
* **A word nobody wrote.** The account drawer printed an event's key with its underscores
  taken out: *sessions ended*, *resolved*, *scrubbed*.

The web half is read as text, the way `test_the_bell_sends_you_where_it_can_be_fixed` reads
it: `client.ts` is one object of methods, each naming its path and its verb.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from app.server.api import callers
from app.server.domain.states import AccountEventKind
from app.server.main import create_app

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web" / "src"
PREFIX = "/api/v1"
VERBS = ("get", "post", "put", "patch", "delete")


# ------------------------------------------------------------------ the server's half


@cache
def _spec() -> dict:
    return create_app().openapi()


@cache
def _routes() -> frozenset[tuple[str, str]]:
    """Every operation under `/api/v1`: what OpenAPI lists, and what is hidden from it."""
    found = {
        (verb.upper(), path[len(PREFIX) :])
        for path, operations in _spec()["paths"].items()
        if path.startswith(PREFIX)
        for verb in operations
        if verb in VERBS
    }
    assert len(found) > 250, "the OpenAPI document is not being read"
    return frozenset(found | set(callers.HIDDEN_FROM_THE_SCHEMA))


def _shape(path: str) -> str:
    """A path with its parameters blanked: `/tasks/{task_id}` and `/tasks/${id}` are one."""
    return re.sub(r"\{[^}]*\}", "{}", path).rstrip("/") or "/"


# --------------------------------------------------------------------- the web's half


def _client_path(literal: str) -> str:
    path = literal.removeprefix("${BASE}")
    for cut in ("${qs(", "?"):
        at = path.find(cut)
        if at != -1:
            path = path[:at]
    path = re.sub(r"\$\{[^{}]*\}", "{}", path)
    at = path.find("${")  # a nested template, e.g. the `?v=` an avatar's address ends with
    if at != -1:
        path = path[:at]
    return path.rstrip("/") or "/"


@cache
def _client() -> dict[str, tuple[str, tuple[str, ...], str]]:
    """`client.ts`'s methods: name → (verb, the paths it names, its own text)."""
    source = (WEB / "api" / "client.ts").read_text(encoding="utf-8")
    block = source[source.index("export const api = {") :]
    block = block[: block.index("\n};")]
    starts = [(match.group(1), match.start()) for match in re.finditer(r"^  (\w+):", block, re.M)]
    methods: dict[str, tuple[str, tuple[str, ...], str]] = {}
    for index, (name, start) in enumerate(starts):
        body = block[start : starts[index + 1][1] if index + 1 < len(starts) else len(block)]
        paths = tuple(
            _client_path(literal)
            for literal in re.findall(r"[`\"]((?:\$\{BASE\})?/[^`\"\n]*)[`\"]", body)
            if not literal.startswith("//")
        )
        uploaded = re.search(r"upload<[^(]*\(\s*[`\"][^`\"]+[`\"],\s*\"(PUT|POST)\"", body)
        stated = re.search(r"method:\s*\"(GET|POST|PUT|PATCH|DELETE)\"", body)
        verb = uploaded.group(1) if uploaded else stated.group(1) if stated else "GET"
        methods[name] = (verb, paths, body)
    assert len(methods) > 200, "client.ts is not being read"
    return methods


@cache
def _screens() -> str:
    """Everything in `app/web/src` that is not the client itself, and not a test."""
    files = [
        path
        for path in sorted(WEB.rglob("*.ts*"))
        if path.name != "client.ts" and ".test." not in path.name
    ]
    assert len(files) > 100, "app/web/src is not being read"
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def _called(name: str) -> bool:
    # `api\n  .systemStop()` is a call too: a chain broken across lines is how the longer
    # ones are written, and reading only `api.name` on one line called three of them dead.
    return re.search(rf"\bapi\s*\.\s*{name}\b", _screens()) is not None


@cache
def _reached() -> frozenset[tuple[str, str]]:
    """Every (verb, path shape) some screen asks for."""
    reached = {
        (verb, _shape(path))
        for name, (verb, paths, _) in _client().items()
        if _called(name)
        for path in paths
    }
    # The live stream is opened by `api/live.ts` itself, by its whole address.
    reached |= {
        ("GET", _shape(path))
        for path in re.findall(rf"[`\"]{PREFIX}(/[^`\"\s?$]+)[`\"]", _screens())
    }
    return frozenset(reached)


# ----------------------------------------------------------------- routes and screens


def test_every_route_is_a_screens_or_says_whose() -> None:
    """A route with no screen and no name is work somebody did that nobody can reach."""
    orphans = sorted(
        route
        for route in _routes()
        if (route[0], _shape(route[1])) not in _reached() and route not in callers.NOT_FOR_SCREENS
    )
    assert not orphans, (
        "no screen calls these and `api/callers.py` does not say whose they are — give each "
        f"a screen, or name its caller there: {orphans}"
    )


def test_a_route_that_says_whose_is_real_and_is_not_also_a_screens() -> None:
    """The list is of exceptions. One that stopped being an exception comes off it."""
    for route, (owner, why) in callers.NOT_FOR_SCREENS.items():
        assert route in _routes(), f"{route} is named in callers.py and is not a route"
        assert owner in callers.OWNERS, f"{route}: {owner!r} is not a kind of caller"
        assert len(why) > 20, f"{route}: say why no screen calls it"
        assert (route[0], _shape(route[1])) not in _reached(), (
            f"{route} is called by a screen now — take it off the list in callers.py"
        )


def test_a_route_hidden_from_the_schema_is_named() -> None:
    """`include_in_schema=False` hides a route from the one list this file reads."""
    hidden = sum(
        path.read_text(encoding="utf-8").count("include_in_schema=False")
        for path in sorted((ROOT / "app/server/api/routes").glob("*.py"))
    )
    assert hidden == len(callers.HIDDEN_FROM_THE_SCHEMA), (
        "a route was hidden from OpenAPI — name it in callers.HIDDEN_FROM_THE_SCHEMA, or the "
        "gate above cannot see it"
    )


def test_nothing_is_waiting_for_a_screen() -> None:
    """`pending` was how 5c-2 could land before 5c-3 built the screens: twelve routes that
    were finished work with nowhere to reach it from — a sale's receipt and its correction,
    the recovery pass, the clean-up of sold accounts, two reports. Each has its screen now, and
    the kind is gone: a new route gets its screen, or its caller's name, in the commit that
    adds it."""
    assert "pending" not in callers.OWNERS
    for route in [
        ("GET", "/sales/{sale_id}/receipt"),
        ("POST", "/sales/{sale_id}/adjust"),
        ("GET", "/sell/recovery"),
        ("POST", "/sell/recovery"),
        ("POST", "/cleanup/run"),
        ("GET", "/cleanup/jobs"),
        ("GET", "/cleanup/jobs/{job_id}/logs"),
        ("GET", "/archive/{phone}"),
        ("POST", "/archive/{phone}/restore"),
        ("GET", "/reports/decay"),
        ("GET", "/reports/otp"),
    ]:
        assert (route[0], _shape(route[1])) in _reached(), f"{route} has lost its screen"
        assert route not in callers.NOT_FOR_SCREENS


# ------------------------------------------------------------- the client's own honesty


def test_every_client_method_has_a_caller() -> None:
    """A method nothing calls is a button that came off a page and left its half behind."""
    dead = sorted(name for name in _client() if not _called(name))
    assert not dead, (
        f"nothing in app/web calls api.{', api.'.join(dead)} — delete them, or use them"
    )


def test_every_client_call_is_a_route_the_server_has() -> None:
    known = {(verb, _shape(path)) for verb, path in _routes()}
    lost = sorted(
        (name, verb, path)
        for name, (verb, paths, _) in _client().items()
        for path in paths
        if (verb, _shape(path)) not in known
    )
    assert not lost, f"client.ts asks for what the server does not have: {lost}"


# ------------------------------------------------------------------------- the fields


def _typed() -> dict[str, set[str]]:
    """Every exported object type in `client.ts`, by name, as its own top-level keys."""
    source = (WEB / "api" / "client.ts").read_text(encoding="utf-8")
    types = {
        match.group(1) or match.group(2): set(re.findall(r"^  (\w+)\??:", match.group(3), re.M))
        for match in re.finditer(
            r"^export (?:type (\w+) = \{|interface (\w+) \{)\n(.*?)^\};?$", source, re.M | re.S
        )
    }
    assert len(types) > 100, "client.ts's types are not being read"
    return types


def _model(schema: dict | None) -> str | None:
    """The component a response schema names: itself, a list of it, or nullable it."""
    if not schema:
        return None
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if schema.get("type") == "array":
        return _model(schema.get("items"))
    for alternative in [*schema.get("anyOf", []), *schema.get("allOf", [])]:
        if name := _model(alternative):
            return name
    return None


def _pairs() -> dict[tuple[str, str], str]:
    """(the type a method says it returns, the model its route answers with) → a method."""
    components = _spec()["components"]["schemas"]
    operations = {
        _shape(path[len(PREFIX) :]): found
        for path, found in _spec()["paths"].items()
        if path.startswith(PREFIX)
    }
    typed = _typed()
    pairs: dict[tuple[str, str], str] = {}
    for name, (verb, paths, body) in _client().items():
        said = re.search(r"request<([^(]*?)>\(", body, re.S)
        if said is None or not paths:
            continue
        written = re.sub(r"\s+", "", said.group(1))
        paged = written.startswith("Page<")
        ts_name = written.removeprefix("Page<").removesuffix(">").removesuffix("[]")
        if ts_name not in typed:
            continue  # an inline shape, or a primitive: nothing by that name to compare
        operation = operations.get(_shape(paths[0]), {}).get(verb.lower())
        if operation is None:
            continue
        answers = operation.get("responses", {})
        answer = answers.get("200") or answers.get("201") or {}
        model = _model(answer.get("content", {}).get("application/json", {}).get("schema"))
        if paged and model in components:
            model = _model(components[model].get("properties", {}).get("items"))
        if model in components:
            pairs.setdefault((ts_name, model), name)
    assert len(pairs) > 60, "the types and the models are not being matched"
    return pairs


def test_what_the_server_sends_is_what_the_screens_type() -> None:
    """Sent and not typed is a fact no screen can show. Typed and not sent is a branch that
    is never taken — `row.provider ? … : …` chose its second arm for as long as it lived."""
    components = _spec()["components"]["schemas"]
    typed = _typed()
    differences = []
    for (ts_name, model), method in sorted(_pairs().items()):
        sent = set(components[model].get("properties", {}))
        not_typed, not_sent = sorted(sent - typed[ts_name]), sorted(typed[ts_name] - sent)
        if not_typed or not_sent:
            differences.append(
                f"{ts_name} ← {model} (api.{method}): sent and not typed {not_typed}; "
                f"typed and not sent {not_sent}"
            )
    assert not differences, "\n".join(differences)


# -------------------------------------------------------------------------- the words


def test_every_account_event_has_words() -> None:
    """The drawer's *Activity* printed `event.kind` with the underscores taken out."""
    source = (WEB / "features/inventory/accountEvents.ts").read_text(encoding="utf-8")
    table = re.search(r"ACCOUNT_EVENT_WORDS[^=]*= \{(.*?)\n\};", source, re.S)
    assert table is not None, "accountEvents.ts has no ACCOUNT_EVENT_WORDS"
    worded = dict(re.findall(r"^\s+(\w+): \"([^\"]+)\"", table.group(1), re.M))
    for kind in AccountEventKind:
        assert kind.value in worded, f"an account's {kind.value!r} event has no words"
        assert "_" not in worded[kind.value]
    assert set(worded) == {kind.value for kind in AccountEventKind}, "words for no event"

    drawer = (WEB / "features/inventory/AccountDrawer.tsx").read_text(encoding="utf-8")
    assert "accountEventWords(" in drawer
    assert 'event.kind.replace(/_/g, " ")' not in drawer, "the key is still printed as words"
