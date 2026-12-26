"""Application configuration.

**There is no ``.env`` file** (**D101**). What an operator changes is kept in the database
and changed in the app — Settings → Site Settings, Connects → Proxy — through
``services/app_settings``, whose rows outrank everything here. What is left in this module
is the code's own defaults, and the process environment (prefix ``TGSELL_``) for the three
places that need to say something before a database exists: a test, CI, and a developer's
window. Nothing reads a file of settings: not this module, not the launchers.

That was true by accident from 2026-10-13, when ``env_file=".env"`` was deleted from
``model_config`` in a commit about something else, while every document and a bell notice
went on saying the file was read. It is on purpose now, and
``tests/test_there_is_no_env_file.py`` holds it there.

Nothing safety-critical lives here: a run's dry/live nature and its account set come
from the request and the confirmation token, never from configuration (see
docs/ANALYSIS.md#c1).
"""

from __future__ import annotations

import contextlib
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TGSELL_",
        extra="ignore",
    )

    # --- paths -------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data")
    """Root of everything the app owns at runtime: database, vault, logs, backups."""

    backups_root: Path | None = Field(default=None, validation_alias="TGSELL_BACKUPS_DIR")
    """Where backup sets are written when it is not ``data/backups`` (**W1**).

    A backup on the disk it is a copy of covers a deleted row and a corrupted file, and
    nothing else: the day the disk dies it takes both. Point this at a second disk and each
    set — the two encrypted files and the key file that opens them — is written there.

    This is the environment's word, for a test or a developer. The operator's is a Site
    Settings row, *Backup folder*, which outranks it; ``services.backup.folder()`` is what the
    app asks and resolves both. Unset, or set to nothing, means the default. A folder that
    is not there (the disk unplugged) stops the backup and is said on the bell; it never
    stops the app from starting."""

    # --- server ------------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8765
    """This machine alone (D219, 2026-11-24): a PC opens no door, and deliveries go to
    center.sabamobela.com. It was ``0.0.0.0`` from 2026-10-19 so a device on the WiFi could
    deliver. The server image sets ``0.0.0.0`` for itself (its proxy reaches it over the
    container network); the installed desktop app always said ``127.0.0.1``."""

    open_browser: bool = False
    """Let ``serve --open`` (what ``start.bat`` passes) *also* open a tab in the operator's browser.

    Off since 2026-10-20 — the operator: *"open it like Windows software, in the Chromium
    browser; don't open the web browser."* A start opens the app in its own window
    (:attr:`open_desktop_app`), and a tab only when no Chromium window can open, so a machine
    with none still gets the app. On adds a tab beside the window on every start; the app never
    closes it."""

    run_as_admin: bool = True
    """Ask Windows for Administrator rights when ``start.bat`` is clicked (2026-10-21: *"when
    the user clicks start.bat it opens directly in full access mode"*).

    The launcher acts on this before the app runs, so it cannot ask the app: it asks
    ``preflight launcher``, which reads the operator's choice — a Site Settings row — straight
    from the database with the standard library. ``TGSELL_RUN_AS_ADMIN`` in the window still
    wins. Off starts with standard rights; *Restart as Administrator* on Device Access asks
    when it is wanted."""

    open_desktop_app: bool = True
    """Open the app in its own window: Chromium in application mode (``--app``) — frameless, no
    address bar, no tabs — the portable Chromium this project ships (``browser\\``) first, then
    an installed Chrome, Edge or Brave (``cli._find_chromium_candidates``)."""

    window_shell: Literal["", "electron"] = ""
    """What made the app's window (**D237**). Unset — ``start.bat``, ``desktop.bat``, ``serve``
    from a copy of the code — the window is the one ``start.bat`` opens, Chromium in application
    mode, which this server finds by its title and drives: it takes Windows' frame off, and the
    top bar's × stops everything (**D124**). ``electron`` is the installed app: ``desktop/main.cjs``
    starts this server and says so, and its window keeps Windows' own frame and closes with the
    app's own *Exit*. Nothing else has a reason to set it."""

    tools_autosetup: bool = True
    """Let ``start.bat`` download and set up TG Lab's tools when they are missing — the portable
    Chromium, Telegram Portable and its APK, ADB and scrcpy (``tools_setup``). What is there
    already is skipped in a moment. Off leaves ``tools\\`` alone."""

    chromium_path: Path | None = None
    """Optional explicit path to a Chromium binary (e.g. Chrome, Edge, Brave, or custom chromium.exe).
    If set, overrides automatic detection."""

    softwares_dir: Path | None = None
    """Optional explicit path to the Softwares directory containing Telegram-portable, td-setup, and Telegram.apk.
    If not set, automatically checks tools/softwares and D:/Saba Center/SB Projects/Saba Master TG-Sell/Softwares."""

    worker_enabled: bool = True
    """Run the durable worker inside this process. Only the suite turns it off.

    Tests drive tasks explicitly through ``worker.run_once``. A background loop polling the
    same lease table turns that into a race: whichever worker claims the import first runs
    it, and a test that then stops draining because the queue *looks* empty asserts against
    a half-finished import. That is exactly how CI failed on a slow runner while every
    workstation stayed green."""

    # --- safety ------------------------------------------------------------
    safe_mode: bool = True
    """When true, any destructive Telegram call raises. P0 has none; it stays on."""

    sole_possession_before_handover: bool = True
    #: Whether an **automated run** may sign other devices out before handing a number over.
    #: Off at the operator's instruction (§227): unattended, in a loop, over hundreds of
    #: numbers, doing something irreversible to somebody else's session to avoid a refusal
    #: that costs nothing but the offer. The drawer and the hourly sweep are unaffected.
    sign_out_other_devices_during_runs: bool = False
    #: Start Telegram's seven-day removal of a cloud password nobody here holds, unasked.
    #: On, for the same reason `sole_possession_before_handover` is: it is preparation a
    #: sale needs, it is reversible until the seventh day (`cancel_cloud_password_reset`),
    #: and the alternative is stock sitting in a worklist nobody gets to.
    clear_cloud_passwords_automatically: bool = True
    #: Retry an account Telegram could not be reached for, on a ladder, and propose it to a
    #: person once after a week (§260). On: it only ever asks Telegram — a late *alive* puts
    #: the number back (D69) — and marks nothing dead by itself.
    retry_unreachable_accounts: bool = True
    #: Clear an account (*Clear all data*) as it joins *Active*, and send nothing out
    #: uncleared (§261). **Off**, and never a default: a clear deletes photos, contacts and
    #: chats at Telegram, and that is a decision a person makes once, not a side effect.
    clear_new_stock_automatically: bool = False
    #: Accept a delivery a program sent with an import key, every five minutes while the vault
    #: is open (D216). **Off**: accepting puts a stranger's files into the vault and dials them.
    import_deliveries_automatically: bool = False
    #: H-32: this desktop takes its accounts from the hub, under leases. Off by default; never
    #: on the server copy (D219). Initial value only; Site Settings changes it at runtime.
    work_from_the_hub: bool = False
    #: H-36 (D235): a desktop sends the accounts it imports to the hub, sealed, for the team's
    #: own tenant. **Always on** (D257): the owner asked that an import is in the database, never
    #: on the desk alone, so Site Settings has no switch for it. Off here is for a developer's PC
    #: or a test only. Never on the server copy.
    send_imports_to_the_hub: bool = True
    #: The recovery point objective, in seconds. Hourly: a daily backup of a money ledger
    #: means a disk failure can cost a day of sales, and the WAL is on the same disk (§226).
    backup_interval_seconds: int = 3600
    """Sign the other devices out of an account before its number goes to a buyer (**D57**).
    Initial value only; Site Settings changes it at runtime."""

    offer_shared_accounts: bool = False
    """When the other devices cannot be signed out (Telegram refuses it from a session under a
    day old), still hand the number over to a buyer that requires sole possession. Off means
    the account is parked as *Waiting* until the day is up. Initial value only."""

    # --- telegram ----------------------------------------------------------
    seller_api_id: int = 2040
    seller_api_hash: str = "b18441a1ff607e10a989891a5462e627"
    """Telegram Desktop's published application id. The seller account is the operator's
    own; inventory accounts always dial with the api_id stored in their own sidecar."""

    price_refresh_seconds: int = 3600
    """How often each buyer's bot is asked for its prices. Buyers move them within a day
    (**N17**). Initial value only; Site Settings changes it at runtime (**D61**)."""

    price_channel_seconds: int = 60
    """How often the buyers' price channels are read — only what is new since the last
    parsed post. Initial value only; Site Settings changes it at runtime."""

    price_drop_alert_percent: float = 30.0
    """A payout falling by more than this in one update raises an alert worth a glance before
    a run. Initial value only; Site Settings changes it at runtime."""

    buyer_history_seconds: int = 300
    """How often each connected account's buyer conversations are brought up to date — the
    receipts, credits and refusals that verify a sale or hand an account back (**D63**). Was
    six hours. Initial value only; Site Settings changes it at runtime."""

    telegram_fake: bool = False
    """Development only. Route every Telegram call to the in-memory fake, so the UI can be
    exercised end to end against a throwaway data directory. Reported by /health."""

    login_code_wait_seconds: int = 120
    """How long the manual-sale login-code reader listens before giving up."""

    run_listen_seconds: int = 60
    """After its last account, a live run keeps reading the buyer's chat this long for a
    refusal that arrives as an edit of the receipt — TG GET's ``rejected due to spam!``
    (**D62**). ``0`` turns the wait off; the read-back after every account and the six-hourly
    record pass remain."""

    login_code_recent_seconds: int = 300
    """How old a code already in the service chat may be and still be offered.

    Was a hard-coded 90 seconds, which is shorter than the gap between a buyer pressing *Send
    Code* and an operator finishing the paste — so a perfectly good code was discarded as stale
    and the reader then listened two minutes for a message Telegram had already sent. Telegram's
    own app codes outlive 90 seconds comfortably. Past this the code is not thrown away silently
    either: the miss reports its age and lets the operator decide (**R3**).
    """

    otp_submit_delay_seconds: float = 1.0
    """How long a login code is **held** after it arrives, before it is sent to the buyer.

    The code is not forwarded at the instant it lands. It is captured, held for this long, and
    only then submitted — which gives the run a window in which a stop actually stops it: a code
    that has not been sent is an account that has not been handed over, and that is the last
    moment where being wrong is still free.

    Seconds, and small on purpose. A long pause would spend the code's own lifetime (Telegram's
    codes expire in minutes) and the buyer is waiting on it. A dialogue step may override it with
    ``{"step": "read_otp", "delay_s": …}``, so a buyer that needs a different pause is data
    rather than a branch. ``0`` restores the old send-immediately behaviour."""

    verify_concurrency: int = 4
    """How many stock accounts prove their sign-in at once — and, since **D74**, the width of
    the *verify lane*. Kept under its original name because it is in `.env.example`, in
    `docs/env.md`, and set by hand on installations that would silently lose the value under
    a rename."""
    verify_timeout_s: int = 45

    # --- lanes (D74) ---------------------------------------------------------
    #
    # One width per lane, so a workflow is never behind another workflow. Every one of these
    # is also a Site Settings key, and the database outranks what is here (**D61**): the
    # operator changes the shape of the queue without a restart.
    lane_interactive_width: int = 2
    """Work a person is standing over: a login code, a settlement, an exit typed by hand.
    Two, so a second click is not behind the first."""

    lane_sell_width: int = 4
    """Live selling — runs and hand-sale watches. Bounded again at claim time by how many
    connected accounts are actually free, so this is a ceiling and not a target."""

    lane_import_width: int = 1
    """Imports. One at a time by default. With more, a number that is in two folders is taken
    by one import and found already held by the other (`importing.one_import_at_a_time`,
    review I8) — it used to be copied by both, and the loser's clean-up removed the winner's
    files."""

    import_pairs_at_once: int = 4
    """How many pairs of one delivery are in hand at once (**D264**). Most of a pair's time
    is the disk confirming three files, which several threads wait for side by side; each
    pair is still its own lock, its own transaction and its own commit, and they write their
    rows one at a time. ``1`` takes them one after another, as before."""

    lane_sync_width: int = 1
    """Price passes, buyer books and the record top-ups. These speak through the operator's
    own accounts, and two of them on one account is two clients on one session file."""

    lane_maintenance_width: int = 1
    """Sweeps and the reconcilers. The reconcilers rewrite the ledger."""

    lane_exits_width: int = 1
    """The check of the exits, one part of 500 at a time (D264). One: a part dials many side by
    side already."""

    lane_hub_leases_width: int = 1
    """The renewal of a desk's leases on the hub (H-INTAKE-10). One HTTP call, no files; one at
    a time is all it needs, and not on screen for the same reason as the exclusive lane's."""

    lane_exclusive_width: int = 1
    """The backup and the shredder. Above one this is meaningless — an exclusive lane waits
    for the machine to be quiet — and it exists only so every lane's width is readable in
    one place."""

    verify_per_exit: int = 2
    """The most stock accounts dialled through **one exit row** at the same time.

    Usually a no-op: each account has its own kookeey exit, so a lane four wide is four
    exits. It earns its keep on a delivery where several numbers arrived behind one IP,
    where four simultaneous connections from one residential address is the shape that gets
    an exit throttled. ``0`` turns the spread off."""

    buyer_history_days: int = 90
    """How far back a freshly connected account's buyer conversations and price-channel posts
    are read and kept on record, and the cap every later top-up keeps to. The operator asked
    for ninety days on 2026-08-29. Set via ``TGSELL_BUYER_HISTORY_DAYS``."""

    chat_export_days: int = 90
    """How far back the drawer's download reads one chat, live, when the request names no
    window. The operator asked for at least three months on 2026-08-31. Set via
    ``TGSELL_CHAT_EXPORT_DAYS``."""

    chat_export_max_messages: int = 20000
    """The most messages one chat download reads before it stops and says so at the foot of
    the file — a busy buyer bot writes three thousand lines in eighteen days, and a request
    has to end. Set via ``TGSELL_CHAT_EXPORT_MAX_MESSAGES``."""

    # --- proxy provider ------------------------------------------------------
    #
    # kookeey's residential gateway takes the whole proxy in the credential itself:
    #
    #     username = <developer id>-<security name>
    #     password = <security pass>-<iso code>-<session>[-<rotate time>]
    #
    # The developer id, country and session come from the account's own sidecar. The two
    # *security* halves are a single account-wide identity, set under Residential → Proxy
    # Generator → Security, and changing it invalidates every credential ever written into
    # a sidecar — both halves, not just the password.
    kookeey_master_password: str | None = None
    """The **security pass**: the first segment of a kookeey gateway password.

    Named ``master password`` before the composition above was understood, and kept under
    that name so existing ``.env`` files keep working. Read from
    ``TGSELL_KOOKEEY_MASTER_PASSWORD``. Never logged, never shown, never stored in the
    database."""

    kookeey_security_name: str | None = None
    """The **security name**: the segment after the developer id in a gateway username.

    Without this, a sidecar written before the account's security identity changed keeps
    dialling as ``<developer id>-<old name>`` and the exit rejects it however correct the
    password is — verified against the live exit on 2026-08-28, where a freshly generated
    password still failed under the old username. Set via ``TGSELL_KOOKEEY_SECURITY_NAME``.
    Unset leaves every username untouched."""

    # --- behaviour ---------------------------------------------------------
    verification_stale_days: int = 7
    retention_days: int = 30
    """How long a revoked session copy is kept after a sale (**B22**)."""

    #: Raised with the hourly cadence (§226). Fourteen was two weeks of daily backups; at one
    #: an hour it would have been fourteen *hours* of history, which is a worse position to
    #: restore from than the daily one it replaced. Seventy-two is three days, ~430 MB at this
    #: installation's ~6 MB a snapshot — and the prune is per artefact, so it is the newest 72
    #: of each.
    backup_keep: int = 72
    """How many of each backup artefact — database and vault — survive a prune.

    Was a bare default on ``services.backup.run_backup`` that nothing could reach: the
    scheduled job and the API both called it with no argument, so the number was a literal
    in a signature. It is configuration, so it is here, and the Site Settings page can
    change it without an edit and a restart."""

    backup_daily_enabled: bool = True
    """Whether the daily backup job is scheduled at all.

    The job itself is unconditional in ``jobs.JOBS``; this is the switch that lets an
    operator stop it from the UI — on a machine with no vault to protect yet, or while
    the disk it writes to is being moved — without commenting a job out of the source."""
    import_allowed_roots: list[str] = Field(default_factory=list)
    """Optional allow-list of directories the importer may read from. Empty = any
    readable path outside the vault."""

    # --- auth --------------------------------------------------------------
    session_ttl_minutes: int = 60
    kept_sign_in_days: int = 30
    """How long *Keep me signed in* keeps a sign-in on this PC (**D208**), counted from the
    sign-in that gave the password and the authenticator code and never moved on. Until then
    the same person comes back with their PIN; after it, with all three again. Thirty days, the
    website's own remembered period. Changeable from Site Settings; a PC's only — the copy on a
    server keeps no sign-in."""
    passphrase: str | None = None
    """Development convenience only. When set, the app unlocks itself at startup."""

    login_max_failures: int = 5
    """Wrong passwords tolerated for one name, or from one address, inside the lockout
    window before sign-in is refused without looking at the password. Changeable from Site
    Settings; ``TGSELL_LOGIN_MAX_FAILURES`` is the starting value."""

    login_lockout_minutes: int = 15
    """How long that refusal lasts, and how far back the failures are counted. A person's
    own lockout also survives a restart (``users.locked_until``)."""

    login_history_days: int = 365
    """How long a sign-in attempt stays on record before the daily prune removes it. The
    counters on the user row are kept for ever; this is only the per-attempt table."""

    center_url: str = "https://center.sabamobela.com"
    """Saba Center, the sign-in every person here uses (**D115**): their Saba MoBeLa team
    account's email, password and authenticator code, checked there, with the project switch
    *Saba Center* turned on for them. HTTPS, except an address on this PC (a website run locally
    for development). There is no off position: accounts come from Saba Center."""

    hub_anchor_webhook: str | None = None
    """Where each day's anchor of the hub's event log is also sent, off the server (**H-41**): an
    HTTPS address the owner controls -- a webhook of a chat, a log service. Read only by the server
    copy with the hub connected. Unset, the anchors are kept on center alone."""

    hub_url: str = "https://hub.sabamobela.com"
    """The hub (**D219**, H-32): where this desktop, working from the hub, takes the accounts
    assigned to it under leases and sends its log. HTTPS, except an address on this PC. Used
    only while *Work from the hub* is on in Site Settings."""

    # --- server mode (D125) ------------------------------------------------
    public_url: str | None = None
    """**Server mode.** The address this app is reached at when it runs on a server rather
    than a PC: ``TGSELL_PUBLIC_URL=https://center.sabamobela.com``. Unset — every PC — the app
    answers the machine it runs on and nobody else, exactly as before **D125**. Set, a request
    for that name which arrived through :attr:`trusted_proxy` reaches the app, and everything
    behind the sign-in still asks for a session. HTTPS only, and no path: on a server the
    cookie is the session, and it travels encrypted or not at all."""

    trusted_proxy: str | None = None
    """The one address a forwarded request is believed from, in server mode: the reverse proxy
    in front of the app (``TGSELL_TRUSTED_PROXY``). Server mode will not start without it —
    every caller would be the proxy, one address for the whole internet, and that address a
    private one the app calls *Local*."""

    pepper: str | None = None
    """The vault's pepper, in server mode: a secret made on the server and kept in its own
    settings (``TGSELL_PEPPER``), never in git. A PC keeps its pepper in Windows' keyring; a
    Linux server has no keyring, and the app's fallback there is a constant in the source —
    a copy of the database would then be only as strong as a password. Required in server
    mode, at least 32 characters, and refused on a PC, where it would quietly bind the vault
    to a line of text in somebody's window. **Losing it** does not lose the vault: the
    recovery key opens it and each person's next sign-in makes their copy again. **Changing
    it** has the same effect, once, for everybody."""

    server_opens_vault: bool = False
    """**Server mode only** (**D129**, ``TGSELL_SERVER_OPENS_VAULT``): the server keeps a copy
    of the vault's key under a key derived from :attr:`pepper` and nothing in the data folder,
    and opens a shut vault with it for a person the sign-in server has just vouched for — on
    the form or from the website. **The trade:** whoever holds both the data folder and the
    server's environment file opens the vault without anybody's password. Off unless set; off,
    a copy found at start is removed. Refused on a PC. The hosted copy sets it on (the owner,
    2026-11-18)."""

    hub_staff_url: str | None = None
    """**Server mode only** (H-16, **D220**, ``TGSELL_HUB_STAFF_URL``): the hub's staff process on
    the private network this copy shares with it alone -- ``http://hub-staff:8771`` on the server.
    Unset, the *Hub* pages say the hub is not connected here. Refused on a PC: a desktop reads
    nothing of the fleet."""

    hub_dashboard_key: str | None = Field(default=None, repr=False)
    """**Server mode only** (``TGSELL_HUB_DASHBOARD_KEY``): this copy's own Ed25519 private key --
    a PEM, base64-encoded on one line -- made once by ``deploy/deploy.sh`` and never in git. It
    signs the assertion each read of the hub carries; the hub holds its public half."""

    # --- logging -----------------------------------------------------------
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("data_dir", mode="after")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return value.resolve()

    @field_validator("backups_root", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """``TGSELL_BACKUPS_DIR=`` is *not set*. Read as a path it would be ``.`` — wherever
        the app happened to be started from — and every backup would land there."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("backups_root", mode="after")
    @classmethod
    def _absolute_backups(cls, value: Path | None) -> Path | None:
        return None if value is None else value.resolve()

    @field_validator(
        "public_url", "trusted_proxy", "pepper", "hub_staff_url", "hub_dashboard_key", mode="before"
    )
    @classmethod
    def _blank_means_a_pc(cls, value: object) -> object:
        """``TGSELL_PUBLIC_URL=`` is *not set*: an empty line in a server's settings must not
        be half a server mode."""
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("public_url", mode="after")
    @classmethod
    def _a_public_address_is_https_and_nothing_more(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from urllib.parse import urlsplit

        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("TGSELL_PUBLIC_URL must be an https:// address")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("TGSELL_PUBLIC_URL is an address and nothing else")
        if parts.path not in ("", "/"):
            raise ValueError("TGSELL_PUBLIC_URL has no path: the app is served at the root")
        return f"https://{parts.netloc.lower()}"

    @field_validator("trusted_proxy", mode="after")
    @classmethod
    def _a_proxy_is_one_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        import ipaddress

        try:
            return str(ipaddress.ip_address(value))
        except ValueError as exc:
            raise ValueError("TGSELL_TRUSTED_PROXY must be one IP address") from exc

    @model_validator(mode="after")
    def _a_server_names_its_proxy(self) -> Settings:
        if self.public_url is not None and self.trusted_proxy is None:
            raise ValueError(
                "TGSELL_PUBLIC_URL is set, so TGSELL_TRUSTED_PROXY must be too: the address of "
                "the reverse proxy in front of this app"
            )
        if self.public_url is None and self.server_opens_vault:
            raise ValueError(
                "TGSELL_SERVER_OPENS_VAULT is a server's (with TGSELL_PUBLIC_URL): a PC opens its "
                "vault with a person's own password and keeps no copy of its key to open it with"
            )
        if self.public_url is None and self.pepper is not None:
            raise ValueError(
                "TGSELL_PEPPER is a server's (with TGSELL_PUBLIC_URL): a PC keeps the vault's "
                "pepper in Windows' keyring, and does not take one from its environment"
            )
        if self.public_url is not None and (self.pepper is None or len(self.pepper) < 32):
            raise ValueError(
                "TGSELL_PUBLIC_URL is set, so TGSELL_PEPPER must be too, and at least 32 "
                "characters long: a server has no keyring to keep the vault's pepper in"
            )
        if self.public_url is None and (self.hub_staff_url or self.hub_dashboard_key):
            raise ValueError(
                "TGSELL_HUB_STAFF_URL and TGSELL_HUB_DASHBOARD_KEY are a server's (with "
                "TGSELL_PUBLIC_URL): the desktop app reads nothing of the hub's fleet (D220)"
            )
        if self.hub_staff_url is not None and not self.hub_staff_url.startswith(
            ("http://", "https://")
        ):
            raise ValueError("TGSELL_HUB_STAFF_URL must be an http:// or https:// address")
        if self.public_url is not None and (self.passphrase or "").strip():
            # It opens the vault at start-up with nobody signed in: a developer's convenience
            # on a PC, an open vault behind a public door on a server.
            raise ValueError(
                "TGSELL_PASSPHRASE cannot be set together with TGSELL_PUBLIC_URL: on a server "
                "the vault opens when a person signs in, never by itself"
            )
        return self

    # --- server mode, derived ----------------------------------------------
    @property
    def server_mode(self) -> bool:
        """Is this the copy on a server (**D125**)? Everything that differs there asks this."""
        return self.public_url is not None

    @property
    def installed_app(self) -> bool:
        """Is this the installed Windows app (**D237**)? Its shell started this server and owns
        the window, and there is no ``start.bat`` beside it: what is ``start.bat``'s alone — the
        window it opens and drives, the switch it reads, the restart through it — is not here."""
        return self.window_shell == "electron"

    @property
    def public_host(self) -> str | None:
        """The name the public address is asked for by, without a port, in lower case."""
        if self.public_url is None:
            return None
        from urllib.parse import urlsplit

        return urlsplit(self.public_url).hostname

    # --- derived paths -----------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def database_url(self) -> str:
        return f"sqlite+pysqlite:///{self.db_path.as_posix()}"

    @property
    def vault_dir(self) -> Path:
        return self.data_dir / "vault"

    @property
    def accounts_dir(self) -> Path:
        return self.vault_dir / "accounts"

    @property
    def quarantine_dir(self) -> Path:
        return self.data_dir / "quarantine"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        """Where backup sets go: ``TGSELL_BACKUPS_DIR`` when it is set, else ``data/backups``."""
        return self.backups_root if self.backups_root is not None else self.data_dir / "backups"

    @property
    def avatars_dir(self) -> Path:
        """Profile pictures, one file per user id. Not secret, not in the vault, not in the
        database — an image is read every time the rail draws, and the row is read constantly."""
        return self.data_dir / "avatars"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.vault_dir,
            self.accounts_dir,
            self.quarantine_dir,
            self.inbox_dir,
            self.exports_dir,
            self.avatars_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        # Not with the others. Every start comes through here, and the backup folder is the
        # one path that may be on another disk: an unplugged drive would otherwise be an app
        # that does not start. The backup says it (`services/backup`), and so does the bell.
        with contextlib.suppress(OSError):
            self.backups_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Tests point the app at a temporary data directory."""
    get_settings.cache_clear()


#: The most rows one page may carry, and therefore what the tables' **All** actually asks for.
#:
#: Every list clamps its own `page_size`, and every one of them clamped to 200 — which is what
#: *All* would have quietly meant on a 1,157-account inventory. Raised only for the two lists
#: whose tables offer the control (Inventory and Activity); the rest keep 200, because a bound
#: nothing can reach is a bound with no reason to move.
#:
#: It stays a bound rather than becoming "no limit". The table is not virtualised, so the page
#: size is a DOM size: two thousand rows is the point past which this becomes a performance
#: question rather than a convenience, and a page that big is better read as a CSV export —
#: which Inventory and Sales both already offer.
MAX_PAGE_SIZE = 2000
