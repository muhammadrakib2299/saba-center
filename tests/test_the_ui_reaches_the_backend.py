"""Every request the web client makes resolves to a real endpoint.

The frontend and the backend are checked by different tools that never look at each other:
`tsc` proves the client is internally consistent and `pytest` proves the server is, and a
client method pointing at a path no route serves passes both. It is only wrong at runtime,
on a screen, in front of the operator.

Two exact checks, in the spirit of `test_docs_match_the_build.py`:

1. every path in `client.ts` matches a route, **with the right verb** — resolved by asking
   Starlette's own matcher, not by comparing strings, so `/accounts/{phone}` versus
   `/accounts/{id}` and trailing-slash and query-string differences cannot produce a wrong
   answer in either direction;
2. every `api.something(...)` a screen calls is defined in `client.ts`.

Both were confirmed to fail before being trusted, by breaking a path and a verb on purpose:
the first version of check 1 stayed green because the SPA fallback route matches every path.

What is deliberately *not* asserted: that every route is reached and every client method is
called. A route can legitimately be reached by `window.open` or an `<img src>` rather than by
`fetch`, and a method may exist for a screen not yet written — so that check can only be
approximate, and an approximate check that cries wolf gets muted.
"""

from __future__ import annotations

import re
from pathlib import Path

from starlette.routing import Match

from app.server.main import create_app

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "app" / "web" / "src"
CLIENT = WEB / "api" / "client.ts"

#: Stands in for an interpolated path segment. Every FastAPI path parameter here compiles to
#: Starlette's default `[^/]+`, so any single segment matches — the types are enforced by
#: pydantic after routing, which is not what this file is about.
SEGMENT = "x"

#: Marks an interpolation while a template literal is being read.
HOLE = "\x00"


def _read_template(src: str, i: int) -> tuple[str, int]:
    """Read the template literal starting at ``src[i] == '`'``.

    Brace-balanced and recursive, because an interpolation may contain a nested template —
    `accountPhotoUrl` has one — and a regex that stops at the first backtick truncates the
    path halfway through.
    """
    out: list[str] = []
    i += 1
    while i < len(src):
        c = src[i]
        if c == "\\":
            out.append(src[i : i + 2])
            i += 2
        elif c == "`":
            return "".join(out), i + 1
        elif c == "$" and src[i + 1 : i + 2] == "{":
            i, depth = i + 2, 1
            while i < len(src) and depth:
                d = src[i]
                if d == "{":
                    depth, i = depth + 1, i + 1
                elif d == "}":
                    depth, i = depth - 1, i + 1
                elif d == "`":
                    _, i = _read_template(src, i)
                elif d in "\"'":
                    quote, i = d, i + 1
                    while i < len(src) and src[i] != quote:
                        i += 2 if src[i] == "\\" else 1
                    i += 1
                else:
                    i += 1
            out.append(HOLE)
        else:
            out.append(c)
            i += 1
    raise AssertionError("client.ts has an unterminated template literal")


def _resolve(raw: str) -> str:
    """Turn a template's text into the path a browser would actually request.

    An interpolation straight after a `/` is a path parameter. One anywhere else is a query
    string being appended — `${qs(params)}` or a conditional `?v=` — and the path ends there.
    """
    if raw.startswith(HOLE):  # `${BASE}/...`, and request() prepends BASE too
        raw = raw[1:]
    out: list[str] = []
    for index, char in enumerate(raw):
        if char == "?":
            break
        if char == HOLE:
            if index and raw[index - 1] == "/":
                out.append(SEGMENT)
                continue
            break
        out.append(char)
    return ("".join(out) or "/").rstrip("/") or "/"


def _api_calls() -> dict[str, tuple[str, str]]:
    """`{name: (verb, path)}` for every entry in `client.ts`'s exported `api` object.

    Entries are split at the two-space indent rather than matched with one greedy regex: the
    greedy version pairs a method's name with the *next* method's path, which is a wrong
    answer dressed as a right one.
    """
    source = CLIENT.read_text(encoding="utf-8")
    body = source[source.index("export const api = {") :]

    chunks: dict[str, str] = {}
    name: str | None = None
    buffer: list[str] = []
    for line in body.splitlines()[1:]:
        opener = re.match(r"^  (\w+):", line)
        if opener:
            if name:
                chunks[name] = "\n".join(buffer)
            name, buffer = opener.group(1), [line]
        elif re.match(r"^\};?$", line):
            break
        elif name:
            buffer.append(line)
    if name:
        chunks[name] = "\n".join(buffer)

    assert len(chunks) > 40, f"only {len(chunks)} api entries parsed — has client.ts moved?"

    calls: dict[str, tuple[str, str]] = {}
    for method_name, chunk in chunks.items():
        # The first path-shaped literal in the entry: a template, or a plain string.
        tick = chunk.find("`")
        quoted = re.search(r'"(/[\w{}\-./:]*)"', chunk)
        raw: str | None = None
        if tick != -1 and (not quoted or tick < quoted.start()):
            raw, _ = _read_template(chunk, tick)
        elif quoted:
            raw = quoted.group(1)
        if raw is None:
            continue

        path = _resolve(raw)
        if not path.startswith("/"):
            continue
        verb = (re.search(r'method:\s*"(\w+)"', chunk) or [None, "GET"])[1]
        calls[method_name] = (verb, path)
    return calls


def test_every_path_the_client_asks_for_is_a_route_that_exists() -> None:
    # Only the API routes are candidates. The SPA fallback is `GET /{full_path:path}`, which
    # matches *everything* — leaving it in made this check pass for any path at all, which
    # was found by breaking a path on purpose and watching the test stay green.
    routes = [r for r in create_app().routes if getattr(r, "path", "").startswith("/api/v1")]
    assert len(routes) > 50, "no API routes found — the prefix has probably changed"
    calls = _api_calls()
    assert len(calls) > 40, "the parser found suspiciously few calls; it has probably drifted"

    wrong_path: list[str] = []
    wrong_verb: list[str] = []
    for name, (verb, path) in sorted(calls.items()):
        scope = {
            "type": "http",
            "method": verb,
            "path": f"/api/v1{path}",
            "path_params": {},
            "root_path": "",
            "headers": [],
        }
        # Match is a plain Enum here, so rank it by value rather than comparing members.
        best = max((route.matches(scope)[0] for route in routes), key=lambda m: m.value)
        if best is Match.FULL:
            continue
        (wrong_verb if best is Match.PARTIAL else wrong_path).append(f"api.{name} -> {verb} {path}")

    assert not wrong_path, (
        f"{len(wrong_path)} client call(s) point at a path no route serves — "
        f"each is a dead control on a screen: {wrong_path}"
    )
    assert not wrong_verb, (
        f"{len(wrong_verb)} client call(s) reach a real path with the wrong verb, "
        f"which is a 405 the operator sees as 'nothing happened': {wrong_verb}"
    )


def test_no_screen_calls_a_client_method_that_does_not_exist() -> None:
    """`api.somethingRenamed(...)` in a `.tsx` is a runtime `undefined is not a function`.

    TypeScript catches this when the screen is type-checked, so this is a backstop rather
    than the first line of defence — but it costs nothing and it runs in CI, which `tsc`
    does not.
    """
    defined = set(_api_calls())
    source = CLIENT.read_text(encoding="utf-8")
    defined |= set(re.findall(r"^  (\w+):", source[source.index("export const api = {") :], re.M))

    missing = sorted(
        {
            match.group(1)
            for screen in WEB.rglob("*.tsx")
            for match in re.finditer(r"\bapi\.(\w+)\s*\(", screen.read_text(encoding="utf-8"))
            if match.group(1) not in defined
        }
    )
    assert not missing, f"screens call api methods that client.ts does not define: {missing}"
