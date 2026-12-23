"""Who calls a route that no screen calls.

263 routes, and `app/web` asks for most of them. The ones it does not ask for used to be of
two kinds that read the same from the outside: routes meant for somebody else — `start.bat`
asking whether it holds newer code, a script reading `/state` with a key, the upload page —
and work nobody could reach: a sale's receipt, the recovery pass, the weekly clean-up, two
reports. The second kind is how a backend drifts from its interface, one finished feature at
a time, and nothing said which was which (the operator, 2026-11-12: *"frontend backend fully
align each of them?"*).

So every route no screen calls is named here, with whose it is and why no screen needs it.
`tests/test_the_screens_and_the_server_agree.py` holds the list to the code both ways: a new
route with no screen and no entry fails, and an entry a screen has since started calling
fails too. This module is data. Nothing at run time reads it.

The kinds of caller:

* ``launcher`` — `start.bat`, `desktop.bat` and the desktop window, before or around the app.
* ``portal``   — the upload page (`/upload`), which is not part of `app/web`.
* ``program``  — a script or another project holding an API key (**D75**). Reads and exports
  the screens get another way.
* ``kept``     — nothing calls it today. Kept on purpose, and the entry says why; a route that
  is here with no reason left should be deleted, not listed.
* ``alias``    — an old address for a route that has a caller under its new one.
* ``website``  — the sign-in server, sending a browser back to this app (**D128**).
* ``desktop``  — a member's installed app, asking center's server copy as that member, with
  its bound sign-in (**D259**).
"""

from __future__ import annotations

OWNERS: frozenset[str] = frozenset(
    {"launcher", "portal", "program", "kept", "alias", "website", "desktop"}
)

#: Routes declared with ``include_in_schema=False``. OpenAPI is the list the gate reads, and
#: these are not on it, so they are written here by hand — and counted against the source.
HIDDEN_FROM_THE_SCHEMA: dict[tuple[str, str], str] = {
    ("GET", "/system/network-info"): "the older spelling of /system/network/info",
    # H-50 (D233): MCP's transport, JSON-RPC over one address -- not a REST operation.
    ("POST", "/mcp"): "the remote MCP server's messages (Streamable HTTP)",
    ("GET", "/mcp"): "the remote MCP server's stream, which it does not open (405)",
    # D255: the upload page's old address. It drew the page for anybody; it answers a bare 404
    # now, and the page is /upload/<key>, drawn only for a key that opens it.
    ("GET", "/imports/upload"): "the old address of the upload page, which shows nothing now",
}

_SPREADSHEET = (
    "a spreadsheet for a script. Every table on a screen exports the rows it is showing, and "
    "*Export CSV* came off Sales on the operator's word"
)
_SIGN_INS = (
    "everyone's sign-ins in one answer, for a program. The Users page reads one person's "
    "(/users/{id}/login-history) and Account reads your own"
)
_ADD_A_PROXY = (
    "*Add a proxy* came off Connects → Proxy on 2026-10-08, the operator's word (todo.md §8). "
    "The server's half stays: an exit saved before then is still listed, kept and offered"
)
_WINDOW = (
    "*Minimise* and *Maximise* were built for the top bar on 2026-10-18 (todo.md §21) and the "
    "bar does not draw them: it has one window button, *Stop Saba Center*, behind a confirmation"
)

#: (verb, path under /api/v1) → (whose it is, why no screen calls it).
NOT_FOR_SCREENS: dict[tuple[str, str], tuple[str, str]] = {
    # -- a member's own desktop, asking center (D259) ---------------------------------------
    ("POST", "/desktop/connections"): (
        "desktop",
        "the installed app's `bring_connections` asks center for the Telegram and proxy "
        "accounts its member connected there; the PC's Connects screen shows what came of it",
    ),
    ("POST", "/desktop/sellers/{phone}/approve-login"): (
        "desktop",
        "the installed app asks center's session of its member's Telegram account to approve "
        "a QR sign-in of the PC's own, so the account is connected there with no code",
    ),
    # -- an agent with a key (H-50, D233) ----------------------------------------------------
    ("POST", "/mcp"): (
        "program",
        "an MCP client -- an agent with a key of this site -- sends its JSON-RPC messages here; "
        "the screens read the same answers through their own routes",
    ),
    ("GET", "/mcp"): (
        "program",
        "an MCP client may ask for a stream from the server; this one opens none and says so",
    ),
    # -- a program asking a person (D108) -------------------------------------------------
    ("POST", "/approvals/live-run"): (
        "program",
        "a key asks for a live run it cannot start itself. A person has the Sell dialog, "
        "and answers these under Settings → API keys",
    ),
    ("GET", "/approvals/{approval_id}"): (
        "program",
        "the program that asked reads what became of its request. The panel reads the list",
    ),
    # -- one sign-in for both sites (D128) ---------------------------------------------------
    ("GET", "/auth/handoff/callback"): (
        "website",
        "the way back from the sign-in server's authorize: the website sends the browser here "
        "with a code or an error. The gate starts the round at /auth/handoff/start",
    ),
    # -- a desktop signs in through the browser (D210) ---------------------------------------
    ("GET", "/auth/device/callback"): (
        "website",
        "the way back from the website's authorize, in the system browser: it arrives here "
        "with a code or an error, and the window claims the session (/auth/device/claim)",
    ),
    # -- a PIN is required since A3 ---------------------------------------------------------
    ("DELETE", "/auth/screen/pin"): (
        "kept",
        "*Remove it* came off My account → Security on 2026-11-12 (A3): a person chooses a PIN "
        "before the app opens, so a removed one would be asked for again at once. The route "
        "stays for the API and the tests; *Change PIN* is the screen's",
    ),
    # -- the launcher ---------------------------------------------------------------------
    ("GET", "/system/code"): (
        "launcher",
        "start.bat asks whether the running server is the code in its folder, and restarts "
        "it when it is not (:check_code)",
    ),
    ("POST", "/system/window/open"): (
        "launcher",
        "`start.bat open`: the server that is already running opens its own window",
    ),
    ("POST", "/system/shutdown"): (
        "launcher",
        "the installed app's window, as it closes: it asks its server to stop and waits for it "
        "(desktop/stop.cjs, D238)",
    ),
    # -- the upload page ------------------------------------------------------------------
    ("GET", "/imports/upload"): (
        "portal",
        "the old address of the upload page, which drew it for anybody; a bare 404 now (D255). "
        "The page is /upload/<key>, drawn only for a key that opens it",
    ),
    # Resume lookup (D198) for checking how far a ZIP upload got after a dropped connection;
    # the active upload methods (`POST /imports/uploads`, chunks, files, finish, cancel) are now
    # called directly from the web client (`features/imports/uploadPieces.ts`).
    ("GET", "/imports/uploads/{upload_id}"): (
        "portal",
        "the upload page asks how far a delivery got, to resume a ZIP after a dropped line",
    ),
    ("GET", "/imports/key"): (
        "portal",
        "the upload page asks whether the key typed can deliver, before any file is chosen "
        "(D252). The app's own screens sign in as a person and never ask it",
    ),
    # -- a program with a key -------------------------------------------------------------
    ("GET", "/state"): (
        "program",
        "one machine-readable snapshot of everything that matters (§228). The screens read "
        "the parts, each from its own route",
    ),
    ("POST", "/imports/push"): (
        "program",
        "a program delivers pairs as JSON. A person uploads files, on Imports or the portal",
    ),
    ("GET", "/buyers/{key}"): (
        "program",
        "one buyer by its key. The Buyers page reads the list and finds the row in it",
    ),
    ("POST", "/buyers/seed"): (
        "program",
        "the observed buyers in one call — `tgsell buyers --seed` does the same. The Buyers "
        "page adds one at a time, from a template",
    ),
    ("POST", "/ai/ask"): (
        "kept",
        "the assistant's whole answer in one body. Its page asked this way until it drew the "
        "answer as it is written (734ade45), and asks `/ai/ask/stream` now; this is the same "
        "question without the stream, for a path between a person and center that will not "
        "carry one, and it is the door the assistant's own tests ask through",
    ),
    # The report's own dialog links to `/imports/{id}/report.csv` since D264 (*Every row*, when
    # the dialog shows 1,000 rows out of more), so it is a screen's now and is not listed here.
    ("POST", "/imports/preview"): (
        "program",
        "a pre-scan in one request, for a script that waits for the whole answer: what a "
        "folder holds, with nothing copied. The Imports page asked this way until a folder of "
        "40,000 pairs gave no answer; it asks `POST /imports/prescans` and then asks about it "
        "(D264). The answer here is cut to the same size",
    ),
    ("GET", "/sales/export.csv"): ("program", _SPREADSHEET),
    ("GET", "/prices/best"): (
        "program",
        "who pays most for each country, as an answer on its own. The Prices page reads the "
        "whole list and shows the same thing in it",
    ),
    ("GET", "/prices/realtime"): (
        "program",
        "read-only real-time price snapshot across countries for API keys / external programs (D205)",
    ),
    ("GET", "/prices/realtime/{country}"): (
        "program",
        "read-only real-time price lookup for a single country for API keys / external programs (D205)",
    ),
    ("GET", "/prices/realtime/stream"): (
        "program",
        "read-only real-time price SSE stream for API keys / external programs (D205)",
    ),
    ("GET", "/prices/alerts"): (
        "program",
        "the open price alerts as rows. A person meets them as notices on the bell, which "
        "names the alerts under each one",
    ),
    ("POST", "/prices/alerts/{alert_id}/ack"): (
        "program",
        "one alert at a time. Reading a notice on the bell acknowledges every alert under it "
        "together, through /prices/alerts:ack (§259)",
    ),
    ("GET", "/offers"): (
        "program",
        "offers across runs, filtered. The run console reads one run's offers live "
        "(/sell/runs/{id}/live), which is where a person reads them",
    ),
    ("GET", "/offers/{offer_id}/transcript"): (
        "program",
        "one offer's exchange. The run console draws the same words as a chat, from the run "
        "it is showing",
    ),
    ("GET", "/accounts/readiness:summary"): (
        "program",
        "the whole stock in one line, by first blocker. The Dashboard reads /reports/dashboard "
        "and Inventory shows the blocker on each row",
    ),
    ("GET", "/reports/reconciliation"): (
        "program",
        "the books checked against themselves, as three lists of offer ids. A person meets the "
        "same three facts on the bell — by number, each with the screen that settles it",
    ),
    ("GET", "/login-history"): ("program", _SIGN_INS),
    ("GET", "/login-history/stats"): ("program", _SIGN_INS),
    ("GET", "/users/{user_id}/login-stats"): ("program", _SIGN_INS),
    # -- kept, with no caller -------------------------------------------------------------
    ("POST", "/proxies"): ("kept", _ADD_A_PROXY),
    ("POST", "/proxies/test"): ("kept", _ADD_A_PROXY),
    ("POST", "/accounts/reproxy:unreachable"): (
        "kept",
        "the unreachable ladder gives a number a fresh exit by itself, an hour after the miss "
        "(**D43**, **D88**), and a row has *Try a fresh exit*. The button for all of them "
        "came off the bar; the audit trail still names what it did",
    ),
    ("POST", "/system/window/minimize"): ("kept", _WINDOW),
    ("POST", "/system/window/maximize"): ("kept", _WINDOW),
    ("POST", "/system/window/close"): (
        "kept",
        "closes the window and leaves the server running. The top bar's × stops the project "
        "instead (/system/window/stop), behind a confirmation",
    ),
    ("GET", "/system/permissions/workstation"): (
        "kept",
        "*This PC* — what start.bat has set up, and a tool still downloading — came off Device "
        "access on 2026-11-13 (the operator: two boxes, nothing to read). Read-only, and still "
        "the quickest way for support to see what a PC is missing; delete it together with "
        "services/setup_status once nobody reads it by hand",
    ),
    ("POST", "/system/permissions/reset"): (
        "kept",
        "forgets the first-run answers so the permission screen is shown again — a support "
        "step. Account → Device access turns each access on and off without it",
    ),
    # Account Lab's PC launchers (2026-11-25). Account Lab became the site's page at the owner's
    # word ("keep the TG Lab page in center.sabamobela.com only"), and the site's page reads an
    # account's number, login code and 2FA through /accounts. These drive the PC the app runs on
    # -- Telegram Portable, ADB, scrcpy, Explorer, the clipboard, the loopback exit bridge (D94)
    # -- which the site has none of and refuses (`deps.pc_only`), so no screen calls them now.
    # Kept rather than deleted so Account Lab can come back to a PC without being rebuilt.
    ("POST", "/tglab/prepare/portable"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "opened Telegram Portable behind the account's own exit",
    ),
    ("POST", "/tglab/prepare/android"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; set "
        "up Telegram on a phone over ADB behind the account's exit",
    ),
    ("POST", "/tglab/close"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "ended an account's Telegram and its exit bridge",
    ),
    ("GET", "/tglab/clients/{phone}"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "read an account's Telegram and bridge state on this PC",
    ),
    ("POST", "/tglab/clipboard"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; put "
        "a code on this PC's clipboard while the page was behind",
    ),
    ("GET", "/tglab/softwares"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "listed the Telegram, ADB and scrcpy installed on this PC",
    ),
    ("POST", "/tglab/launch/apk"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "showed the Telegram APK in Explorer",
    ),
    ("POST", "/tglab/open-folder"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "opened the tools folder in Explorer",
    ),
    ("POST", "/tglab/open-profile-folder"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "opened an account's Portable profile in Explorer",
    ),
    ("POST", "/tglab/android/scrcpy"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "mirrored a phone's screen with scrcpy",
    ),
    ("POST", "/tglab/android/install-apk"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "installed Telegram on a phone over ADB",
    ),
    ("POST", "/tglab/android/connect"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "pointed ADB at a phone over the network",
    ),
    ("POST", "/tglab/android/input-text"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "typed into the phone's Telegram over ADB",
    ),
    ("GET", "/tglab/android/devices"): (
        "kept",
        "Account Lab's PC launchers, kept since 2026-11-25 when the page became the site's; "
        "listed every phone ADB could see",
    ),
    # -- an old address -------------------------------------------------------------------
    ("GET", "/system/network-info"): (
        "alias",
        "the older spelling of /system/network/info, still answered for a saved link",
    ),
}
