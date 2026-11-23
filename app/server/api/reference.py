"""The API reference at ``/api/docs`` — the OpenAPI document as one page, with no script on it.

**Why not FastAPI's own pages.** Swagger UI (``/api/docs``) and ReDoc (``/redoc``) load their code
from a CDN and start it with an inline script. The content-security policy this app sends on every
response (``SecurityHeaders``, §226) allows neither — ``script-src 'self'`` — so from 2026-09-15
both were a blank page, and *Help → API reference* opened one (todo.md §11, 2026-10-08).
Loosening the policy for them would put third-party code on the origin that holds the operator's
session — and a docs page with *Try it out* is one click from ``POST /sell/runs``. So the same
document is rendered here as plain HTML: read-only, offline, and inside the policy as it stands.

Built from ``app.openapi()`` — the very document ``/api/openapi.json`` serves — so it cannot
describe an API the app does not have. Rendered once per process and kept: the routes do not
change while it runs.
"""

from __future__ import annotations

import html
from collections import defaultdict
from typing import Any

METHODS = ("get", "post", "put", "patch", "delete")

#: The order the screens use, then anything else alphabetically.
TAG_ORDER = (
    "auth",
    "people",
    "inventory",
    "imports",
    "selling",
    "sales",
    "buyers",
    "sellers",
    "ops",
    "settings",
    "api-keys",
)

TAG_TITLES = {
    "auth": "Sign-in, the vault and sessions",
    "people": "People and teams",
    "inventory": "Inventory — the accounts held",
    "imports": "Imports",
    "selling": "Selling — runs, offers and the console",
    "sales": "Sales and the ledger",
    "buyers": "Buyers, markers and prices",
    "sellers": "Connected Telegram accounts",
    "ops": "Operations — proxies, the checklist, the bell, audit, backups",
    "settings": "Site Settings",
    "api-keys": "API keys",
}

_CSS = """
:root { color-scheme: light dark; --paper:#e3eae0; --panel:#f2f5f0; --ink:#1b2620; --muted:#4d5b53;
  --faint:#5c6a62; --line:#c9d3c6; --blue:#2554a8; --good:#1f6b3a; --warn:#8a5a00; --bad:#a3262a; }
@media (prefers-color-scheme: dark) { :root { --paper:#0e1511; --panel:#141c17; --ink:#e4ebe5;
  --muted:#a9b6ad; --faint:#7f8f83; --line:#26322b; --blue:#86acf2; --good:#6fcf8f; --warn:#e8b45c;
  --bad:#f08a8d; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--paper); color:var(--ink);
  font:14px/1.5 "IBM Plex Sans","Segoe UI",system-ui,sans-serif; }
code, .mono { font-family:"IBM Plex Mono",Consolas,ui-monospace,monospace; font-size:12.5px; }
a { color:var(--blue); text-decoration:none; } a:hover { text-decoration:underline; }
.wrap { max-width:1100px; margin:0 auto; padding:24px 20px 64px; }
header h1 { margin:0 0 4px; font-size:22px; }
.lede { color:var(--muted); margin:0 0 16px; }
.panel { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:14px 16px;
  margin:0 0 14px; }
.panel h2 { margin:0 0 8px; font-size:15px; }
.panel ul { margin:0; padding-left:18px; } .panel li { margin:3px 0; }
nav.toc { columns:2; column-gap:28px; } nav.toc a { display:block; padding:2px 0; }
nav.toc .n { color:var(--faint); font-size:12px; }
section.tag > h2 { font-size:17px; margin:28px 0 10px; padding-bottom:6px;
  border-bottom:1px solid var(--line); }
details.op { background:var(--panel); border:1px solid var(--line); border-radius:7px; margin:6px 0; }
details.op > summary { cursor:pointer; list-style:none; padding:7px 10px; display:flex; gap:10px;
  align-items:baseline; }
details.op > summary::-webkit-details-marker { display:none; }
details.op[open] > summary { border-bottom:1px solid var(--line); }
.verb { display:inline-block; min-width:58px; text-align:center; font-weight:700; font-size:11px;
  border-radius:4px; padding:2px 6px; color:#fff; letter-spacing:.04em; }
.get { background:#2f6db3; } .post { background:#1f7a46; } .put, .patch { background:#9a6a00; }
.delete { background:#a3262a; }
.path { font-weight:600; } .sum { color:var(--muted); }
.body { padding:10px 12px 12px; } .desc { white-space:pre-line; color:var(--ink); margin:0 0 10px; }
table { border-collapse:collapse; width:100%; margin:6px 0 10px; font-size:13px; }
th, td { text-align:left; vertical-align:top; padding:4px 8px; border-top:1px solid var(--line); }
th { color:var(--faint); font-weight:600; font-size:12px; text-transform:uppercase;
  letter-spacing:.04em; border-top:none; }
h4 { margin:10px 0 2px; font-size:12px; color:var(--faint); text-transform:uppercase;
  letter-spacing:.05em; }
.req { color:var(--bad); font-weight:600; } .muted { color:var(--muted); }
pre.example { background:var(--paper); border:1px solid var(--line); border-radius:6px;
  padding:8px 10px; overflow-x:auto; margin:6px 0 10px; }
details.schema { border-top:1px solid var(--line); padding:6px 0; }
details.schema > summary { cursor:pointer; font-weight:600; }
"""


def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _anchor(text: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in text).strip("-").lower()


def _type(schema: dict | None) -> str:
    """A schema as a short phrase — a link for a named schema, words for an inline one."""
    if not schema:
        return "any"
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return f'<a href="#schema-{_anchor(name)}" class="mono">{_e(name)}</a>'
    for key in ("anyOf", "oneOf"):
        if key in schema:
            parts = [part for part in schema[key] if part.get("type") != "null"]
            nullable = len(parts) < len(schema[key])
            text = " | ".join(_type(part) for part in parts) or "null"
            return f"{text}{' or null' if nullable else ''}"
    if "allOf" in schema:
        return " & ".join(_type(part) for part in schema["allOf"])
    if "enum" in schema:
        return " · ".join(f"<code>{_e(value)}</code>" for value in schema["enum"])
    kind = schema.get("type")
    if kind == "array":
        return f"array of {_type(schema.get('items'))}"
    if kind == "object" and isinstance(schema.get("additionalProperties"), dict):
        return f"object of {_type(schema['additionalProperties'])}"
    if "const" in schema:
        return f"<code>{_e(schema['const'])}</code>"
    if kind:
        fmt = schema.get("format")
        return _e(f"{kind} ({fmt})" if fmt else kind)
    return "any"


def _body_schema(content: dict | None) -> tuple[str, dict] | None:
    if not content:
        return None
    for media, value in content.items():
        return media, value.get("schema") or {}
    return None


def _operation(method: str, path: str, op: dict) -> str:
    out = [
        f'<details class="op" id="{_e(_anchor(method + "-" + path))}">',
        f'<summary><span class="verb {method}">{method.upper()}</span>'
        f'<span class="path mono">{_e(path)}</span>'
        f'<span class="sum">{_e(op.get("summary") or "")}</span></summary>',
        '<div class="body">',
    ]
    if op.get("description"):
        out.append(f'<p class="desc">{_e(op["description"].strip())}</p>')

    # What the route asks of its caller, as the document carries it (`api/openapi.py`).
    asks: list[str] = []
    if op.get("x-permissions"):
        keys = ", ".join(f'<span class="mono">{_e(key)}</span>' for key in op["x-permissions"])
        asks.append(f"Needs {keys}")
    if op.get("x-permissions-any"):
        keys = ", ".join(f'<span class="mono">{_e(key)}</span>' for key in op["x-permissions-any"])
        asks.append(f"Needs any of {keys}")
    if op.get("x-asks-only"):
        asks.append("Read-only POST")
    if op.get("x-remote-key"):
        asks.append("Remote API key allowed")
    if op.get("x-person-only"):
        asks.append("A person only — not an API key")
    if op.get("x-local-only"):
        asks.append("This machine only")
    if asks:
        out.append(f'<p class="muted">{" · ".join(asks)}</p>')

    params = op.get("parameters") or []
    if params:
        out.append(
            "<h4>Parameters</h4><table><tr><th>Name</th><th>In</th><th>Type</th><th></th></tr>"
        )
        for param in params:
            required = '<span class="req">required</span>' if param.get("required") else ""
            note = _e(param.get("description") or "")
            out.append(
                f'<tr><td class="mono">{_e(param.get("name"))}</td><td>{_e(param.get("in"))}</td>'
                f"<td>{_type(param.get('schema'))}</td><td>{required} {note}</td></tr>"
            )
        out.append("</table>")

    body = op.get("requestBody")
    found = _body_schema((body or {}).get("content"))
    if found:
        media, schema = found
        required = ' <span class="req">required</span>' if body.get("required") else ""
        out.append(
            f'<h4>Body</h4><p>{_type(schema)} <span class="muted">· {_e(media)}</span>{required}</p>'
        )

    responses = op.get("responses") or {}
    if responses:
        out.append("<h4>Responses</h4><table><tr><th>Status</th><th>Body</th><th></th></tr>")
        for status, response in responses.items():
            found = _body_schema(response.get("content"))
            shape = (
                f'{_type(found[1])} <span class="muted">· {_e(found[0])}</span>' if found else ""
            )
            out.append(
                f'<tr><td class="mono">{_e(status)}</td><td>{shape}</td>'
                f'<td class="muted">{_e(response.get("description") or "")}</td></tr>'
            )
        out.append("</table>")
    out.append("</div></details>")
    return "".join(out)


def _schema(name: str, schema: dict) -> str:
    out = [
        f'<details class="schema" id="schema-{_e(_anchor(name))}"><summary class="mono">{_e(name)}</summary>'
    ]
    if schema.get("description"):
        out.append(f'<p class="desc">{_e(schema["description"].strip())}</p>')
    properties = schema.get("properties") or {}
    if properties:
        required = set(schema.get("required") or [])
        out.append("<table><tr><th>Field</th><th>Type</th><th></th></tr>")
        for field, spec in properties.items():
            mark = '<span class="req">required</span> ' if field in required else ""
            note = _e(spec.get("description") or "")
            out.append(
                f'<tr><td class="mono">{_e(field)}</td><td>{_type(spec)}</td><td>{mark}{note}</td></tr>'
            )
        out.append("</table>")
    elif schema:
        out.append(f"<p>{_type(schema)}</p>")
    out.append("</details>")
    return "".join(out)


#: What a partner copies to start (D214). ``$SABA_URL`` and ``$SABA_KEY`` are theirs to set: no
#: address is guessed and no key is ever printed on this page.
_EXAMPLES = (
    (
        "Check the key and read the prices (prices.read)",
        'curl -H "Authorization: Bearer $SABA_KEY" "$SABA_URL/api/v1/prices/realtime"',
    ),
    (
        "Deliver a zip of accounts (imports.run)",
        'curl -H "Authorization: Bearer $SABA_KEY" -F "file=@accounts.zip" '
        '"$SABA_URL/api/v1/imports/upload"',
    ),
)


def _partners(operations: list[tuple[str, str, dict]]) -> str:
    """The panel for a partner holding a key (**D214**): every operation a key may call from
    another machine, as the document marks it (``x-remote-key``, the same rule the door applies,
    ``deps.is_remote_route``), with what each needs and a link to it below; then how to call."""
    remote = sorted(
        (entry for entry in operations if entry[2].get("x-remote-key")),
        key=lambda entry: (entry[1], METHODS.index(entry[0])),
    )
    rows = []
    for method, path, op in remote:
        needs = op.get("x-permissions") or op.get("x-permissions-any") or []
        scope = ", ".join(f'<span class="mono">{_e(key)}</span>' for key in needs) or "any key"
        rows.append(
            f'<tr><td><span class="verb {method}">{method.upper()}</span></td>'
            f'<td><a class="mono" href="#{_e(_anchor(method + "-" + path))}">{_e(path)}</a></td>'
            f'<td>{scope}</td><td class="muted">{_e(op.get("summary") or "")}</td></tr>'
        )
    examples = "".join(
        f'<p class="muted">{_e(title)}</p><pre class="example mono">{_e(command)}</pre>'
        for title, command in _EXAMPLES
    )
    return f"""<div class="panel" id="partners">
<h2>For a partner with an API key</h2>
<p>From another machine a key reaches these {len(remote)} endpoints and nothing else; each needs
the scope named, ticked when the key was made on the <em>API keys</em> page. Set
<code>SABA_URL</code> to this app's address and <code>SABA_KEY</code> to the key you were given.
A refused key answers <code>401</code>; a key without the scope, <code>403</code>.</p>
<table><tr><th></th><th>Endpoint</th><th>Needs</th><th></th></tr>{"".join(rows)}</table>
{examples}
</div>"""


def render(document: dict) -> str:
    """The whole page, from an OpenAPI document."""
    info = document.get("info", {})
    by_tag: dict[str, list[tuple[str, str, dict]]] = defaultdict(list)
    for path, item in document.get("paths", {}).items():
        for method in METHODS:
            op = item.get(method)
            if op is not None:
                by_tag[(op.get("tags") or ["other"])[0]].append((method, path, op))
    tags = [tag for tag in TAG_ORDER if tag in by_tag] + sorted(set(by_tag) - set(TAG_ORDER))
    total = sum(len(ops) for ops in by_tag.values())
    schemas = document.get("components", {}).get("schemas", {})

    toc = "".join(
        f'<a href="#tag-{_e(_anchor(tag))}">{_e(TAG_TITLES.get(tag, tag))} '
        f'<span class="n">{len(by_tag[tag])}</span></a>'
        for tag in tags
    )
    sections = []
    for tag in tags:
        ops = sorted(by_tag[tag], key=lambda entry: (entry[1], METHODS.index(entry[0])))
        sections.append(
            f'<section class="tag" id="tag-{_e(_anchor(tag))}"><h2>{_e(TAG_TITLES.get(tag, tag))}</h2>'
            + "".join(_operation(method, path, op) for method, path, op in ops)
            + "</section>"
        )
    schema_html = "".join(_schema(name, spec) for name, spec in sorted(schemas.items()))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(info.get("title", "API"))} — API reference</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
<header>
<h1>{_e(info.get("title", "API"))} — API reference</h1>
<p class="lede">Version {_e(info.get("version", ""))} · {total} endpoints · {_e(info.get("description", ""))}</p>
</header>
<div class="panel">
<h2>Calling it</h2>
<ul>
<li>Every endpoint is under <code>/api/v1</code>. On a PC it answers loopback only (plus account
delivery and read-only real-time price routes over LAN or a configured tunnel); on a server it
answers signed-in people at the public address and remote API keys on routes marked
<em>Remote API key allowed</em>.</li>
<li><strong>From a program</strong>: an API key minted on the <em>API keys</em> page
(<code>/api-keys</code>), sent as <code>Authorization: Bearer &lt;key&gt;</code> or
<code>X-API-Key: &lt;key&gt;</code> — 120 requests a minute per key. Scopes match permissions:
remote delivery uses <code>imports.run</code> and remote read-only real-time prices
(<code>GET /api/v1/prices/realtime</code>, <code>/prices/realtime/{{country}}</code>, and
<code>/prices/realtime/stream</code>) use <code>prices.read</code>.</li>
<li><strong>From the app's own screens</strong>: the session cookie a sign-in sets, plus
<code>X-Requested-With: tg-sell</code> on anything that changes something.</li>
<li>Mutating endpoints accept an optional <code>Idempotency-Key</code> header so retries are
applied at most once.</li>
<li>Errors are <code>application/problem+json</code>: <code>type</code>, <code>title</code>,
<code>status</code>, <code>detail</code>, and a stable <code>code</code> to switch on.</li>
<li>The same document, machine-readable: <a href="/api/openapi.json" class="mono">/api/openapi.json</a>
(OpenAPI {_e(document.get("openapi", ""))}). This page is read-only on purpose — nothing here can
call an endpoint, and nothing on it loads from anywhere but this app.</li>
</ul>
</div>
{_partners([entry for ops in by_tag.values() for entry in ops])}
<div class="panel"><h2>Contents</h2><nav class="toc"><a href="#partners">For a partner</a>{toc}<a href="#schemas">Schemas
<span class="n">{len(schemas)}</span></a></nav></div>
{"".join(sections)}
<section class="tag" id="schemas"><h2>Schemas</h2>{schema_html}</section>
</div>
</body>
</html>
"""
