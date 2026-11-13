"""A local MCP server: this app's API, as tools an agent can read with (review §7 item 5).

**It is a client of the app, and nothing more.** It holds an API key (**D75**) and asks the
same HTTP doors every other program asks, on this machine. So everything the app already
enforces applies to an agent without a line here: the loopback guard, the key's scopes, the
rule that a key changes nothing a permission does not name (**D106**), the rate limit, and
the audit trail's ``key:<name>``. This file adds no power; it is a translation.

**The tools are written by the API document** (`GET /api/openapi.json`), which says for each
operation its name, what it needs and whether a key may call it (`api/openapi.py`). A tool
is offered when the document says the operation **changes nothing** — a ``GET``, or a
``POST`` that only asks — **a key may call it**, and **its answer has a shape**. Nothing is
listed by hand, so a new read becomes a tool the day its route is written, and a route that
changes something cannot become one by mistake.

One tool is not a read, and is offered only when asked for (``TGSELL_MCP_ALLOW_ASK=1``):
*ask a person for a live run* (**D109**). It starts nothing — a signed-in person answers.

**The key goes to one door.** The address must be this machine; the request goes straight
to it — through no proxy, whatever the environment or Windows' own settings name — and a
redirect is not followed. Each of those is a way a request with a key in it ends up
somewhere it was not sent.

**One request it cannot answer is one error.** The app not running, another program on its
port, a message that is not the protocol's, a failure of this file's own: each is said to
whoever asked, and the next line is still answered. A session is as long as the client's.

**Standard library only.** An MCP client starts this with whatever Python it is pointed at;
it should not need the app's own packages, and the protocol it speaks over stdin and stdout
is small: one JSON-RPC message per line in, one per line out. Nothing but protocol goes to
stdout; what a person might want to read goes to stderr, and the key goes to neither.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TextIO

#: The protocol revisions this server speaks, newest first. A client that asks for one of
#: them gets it; one that asks for anything else is offered the newest, and decides.
#:
#: There are two newer ones, and neither is claimed here. A client offering ``2025-11-25``
#: is answered ``2025-06-18``, which both official client libraries accept. ``2026-07-28``
#: has no handshake at all: a client looking for it asks ``server/discover`` first, is told
#: this server has no such method, and falls back to ``initialize`` — which is why that
#: answer must stay the protocol's own *no such method* (`docs/MCP.md`, what was checked).
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

#: The first tools an agent needs, by operation name: what state the app is in, what is
#: asking for a person, the stock, the prices, the money, the work. ``TGSELL_MCP_TOOLS=all``
#: offers every read there is instead — about a hundred, which is a lot to read before
#: doing anything, and the reason this list exists.
FIRST_TOOLS = (
    "system_state",
    "health",
    "list_notifications",
    "account_stats",
    "list_accounts",
    "get_account",
    "account_readiness",
    "readiness_summary",
    "list_buyers",
    "get_buyer_health",
    "list_prices",
    "best_prices",
    "price_changes",
    "price_alerts",
    "overview",
    "list_sales",
    "summary",
    "list_runs",
    "runs_board",
    "live_run",
    "list_offers",
    "lanes_status",
    "job_status",
    "list_dead_tasks",
    "get_task",
    "list_imports",
    "import_report",
    "list_requests",
    "get_request",
    "dashboard",
)

#: The one tool that is not a read. Offered only when it is asked for.
ASK = "ask_for_live_run"

#: This machine, as a URL may name it.
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})

_PARSE_ERROR, _INVALID_REQUEST, _NO_SUCH_METHOD, _INVALID_PARAMS = -32700, -32600, -32601, -32602
_INTERNAL_ERROR = -32603

#: What an `ask` answers: the status, the content type, and the body as it was sent.
Asked = tuple[int, str, bytes]


class Refused(Exception):
    """This server will not start, or will not make this call. The message says why."""


@dataclass(frozen=True)
class Config:
    """Where the app is, and the key to ask it with."""

    url: str
    key: str = field(repr=False)  # never in a log line, a traceback or a tool's answer
    tools: str = "first"
    allow_ask: bool = False

    def __post_init__(self) -> None:
        parsed = urllib.parse.urlsplit((self.url or "").strip())
        if (
            parsed.scheme not in ("http", "https")
            or (parsed.hostname or "") not in _LOOPBACK
            or "@" in parsed.netloc  # `http://elsewhere@127.0.0.1`: an address is an address
        ):
            raise Refused(
                "TGSELL_URL must be this machine — http://127.0.0.1:<port>. This server "
                "carries an API key, and it sends it nowhere else."
            )
        if not (self.key or "").strip():
            raise Refused(
                "TGSELL_API_KEY is not set. Make a key in the app (Settings → API keys); a "
                "key with no scopes is enough to read."
            )
        object.__setattr__(self, "url", f"{parsed.scheme}://{parsed.netloc}")
        if self.tools not in ("first", "all"):
            raise Refused('TGSELL_MCP_TOOLS is "first" (the default) or "all".')

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        return cls(
            url=env.get("TGSELL_URL", "http://127.0.0.1:8765"),
            key=env.get("TGSELL_API_KEY", ""),
            tools=env.get("TGSELL_MCP_TOOLS", "first").strip().lower() or "first",
            allow_ask=env.get("TGSELL_MCP_ALLOW_ASK", "").strip().lower() in ("1", "true", "yes"),
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is not followed: it is how a request ends up somewhere it was not sent,
    and urllib sends every header along — the key with them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def over_http(config: Config) -> Callable[..., Asked]:
    """Ask the app, on this machine, with the key. The one place a request is made.

    Straight to it. An ordinary request goes through whatever proxy the environment names
    (`HTTP_PROXY`), or Windows' own settings; this one would hand that proxy the key and
    never reach this machine's own port. So: no proxy, and no redirect followed.
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def ask(method: str, path: str, query: dict | None = None, body: Any = None) -> Asked:
        url = config.url + path
        if query:
            url += "?" + urllib.parse.urlencode(query, doseq=True)
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method.upper())
        request.add_header("X-API-Key", config.key)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with opener.open(request, timeout=60) as answer:
                return answer.status, answer.headers.get("content-type", ""), answer.read()
        except urllib.error.HTTPError as refused:
            return refused.code, refused.headers.get("content-type", ""), refused.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError) as gone:
            raise Refused(
                f"The app is not answering at {config.url} ({getattr(gone, 'reason', gone)}). "
                "Start it, then try again."
            ) from None

    return ask


# ------------------------------------------------------------------ tools, from the document


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict
    method: str
    path: str
    in_path: tuple[str, ...]
    in_query: tuple[str, ...]
    takes_body: bool


def _inlined(schema: Any, schemas: dict, seen: tuple[str, ...] = ()) -> Any:
    """A schema with its ``$ref``\\ s written out, so a tool's arguments stand on their own."""
    if isinstance(schema, list):
        return [_inlined(item, schemas, seen) for item in schema]
    if not isinstance(schema, dict):
        return schema
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        name = ref.rsplit("/", 1)[-1]
        if name in seen or name not in schemas:
            return {"type": "object"}  # a shape that contains itself is described no further
        return _inlined(schemas[name], schemas, (*seen, name))
    return {key: _inlined(value, schemas, seen) for key, value in schema.items()}


def _has_a_shape(operation: dict) -> bool:
    """Whether what the operation answers can be handed to an agent: JSON, and described.

    A file, a picture or a stream is documented with an empty schema (the document's own
    known gap), and none of them is an answer to hand over as text.
    """
    for status, response in (operation.get("responses") or {}).items():
        if not str(status).startswith("2"):
            continue
        schema = (response.get("content") or {}).get("application/json", {}).get("schema")
        if schema is None:
            return False
        described = (
            "$ref" in schema
            or schema.get("type")
            or schema.get("items")
            or schema.get("anyOf")
            or schema.get("properties")
        )
        return bool(described)
    return False


def _is_a_read(method: str, operation: dict) -> bool:
    """What the document says: it changes nothing, and a key is let in."""
    asks = method == "get" or bool(operation.get("x-asks-only"))
    return asks and not operation.get("x-person-only") and not operation.get("x-local-only")


def _tool(method: str, path: str, operation: dict, schemas: dict, *, note: str = "") -> Tool:
    properties: dict[str, Any] = {}
    required: list[str] = []
    in_path: list[str] = []
    in_query: list[str] = []
    for parameter in operation.get("parameters") or []:
        where, name = parameter.get("in"), parameter.get("name")
        if where not in ("path", "query") or not name:
            continue  # a header is the server's to send, not the agent's
        described = dict(_inlined(parameter.get("schema") or {}, schemas))
        if parameter.get("description"):
            described["description"] = parameter["description"]
        properties[name] = described
        (in_path if where == "path" else in_query).append(name)
        if where == "path" or parameter.get("required"):
            required.append(name)

    body = ((operation.get("requestBody") or {}).get("content") or {}).get("application/json")
    if body is not None:
        properties["body"] = _inlined(body.get("schema") or {"type": "object"}, schemas)
        required.append("body")

    words = [operation.get("summary") or "", (operation.get("description") or "").strip()]
    needs = operation.get("x-permissions") or []
    if needs:
        words.append(f"Needs a key with: {', '.join(needs)}.")
    if note:
        words.append(note)
    return Tool(
        name=operation["operationId"],
        description="\n\n".join(word for word in words if word)[:1500],
        input_schema={"type": "object", "properties": properties, "required": required},
        method=method.upper(),
        path=path,
        in_path=tuple(in_path),
        in_query=tuple(in_query),
        takes_body=body is not None,
    )


def tools_from(document: dict, *, which: str = "first", allow_ask: bool = False) -> dict[str, Tool]:
    """The tools the API document allows, by name. Nothing here is listed by hand but the
    order of the first ones."""
    schemas = (document.get("components") or {}).get("schemas") or {}
    reads: dict[str, Tool] = {}
    ask: Tool | None = None
    for path, item in (document.get("paths") or {}).items():
        for method, operation in item.items():
            if not isinstance(operation, dict) or "operationId" not in operation:
                continue
            if operation["operationId"] == ASK and method == "post":
                ask = _tool(
                    method,
                    path,
                    operation,
                    schemas,
                    note=(
                        "This does not start anything. It asks a person: the request shows "
                        "in the app, and someone signed in approves or refuses it. Read "
                        "what became of it with get_request."
                    ),
                )
            elif _is_a_read(method, operation) and _has_a_shape(operation):
                reads[operation["operationId"]] = _tool(method, path, operation, schemas)

    if which == "all":
        offered = dict(sorted(reads.items()))
    else:
        offered = {name: reads[name] for name in FIRST_TOOLS if name in reads}
    if allow_ask and ask is not None:
        offered[ask.name] = ask
    return offered


# ------------------------------------------------------------------ the server


class Server:
    """One MCP session: what it offers, and how it answers a message."""

    #: The most text one answer carries. Past it the answer is cut, and says so — an agent
    #: handed two megabytes of accounts has been handed nothing it can use.
    most_text = 60_000

    def __init__(self, config: Config, ask: Callable[..., Asked] | None = None) -> None:
        self.config = config
        self._ask = ask or over_http(config)
        self._tools: dict[str, Tool] | None = None
        self._version = "?"

    # -- the app ---------------------------------------------------------------------------

    def tools(self) -> dict[str, Tool]:
        """Read once, from the app that is running: its document is what it will do."""
        if self._tools is None:
            status, _kind, raw = self._ask("GET", "/api/openapi.json")
            if status != 200:
                raise Refused(f"The app would not give its API document ({status}).")
            try:
                document = json.loads(raw)
            except ValueError:
                document = None
            if not isinstance(document, dict) or not isinstance(document.get("paths"), dict):
                # Another program on that port answers 200 to anything.
                raise Refused(
                    f"What answers at {self.config.url} is not this app: it has no API "
                    "document. Check TGSELL_URL, and that the app is the one running there."
                )
            self._version = str((document.get("info") or {}).get("version") or "?")
            self._tools = tools_from(
                document, which=self.config.tools, allow_ask=self.config.allow_ask
            )
        return self._tools

    def _scrubbed(self, text: str) -> str:
        """The key is in nothing this server says, whatever the app sent back."""
        return text.replace(self.config.key, "«key»") if self.config.key else text

    def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        """Carry out one tool. Returns the text to hand back, and whether it is an error."""
        tool = self.tools().get(name)
        if tool is None:
            return f"There is no tool called {name}. tools/list names the ones there are.", True
        schema = tool.input_schema
        missing = [key for key in schema["required"] if arguments.get(key) is None]
        if missing:
            return f"{name} needs: {', '.join(missing)}.", True
        unknown = sorted(set(arguments) - set(schema["properties"]))
        if unknown:
            return f"{name} does not take: {', '.join(unknown)}.", True

        path = tool.path
        for key in tool.in_path:
            path = path.replace("{" + key + "}", urllib.parse.quote(str(arguments[key]), safe=""))
        query = {key: arguments[key] for key in tool.in_query if arguments.get(key) is not None}
        body = arguments.get("body") if tool.takes_body else None

        status, kind, raw = self._ask(tool.method, path, query, body)
        text = raw.decode("utf-8", errors="replace")
        if 300 <= status < 400:
            text = f"The app answered {name} with a redirect ({status}). This server follows none."
        elif "json" in kind:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            if status >= 400 and isinstance(parsed, dict):
                # The app's own refusal: the code to switch on, then the sentence.
                text = (
                    f"{parsed.get('code', status)}: {parsed.get('detail') or parsed.get('title')}"
                )
            elif parsed is not None:
                text = json.dumps(parsed, indent=2, ensure_ascii=False)
        elif status < 400:
            text = (
                f"{name} answered {kind or 'something that is not JSON'}; it is not carried here."
            )
        if len(text) > self.most_text:
            text = (
                text[: self.most_text]
                + f"\n… cut here: the answer was {len(text):,} characters. Ask for less — a "
                "smaller page, or a filter."
            )
        return self._scrubbed(text), status >= 300

    # -- the protocol ----------------------------------------------------------------------

    def handle(self, message: Any) -> dict | None:
        """Answer one JSON-RPC message. ``None`` for a notification, which gets no answer.

        Whatever goes wrong is an answer to this message and to no other: this never raises.
        """
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, _INVALID_REQUEST, "Not a JSON-RPC 2.0 message.")
        method, ident = message.get("method"), message.get("id")
        if ident is None:
            return None  # a notification: `notifications/initialized`, a cancellation, …
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _error(ident, _INVALID_PARAMS, "params is an object: each one by its name.")
        try:
            return self._answer(method, ident, params)
        except Refused as refused:
            # The app is not there, or is not the app. Said in the protocol's own way: a
            # client checks a `tools/list` answer for a list, and this is not one.
            return _error(ident, _INTERNAL_ERROR, self._scrubbed(str(refused)))
        except Exception as broke:  # this file's own failure: one error, and the session goes on
            print(f"tg-sell mcp: {type(broke).__name__} while answering {method}", file=sys.stderr)
            return _error(
                ident,
                _INTERNAL_ERROR,
                self._scrubbed(
                    f"This server could not answer {method} ({type(broke).__name__}: {broke})."
                ),
            )

    def _answer(self, method: Any, ident: Any, params: dict) -> dict:
        if method == "initialize":
            asked = str(params.get("protocolVersion") or "")
            return _result(
                ident,
                {
                    "protocolVersion": asked
                    if asked in PROTOCOL_VERSIONS
                    else PROTOCOL_VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "tg-sell", "version": self._app_version()},
                    "instructions": (
                        "Saba Center on this machine, to read. Start with system_state: the "
                        "whole installation in one answer, with what is asking for a "
                        "person. These tools change nothing."
                        + (
                            " ask_for_live_run asks a person to start a run; it starts "
                            "nothing by itself."
                            if self.config.allow_ask
                            else ""
                        )
                    ),
                },
            )
        if method == "ping":
            return _result(ident, {})
        if method == "tools/list":
            return _result(
                ident,
                {
                    "tools": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "inputSchema": tool.input_schema,
                        }
                        for tool in self.tools().values()
                    ]
                },
            )
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return _error(ident, _INVALID_PARAMS, "tools/call takes a name and arguments.")
            try:
                text, failed = self.call(name, arguments)
            except Refused as refused:
                # The app is not there: a tool that was called answers as a tool — failed.
                text, failed = self._scrubbed(str(refused)), True
            return _result(ident, {"content": [{"type": "text", "text": text}], "isError": failed})
        return _error(ident, _NO_SUCH_METHOD, f"This server has no method {method!r}.")

    def _app_version(self) -> str:
        try:
            self.tools()
        except Exception:  # the app may not be running yet; say so when a tool is called
            return "?"
        return self._version

    def serve(self, incoming: TextIO, outgoing: TextIO) -> None:
        """One message per line in, one per line out, until the client hangs up."""
        for line in incoming:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                answer: dict | None = _error(None, _PARSE_ERROR, "That line is not JSON.")
            else:
                answer = self.handle(message)
            if answer is not None:
                # One line, whatever is in it: a newline inside would be two messages. And
                # plain ASCII — every other character as its escape, which any JSON reader
                # turns back — so no console's code page can refuse a line.
                outgoing.write(json.dumps(answer) + "\n")
                outgoing.flush()


def _result(ident: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def main(argv: list[str] | None = None) -> int:
    """Start the server on stdin and stdout. What a person should read goes to stderr."""
    # UTF-8 on all three, whatever the console's own code page is: the protocol is JSON, and
    # JSON is UTF-8; a sentence for a person should not arrive as `\u2014`. Bytes that are
    # not text at all are read as a line that is not JSON, and answered as one.
    for stream, errors in (
        (sys.stdin, "replace"),
        (sys.stdout, "backslashreplace"),
        (sys.stderr, "backslashreplace"),
    ):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors=errors)
    try:
        config = Config.from_env()
    except Refused as refused:
        print(f"tg-sell mcp: {refused}", file=sys.stderr)
        return 2
    print(
        f"tg-sell mcp: reading {config.url} · tools: {config.tools}"
        + (" · may ask a person for a live run" if config.allow_ask else ""),
        file=sys.stderr,
    )
    Server(config).serve(sys.stdin, sys.stdout)
    return 0
