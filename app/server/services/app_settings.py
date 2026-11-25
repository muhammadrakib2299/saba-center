"""Operator-changeable settings, held in the database.

The code's defaults are the **initial** configuration. This module is the **running** one,
and there is no file between them (**D101**): where this module's older sentences say
``.env``, read *the process environment, or the code's default*.

Every value here already existed as a field on :class:`app.server.config.Settings`, read
once at process start. That is the property ``docs/env.md`` names as the flaw in safe mode:

    It is read **once, at startup**, which is the property that makes it easy to leave off
    by accident: the machine that sold something last week is still unguarded today.

So each key in :data:`DEFINITIONS` gets an optional override row in the existing ``settings``
table, and the resolution order is **database, then ``.env``, then the code's default**. An
untouched installation behaves exactly as before — there is no row, so the environment still
decides — and the Site Settings page can change any of them without an edit and a restart.

Three rules this module exists to keep:

* **One configuration system, not two.** The overrides live in ``SettingRow``, the same table
  that already holds the wrapped vault key, the 2FA enrolment and every job's clock. There is
  no second file, no second loader, and :func:`value` is the only reader.
* **Secrets are not settings.** Only keys in :data:`DEFINITIONS` can be read or written
  through this module, and nothing secret is in it. The kookeey pair, the seller api hash and
  the development passphrase have no definition, so the API cannot name them — a denylist
  that cannot be got round by spelling, because it is an allow-list. ``tests`` assert it.
* **A change is an event.** Every write goes through :func:`set_value`, which records an
  audit row in the same transaction as the change, so "who turned the guard off, and when"
  is answerable from the Activity page rather than from memory.

The cache is what makes this affordable in the hot paths. ``safety.active()`` is asked before
every sign-out and ``stale_before()`` on most inventory reads; neither should mean a query.
Values are held for :data:`CACHE_TTL` seconds and refreshed on demand, and :func:`set_value`
updates the cache in place so a toggle is visible to the very next read in this process.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import NotFoundError, ValidationError
from ..infra.logging import get_logger
from ..infra.models import SettingRow
from . import audit

log = get_logger("app_settings")

#: Every override row is namespaced. ``job.last_run.*``, ``twofa`` and the wrapped vault key
#: share this table; a prefix keeps a settings key from ever colliding with one of them.
PREFIX = "config."

#: How long a resolved value is trusted before the table is read again. Short enough that a
#: change made by the CLI — a different process, with its own cache — is picked up while the
#: operator is still looking at the screen, long enough that a burst of guard checks during a
#: run is one query rather than hundreds.
CACHE_TTL = 2.0

#: ``path`` is a folder on this machine: a whole path, proved writable at the moment it is
#: chosen (:func:`set_value`), so a typo is refused on the page and not found out an hour
#: later by a backup that did not arrive.
Kind = Literal["bool", "int", "float", "path"]
Section = Literal["safety", "selling", "prices", "security", "backup", "workers"]


@dataclass(frozen=True, slots=True)
class Definition:
    """One operator-changeable setting.

    ``key`` is the field name on :class:`Settings`, so the ``.env`` default is found by
    attribute lookup and the two can never drift apart under a rename.
    """

    key: str
    kind: Kind
    section: Section
    label: str
    description: str
    #: Shown beside the value so the operator can find the same setting in ``.env``.
    env_var: str
    minimum: float | None = None
    maximum: float | None = None
    #: Appended to a number in the UI ("seconds", "days"). Empty for a switch.
    unit: str = ""
    #: True when turning this **off** removes a protection. The UI confirms before it does.
    danger_off: bool = False
    #: True when the running process cannot honour a change until it restarts.
    restart_required: bool = False
    #: True when only the owner may change it at all — not only switch it off. The route
    #: asks for the owner-only ``safety.override`` (``api/routes/site_settings``).
    owner_only: bool = False
    #: True for a setting of the Windows PC the app is installed on: how ``start.bat`` starts
    #: it, which disk the backups go to. The copy on a server (**D125**) has neither, so there
    #: the setting is not listed, not changed, and always its default (the owner, 2026-11-19,
    #: of the site's settings: "keep only those we need").
    pc_only: bool = False
    #: True for a setting only ``start.bat`` reads, before the app runs. The installed app is
    #: started by its own shell and has no ``start.bat`` (**D237**), so there too the setting is
    #: not listed, not changed, and always its default: a switch there would change nothing.
    launcher_only: bool = False


DEFINITIONS: tuple[Definition, ...] = (
    # ---------------------------------------------------------------- safety
    Definition(
        key="safe_mode",
        kind="bool",
        section="safety",
        label="Safety guard",
        description=(
            "While on, no code path can sign an account out except a sale you confirmed — a "
            "hand-sale, or a live run whose buyer name you typed — and only for those accounts "
            "while they sell. Turning it off removes the guard for everything, permanently, "
            "until it is turned back on."
        ),
        env_var="TGSELL_SAFE_MODE",
        danger_off=True,
    ),
    Definition(
        key="otp_submit_delay_seconds",
        kind="float",
        section="safety",
        label="Hold a login code before sending",
        description=(
            "How long a login code is held after it arrives, before it goes to the buyer. A "
            "code not yet submitted is an account not yet handed over, so a stop landing "
            "inside this window still stops the hand-over. 0 sends immediately."
        ),
        env_var="TGSELL_OTP_SUBMIT_DELAY_SECONDS",
        minimum=0.0,
        maximum=60.0,
        unit="seconds",
    ),
    Definition(
        key="verification_stale_days",
        kind="int",
        section="safety",
        label="Treat a verification as stale after",
        description=(
            "An account verified longer ago than this reads as stale, and selling declines to "
            "offer it until it has been proved again."
        ),
        env_var="TGSELL_VERIFICATION_STALE_DAYS",
        minimum=1,
        maximum=365,
        unit="days",
    ),
    # -------------------------------------------------------------- security
    Definition(
        key="session_ttl_minutes",
        kind="int",
        section="security",
        label="Sign out an idle session after",
        description=(
            "How long a session lasts when nothing is asked of it. Every request you make "
            "renews it; left alone this long it ends and the vault shuts. A sign-in you asked "
            "to be kept comes back with your PIN; any other signs in again."
        ),
        env_var="TGSELL_SESSION_TTL_MINUTES",
        minimum=5,
        maximum=1440,
        unit="minutes",
    ),
    Definition(
        key="kept_sign_in_days",
        kind="int",
        section="security",
        label="Keep a sign-in for",
        description=(
            "How long Keep me signed in lasts on this PC, counted from the sign-in that gave "
            "the password and the authenticator code. Until then, opening the app asks for "
            "your PIN; after it, for all three again. Signing out ends it at once. A change "
            "applies to sign-ins kept from now on."
        ),
        env_var="TGSELL_KEPT_SIGN_IN_DAYS",
        minimum=1,
        maximum=90,
        unit="days",
        # The copy on a server keeps no sign-in: the website vouches for a browser there.
        pc_only=True,
    ),
    Definition(
        key="login_max_failures",
        kind="int",
        section="security",
        label="Lock a sign-in after",
        description=(
            "Wrong passwords tolerated for one name, or from one address, before sign-in is "
            "refused for the lockout period below. Refused attempts are written down as "
            "locked, without the password being checked."
        ),
        env_var="TGSELL_LOGIN_MAX_FAILURES",
        minimum=3,
        maximum=20,
        unit="attempts",
    ),
    Definition(
        key="login_lockout_minutes",
        kind="int",
        section="security",
        label="Keep it locked for",
        description=(
            "How long a locked name or address stays refused, and how far back the failures "
            "are counted. A person's own lockout survives a restart."
        ),
        env_var="TGSELL_LOGIN_LOCKOUT_MINUTES",
        minimum=1,
        maximum=1440,
        unit="minutes",
    ),
    Definition(
        key="login_history_days",
        kind="int",
        section="security",
        label="Keep sign-in history for",
        description=(
            "How long each sign-in attempt stays on record. The totals on a person's account "
            "are kept for ever; this only prunes the per-attempt rows."
        ),
        env_var="TGSELL_LOGIN_HISTORY_DAYS",
        minimum=30,
        maximum=3650,
        unit="days",
    ),
    Definition(
        key="run_as_admin",
        kind="bool",
        section="security",
        label="Start with Administrator rights",
        description=(
            "When start.bat is clicked, ask Windows for Administrator rights first — one "
            "Windows prompt — so Account Lab and the device controls have full access from the "
            "start. Off starts with standard rights, and Account → Device Access → Restart as "
            "Administrator asks when you want them. Read by start.bat at the next start."
        ),
        env_var="TGSELL_RUN_AS_ADMIN",
        restart_required=True,
        # Windows asks, and start.bat reads the answer: a server has neither, and the installed
        # app, which its own shell starts, has no start.bat.
        pc_only=True,
        launcher_only=True,
    ),
    # ---------------------------------------------------------------- backup
    Definition(
        key="backup_daily_enabled",
        kind="bool",
        section="backup",
        label="Daily backup",
        description=(
            "Run the encrypted database and vault snapshot once a day. It is skipped and "
            "reported — never written in plaintext — while the vault is locked."
        ),
        env_var="TGSELL_BACKUP_DAILY_ENABLED",
        danger_off=True,
    ),
    Definition(
        key="backups_dir",
        kind="path",
        section="backup",
        label="Backup folder",
        description=(
            "Where each backup set is written: the encrypted database, the encrypted vault "
            "archive and the key file that opens them. On the disk it copies, a backup "
            "covers a deleted row and nothing else — choose a folder on a second disk. The "
            "folder is checked when you choose it. If the disk is later unplugged, backups "
            "are skipped and the bell says so. Guard the folder as you guard this PC."
        ),
        env_var="TGSELL_BACKUPS_DIR",
        owner_only=True,
        # A second disk is a PC's. The copy on a server writes to one volume and to nothing
        # else of its container (`deploy/docker-compose.yml`): the only other folder that
        # would pass the check there is /tmp, which is memory and is gone at the next start.
        pc_only=True,
    ),
    Definition(
        key="backup_keep",
        kind="int",
        section="backup",
        label="Keep the newest",
        description=(
            "How many of each artefact — database and vault — survive a prune. Older ones are "
            "deleted after each successful backup. Read together with the interval: this many "
            "hourly snapshots is how far back you can restore."
        ),
        env_var="TGSELL_BACKUP_KEEP",
        minimum=1,
        maximum=2000,
        unit="of each",
    ),
    Definition(
        key="retention_days",
        kind="int",
        section="backup",
        label="Shred a revoked session after",
        description=(
            "How long the copy of a sold account's session is kept before it is shredded "
            "(B22). It exists so a disputed sale can be proved; it is a live credential until "
            "it is destroyed."
        ),
        env_var="TGSELL_RETENTION_DAYS",
        minimum=1,
        maximum=3650,
        unit="days",
    ),
    # ---------------------------------------------------------------- selling
    Definition(
        key="sole_possession_before_handover",
        kind="bool",
        section="selling",
        label="Sign other devices out before a hand-over",
        description=(
            "Right before a number goes to a buyer, sign every other device out of the account "
            "from the account's own connection and check it is alone. A buyer that finds "
            "another device refuses to pay and waits a day (TG GET). Off means shared "
            "accounts are only reported, never cleared."
        ),
        env_var="TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER",
    ),
    Definition(
        key="backup_interval_seconds",
        kind="int",
        section="backup",
        label="Back up every",
        description=(
            "How often the encrypted database and vault snapshot is taken. This is the app's "
            "recovery point: a disk failure loses at most this much. Hourly by default, because "
            "the sales ledger is the one thing here that cannot be reconstructed."
        ),
        env_var="TGSELL_BACKUP_INTERVAL_SECONDS",
        minimum=300,
        maximum=604800,
        unit="seconds",
    ),
    Definition(
        key="clear_cloud_passwords_automatically",
        kind="bool",
        section="selling",
        label="Clear a cloud password nobody here holds",
        description=(
            "When Telegram says an account has a two-step password the delivery never supplied, "
            "start Telegram's own seven-day removal for it without being asked (D59). The "
            "account parks under 2FA Waiting with the date, is asked again on the day, and comes "
            "back to Active Stock re-verified. Off leaves it in 2FA Waiting for a person to "
            "start by hand. It never touches a password this app does hold."
        ),
        env_var="TGSELL_CLEAR_CLOUD_PASSWORDS_AUTOMATICALLY",
    ),
    Definition(
        key="clear_new_stock_automatically",
        kind="bool",
        section="selling",
        label="Clear an account as it joins Active Stock",
        description=(
            "Clear all data — photos, the last name and bio, the username, contacts, drafts, "
            "chats and the block list, at Telegram — for every account that reaches Active "
            "Stock and has not been cleared here before, and send nothing to a buyer until its "
            "clear has run. It stays signed in; it is not a sign-out. Off leaves clearing to "
            "you, one account or one selection at a time. A number back from 2FA Waiting is "
            "cleared on Telegram's ok either way."
        ),
        env_var="TGSELL_CLEAR_NEW_STOCK_AUTOMATICALLY",
    ),
    Definition(
        key="sign_out_other_devices_during_runs",
        kind="bool",
        section="selling",
        label="Let an automated run sign other devices out",
        description=(
            "Off: an automated run hands the number over as it is, and only our own session is "
            "signed out — at settlement, as it always is. On: the run also signs out anyone "
            "else logged into the account first, the way the sell-by-hand drawer does. Off by "
            "default because a run does this unattended across hundreds of numbers, and a "
            "buyer refusing a shared number costs only the offer while a sign-out cannot be "
            "undone."
        ),
        env_var="TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS",
    ),
    Definition(
        key="offer_shared_accounts",
        kind="bool",
        section="selling",
        label="Hand over an account that is still shared",
        description=(
            "When the other devices cannot be signed out — Telegram refuses it from a session "
            "under a day old — still send the number to a buyer that requires sole possession. "
            "Off parks the account as Waiting until the day is up, which is when the buyer's "
            "own session could take it anyway."
        ),
        env_var="TGSELL_OFFER_SHARED_ACCOUNTS",
    ),
    # ---------------------------------------------------------------- prices
    Definition(
        key="price_channel_seconds",
        kind="int",
        section="prices",
        label="Read the price channels every",
        description=(
            "How often each buyer's price channel is read for new posts. A channel post is "
            "live, so this is the pace the matrix moves at; the live feed tells the browser "
            "the moment a read finds a change."
        ),
        env_var="TGSELL_PRICE_CHANNEL_SECONDS",
        minimum=30,
        maximum=3600,
        unit="seconds",
    ),
    Definition(
        key="price_refresh_seconds",
        kind="int",
        section="prices",
        label="Ask each buyer's bot every",
        description=(
            "How often /list and /cap are sent to each buyer's bot. A bot answer is the "
            "buyer's whole list and outranks its channel (D26); it costs a message per buyer, "
            "so hourly is the usual pace. A price older than three of these reads as stale."
        ),
        env_var="TGSELL_PRICE_REFRESH_SECONDS",
        minimum=300,
        maximum=86400,
        unit="seconds",
    ),
    Definition(
        key="price_drop_alert_percent",
        kind="float",
        section="prices",
        label="Alert when a price falls by",
        description=(
            "A payout dropping by at least this much in one update raises a price alert, "
            "which the Dashboard and the bell show until it is acknowledged."
        ),
        env_var="TGSELL_PRICE_DROP_ALERT_PERCENT",
        minimum=5,
        maximum=90,
        unit="%",
    ),
    Definition(
        key="buyer_history_seconds",
        kind="int",
        section="prices",
        label="Read the buyers' chats every",
        description=(
            "How often each connected account's buyer conversations are brought up to date — "
            "the receipts, credits and refusals that verify a sale or hand an account back. "
            "Was six hours; a credit the buyer sent five minutes ago is on the Sales page "
            "within five more, and the Buyer history tab follows."
        ),
        env_var="TGSELL_BUYER_HISTORY_SECONDS",
        minimum=60,
        maximum=21600,
        unit="seconds",
    ),
    # ---------------------------------------------------------------- workers (D74)
    #
    # One width per lane. These are the only settings on this page that change what the
    # machine *does at once* rather than how often it does it, so each description says what
    # the number is bounded by in reality — a width the hardware or Telegram will not honour
    # is a number that lies on a screen.
    Definition(
        key="lane_interactive_width",
        kind="int",
        section="workers",
        label="Work you are standing over",
        description=(
            "How many login codes, settlements and hand-typed exits may run at once. These "
            "have their own slots so a click is never behind a sweep."
        ),
        env_var="TGSELL_LANE_INTERACTIVE_WIDTH",
        minimum=1,
        maximum=8,
        unit="at once",
    ),
    Definition(
        key="lane_sell_width",
        kind="int",
        section="workers",
        label="Selling",
        description=(
            "How many runs and hand-sale watches may go at once. A run also needs a "
            "connected Telegram account nobody else is using, so the real number is this or "
            "the number of free accounts, whichever is smaller — the Lanes panel says which "
            "is binding."
        ),
        env_var="TGSELL_LANE_SELL_WIDTH",
        minimum=1,
        maximum=16,
        unit="at once",
    ),
    Definition(
        key="lane_import_width",
        kind="int",
        section="workers",
        label="Imports",
        description=(
            "How many folders may be taken delivery of at once. One at a time is the "
            "default. With more, a number that is in two of the folders is taken by one "
            "import and found already held by the other."
        ),
        env_var="TGSELL_LANE_IMPORT_WIDTH",
        minimum=1,
        maximum=4,
        unit="at once",
    ),
    Definition(
        key="verify_concurrency",
        kind="int",
        section="workers",
        label="Proving stock",
        description=(
            "How many accounts prove their sign-in at once. This is the queue's bulk — a "
            "thousand-account import queues a thousand of these — and it is also the "
            "installation's flood-risk knob, because every account shares one api_id. A "
            "flood wait halves this by itself and widens it back a slot at a time."
        ),
        env_var="TGSELL_VERIFY_CONCURRENCY",
        minimum=1,
        maximum=16,
        unit="at once",
    ),
    Definition(
        key="lane_sync_width",
        kind="int",
        section="workers",
        label="Reading the buyers",
        description=(
            "How many price passes, buyer-book reads and record top-ups may run at once. "
            "These speak through your own connected accounts; two on one account would be "
            "two clients on one session file, so raise this only with several connected."
        ),
        env_var="TGSELL_LANE_SYNC_WIDTH",
        minimum=1,
        maximum=8,
        unit="at once",
    ),
    Definition(
        key="lane_maintenance_width",
        kind="int",
        section="workers",
        label="Housekeeping",
        description=(
            "Sweeps, the exit probe and the reconcilers. The reconcilers rewrite the ledger, "
            "so one at a time is the honest setting."
        ),
        env_var="TGSELL_LANE_MAINTENANCE_WIDTH",
        minimum=1,
        maximum=4,
        unit="at once",
    ),
    Definition(
        key="verify_per_exit",
        kind="int",
        section="workers",
        label="Dials through one exit",
        description=(
            "The most accounts dialled through the same exit at the same time. Usually does "
            "nothing — each account has its own — and it matters on a delivery where several "
            "numbers arrived behind one IP, which is where simultaneous connections get an "
            "exit throttled."
        ),
        env_var="TGSELL_VERIFY_PER_EXIT",
        minimum=1,
        maximum=8,
        unit="at once",
    ),
    Definition(
        key="import_deliveries_automatically",
        kind="bool",
        section="workers",
        # D216: the Imports page's *Accept & Import*, pressed by the app for what a program sent.
        label="Import deliveries automatically",
        description=(
            "Every five minutes, while the vault is open, accept the deliveries a partner's "
            "program sent with an import key and import them, each verified and its exits "
            "checked, as Accept & Import does. A delivery sent from this app's own page, one "
            "whose import stopped part way, and one the importer refused stay for you. Off "
            "leaves every delivery waiting on the Imports page."
        ),
        env_var="TGSELL_IMPORT_DELIVERIES_AUTOMATICALLY",
    ),
    Definition(
        key="work_from_the_hub",
        kind="bool",
        section="workers",
        # H-32 (D219, D227, D228): this desktop takes its accounts from the hub, under leases.
        label="Work from the hub",
        description=(
            "Every minute, while the vault is open: take a lease on each account the hub has "
            "assigned to this computer, receive its files sealed to this computer's own key and "
            "import them as every import is, keep the leases alive, report the accounts sold or "
            "gone, and send this computer's log to the hub. An account whose lease the hub ends "
            "is held here, not worked. Off takes nothing from the hub. Never on the server copy."
        ),
        env_var="TGSELL_WORK_FROM_THE_HUB",
    ),
    Definition(
        key="send_imports_to_the_hub",
        kind="bool",
        section="workers",
        # H-36 (D235): what this desktop imports is kept at the hub too, as this computer's.
        label="Send imports to the hub",
        description=(
            "After an import, while the vault is open and somebody is signed in here with "
            "their sabamobela.com account: send the accounts it added to the hub, each sealed "
            "on this computer so that only the hub's worker can open it, and the import's "
            "record with them. They stay this computer's accounts there; one sold or gone "
            "here is reported. Tried again when the hub is out of reach. Off sends nothing: "
            "what is imported stays on this computer alone. Never on the server copy."
        ),
        env_var="TGSELL_SEND_IMPORTS_TO_THE_HUB",
    ),
    Definition(
        key="retry_unreachable_accounts",
        kind="bool",
        section="workers",
        # **D175**: what the app does by itself for an account that does not work yet — the four
        # steps, in the order they are tried. The key is the one the ladder has always had, so
        # a switch somebody already set keeps its value.
        label="Fix stuck accounts automatically",
        description=(
            "An account whose dial never reached Telegram's answer is mended by the app. While "
            "no proxy account is connected for its exit it is not dialled, and it is checked "
            "when one is. A broken exit is replaced at once by a fresh one from the same "
            "provider in the same country, and the account is moved only after a real Telegram "
            "handshake through it. If none there carries Telegram, an exit from the other "
            "connected provider in that country is tried the same way. If nothing does, the "
            "account is asked again after 1, 3, 6 and 12 hours, then daily for fourteen days; "
            "after a week and three real attempts it is put to you once, with the evidence, and "
            "nothing is marked dead without you. A working account's exit is never changed. Off "
            "leaves a stuck account to Try a fresh exit and Change proxy."
        ),
        env_var="TGSELL_RETRY_UNREACHABLE_ACCOUNTS",
    ),
)

BY_KEY: dict[str, Definition] = {d.key: d for d in DEFINITIONS}

# ------------------------------------------------------------------ the cache

_lock = threading.Lock()
_cache: dict[str, Any] = {}
_cache_at: float = 0.0


def reset_cache() -> None:
    """Forget every resolved value. Tests rebuild the engine under us; so must this."""
    global _cache, _cache_at
    with _lock:
        _cache = {}
        _cache_at = 0.0


def _fresh() -> dict[str, Any]:
    """The override map, re-read from the table at most every :data:`CACHE_TTL` seconds."""
    global _cache, _cache_at
    now = time.monotonic()
    with _lock:
        if _cache_at and (now - _cache_at) < CACHE_TTL:
            return _cache

    loaded: dict[str, Any] = {}
    try:
        from ..infra.db import session_scope

        with session_scope() as session:
            rows = session.scalars(select(SettingRow).where(SettingRow.key.like(f"{PREFIX}%")))
            for row in rows:
                loaded[row.key[len(PREFIX) :]] = row.value
    except Exception:  # pragma: no cover - a missing table at startup is not a crash
        # Before the first migration runs there is no `settings` table. Defaults apply, and
        # the stamp still moves so this is not retried on every single guard check.
        with _lock:
            _cache_at = time.monotonic()
        return _cache

    with _lock:
        _cache = loaded
        _cache_at = time.monotonic()
        return _cache


def default_for(key: str) -> Any:
    """What the process environment — or, failing that, the code — says this should be."""
    return getattr(get_settings(), key)


def _offered_here(definition: Definition) -> bool:
    """Whether this installation has the setting at all: everything on a PC started by
    ``start.bat``, on the copy on a server everything but what is a Windows PC's own
    (``pc_only``), and in the installed app everything but what only ``start.bat`` reads
    (``launcher_only``)."""
    settings = get_settings()
    if definition.pc_only and settings.server_mode:
        return False
    return not (definition.launcher_only and settings.installed_app)


def value(key: str) -> Any:
    """The value in force right now: the override if there is one, else the default.

    A PC's own setting has no say on a server. A row left there from before it stopped being
    offered would otherwise be followed by a copy whose page no longer shows it.
    """
    if key not in BY_KEY:  # pragma: no cover - a typo here is a programming error
        raise KeyError(f"{key} is not an overridable setting")
    if not _offered_here(BY_KEY[key]):
        return default_for(key)
    overrides = _fresh()
    if key in overrides:
        return _coerce(BY_KEY[key], overrides[key])
    return default_for(key)


def safe_mode() -> bool:
    """The safety guard, as it stands now rather than as it stood at startup."""
    return bool(value("safe_mode"))


# ------------------------------------------------------------- reading/writing


def _coerce_path(definition: Definition, raw: Any) -> str:
    """A folder, as a whole path. Not checked against the disk here — see :func:`set_value`.

    One refusal covers everything that is not one: a bare name, nothing at all, a number, a
    switch. Each would be a folder under wherever the app happened to be started from.
    """
    written = str(raw).strip()
    path = Path(written).expanduser()
    if not path.is_absolute():
        raise ValidationError(
            f'{definition.label} takes a whole path, from the drive down. "{written}" '
            "would be wherever the app happened to be started from."
        )
    return str(path.resolve())


def _prove_writable(definition: Definition, folder: str) -> None:
    """Make the folder and write one file into it, now, while a person is looking at the page.

    The alternative is finding out from the bell, an hour later, that the path had a typo in
    it and every backup since was skipped. The file is removed again; the folder stays.
    """
    path = Path(folder)
    probe = path / ".tgsell-can-write"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        raise ValidationError(
            f"{definition.label}: {folder} cannot be written ({exc.strerror or exc}). "
            "Nothing was changed."
        ) from exc


def _coerce(definition: Definition, raw: Any) -> Any:
    """Turn whatever arrived into the declared type, or say precisely why it cannot be."""
    if definition.kind == "path":
        return _coerce_path(definition, raw)
    if definition.kind == "bool":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.lower() in {"true", "false"}:
            return raw.lower() == "true"
        raise ValidationError(f"{definition.label} is a switch: it takes true or false.")

    if isinstance(raw, bool):  # bool is an int in Python; a switch is not a number
        raise ValidationError(f"{definition.label} takes a number, not true or false.")
    try:
        number = int(raw) if definition.kind == "int" else float(raw)
    except (TypeError, ValueError):
        raise ValidationError(f"{definition.label} takes a number.") from None

    unit = f" {definition.unit}" if definition.unit else ""
    if definition.minimum is not None and number < definition.minimum:
        least = int(definition.minimum) if definition.kind == "int" else definition.minimum
        raise ValidationError(f"{definition.label} cannot be below {least}{unit}.")
    if definition.maximum is not None and number > definition.maximum:
        most = int(definition.maximum) if definition.kind == "int" else definition.maximum
        raise ValidationError(f"{definition.label} cannot be above {most}{unit}.")
    return number


def describe(session: Session) -> list[dict]:
    """Every setting, with what it is now and where that answer came from.

    ``source`` is the honest one: ``database`` means an operator changed it here,
    ``environment`` means ``.env`` or the code default is still in charge.
    """
    overrides = {
        row.key[len(PREFIX) :]: row
        for row in session.scalars(select(SettingRow).where(SettingRow.key.like(f"{PREFIX}%")))
    }
    out: list[dict] = []
    for definition in DEFINITIONS:
        if not _offered_here(definition):
            continue
        row = overrides.get(definition.key)
        default = default_for(definition.key)
        if definition.kind == "path":
            default = str(default)
        current = _coerce(definition, row.value) if row is not None else default
        out.append(
            {
                "key": definition.key,
                "kind": definition.kind,
                "section": definition.section,
                "label": definition.label,
                "description": definition.description,
                "env_var": definition.env_var,
                "unit": definition.unit,
                "minimum": definition.minimum,
                "maximum": definition.maximum,
                "danger_off": definition.danger_off,
                "restart_required": definition.restart_required,
                "owner_only": definition.owner_only,
                "value": current,
                "default": default,
                "source": "database" if row is not None else "environment",
                "updated_at": row.updated_at if row is not None else None,
                "updated_by": row.updated_by if row is not None else None,
            }
        )
    return out


def _a_setting_here(key: str) -> Definition:
    """The setting ``key`` names, or the refusal: no such setting, not one of a server's, or
    not one of the installed app's."""
    definition = BY_KEY.get(key)
    if definition is None:
        raise NotFoundError(f"{key} is not a setting this application can change.")
    if not _offered_here(definition):
        if get_settings().installed_app:
            raise NotFoundError(
                f"{definition.label} is read by start.bat, and the installed app does not use it."
            )
        raise NotFoundError(
            f"{definition.label} is a setting of the Windows PC Saba Center is installed on, "
            "not of the server."
        )
    return definition


def set_value(session: Session, key: str, raw: Any, *, actor: str = "operator") -> dict:
    """Validate, persist and audit one change. Returns the setting's new description."""
    definition = _a_setting_here(key)

    global _cache_at

    new = _coerce(definition, raw)
    if definition.kind == "path":
        _prove_writable(definition, new)
    before = value(key)
    if isinstance(before, Path):
        before = str(before)
    actor = audit.resolve_actor(actor)

    row = session.get(SettingRow, PREFIX + key)
    if row is None:
        session.add(SettingRow(key=PREFIX + key, value=new, updated_by=actor))
    else:
        row.value = new
        row.updated_by = actor

    # In the same transaction as the change it describes, which is the rule for this table.
    audit.record(
        session,
        action="settings.update",
        actor=actor,
        entity_type="setting",
        entity_id=key,
        before={key: before},
        after={key: new},
        note=f"{definition.label}: {before} → {new}",
    )
    log.info("settings.update", key=key, before=before, after=new, actor=actor)

    # Make it true for this process immediately. The route's transaction has not committed
    # yet, so a re-read here would still see the old row; writing through the cache means the
    # very next `safe_mode()` — including the one in the response — is already correct.
    with _lock:
        _cache[key] = new
        _cache_at = time.monotonic()

    return next(item for item in describe(session) if item["key"] == key)


def clear(session: Session, key: str, *, actor: str = "operator") -> dict:
    """Drop the override so the default decides again."""
    definition = _a_setting_here(key)

    actor = audit.resolve_actor(actor)
    row = session.get(SettingRow, PREFIX + key)
    if row is not None:
        before = value(key)
        after = default_for(key)
        if definition.kind == "path":
            before, after = str(before), str(after)
        session.delete(row)
        audit.record(
            session,
            action="settings.reset",
            actor=actor,
            entity_type="setting",
            entity_id=key,
            before={key: before},
            after={key: after},
            note=f"{definition.label} reset to the default",
        )
    reset_cache()
    session.flush()
    return next(item for item in describe(session) if item["key"] == key)
