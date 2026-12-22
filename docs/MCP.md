# The MCP server — this app, for an agent to read

*Built 2026-11-12 (review §7 item 5, **D110**). Checked with the official MCP client
libraries; not yet opened inside a desktop application. What was and was not checked is at
the end.*

An MCP server lets an AI agent (Claude Desktop, Claude Code, any MCP client) use this app as
a set of tools. This one is **`python -m app.mcp`**. It gives an agent the app to **read** —
the stock, the prices, the sales, the runs, what is asking for a person — and nothing to
change it with.

## What it is, in one paragraph

It is a small program that sits between the agent and the app. It holds an **API key** and
asks the app's own HTTP API, on this machine, exactly as any other program would. So it adds
no power of its own: what it can do is what its key can do, the app refuses it what it
refuses any key, and everything it asks is in the audit trail as `key:<name>`.

## Set it up

1. **Start the app** as usual, and leave it running. The tools are read from the running
   app; a client that starts while the app is off is told so, and most clients do not ask
   again until they are restarted.
2. **Make a key.** On `center.sabamobela.com`, open **API keys** (`/api-keys`) → *New key* (API keys is server-only and its own sidebar page since 2026-11-23; center is closed since 2026-12-22, so no key can be made on screen until a server answers again — `docs/OPERATIONS.md` §13). Tick **nothing**: a key with no scopes
   reads everything the tools need and can change nothing (**D106**). Copy the token; it is
   shown once.
3. **Tell your MCP client to run the server.** Three things: the app's own Python, the
   module, and where this folder is.

In a client that is set up with a JSON file (Claude Desktop's `claude_desktop_config.json`,
and others with the same `mcpServers` shape):

```json
{
  "mcpServers": {
    "saba-center": {
      "command": "C:\\path\\to\\saba-center\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp"],
      "env": {
        "PYTHONPATH": "C:\\path\\to\\saba-center",
        "TGSELL_API_KEY": "tgs_<prefix>_<secret>"
      }
    }
  }
}
```

In Claude Code, one command (all on one line):

```bash
claude mcp add --env TGSELL_API_KEY=<your-tgs-key> --env PYTHONPATH=C:\path\to\saba-center --transport stdio saba-center -- C:\path\to\saba-center\.venv\Scripts\python.exe -m app.mcp
```

Put the token you copied where it says `tgs_…` or `your-key-here`. `PYTHONPATH` is how the
server is found: it does not matter which folder the client starts it in. The server needs nothing but Python's standard library (3.11 or newer); the app's own
Python in `.venv` is the one that is certainly there.

**Keep the key out of this folder.** Both ways above store it in the client's own settings,
outside the project. A settings file *inside* the project (`.mcp.json`) is ignored by git,
and `scripts/scan_secrets.py` refuses a commit with one of this app's keys anywhere in it —
but the simple rule is not to write it here at all. A key that got out is revoked in
**API keys** (`/api-keys`) on `center.sabamobela.com`.

| Setting | Default | What it does |
|---|---|---|
| `TGSELL_API_KEY` | — | The key. Required. |
| `PYTHONPATH` | — | The project folder. How Python finds `app.mcp`. |
| `TGSELL_URL` | `http://127.0.0.1:8765` | Where the app is. **Must be this machine** — the server refuses anything else. Change it only if the app runs on another port. |
| `TGSELL_MCP_TOOLS` | `first` | `first`: thirty tools, the ones an agent needs first. `all`: every read the API has (100+ endpoints across inventory/facets, prices/realtime, hub, ai, etc.). |
| `TGSELL_MCP_ALLOW_ASK` | off | `1` adds one tool, `ask_for_live_run`. See below. |

## The tools

**The tools are the API's own read operations**, under the API's own names
(`docs/API.md`, `/api/docs` in the app). Nothing is listed by hand: the server reads the API
document from the running app and offers an operation when the document says it **changes
nothing** (a `GET`, or a `POST` that only asks a question), **a key may call it**, and **its
answer has a shape**. A file, a picture and the live stream are not offered.

Start with **`system_state`**: the whole installation in one answer — what the app will and
will not do right now, the stock, the money, the work, and what is asking for a person.

The first thirty: `system_state` · `health` · `list_notifications` · `account_stats` ·
`list_accounts` · `get_account` · `account_readiness` · `readiness_summary` · `list_buyers`
· `get_buyer_health` · `list_prices` · `best_prices` · `price_changes` · `price_alerts` ·
`overview` (the sell matrix) · `list_sales` · `summary` (of sales) · `list_runs` ·
`runs_board` · `live_run` · `list_offers` · `lanes_status` · `job_status` ·
`list_dead_tasks` · `get_task` · `list_imports` · `import_report` · `list_requests` ·
`get_request` · `dashboard`.

An answer is the app's own JSON. A refusal comes back as an error with the app's own code
and sentence (`resource.not_found: No task with id 9.`). An answer over 60,000 characters is
cut and says so — ask for a smaller page.

## The one tool that is not a read

With `TGSELL_MCP_ALLOW_ASK=1`, and a key that holds `sell.run`, there is one more:
**`ask_for_live_run`**. It does **not** start a run. It asks a person: the request appears
on the bell and under **API keys** (`/api-keys`), and someone signed in approves it — typing the
buyer's name — or refuses it (**D109**). The agent reads what became of it with
`get_request`.

There is no tool that starts a live run, signs an account out, reveals a secret, or changes
a setting, and none can be added by configuration: the app refuses a key all four
(**D106**, **D108**).

## Where the key goes

To the app on this machine, and nowhere else:

- `TGSELL_URL` must be `127.0.0.1`, `localhost` or `::1`, or the server does not start.
- The request goes **straight there, through no proxy** — whatever `HTTP_PROXY` or Windows'
  own proxy settings say. A proxy would be handed the key, and could not reach this
  machine's own port anyway.
- **A redirect is not followed.** It comes back as an error.
- The key is in no answer the server gives and no line it writes to its log.

It is still in your MCP client's settings. Treat that file as you treat the key.

## When something is wrong

| The agent, or the client's log, says | What it means |
|---|---|
| `The app is not answering at http://127.0.0.1:8765 … Start it, then try again.` | The app is not running, or runs on another port (`TGSELL_URL`). Start it; if the client shows no tools, restart the client. |
| `What answers at … is not this app` | Another program has that port. |
| `TGSELL_URL must be this machine` · `TGSELL_API_KEY is not set` | The server did not start: the setting named is wrong or missing. |
| `No module named 'app'` | `PYTHONPATH` is missing or is not the project folder. |
| `auth.api_key: That API key is not valid, or has been revoked.` on every call | As it says. The tools are still listed — the list needs no key. Make a new key. |
| A tool the app has is not offered | Restart the client: the API document is read once, the first time the server reaches the app. |

## What was checked, and what was not

**Checked** (2026-11-12, on Linux, against a running app with a key that holds no scopes):

- By the test suite (`tests/test_the_mcp_server_only_reads.py`): every rule on this page,
  including the server run as a real program on its own stdin and stdout.
- **With the official MCP client libraries** — the Python SDK 2.3.0 and the TypeScript SDK
  1.32.2, which is what client applications are built on. Each started the server as a
  client would (another folder, `PYTHONPATH` saying where this one is), connected, listed
  the thirty tools, called `system_state`, `list_accounts` and `get_task`, and was given the
  errors above for a missing task, a tool that is not offered, and an app that is not
  running. Both check every answer against the protocol's own shapes.
- Under Python 3.11, 3.12 and 3.13, with a dead proxy set in the environment.

**Not checked:**

- **Inside a desktop application** (Claude Desktop, Claude Code): the libraries they are
  built on were used, the applications were not. The first person to add it should see
  thirty tools and get an answer from `system_state`.
- **On Windows.** Every check was on Linux. The paths in the examples above are the shape,
  not something that was run.
- **The protocol's newest revisions.** The server speaks `2025-06-18`, `2025-03-26` and
  `2024-11-05`. A client offering `2025-11-25` is answered `2025-06-18`, and both libraries
  accept that. Revision `2026-07-28` has no handshake; the Python SDK's client asks for it
  first, is told this server has no such method, and falls back — a client that *only*
  speaks that revision will not connect. (This is what the SDKs' own code says; the
  specification site could not be reached from where this was built.)

## The remote server, on center.sabamobela.com (H-50, D233)

*Closed with its server since 2026-12-22 (`docs/OPERATIONS.md` §13); what follows is how it works
when center answers.*

*Built 2026-11-25.* The same idea, without running anything on the agent's PC: an MCP server
inside center itself, at **`https://center.sabamobela.com/api/v1/mcp`** (Streamable HTTP,
protocol 2025-06-18; one request, one JSON answer).

- **Connect with a key of the site.** On `center.sabamobela.com`: open **API keys** (`/api-keys`) → *New
  key*. A key with no scopes reads the stock, the sales, the prices, the runs, the imports, an
  account, the attention list and the sellers; tick **See everyone's history** (`audit.read`)
  for the activity log and **See the hub** (`hub.read`) for the fleet. The key goes in the
  `Authorization: Bearer` header -- never in the address.
- **The tools are the assistant's** (D221): read-only, each offered only when the key's
  permissions open the screen that makes the same read, every answer cleaned of secrets and
  numbers masked. Nothing changes anything; no file, key or secret is ever returned.
- **Not from a browser.** A cookie is not a key: a signed-in browser is refused, and so is a
  request whose `Origin` is another site's.

In Claude Code:

```
claude mcp add --transport http saba-center https://center.sabamobela.com/api/v1/mcp \
  --header "Authorization: Bearer tgs_<prefix>_<secret>"
```

In a client set up with JSON, an entry of type `http` with that URL and that header.

**Next (D194's second stage):** sign-in through sabamobela.com (OAuth), so a person connects an
agent -- claude.ai's connectors among them -- without handing it a key.
