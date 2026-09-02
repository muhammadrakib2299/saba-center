"""Turn one recorded NewOne session into the observation **[Q13]** asks for.

**D20** refuses to automate the mini app until its API is *observed rather than guessed* —
"driving an undocumented API blind, next to a `log_out()`, is precisely the combination this
design exists to prevent". The observation has never been done, so NewOne is the best-paying
buyer for several countries and the only one that cannot be sold to by a run.

This is the half of that job a machine can do. The operator records one sale with the browser's
network log open and exports a HAR; this reads it and writes down what the mini app actually
called, in the order it called it. What comes out is a document to *review*, not code to run —
the `MiniAppAdapter` is written afterwards, from the answer, like every other buyer.

    python scripts/read_miniapp_capture.py newone.har -o docs/capture/newone-miniapp.md

**It never writes a value it was not sure about.** A mini app authenticates with Telegram's
`initData` — a signed blob that is a bearer credential for the session — and the responses carry
balances, order ids and the numbers being sold. So the rule here is the same one
`scan_secrets.py` follows: report the *shape* and the *place*, never the secret. Keys, types,
methods, paths, status codes and call order are kept; values are redacted unless they are short,
non-numeric and look like an enum (`"status": "pending"`), which is the one class that has to
survive for a rulebook to be writable at all.

Standard library only, so it runs anywhere the capture does.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

# --------------------------------------------------------------------- redaction

#: Hosts that are never the buyer's backend. A Telegram mini app loads inside Telegram, so a
#: capture is mostly Telegram's own traffic; keeping it would bury the twenty calls that matter.
NOISE_HOSTS = re.compile(
    r"(^|\.)("
    r"telegram\.org|telegram\.me|t\.me|telesco\.pe|tdesktop\.com|"
    r"google-analytics\.com|googletagmanager\.com|doubleclick\.net|"
    r"gstatic\.com|googleapis\.com|cloudflare\.com|cloudflareinsights\.com|"
    r"sentry\.io|bugsnag\.com|hotjar\.com|facebook\.(com|net)"
    r")$",
    re.I,
)

#: Anything named like this carries a credential, wherever it appears — header, query or body.
SECRET_KEY = re.compile(
    r"init[-_ ]?data|tgWebApp|auth|token|hash|signature|sign|secret|password|passwd|"
    r"session|cookie|bearer|api[-_ ]?key|jwt|otp|code|credential",
    re.I,
)

#: A value that is a secret by its own shape, whatever it is called: long opaque blobs, and
#: anything that looks like a phone number we are selling.
LONG_OPAQUE = re.compile(r"^[A-Za-z0-9_\-+/=%.]{40,}$")
PHONE_LIKE = re.compile(r"(?<!\d)\+?\d{7,15}(?!\d)")

#: The one class of value worth keeping: a short word that names a state. A rulebook cannot be
#: written without knowing that `status` can be `pending`, and `pending` is not a secret.
ENUMISH = re.compile(r"^[a-z][a-z0-9_\- ]{0,23}$", re.I)

REDACTED = "«redacted»"


def looks_secret(key: str, value: Any) -> bool:
    if SECRET_KEY.search(key or ""):
        return True
    return isinstance(value, str) and bool(LONG_OPAQUE.match(value) or PHONE_LIKE.search(value))


def safe_value(key: str, value: Any) -> Any:
    """A value fit to write down, or a note about the one that was not."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        # A number can be a balance or an id. Its *type* is what a schema needs.
        return f"«{type(value).__name__}»"
    if isinstance(value, str):
        if looks_secret(key, value):
            return REDACTED
        return value if ENUMISH.match(value) else f"«str, {len(value)} chars»"
    return value


def shape(value: Any, key: str = "", depth: int = 0) -> Any:
    """The structure of a payload, with every leaf made safe."""
    if depth > 6:
        return "«deep»"
    if isinstance(value, dict):
        return {k: shape(v, k, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        if not value:
            return []
        return (
            [shape(value[0], key, depth + 1), f"«… {len(value)} items»"]
            if len(value) > 1
            else [shape(value[0], key, depth + 1)]
        )
    return safe_value(key, value)


def enum_values(bodies: list[Any]) -> dict[str, list[str]]:
    """Every short, non-secret value a key was ever seen holding.

    The document used to print the *first* response per endpoint, which is one sample of a thing
    whose whole interest is its range: polling an order returns `verifying` and then `paid`, and
    a rulebook is made of exactly that set. One sample loses the terminal state — the
    classifier's most important marker — so the values are unioned across every call instead.
    """
    seen: dict[str, set[str]] = defaultdict(set)

    def walk(node: Any, key: str = "", depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k, depth + 1)
        elif isinstance(node, list):
            for item in node[:20]:
                walk(item, key, depth + 1)
        elif isinstance(node, str) and key and not looks_secret(key, node) and ENUMISH.match(node):
            seen[key].add(node)

    for body in bodies:
        if body is not None:
            walk(body)
    return {k: sorted(v) for k, v in sorted(seen.items()) if v}


#: `/api/orders/8814/status` and `/api/orders/9902/status` are one endpoint.
ID_SEGMENT = re.compile(r"^(\d+|[0-9a-f]{8,}|[A-Za-z0-9_\-]{24,})$")


def generalise(path: str) -> str:
    parts = [("{id}" if ID_SEGMENT.match(p) else p) for p in path.split("/")]
    return "/".join(parts) or "/"


# ------------------------------------------------------------------------ reading


def entries(har: dict) -> list[dict]:
    return list(har.get("log", {}).get("entries", []))


def body_of(message: dict) -> Any:
    """The body of a HAR request/response as a structure, or None.

    JSON first, then form encoding. An undocumented backend is under no obligation to speak
    JSON — plenty of mini apps POST `application/x-www-form-urlencoded` — and a reader that
    only understood JSON would hand back an empty document for exactly the API it was written
    to describe, after the one sale that could have been recorded.
    """
    post = message.get("postData", {}) or {}
    content = message.get("content", {}) or {}
    text = post.get("text") or content.get("text")

    if text:
        with contextlib.suppress(ValueError, TypeError):
            return json.loads(text)

    # HAR gives a parsed form under `params` when it recognised one; fall back to the raw text.
    if post.get("params"):
        return {p.get("name", ""): p.get("value", "") for p in post["params"] if p.get("name")}

    mime = (post.get("mimeType") or content.get("mimeType") or "").lower()
    if text and "form-urlencoded" in mime:
        return {k: (v[0] if v else "") for k, v in parse_qs(text, keep_blank_values=True).items()}
    return None


def auth_carriers(entry: dict) -> list[str]:
    """*Where* the credential rides, which is the one thing an adapter must reproduce."""
    found = []
    for header in entry.get("request", {}).get("headers", []):
        name = header.get("name", "")
        if SECRET_KEY.search(name) or name.lower() in {"authorization", "cookie"}:
            found.append(f"header `{name}`")
    for q in entry.get("request", {}).get("queryString", []):
        if SECRET_KEY.search(q.get("name", "")):
            found.append(f"query `{q.get('name')}`")
    body = body_of(entry.get("request", {}))
    if isinstance(body, dict):
        found += [f"body `{k}`" for k in body if SECRET_KEY.search(k)]
    return sorted(set(found))


def analyse(har: dict, *, host_filter: str | None) -> dict:
    calls: list[dict] = []
    hosts: Counter[str] = Counter()

    for entry in entries(har):
        url = entry.get("request", {}).get("url", "")
        if not url.startswith(("http://", "https://")):
            continue
        split = urlsplit(url)
        host = split.hostname or ""
        if not host:
            continue
        hosts[host] += 1
        if NOISE_HOSTS.search(host):
            continue
        if host_filter and host_filter not in host:
            continue
        # A mini app's API speaks JSON. Images, fonts and the shell HTML are not the protocol.
        mime = (entry.get("response", {}).get("content", {}) or {}).get("mimeType", "")
        req_body = body_of(entry.get("request", {}))
        res_body = body_of(entry.get("response", {}))
        # An API call is one that carried a structure either way, or answered with JSON. Images,
        # fonts and the shell HTML are not the protocol; a form-encoded POST is.
        if "json" not in mime.lower() and req_body is None and res_body is None:
            continue

        calls.append(
            {
                "started": entry.get("startedDateTime", ""),
                "method": entry.get("request", {}).get("method", "?"),
                "host": host,
                "path": generalise(split.path),
                "raw_path": split.path,
                "status": entry.get("response", {}).get("status", 0),
                "auth": auth_carriers(entry),
                "query_keys": sorted(
                    {q.get("name", "") for q in entry.get("request", {}).get("queryString", [])}
                ),
                "request": shape(req_body) if req_body is not None else None,
                "response": shape(res_body) if res_body is not None else None,
                # Kept unredacted *in memory only*, so the value union can be taken over every
                # call rather than the first. Nothing from here is written without passing
                # `looks_secret` and `ENUMISH` first.
                "_raw_request": req_body,
                "_raw_response": res_body,
            }
        )

    calls.sort(key=lambda c: c["started"])
    return {"calls": calls, "hosts": hosts}


# ------------------------------------------------------------------------ writing


def render(result: dict, source: Path) -> str:
    calls = result["calls"]
    hosts = result["hosts"]
    if not calls:
        return (
            "# NewOne mini app — capture read\n\n"
            f"`{source.name}` held no API calls to a non-Telegram host.\n\n"
            "Hosts seen, by request count:\n\n"
            + "\n".join(f"- `{h}` — {n}" for h, n in hosts.most_common(25))
            + "\n\nIf the backend is there, re-run with `--host` to name it.\n"
        )

    by_endpoint: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for call in calls:
        by_endpoint[(call["host"], call["method"], call["path"])].append(call)

    auth = Counter(a for call in calls for a in call["auth"])
    api_hosts = Counter(call["host"] for call in calls)

    out: list[str] = []
    out.append("# NewOne mini app — what one session actually called\n")
    out.append(
        f"Read from `{source.name}` by `scripts/read_miniapp_capture.py` on "
        f"{datetime.now(UTC).strftime('%Y-%m-%d')}. **Values are redacted**; this records the "
        "shape, the order and the place a credential rides, which is what **D20** means by "
        "*observed rather than guessed*.\n"
    )
    # "JSON calls" was wrong the moment form-encoded bodies were understood, and a document that
    # miscounts itself is the first thing a reviewer stops trusting.
    n_calls, n_ends = len(calls), len(by_endpoint)
    out.append(
        f"{n_calls} API call{'s' if n_calls != 1 else ''} across "
        f"{n_ends} endpoint{'s' if n_ends != 1 else ''}.\n"
    )

    out.append("## Backend\n")
    for host, n in api_hosts.most_common():
        out.append(f"- `{host}` — {n} call{'s' if n != 1 else ''}")
    out.append("")

    out.append("## How it authenticates\n")
    if auth:
        for where, n in auth.most_common():
            out.append(f"- {where} — on {n} call{'s' if n != 1 else ''}")
        out.append(
            "\nA Telegram mini app is given `initData` by the client and signs nothing itself, "
            "so whatever carries it above **is** the credential: it is minted per session by "
            "Telegram, it expires, and it cannot be stored in the database as a password would "
            "be. An adapter has to mint one per run through `requestWebView`.\n"
        )
    else:
        out.append("- nothing recognisable — read the raw capture before trusting this.\n")

    out.append("## The calls, in the order they happened\n")
    seen: set[tuple[str, str, str]] = set()
    for call in calls:
        key = (call["host"], call["method"], call["path"])
        marker = " " if key in seen else "*"
        seen.add(key)
        out.append(f"{marker} `{call['method']} {call['path']}` → {call['status']}")
    out.append("\n`*` marks the first time an endpoint appears.\n")

    out.append("## Each endpoint\n")
    for (host, method, path), group in sorted(by_endpoint.items(), key=lambda kv: kv[0][2]):
        out.append(f"### `{method} {path}`\n")
        out.append(f"- host `{host}`, called {len(group)}×")
        statuses = Counter(c["status"] for c in group)
        out.append(f"- status {', '.join(f'{s} ×{n}' for s, n in statuses.most_common())}")
        if group[0]["query_keys"]:
            out.append(f"- query keys: {', '.join(f'`{k}`' for k in group[0]['query_keys'])}")
        if group[0]["auth"]:
            out.append(f"- auth: {', '.join(group[0]['auth'])}")
        values = enum_values(
            [c["_raw_response"] for c in group] + [c["_raw_request"] for c in group]
        )
        if values:
            out.append(
                "- values seen: "
                + " · ".join(f"`{k}` in {{{', '.join(v)}}}" for k, v in values.items())
            )
        for label in ("request", "response"):
            body = next((c[label] for c in group if c[label] is not None), None)
            if body is not None:
                out.append(f"\n**{label}**\n")
                out.append("```json")
                out.append(json.dumps(body, indent=2, ensure_ascii=False)[:2500])
                out.append("```")
        out.append("")

    out.append("## What is still unknown\n")
    out.append(
        "- Whether any of this is stable, or a build hash away from changing.\n"
        "- What the backend does with a *repeated* order, which is the question **B6** asks of "
        "every buyer and the one a capture of a single happy path cannot answer.\n"
        "- What it answers when the number is refused, already sold, or the country is full — "
        "the three replies a rulebook is mostly made of.\n\n"
        "Write the `MiniAppAdapter` against the endpoints above, dry-run it like any other "
        "buyer, and leave `supports_automated_settlement` off until a rehearsal has been read.\n"
    )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    # The document carries arrows and guillemets, and a Windows console is cp1252 by default —
    # which turns a finished report into a traceback at the last line. `serve_demo.py` says the
    # same thing to its streams for the same reason.
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("har", type=Path, help="a .har exported from the browser's network log")
    parser.add_argument("-o", "--out", type=Path, help="write the document here (default: stdout)")
    parser.add_argument("--host", help="only calls whose host contains this")
    parser.add_argument("--hosts", action="store_true", help="just list the hosts seen, and stop")
    args = parser.parse_args(argv)

    if not args.har.exists():
        print(f"no such capture: {args.har}", file=sys.stderr)
        return 2
    try:
        har = json.loads(args.har.read_text(encoding="utf-8", errors="replace"))
    except ValueError as exc:
        print(f"that is not a readable HAR: {exc}", file=sys.stderr)
        return 2

    result = analyse(har, host_filter=args.host)
    if args.hosts:
        for host, n in result["hosts"].most_common():
            flag = "  (ignored as Telegram/CDN)" if NOISE_HOSTS.search(host) else ""
            print(f"{n:6d}  {host}{flag}")
        return 0

    document = render(result, args.har)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
        print(f"wrote {args.out} — read it before anything is built against it.")
    else:
        print(document)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
