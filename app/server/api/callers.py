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
* ``pending``  — no screen *yet*: work that is built and that a person should be able to
  reach. 5c-3 gives each one its screen and this kind goes; the test pins the list so it can
  only shrink.
"""

from __future__ import annotations

OWNERS: frozenset[str] = frozenset({"launcher", "portal", "program", "kept", "alias", "pending"})

#: Routes declared with ``include_in_schema=False``. OpenAPI is the list the gate reads, and
#: these are not on it, so they are written here by hand — and counted against the source.
HIDDEN_FROM_THE_SCHEMA: dict[tuple[str, str], str] = {
    ("GET", "/system/network-info"): "the older spelling of /system/network/info",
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
    "bar does not draw them: it has one window button, *Stop TG Sell*, behind a confirmation"
)

#: (verb, path under /api/v1) → (whose it is, why no screen calls it).
NOT_FOR_SCREENS: dict[tuple[str, str], tuple[str, str]] = {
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
    # -- the upload page ------------------------------------------------------------------
    ("GET", "/imports/upload"): (
        "portal",
        "the upload page asks what it may send, from a device on the WiFi or through the "
        "tunnel. The app's own Imports page posts to the same address and never reads it",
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
    ("GET", "/accounts/export.csv"): ("program", _SPREADSHEET),
    ("GET", "/imports/{import_id}/report.csv"): ("program", _SPREADSHEET),
    ("GET", "/sales/export.csv"): ("program", _SPREADSHEET),
    ("GET", "/prices/best"): (
        "program",
        "who pays most for each country, as an answer on its own. The Prices page reads the "
        "whole list and shows the same thing in it",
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
    ("POST", "/system/permissions/reset"): (
        "kept",
        "forgets the first-run answers so the permission screen is shown again — a support "
        "step. Account → Device access turns each access on and off without it",
    ),
    ("GET", "/tglab/android/devices"): (
        "kept",
        "every device ADB can see. TG Lab reads the one an account is on from that account's "
        "own status (/tglab/clients/{phone})",
    ),
    ("POST", "/tglab/open-folder"): (
        "kept",
        "opens the tools folder in Explorer. TG Lab lists the tools and their state itself, "
        "and start.bat fetches them",
    ),
    # -- no screen yet (5c-3) -------------------------------------------------------------
    ("GET", "/sales/{sale_id}/receipt"): ("pending", "the buyer's own words for a sale; Sales"),
    ("POST", "/sales/{sale_id}/adjust"): ("pending", "correct a sale with a signed row; Sales"),
    ("GET", "/reports/reconciliation"): ("pending", "the books checked against themselves; Sales"),
    ("GET", "/sell/recovery"): ("pending", "what the last recovery pass found; Live runs"),
    ("POST", "/sell/recovery"): ("pending", "run the recovery pass now; Live runs"),
    ("POST", "/cleanup/run"): ("pending", "the seven-day clean-up of sold accounts; Settings"),
    ("GET", "/cleanup/jobs"): ("pending", "the clean-up's past runs; Settings"),
    ("GET", "/cleanup/jobs/{job_id}/logs"): ("pending", "what one clean-up decided; Settings"),
    ("GET", "/archive/{phone}"): ("pending", "what is kept of a cleaned-up account; Settings"),
    ("POST", "/archive/{phone}/restore"): ("pending", "put an archived account back; Settings"),
    ("GET", "/reports/decay"): ("pending", "how fast stock stops being sellable; Dashboard"),
    ("GET", "/reports/otp"): ("pending", "how login codes arrive, per buyer; Dashboard"),
    # -- an old address -------------------------------------------------------------------
    ("GET", "/system/network-info"): (
        "alias",
        "the older spelling of /system/network/info, still answered for a saved link",
    ),
}
