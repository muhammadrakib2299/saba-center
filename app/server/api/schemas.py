"""Response and request models.

**Redaction is a layer, not a habit.** These types are separate from the ORM models and
physically cannot carry ``api_hash``, a 2FA password, a proxy password or an auth key —
and ``tests/test_api.py::TestRedaction`` asserts it by walking the generated OpenAPI
document — so it covers what the server actually sends, not what this module declares (I7).

Phones are always accompanied by ``phone_masked``, which is what the UI shows by default.
Money, when it arrives in P2, is integer cents; there are no float fields here.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    computed_field,
    field_validator,
    model_validator,
)

from ..domain.batches import batch_id
from ..domain.phones import country_name, dial_code_for, mask
from ..infra.db import iso_millis

#: The type every timestamp this API emits is declared as.
#:
#: ``main.FixedWidthJSONResponse`` was written to enforce one width for every timestamp, and
#: it never fired. FastAPI serialises a route's return value **through its response model**
#: before the response class is reached, so what arrives at ``render`` is already a dict of
#: strings and the ``custom_encoder`` has nothing left to convert. Nearly every endpoint here
#: declares a ``response_model``, so nearly every timestamp came out in Pydantic's spelling —
#: microseconds where the database writes milliseconds, and, on a moment landing exactly on a
#: whole second, ``…T15:31:21Z`` with the fraction dropped entirely. That is the pair that
#: sorts backwards as text, in ``/audit``, whose ordering is the reason any of this exists.
#:
#: Declaring it on the *field* fixes it at the only layer that runs, and
#: ``iso_millis`` is the same function ``UtcDateTime`` writes the database with — so the
#: string on the wire and the string on disk cannot drift apart.
#:
#: ``when_used="json"`` so ``model_dump()`` still hands Python callers a real ``datetime``.
Utc = Annotated[datetime, PlainSerializer(iso_millis, return_type=str, when_used="json")]

#: How long between the 15-minute health checks — for the card's "next sync" read. Kept as a
#: literal here rather than imported from the service, so the response layer stays leaf.
_SELLER_HEALTH_INTERVAL = timedelta(minutes=15)

#: Field names that must never appear in a response model. Enforced by test.
FORBIDDEN_FIELDS = {
    "api_hash",
    "api_hash_enc",
    "app_hash",
    "auth_key",
    "auth_key_hex",
    "twofa",
    "twofa_password",
    "twofa_password_enc",
    "password",
    "password_enc",
    "passphrase",
    "api_key",
    "api_key_enc",
    "credential",
    "init_data",
}


class Page[T](BaseModel):
    items: list[T]
    page: int
    page_size: int
    total: int


class AccountSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    phone: str
    phone_masked: str
    username: str
    first_name: str
    last_name: str
    liveness: str
    availability: str
    country_iso: str | None
    country_name: str | None = None
    """``Spain`` — the ISO code is for machines; a person reads the name."""
    country_source: str
    dial_code: str | None
    twofa_present: bool
    twofa_password_stored: bool
    """The R2 gap is ``twofa_present and not twofa_password_stored`` — visible, never the secret."""
    twofa_wall: bool = False
    """The registrator saved this session at the cloud-password wall — never signed in (§240).
    A password stands and **no reset can be asked for**, so the screen that would offer one
    reads this first and says the sentence instead of drawing the button."""
    proxy_id: int | None
    proxy_health: str | None = None
    proxy_host: str | None = None
    proxy_provider: str | None = None
    """ok · degraded · dead · unknown, from the last exit check. The exit is half the
    account's health: a dead proxy makes a live account unreachable."""
    import_id: int | None
    imported_at: Utc
    register_time: Utc | None = None
    reg_outcome: str | None = None
    """How this number came to be an account, in the registrator's own word — ``registered``
    (signed up fresh for us) · ``adopted`` (an account that already existed, taken over) ·
    ``2fa`` / ``2fa_workable``. It has been on the drawer since P1 and nowhere on the list,
    which is where the question is actually asked: the two kinds age differently, carry
    different histories, and do not fetch the same price. It belongs beside
    ``register_time``, which is present on exactly the rows that have it."""
    last_verified_at: Utc | None
    verify_result: str | None
    held_reason: str | None
    disposition: str | None = None
    """Why a set-aside account was set aside — ``frozen`` · ``banned`` · ``dead`` ·
    ``deleted`` — or null. Only ever set while ``availability`` is ``quarantined``."""
    dialable: bool = True
    """A Telegram client can be built for it — the sidecar carried an ``api_id`` and an
    ``api_hash``. False is a row nothing can dial (§258): the screens stop offering *Verify*,
    *Fresh exit* and the other Telegram acts on it rather than queueing one to fail."""
    new_exit_refused: str | None = None
    """Why a new exit would be refused, in the refusal's own words; null when one would be given.
    An account that works keeps its exit (**D175**), and the list offered *Try a fresh exit* and
    *Change proxy* for it all the same (``inventory.new_exit_refusals``)."""
    is_stale: bool
    ready: bool = False
    """Derived server-side from the seven readiness checks. ``sellable`` says the account is
    in the pool; ``ready`` says it can actually be sold right now. They are different
    facts and the UI must never present one as the other."""
    blocker: str | None = None
    """The first readiness check that fails, when ``ready`` is False on a sellable account."""
    other_sessions: int | None = None
    """Authorizations besides ours at the last verification — what a buyer refuses to pay for
    (**B7b**). ``None`` is "nobody has looked", which is not the same as ``0``."""
    session_created_at: Utc | None = None
    """When our own session on this account was created, as Telegram lists it."""
    sessions_endable_at: Utc | None = None
    """When Telegram will let this account's own session sign the other devices out — a day
    after ours was created. ``None`` is *now, as far as we know* (**D57**)."""
    waiting_until: Utc | None = None
    """When a *Waiting* fate ends and the hourly sweep puts the account back."""
    waiting_kind: str | None = None
    """What it waits for: ``sessions`` · ``twofa_reset`` · null for a date the operator typed."""
    flood_until: Utc | None = None
    """Telegram's own wait on this account (review T3): nothing that only dials it goes out
    before this, and its exit is not changed. Kept after it has passed, until Telegram
    answers the account again — so a screen compares it with the clock before saying
    *waiting*. ``None`` when the last thing Telegram said was not a wait."""
    retry_at: Utc | None = None
    """When the app asks Telegram about a stuck account again, by itself (**D175**): the end of
    its wait on the unreachable ladder, the hourly pass following within the hour. ``None``
    when it will not — not in a streak, the fourteen days over, not the ladder's to dial, or
    *Fix stuck accounts automatically* switched off — and then *Try a fresh exit* is a
    person's (``services/unreachable.next_try_at``)."""
    hand_sale_offer_id: int | None = None
    clearing: str | None = None
    """``queued`` · ``running`` · null — a *Clear all data* pass still open on this account.

    Minutes of work per number, two at a time, and until §237 invisible from the list: the
    toast had gone and nothing on the row moved until the username (not a column) emptied.
    The Status cell reads it; the note line the pass writes says what went afterwards."""
    notes: str | None = None
    """The operator's own words about this account.

    `PATCH /accounts/{phone}` has taken this since P0 and the column has always existed; what
    it never had was a place on a *list*. A note is worth writing down precisely when you are
    looking at forty rows and one of them needs remembering, and until now that meant opening
    a drawer per account."""

    # --- the sale, for a row that has one ---------------------------------------------
    #
    # An account row carried nothing at all about the sale that ended it, so `?availability=sold`
    # showed twenty-six numbers under columns built for stock — *Ready*, *Health*, *Worth* — and
    # not one fact about who bought them, for how much, or whether the money arrived. The sale
    # is a separate table joined on the phone; every sold account here has exactly one row in it.
    sold_at: Utc | None = None
    sold_to: str | None = None
    """The buyer's key. `null` on an account that has not been sold."""
    sold_price_cents: int | None = None
    """What the buyer paid, net of every correction (**B19**) — the figure the Sales page calls
    *Paid* (`net_cents`) for the same sale. It was the booked figure alone until 2026-11-18, so
    a corrected sale read one sum here and another there (the audit's F11). `0` with
    `sold_unpriced` is a buyer that named no figure."""
    sold_quoted_cents: int | None = None
    """What the buyer advertised when the sale was made — the other half of the money (D66).
    A row that shows what was paid without what was promised cannot show a shortfall."""
    sold_deadline_at: Utc | None = None
    """The end of the window the buyer named. The Sold view counts it down the way the Sales
    page does; until §171 a sale past its window read *waiting* here for ever."""
    sold_unpriced: bool = False
    """The buyer confirmed without stating an amount — `price_source = "unstated"`. A zero
    that means *unknown*, not *nothing*, and the two must never be drawn the same."""
    sold_source: str | None = None
    """How it got onto the books: `app` (a run), `manual` (by hand), `buyer_history`
    (reconstructed from the buyer's own chat)."""
    sold_said: str | None = None
    """What the buyer said about this number, verbatim — its confirmation, or its refusal once
    there is one. The same field the Sales page draws in its *Source* column, so one sale reads
    the same on both screens (**D66**)."""
    sold_by: str | None = None
    """Which of the operator's own connected accounts sold it — the accounts on `/profile`.

    The Sold view has no account picker, so before this the row could not say whether a number
    went out through *Md. Rakib* or through the account beside it. `null` means the offer names
    no seller: reconstructed from a deleted account's chat, or a hand sale with nobody
    observed. Not the same as "unknown", and never filled in by guessing."""
    sold_by_masked: str | None = None
    """That account's number, masked — what the picker prints beside the name, so a row can
    tell two accounts apart when they are labelled the same."""
    sold_verified_at: Utc | None = None
    """When the buyer confirmed the money. `null` while it is still owed."""
    sold_rejected_at: Utc | None = None
    sold_blocked_at: Utc | None = None
    """Set when the buyer will not verify while our session is live (TG GET's *wait 24 hours*)."""
    sold_offer_id: int | None = None
    """The offer behind the sale, so a row can act on it.

    `blocked` is the case this exists for: TG GET will not credit while our own session is
    live, and the fix is to finish the sign-out that did not happen. The Sold tab has been
    saying *blocked — sign the account out* with nothing on the row to do it with."""
    owed_sign_out_offer_id: int | None = None
    """For a **held** number: the open offer whose buyer sent its receipt and whose sign-out is
    still owed — an end-of-batch sign-out an emergency stop halted, or one that failed.

    Such a number has no sale yet (the sign-out is what writes it), so `sold_offer_id` is
    empty and the row had no *Sign out* at all: the held reason said *sign it out by hand*,
    and there was no hand (`bugs.md`, 2026-11-18, F1). The row's *Sign out* is the same resume
    a sold row's is, `POST /offers/{id}/settle`. ``None`` for every number the buyer never
    acknowledged: that is a question for a person (**D98**), not a sign-out."""
    owed_sign_out_to: str | None = None
    """The buyer's key, beside ``owed_sign_out_offer_id``."""
    sold_signed_out: bool = True
    """Whether the credential has actually gone. A sale whose offer is still signed in is the
    one an operator has to come back to; defaults True so a row with no offer never invites an
    action it cannot take."""
    """The hand-sale holding this account, if one is open.

    An `offered` account is normally a run mid-conversation, and the row refuses *Sell by hand*
    on it for good reason. This distinguishes the other cause: a sale the operator started and has
    not finished, which they must be able to walk back into."""

    @classmethod
    def from_account(
        cls,
        account: Any,
        *,
        stale_before: datetime,
        proxy_health: str | None = None,
        proxy_host: str | None = None,
        proxy_provider: str | None = None,
        ready: bool = False,
        blocker: str | None = None,
        hand_sale_offer_id: int | None = None,
        sale: Any = None,
        clearing: str | None = None,
        owed_sign_out: tuple[int, str] | None = None,
        new_exit_refused: str | None = None,
    ) -> AccountSummary:
        return cls(
            new_exit_refused=new_exit_refused,
            owed_sign_out_offer_id=owed_sign_out[0] if owed_sign_out else None,
            owed_sign_out_to=owed_sign_out[1] if owed_sign_out else None,
            notes=account.notes,
            clearing=clearing,
            sold_at=getattr(sale, "sold_at", None),
            sold_to=getattr(sale, "buyer_key", None),
            # Net of corrections, attached by `_sales_for`; a bare `Sale` reads its booked figure.
            sold_price_cents=getattr(sale, "net_cents", getattr(sale, "price_cents", None)),
            sold_quoted_cents=getattr(sale, "quoted_price_cents", None),
            sold_deadline_at=getattr(sale, "verification_deadline_at", None),
            sold_unpriced=getattr(sale, "price_source", None) == "unstated",
            sold_source=getattr(sale, "source", None),
            # The refusal wins once there is one: after a buyer hands a number back, its own
            # receipt is the sentence that stopped being true.
            sold_said=(
                getattr(sale, "refused_detail", None)
                if getattr(sale, "rejected_at", None)
                else None
            )
            or getattr(sale, "raw_price_line", None),
            # Attached by `_sales_for`, which does the join once for the whole page. Read with
            # `getattr` like every other field here, so a caller that passes a bare `Sale` —
            # the drawer's `any_state` path did until this joined too — degrades to null rather
            # than raising.
            sold_by=getattr(sale, "seller_label", None),
            sold_by_masked=getattr(sale, "seller_masked", None),
            sold_verified_at=getattr(sale, "verified_at", None),
            sold_rejected_at=getattr(sale, "rejected_at", None),
            sold_blocked_at=getattr(sale, "blocked_at", None),
            sold_offer_id=getattr(sale, "offer_id", None),
            sold_signed_out=bool(getattr(sale, "signed_out", True)),
            phone=account.phone,
            phone_masked=mask(account.phone),
            username=account.username or "",
            first_name=account.first_name or "",
            last_name=account.last_name or "",
            liveness=str(account.liveness),
            availability=str(account.availability),
            country_iso=account.country_iso,
            country_name=country_name(account.country_iso),
            country_source=str(account.country_source),
            dial_code=account.dial_code or dial_code_for(account.country_iso),
            twofa_present=bool(account.twofa_present),
            twofa_password_stored=account.twofa_password_enc is not None,
            twofa_wall=bool(account.twofa_wall),
            proxy_id=account.proxy_id,
            proxy_health=proxy_health,
            proxy_host=proxy_host,
            proxy_provider=proxy_provider,
            import_id=account.import_id,
            imported_at=account.imported_at,
            register_time=account.register_time,
            reg_outcome=account.reg_outcome,
            last_verified_at=account.last_verified_at,
            verify_result=account.verify_result,
            held_reason=account.held_reason,
            disposition=str(account.disposition) if account.disposition else None,
            dialable=bool(account.dialable),
            is_stale=(account.last_verified_at is None or account.last_verified_at < stale_before),
            ready=ready,
            blocker=blocker,
            other_sessions=account.other_sessions,
            session_created_at=account.session_created_at,
            sessions_endable_at=_endable_at(account),
            waiting_until=account.waiting_until,
            waiting_kind=account.waiting_kind,
            flood_until=account.flood_until,
            retry_at=_retry_at(account),
            hand_sale_offer_id=hand_sale_offer_id,
        )


class AccountEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    at: Utc
    kind: str
    from_state: str | None
    to_state: str | None
    actor: str
    detail: dict | None


class ProxyOut(BaseModel):
    """Host and port only. The credentials exist; they are never displayed."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    host: str
    port: int
    has_credentials: bool
    health: str
    provider: str | None = None


def _endable_at(account: Any):
    from ..services.possession import endable_at

    return endable_at(account)


def _retry_at(account: Any):
    from ..services.unreachable import next_try_at

    return next_try_at(account)


class AccountDetail(AccountSummary):
    telegram_user_id: int | None = None
    api_id: int | None = None
    api_hash_present: bool = False
    """Whether a key is stored. The key itself is fetched separately and on purpose."""
    device_fingerprint: dict = Field(default_factory=dict)
    has_photo: bool = False
    photo_at: Utc | None = None
    """Null means nobody has looked yet — different from an account with no photo."""
    dialogs: dict = Field(default_factory=dict)
    dialogs_at: Utc | None = None
    scrubbed_at: Utc | None = None
    """When this account was last cleared back to what a fresh signup looks like. An empty
    username on a cleared account is a fact about the clear, not a gap in the sidecar."""
    reg_provider: str | None = None
    sidecar_country: str | None = None
    cost_cents: int | None = None
    # `notes` is inherited from `AccountSummary`, which carries it for the table's Note column.
    # So is `reg_outcome` since §213, for the Inventory table's **Registered** column. Both were
    # declared here once; a field that moves up to the summary has to leave here and leave the
    # route's keyword list with it, or `AccountDetail(**base.model_dump(), reg_outcome=…)` is
    # the same name twice and Python refuses the call outright. The good failure — the whole
    # drawer 500s the moment it is forgotten, rather than quietly shadowing the parent.
    vault_path: str
    proxy: ProxyOut | None = None
    other_sessions_detail: list[dict] = Field(default_factory=list)
    """The other devices at the last check — device, app, address, country and dates, as the
    account's own Devices screen would list them. No secret in it."""
    events: list[AccountEventOut] = Field(default_factory=list)


class SidecarFileOut(BaseModel):
    """The `<phone>.json` as the vault holds it, split into what the app used and what it
    did not. Secrets arrive as `{"__secret__": true, "length": n}` — never as a value."""

    present: bool = False
    path: str | None = None
    size: int | None = None
    sha256: str | None = None
    modified_at: Utc | None = None
    error: str | None = None
    keys: int = 0
    mapped: dict = Field(default_factory=dict)
    extra: dict = Field(default_factory=dict)
    pending: dict = Field(default_factory=dict)
    """Unfinished business — a 2FA reset timer, an SMS recovery, a sessions reset due."""


class SessionFileOut(BaseModel):
    """What the `.session` database *is*. The auth key is reported as a length and never
    as bytes: 256 is the number that means the credential is whole (**V2**)."""

    present: bool = False
    path: str | None = None
    size: int | None = None
    sha256: str | None = None
    modified_at: Utc | None = None
    error: str | None = None
    dc_id: int | None = None
    server_address: str | None = None
    port: int | None = None
    auth_key_bytes: int | None = None
    schema_version: int | None = None
    tables: dict[str, int] = Field(default_factory=dict)


class AccountFilesOut(BaseModel):
    phone: str
    directory: str
    sidecar: SidecarFileOut
    session: SessionFileOut


class SecretOut(BaseModel):
    """One secret, handed over because someone asked for it by name and it was audited.

    Never part of `AccountDetail`: a field on the detail model would be sent on every drawer
    open, logged by every proxy in between, and cached by the browser. This is a separate
    request with its own audit line.
    """

    phone: str
    field: str
    value: str


class AccountPage(Page[AccountSummary]):
    counts: AccountStats | None = None
    """``GET /accounts/stats`` of the same moment as the rows, with ``with_counts``: the page
    holds one against the other, and of two moments they disagree while the stock moves."""


class AccountStats(BaseModel):
    total: int
    by_availability: dict[str, int]
    by_liveness: dict[str, int] = Field(default_factory=dict)
    """The other axis. `banned` and `dead` are liveness values and never availabilities —
    reading them out of `by_availability` silently always returned zero."""
    by_disposition: dict[str, int] = Field(default_factory=dict)
    """The fate of set-aside stock — `frozen` · `banned` · `dead` · `deleted`. A breakdown
    within `quarantined`; the generic *Set aside* count is `quarantined` minus the sum of
    these. Empty until an account is given a fate by hand."""
    ready: int = 0
    """Sellable *and* unblocked today: exit up, price live, a buyer that wants the country.
    `sellable` is stored state; this is the answer to what can be sold right now."""
    by_country: dict[str, int]
    twofa_gap: int
    twofa_wall: int = 0
    """Cloud-password-wall sessions: saved at the wall, never signed in (§240), so Telegram
    refuses them and no reset can be asked for. Unrecoverable, and mixed into Dead with the
    genuinely-revoked; the *never signed in* filter and the row pill count off this."""
    stale: int
    country_ambiguous: int
    unreachable: int = 0
    """Accounts whose last dial never reached Telegram, over the whole inventory. The header's
    *Fresh exit* acts on all of them, so it may not count only the page in view."""
    sellers_ready: int = 0
    """Connected Telegram accounts that could carry an offer right now — `seller_choices` for
    the `offers` role. Zero means every `ready` account below is ready for nobody: readiness
    asks about the account and never whether the app can speak."""
    open_quarantine: int
    imports: int


class FacetOptionOut(BaseModel):
    """One filter option with its true server-wide count under the other active filters."""

    value: str
    label: str
    count: int


class AccountFacetsOut(BaseModel):
    """Disjunctive facet counts for Inventory's multi-select filters."""

    total: int
    countries: list[FacetOptionOut] = Field(default_factory=list)
    availabilities: list[FacetOptionOut] = Field(default_factory=list)
    dispositions: list[FacetOptionOut] = Field(default_factory=list)
    liveness: list[FacetOptionOut] = Field(default_factory=list)
    twofa: list[FacetOptionOut] = Field(default_factory=list)
    proxy_health: list[FacetOptionOut] = Field(default_factory=list)
    proxy_providers: list[FacetOptionOut] = Field(default_factory=list)
    reg_outcomes: list[FacetOptionOut] = Field(default_factory=list)
    imports: list[FacetOptionOut] = Field(default_factory=list)
    blockers: list[FacetOptionOut] = Field(default_factory=list)
    sold_to: list[FacetOptionOut] = Field(default_factory=list)
    sold_by: list[FacetOptionOut] = Field(default_factory=list)
    sale_status: list[FacetOptionOut] = Field(default_factory=list)
    sold_quoted: list[FacetOptionOut] = Field(default_factory=list)
    sold_price: list[FacetOptionOut] = Field(default_factory=list)
    sold_window: list[FacetOptionOut] = Field(default_factory=list)
    worth: list[FacetOptionOut] = Field(default_factory=list)
    ready_count: int = 0
    """Of the whole list, like the four below: the page under the table is one part of it."""
    worth_cents: int = 0
    worth_stale_count: int = 0
    quoted_cents: int = 0
    paid_cents: int = 0
    fresh_count: int = 0
    stale_count: int = 0
    with_notes_count: int = 0
    without_notes_count: int = 0


class AccountPatch(BaseModel):
    notes: str | None = None
    notes_seen: str | None = None
    """The note as it read when the person began to type over it. Sent with ``notes``, it keeps the
    lines the app has written since (``domain.notes``)."""
    held_reason: str | None = None
    cost_cents: int | None = Field(default=None, ge=0)


class ExitRequest(BaseModel):
    """One exit: typed by hand in the format the providers publish, or one of the saved
    proxies picked by name (*Connects → Proxy*). Exactly one of the two.

    ``line`` empty is not a request to clear — that is ``DELETE``, deliberately, because
    "save an empty box" and "stop dialling through anything" read alike and only one of them
    is what an operator meant to press.
    """

    line: str | None = Field(default=None, min_length=3, max_length=255)
    """``host:port`` or ``host:port:username:password``."""
    proxy_id: int | None = None
    """A saved proxy's id, as the list on *Connects → Proxy* gives it. Only a saved one."""
    kind: str = Field(default="socks5", pattern="^(socks5|socks4|http)$")
    """The transport ``line`` speaks. A saved proxy carries its own."""
    verify: bool = True
    """Prove it: queue a verification through the new exit. A sign-in is the only thing that
    says an exit works for *this* account (**B3**)."""

    @model_validator(mode="after")
    def _one_exit(self) -> ExitRequest:
        if (self.line is None) == (self.proxy_id is None):
            raise ValueError("Give the exit line, or pick a saved proxy — one of the two.")
        return self


class ExitOut(BaseModel):
    """What the account now dials through, and what was queued to prove it."""

    phone: str
    proxy: ProxyOut | None = None
    verify_task_id: int | None = None
    detail: str


class BulkAction(BaseModel):
    action: str = Field(
        pattern="^(hold|release|quarantine|verify|refresh_exit|set_exit|provider_exit|end_sessions"
        "|scrub|frozen|banned|dead|deleted|waiting|duplicate|reset_2fa|recover_frozen)$"
    )
    """``hold`` · ``release`` · ``quarantine`` · ``verify`` are the standing actions;
    ``refresh_exit`` gives an unreachable account a fresh kookeey exit (a new IP in its own
    country) and re-verifies it; the six fates — ``frozen`` · ``banned`` · ``dead`` ·
    ``deleted`` · ``waiting`` · ``duplicate`` — set an account aside with a recorded
    disposition, and every one of them is reversed by ``release``.

    ``set_exit`` · ``end_sessions`` · ``scrub`` are three of the registrator console's four
    per-account buttons, over a selection instead of over one account: point them all at one
    typed exit line and prove it, sign every *other* device out of each, and clear each back
    to what a fresh signup looks like. Each is the single-account route's own service called
    once per phone — same guards, same audit line, same queued task — so a batch can refuse
    one number without abandoning the rest. The console's fourth button, *Sign out*, has no
    bulk form on purpose: here a sign-out **is** the sale, and settlement is the one door
    (**B7**, **I3**).

    ``provider_exit`` gives each account its **own** exit from a connected proxy account —
    ``provider`` names which — in the account's own country, a fresh sticky session tested before
    it is used and verified through after (``services/provider_exits.py``). One task per account,
    so it is queued here and proved in the background; ``set_exit`` is the one-exit-for-all form.

    ``reset_2fa`` · ``recover_frozen`` are the two recovery workflows, each the bulk form of a
    screen's own button: queue ``account.resetPassword`` for the password-wall stock on the
    *2FA waiting* tab, and put a frozen number back through verification to find out whether
    Telegram's freeze has lifted. **Both were implemented and routed while this pattern still
    listed neither**, so every press answered 422 and the two tabs' headline buttons did
    nothing at all — a reminder that the validator is part of the feature, not paperwork
    around it."""
    phones: list[str] = Field(min_length=1, max_length=500)
    reason: str | None = None
    until: Utc | None = None
    """For ``waiting`` only: when the wait ends. The hourly sweep releases the account then
    and re-checks it, so the date is acted on rather than remembered (**D57**) — or holds it,
    when a buyer may have it and nobody has said otherwise (**D98**)."""
    line: str | None = Field(default=None, min_length=3, max_length=255)
    """For ``set_exit`` only: ``host:port`` or ``host:port:username:password``, the line a
    provider published. Required there — unless ``proxy_id`` names a saved proxy instead — and
    refused as a request rather than discovered as a skip: an empty box is not an instruction to
    clear every selected account's exit."""
    proxy_id: int | None = None
    """For ``set_exit`` only, instead of ``line``: one of the saved proxies (*Connects →
    Proxy*)."""
    kind: str = Field(default="socks5", pattern="^(socks5|socks4|http)$")
    """For ``set_exit`` only: the transport that line speaks."""
    provider: str | None = Field(default=None, pattern="^(nodemaven|kookeey)$")
    """For ``provider_exit`` only, and required there: the connected proxy account each exit is
    composed from. Never guessed — with two connected, which one is the operator's choice."""
    buyer_does_not_have_it: bool = False
    """For ``release``, and for ``waiting``, which is a release with a date: a person's word
    that the buyer of a number's open offer does not have it. Without it, either one on a number
    a buyer may be signed in to — a sign-out that is owed, an answer nobody could read
    (**D98**) — comes back under ``skipped`` with the code ``account.with_a_buyer`` and the
    buyer's name, and nothing moves. With it, the number is released, or waits, and the trail
    says who said so (``account.released_from_a_buyer``)."""

    @model_validator(mode="after")
    def _the_word_belongs_to_release(self) -> BulkAction:
        if self.buyer_does_not_have_it and self.action not in {"release", "waiting"}:
            raise ValueError("buyer_does_not_have_it is only read by release and waiting.")
        return self

    @model_validator(mode="after")
    def _line_belongs_to_set_exit(self) -> BulkAction:
        if self.action == "set_exit":
            has_line = bool((self.line or "").strip())
            if has_line == (self.proxy_id is not None):
                raise ValueError(
                    "set_exit needs the exit line to point these accounts at, or a saved proxy "
                    "— one of the two."
                )
        elif self.line is not None or self.proxy_id is not None:
            raise ValueError("line and proxy_id are only read by set_exit.")
        if self.action == "provider_exit":
            if self.provider is None:
                raise ValueError("provider_exit needs the proxy account to compose the exits from.")
        elif self.provider is not None:
            raise ValueError("provider is only read by provider_exit.")
        return self


class TwofaRecoveryBatchPreviewRequest(BaseModel):
    """An explicit, bounded selection; no filter is ever interpreted as "all accounts"."""

    phones: list[str] = Field(min_length=1, max_length=500)

    @field_validator("phones")
    @classmethod
    def _normalize_phones(cls, phones: list[str]) -> list[str]:
        normalized = [phone.strip().removeprefix("+") for phone in phones]
        if any(
            not phone.isascii() or not phone.isdigit() or not 5 <= len(phone) <= 20
            for phone in normalized
        ):
            raise ValueError("Each phone must contain 5–20 digits, with an optional leading +.")
        if len(set(normalized)) != len(normalized):
            raise ValueError("Duplicate phone numbers are not allowed in a recovery batch.")
        return normalized


class TwofaRecoveryBatchItemOut(BaseModel):
    account_id: int | None
    phone_masked: str
    status: str
    reason: str | None = None
    task_id: int | None = None
    task_state: str | None = None
    waiting_until: str | None = None


class TwofaRecoveryBatchOut(BaseModel):
    """Preview and resumable per-account progress; contains no credential fields."""

    batch_id: str
    state: str
    created_by: str
    created_at: Utc
    expires_at: Utc
    confirmed_at: Utc | None = None
    total: int
    eligible_count: int
    already_active_count: int
    blocked_count: int
    queued_count: int
    running_count: int
    waiting_count: int
    completed_count: int
    failed_count: int
    restricted_count: int
    skipped_count: int
    items: list[TwofaRecoveryBatchItemOut]


class ExitProvidersRequest(BaseModel):
    """The accounts *Change proxy → From a proxy account* would move — asked before it does."""

    phones: list[str] = Field(min_length=1, max_length=500)


class ExitProviderOut(BaseModel):
    """One proxy account exits can be composed from, and what it would do to the selection."""

    key: str
    name: str
    connected: bool
    usable: bool
    reason: str | None = None
    """Why it cannot be used right now, in words; ``None`` when it can."""
    gateway: str
    accounts: int
    """Accounts in inventory dialling through this provider now."""
    movable: int
    """Of the accounts asked about: how many would be moved onto it."""
    is_default: bool = False
    """The operator's default proxy account — the one *Change proxy* opens on when two are
    usable. Without a default, nothing is chosen for the operator (2026-10-20)."""
    skipped: dict[str, int] = Field(default_factory=dict)
    """…and why the rest would not, counted by reason (``already on it`` · ``sold`` · …)."""


class ExitProvidersOut(BaseModel):
    providers: list[ExitProviderOut]
    on: dict[str, int] = Field(default_factory=dict)
    """The accounts asked about, by the provider they dial through now (``none`` for no exit)."""


class ImportRequest(BaseModel):
    source_path: str = Field(min_length=1)
    note: str | None = Field(default=None, max_length=500)
    """A short operator note shown beside the path in history. Bounded so a paste gone
    wrong cannot wedge a book-length string into the report."""
    verify_after: bool = True
    """Accepted for compatibility; imports from the API always verify after copying."""
    check_proxies: bool = True
    """Accepted for compatibility; imports always check their configured exits."""
    scan_conversations: bool = True
    """Accepted for compatibility; admitted accounts always receive conversation classification.

    The server deliberately does not provide a partial-import mode through this endpoint. The
    flags remain in the schema so older clients can upgrade without breaking their payloads, but
    the persisted task always records all three workflow stages as enabled.
    """


class ImportPreviewRequest(BaseModel):
    source_path: str = Field(min_length=1)
    check_proxies: bool = True
    """Probe each distinct exit now, synchronously. False makes the preview purely local
    (scan + classify + duplicate/orphan lookups) with no network round-trip."""

    # `scan_conversations` used to sit here, documented as "the intent to scan after import;
    # carried through to the start request if unchanged". Neither half was ever true:
    # `preview_import` never read it, `preview()` has no such parameter, and the start route
    # hardcodes the scan on for every import — so there was no intent to carry and nothing to
    # carry it to. A request field that changes nothing is a promise the API cannot keep.


class ImportPreviewItemOut(BaseModel):
    stem: str
    phone_masked: str
    status: str
    """new · duplicate · reimport · resolves_orphan · orphan · two_numbers · unreadable ·
    incomplete · legacy"""
    detail: str
    country_iso: str | None = None
    country_name: str | None = None
    existing_availability: str | None = None
    missing_required: list[str] = Field(default_factory=list)
    """Sidecar fields without which the pair can never be dialled."""
    missing_recommended: list[str] = Field(default_factory=list)
    """Survivable gaps, shown but never blocking."""
    proxy_label: str | None = None
    """``host:port`` only. The credentials exist; they are never sent to the UI (**I7**)."""
    proxy_code: str | None = None
    """reachable · no_telegram · auth_failed · refused · unreachable · dns_failed · no_proxy ·
    unsupported"""
    proxy_detail: str | None = None
    proxy_provider: str | None = None
    """`kookeey` · `other` · `none` — inferred from the hostname, never stored."""
    twofa_reset_at: str | None = None
    """The registrator's own date, ISO-8601: when its reset completes (``timer``), else when it
    expects to claim the number again. Never a date this app set."""
    twofa_state: str | None = None
    """`held` (the sidecar carries the cloud password) · `protected` (the registrator says one
    stands and did not hand it over — a week in 2FA Waiting after verification, **D84**) ·
    `wall` (saved at the password wall, never signed in — 2FA Waiting, undialled, §240) ·
    `timer` (that wall with the registrator's own reset running from it — parked the same way,
    with the registrator's date; on it the registrator wipes the old account and re-registers
    the number) · `reregister` (the registrator's reset is complete: the number is free to
    register again and this session is deauthorised — it dials dead, and the fresh pair
    re-imports over it) · null. The sidecar's word, never the password (**I7**)."""


class DeliveryFolderOut(BaseModel):
    """A folder the operator can pick instead of typing its path (§237).

    Found beside the deliveries already imported — the immediate subfolders of every parent
    that a recorded import came from, plus the configured import roots — never from anything
    the browser sent. ``imported_as`` names the newest import of exactly this path, so a
    delivery already taken in is marked rather than hidden: re-importing is the documented way
    to pick up files added later (**B1**)."""

    path: str
    name: str
    parent: str
    modified_at: Utc
    pairs: int
    """``.session`` files at the folder's top level — what the pre-scan would count as pairs."""
    imported_as: int | None = None
    imported_at: Utc | None = None


class ImportPreviewOut(BaseModel):
    """What an import would do — duplicates, orphans and unreadable files found before
    anything is copied."""

    source_path: str
    found: int
    new: int
    duplicates: int
    resolves_orphans: int
    orphans: int
    unreadable: int
    incomplete: int = 0
    two_numbers: int = 0
    """Pairs whose file name says one number and whose ``.json`` another: held aside."""
    proxy_failing: int = 0
    twofa_held: int = 0
    """New pairs that arrive with their cloud password — sellable as they are."""
    twofa_protected: int = 0
    """New pairs marked password-protected without the password: each waits about a week in
    2FA Waiting after verification, on its own (**D84**)."""
    twofa_wall: int = 0
    """New pairs the registrator saved at the cloud-password wall — never signed in. They
    import for the record, Telegram refuses them, and the row says why (§240)."""
    twofa_timer: int = 0
    """New pairs the registrator started Telegram's reset on from the wall: parked in 2FA
    Waiting undialled like the wall, with the registrator's completion date — the
    registrator's to re-register on that date, not this app's to sell."""
    twofa_reregister: int = 0
    """New pairs whose reset the registrator has completed: the old account is wiped and the
    number is free to register again. The session dials dead; the fresh pair re-imports."""
    legacy: int
    exits: int = 0
    """How many distinct exits the folder's pairs dial through."""
    exits_tried: int = 0
    """How many of them the pre-scan dialled: all of them up to 48, a sample spread across
    the folder beyond that (**D264**). Every exit is checked by the health scan afterwards."""
    by_country: dict[str, int]
    warnings: list[str]
    items: list[ImportPreviewItemOut]
    items_left_out: int = 0
    """Rows the answer does not carry (**D264**). The counts above are of everything; the
    rows stop at 1,000, those that need a person first. ``0`` for a folder answered whole."""


class PrescanOut(BaseModel):
    """A pre-scan that was asked for: how far it is, and its answer once it has one
    (**D264**). Kept in memory: after a restart it is not known, and is asked for again."""

    id: str
    source_path: str
    stage: str
    """``waiting`` (another folder is being read) · ``reading`` · ``exits`` (the pairs are
    read, the exits are being tried) · ``done`` · ``failed``."""
    done: int = 0
    total: int = 0
    """Pairs read, and pairs in the folder. ``total`` is ``0`` until the folder is listed."""
    error: str | None = None
    preview: ImportPreviewOut | None = None


class ReadinessCheckOut(BaseModel):
    key: str
    label: str
    ok: bool
    detail: str


class ReadinessOut(BaseModel):
    """Whether one account could actually be sold right now, and if not, what to fix."""

    phone_masked: str
    ready: bool
    blocker: str | None = None
    """The key of the *first* failed check — the one worth acting on."""
    best_buyer: str | None = None
    best_price_cents: int | None = None
    checks: list[ReadinessCheckOut] = Field(default_factory=list)


class ReadinessSummaryOut(BaseModel):
    """The same checks across a set of accounts, counting only each one's first failure."""

    total: int
    ready: int
    in_flight: int
    set_aside: int = 0
    """Quarantined under a fate — dead, banned, frozen, deleted, duplicate, waiting. Not a
    blocker: nothing to fix, and not counted as one (§243)."""
    blockers: dict[str, int]
    revenue_cents: int


class ImportScanOut(BaseModel):
    """Progress of the health scan that follows an import — and its verdict."""

    import_id: int
    total: int
    """Accounts this import took custody of. Since **D69** a refused number keeps its row, so
    the rows are the custody and the denominator cannot shrink while the scan runs."""
    checked: int
    pending: int
    retrying: int = 0
    """Accounts being re-dialled through a **fresh exit** right now (**D43**). Their last verdict
    was `unreachable` — a fact about the network, not the account — so it is being superseded
    rather than reported. Counted inside `pending`: the scan is not finished while one is."""
    admitted: int = 0
    """Still inventory: Telegram either accepted them or has not answered yet — every row this
    import brought in that is not set aside as `dead` or `banned`."""
    rejected: int = 0
    """Set aside as `dead` or `banned` — Telegram's refusal (**D41**), or the same fate filed by
    hand. Since **D69** they are still *rows*, with the verdict in the note and the pair still in
    the vault, and they are counted **off the rows** by the History table's own rule (§262): this
    read the quarantine table, which D69 stopped writing, and said 0 beside 36 dead. `admitted`
    and this add up to `total`."""
    sellable: int
    outcomes: dict[str, int]
    proxies: list[dict]
    duplicates: int
    quarantined: int = 0
    """Pairs this import refused: a broken session, or a sidecar too thin to dial."""
    twofa_wall: int = 0
    """Accounts this import admitted that the registrator had saved at the cloud-password wall —
    never signed in (§240). **Its own count over the admitted rows, not a subset of `rejected`**:
    it is known at admission, `rejected` is known at dial time, and a wall session that verifies
    alive belongs to the first and not the second."""
    shared: int = 0
    """Accounts another device is signed in to as well, by their last check. A buyer may refuse
    such a number (**B7b**), and somebody may be using it."""
    stopped: int = 0
    """Dials withdrawn by *Stop importing* before they ran (``POST /imports/{id}/stop``) —
    neither checked nor waiting, and also under ``outcomes.stopped``. *Scan again* asks for
    them."""
    twofa_waiting: int = 0
    """In Inventory's *2FA Waiting* tab, by that tab's own rule (**D81**)."""
    twofa_reset: int = 0
    """Of those, the numbers whose seven-day reset is running or will be asked for. The others
    wait for a password: saved at the wall, or never dialled since the registrator called them
    protected."""
    availability: dict[str, int] = Field(default_factory=dict)
    """Where the imported accounts ended up — the admission verdict, not the raw outcomes."""
    readiness: ReadinessSummaryOut | None = None
    verification_skipped: bool = False
    """True when the operator imported with ``verify_after=false``. ``done`` is then a fact
    rather than a wait — nothing was ever queued to finish."""
    done: bool


class ImportStopOut(BaseModel):
    """What *Stop importing* stopped (``POST /imports/{id}/stop``): the copy, at the next
    pair, and every dial of the health scan not yet started. Idempotent — pressed twice, or
    on a run with nothing left running, it answers with zeros."""

    import_id: int
    copy_stopped: bool
    """A live ``import_path`` task for this run was cancelled: it stops after the pair it is
    on, and no scan is scheduled for what it copied."""
    stopped: int
    """Dials withdrawn before they ran."""
    finishing: int
    """Dials already in flight — a thread cannot be interrupted mid-dial (**B23**) — that
    finish and record their verdict."""
    exit_checks: int
    """Exit checks (``check_proxies``) queued by this import and withdrawn."""
    source: str = "folder"
    """Whose files the import was reading (review I4): ``folder`` — the operator's own, left
    untouched · ``delivery`` — an archive sent to the app, kept and put back on its card to
    be accepted again · ``archive`` — a ``.zip`` of the operator's that the app unpacked."""


class ImportItemOut(BaseModel):
    phone_masked: str
    outcome: str
    detail: str | None
    country_iso: str | None


class HubUploadOut(BaseModel):
    """Where an import's accounts are on their way to the hub (H-36, D235)."""

    state: str
    """waiting · sent (the hub has it and is checking) · done · parked (the hub refused it)."""
    attempts: int = 0
    next_try_at: str | None = None
    error: str | None = None
    to_send: int = 0
    accounts: dict[str, int] | None = None
    """The hub's counts once it has checked: accepted, duplicate, rejected, quarantined."""
    sent_at: str | None = None


class ImportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_path: str
    # No `source_kind`. It is a column on the run row and it is written exactly once, as the
    # literal "folder", by the only code that creates a run — so publishing it gave every
    # client a constant to carry, and no screen has ever drawn it. The column stays: it is
    # cheap, and the day an import comes from something other than a folder it is where that
    # fact belongs.
    started_at: Utc
    finished_at: Utc | None
    found_pairs: int
    imported: int
    duplicates_skipped: int
    quarantined: int
    orphans_resolved: int
    operator_note: str | None
    status: str
    """running · completed · failed — the import's own lifecycle, from the run row."""
    error: str | None = None
    """Why it is not `completed`, already sanitized to one line by ``Importer._safe_error``.

    The same string ``/imports/{id}/report`` has always returned; it is here so the *list* can
    tell a run the operator cancelled from one that failed. ``cancel_task`` records a
    cancellation by writing ``"cancelled by operator"`` here and closing the row, so `status`
    alone says **failed** — and telling operators their own cancellation failed is a lie the
    data does not require. Null on a run that finished.
    """
    admitted: int = 0
    """How many of this import's accounts Telegram actually accepted, *now*.

    `imported` is what the import did: it took custody of a pair and wrote a row. Admission
    is a later and different question, and the two can disagree completely — Batch08 on
    2026-09-01 imported 11 and was admitted 0, because every session had been revoked. The
    history row said "Imported 11" and the operator would have read that as eleven accounts
    gained (**D41**: custody and admission are separate)."""
    refused: int = 0
    """Numbers from this delivery that cannot be sold: accounts set aside as `dead` or `banned`.

    Counted off the accounts since **D69** — a refusal keeps the row, so the quarantine table no
    longer learns about it. Every refusal from before that is still counted, because the migration
    that came with D69 gave those numbers their rows back. An account the *operator* later marks
    dead by hand counts too, which is right for the question this column asks: what did this
    folder bring in that turned out to be no good."""
    twofa_wall: int = 0
    """How many of the accounts this delivery brought in the registrator had saved at the
    cloud-password wall — sessions that never signed in (§240). Not a fault Telegram found; one
    the delivery arrived with, and **counted beside `refused` rather than inside it**: the two
    are read at different moments, and a wall session that verifies alive is in this and not in
    that."""
    hub: HubUploadOut | None = None
    """Where the accounts this import added are on their way to the hub (H-36, D235). Null
    when it has nothing to send: it added none, they came from the hub, or sending is off."""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def batch_id(self) -> int:
        """The ID a person reads: five digits, never another batch's (**D270**)."""
        return batch_id(self.id)


class ActiveImportOut(BaseModel):
    """An import whose run row has no ``finished_at`` yet — what the Imports page uses to
    reconnect after a browser refresh. ``task_id`` is the live ``import_path`` task when one
    exists; it is null when the row was abandoned by a crashed process and is now orphaned."""

    import_id: int
    source_path: str
    started_at: Utc
    status: str
    task_id: int | None = None
    task_state: str | None = None


class ImportReportOut(BaseModel):
    """What the completion modal renders. Counts always reconcile.

    The counts are of the whole import. ``items`` is at most a thousand rows (D264), those
    that need a person first; ``items_left_out`` says how many more ``report.csv`` has.
    """

    import_id: int
    source_path: str
    found: int
    imported: int
    duplicates_skipped: int
    quarantined: int
    orphans_resolved: int
    duration_ms: int
    by_country: dict[str, int]
    warnings: list[str]
    items: list[ImportItemOut]
    items_left_out: int = 0
    """Rows of the import that ``items`` does not carry. Nought for an import that fits."""
    reconciles: bool
    status: str
    """running · completed · failed — drives the report modal's headline."""
    error: str | None = None
    """Sanitized fatal-failure message, when ``status == "failed"``."""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def batch_id(self) -> int:
        """The ID a person reads: five digits, never another batch's (**D270**)."""
        return batch_id(self.import_id)


class QuarantineResolveIn(BaseModel):
    """Which open quarantine items to mark as seen. Nothing is deleted.

    Either is enough; neither is refused. There is no "all" on purpose — a quarantine holds
    the artefacts an import could not turn into accounts, and emptying it should be a thing
    somebody chose, not a default.
    """

    ids: list[int] | None = None
    reason: str | None = Field(
        default=None,
        pattern="^(orphan_session|orphan_sidecar|bad_sidecar|bad_session|legacy_marker"
        "|collision|dead_session|banned_account)$",
    )


class QuarantineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reason: str
    phone_masked: str | None
    filename: str
    note: str | None
    created_at: Utc
    resolved_at: Utc | None
    import_id: int | None


class QuarantinedFileOut(BaseModel):
    """One artefact held for a refused number, and where it is. Nothing is destroyed by a
    rejection, and this is the sentence that proves it."""

    filename: str
    stored_path: str


class ConversationScanRequest(BaseModel):
    """Start a conversation-classification scan over one account.

    ``store_details`` keeps per-conversation metadata rows; the scan's counts are always
    stored either way. No message content is ever collected.
    """

    store_details: bool = False


class ConversationScanCancelOut(BaseModel):
    """The result of soft-cancelling an account's active scan."""

    scan_id: int
    task_id: int | None = None
    """The queued task that was marked DEAD, when one existed (null for an orphaned scan)."""
    status: str


class ConversationScanOut(BaseModel):
    """The counts a scan produced — the deliverable of the classification workflow."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int | None = None
    seller_account_id: int | None = None
    status: str
    total_conversations: int
    person_count: int
    bot_count: int
    group_count: int
    supergroup_count: int
    channel_count: int
    unknown_count: int
    started_at: Utc
    finished_at: Utc | None
    error: str | None
    created_at: Utc
    updated_at: Utc


class AccountConversationOut(BaseModel):
    """One conversation's classified metadata. Never message content."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int | None = None
    seller_account_id: int | None = None
    scan_id: int
    external_conversation_id: int | None
    conversation_type: str
    title: str
    username: str
    is_archived: bool
    is_pinned: bool
    last_activity_at: Utc | None
    member_count: int | None = None
    unread_count: int | None = None
    details: dict | None = None
    """The rest of what the scan read, keyed like ``DialogDetails`` plus ``verified``. Null
    for rows stored before the scan kept it. Names, flags, counts and dates — never text."""


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    state: str
    attempts: int
    last_error: str | None
    result: dict | None
    created_at: Utc
    updated_at: Utc
    started_at: Utc | None = None
    """When the try in hand, or the last one, began (review W6). ``None`` until it is first
    claimed."""
    finished_at: Utc | None = None
    """When that try ended. ``None`` while it runs — and for a try lost with the app."""
    acknowledged_at: Utc | None = None
    """Set when the operator accepted that a dead task will not succeed. The state stays
    ``dead``: this says a person has seen it, not that the work ran."""


class DeadTaskOut(BaseModel):
    """One piece of background work that gave up, as the Lanes tab lists it.

    Only work nobody has looked at: a task withdrawn on purpose (*Cancel*, *Stop importing*, a
    deleted account…) is seen when it is withdrawn, and a dismissed one is seen by whoever
    dismissed it. This is the list the bell's *"background work gave up"* counts.
    """

    id: int
    kind: str
    phone: str | None
    """The number the task was about, where it was about one."""
    about: str | None
    """What the task was about, in a word a person recognises: the number, or an import's folder."""
    last_error: str | None
    attempts: int
    gave_up_at: Utc
    retryable: bool
    """Whether ``POST /tasks/{id}/retry`` will queue it again. Only an import or a chat scan:
    everything else is retried by the sweep that made it, or by a person on its own screen."""


class BestPriceOut(BaseModel):
    """Who pays most for one country right now, and why the others do not.

    ``alternatives`` carries every buyer with its own blocking reason rather than only the
    winner, because a caller shown one number has no way to tell *"nobody else came close"*
    from *"three buyers pay more and are all full"*, and those mean opposite things about
    what to do next.
    """

    country_iso: str
    country_name: str
    dial_code: str | None
    buyer: str | None
    """None when no buyer can take this country right now — ``reason`` says so in words."""
    price_cents: int | None
    reason: str
    price_age_seconds: int | None
    """How long ago the winning price was observed. A number a caller can apply its own
    staleness rule to, rather than one it has to trust."""
    alternatives: list[dict]


class RealtimePriceQuoteOut(BaseModel):
    """One buyer's live quote for a country (D205, read-only)."""

    buyer: str
    buyer_name: str
    price_cents: int
    price_usd: str
    capacity: str
    available: bool
    closed_by: str | None = None
    qty_wanted: int | None = None
    source: str
    observed_at: Utc
    age_seconds: int
    stale: bool
    delisted_at: Utc | None = None


class RealtimeBuyerHealthOut(BaseModel):
    """Summary of one buyer's price feed freshness (read-only, no account or balance data)."""

    key: str
    name: str
    active: bool
    listed_countries: int
    last_observed_at: Utc | None = None
    age_seconds: int | None = None
    stale: bool


class RealtimeCountryPriceOut(BaseModel):
    """Live quotes for one country across buyers, plus the current routing winner."""

    country_iso: str
    country_name: str
    dial_code: str | None
    best_buyer: str | None
    best_price_cents: int | None
    best_price_usd: str | None
    best_age_seconds: int | None
    reason: str
    open_buyers: int
    quotes: list[RealtimePriceQuoteOut]


class RealtimePricesOut(BaseModel):
    """Real-time read-only snapshot of live buyer prices across countries (D205)."""

    checked_at: Utc
    max_age_hours: int
    country_count: int
    quote_count: int
    freshest_age_seconds: int | None
    buyers: list[RealtimeBuyerHealthOut]
    countries: list[RealtimeCountryPriceOut]


class RealtimeSingleCountryOut(BaseModel):
    """Real-time read-only lookup for a single country (D205)."""

    checked_at: Utc
    max_age_hours: int
    country: RealtimeCountryPriceOut
    buyers: list[RealtimeBuyerHealthOut]


# --- API keys (D75) -----------------------------------------------------------


class ScopeOut(BaseModel):
    """One permission a key may be given — the same matrix people are held to."""

    key: str
    label: str
    description: str
    remote: bool = False
    """Whether a key with it can do anything from another machine (**D254**): what the routes
    another device may reach ask for, and the remote MCP's tools. On a server every caller is
    another machine, so only these are offered there, and the others are refused."""


#: Whose accounts a delivery key sends (**D254**): the team's own stock, or one client's.
DeliversFor = Literal["team", "client"]


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    """What the key is for, in the operator's words. It is the actor in the audit log, so a
    vague name here is a vague history later."""
    scopes: list[str] = Field(default_factory=list)
    """Permission keys. Empty — the default — is a read-only key: everything that only asks
    *are you authenticated*, and nothing that names a permission."""
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    delivers_for: DeliversFor | None = None
    """Whose accounts a key that delivers sends (**D254**): ``team`` -- the team's own stock,
    with no client -- or ``client``, with ``client`` set. Left out, ``client`` says it."""
    client: str | None = Field(default=None, max_length=36)
    """The client this key sends account files for (**D234**): their Account ID, as the
    website's Admin Portal shows it, confirmed with sabamobela.com before the key is made
    (**D254**). A key that uploads needs one, or ``delivers_for`` ``team``."""
    client_label: str | None = Field(default=None, max_length=60)
    """What you call that client. A note for the list of keys; the client's name on the
    website when left out."""


class ApiKeyUpdate(BaseModel):
    """What may change on a live key (**D213**): its name, fewer permissions, an earlier end --
    and whose accounts it delivers, once, for a key that says nobody's (**D234**, **D254**). A
    field left out is left as it is."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    scopes: list[str] | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    delivers_for: DeliversFor | None = None
    client: str | None = Field(default=None, max_length=36)
    client_label: str | None = Field(default=None, max_length=60)


class ApiKeyRotate(BaseModel):
    """How long the old key keeps working beside its successor: 0 (revoked at once) to a day."""

    grace_minutes: int = Field(default=0, ge=0, le=1440)


class ApiKeyOut(BaseModel):
    """A key as it can safely be shown. There is no field here that could carry a secret,
    because none is stored — ``TestRedaction`` walks the real OpenAPI document to prove it."""

    id: int
    name: str
    prefix: str
    """The public half. Enough to recognise a key in a log or a config file, and useless
    on its own."""
    scopes: list[str]
    state: str
    """``live`` · ``revoked`` · ``expired`` — one word, because three columns of dates is not
    an answer to *"will this key work?"*"""
    created_at: Utc
    expires_at: Utc | None
    revoked_at: Utc | None
    last_used_at: Utc | None
    last_used_ip: str
    calls: int
    """How many requests this key has made — the cheap answer to *"is anything still using
    it?"*, which is the question that decides whether revoking it is safe."""
    client: str | None = None
    """The client whose files this key sends (**D234**), or null: the team's own key
    (``delivers_for`` ``team``), or a key that cannot upload."""
    client_label: str = ""
    delivers_for: DeliversFor | None = None
    """Whose accounts it delivers (**D254**): ``team``, ``client``, or null for nobody yet."""
    needs_client: bool = False
    """A live key that delivers, tied to nobody, where deliveries go on to the hub: every
    upload it tries is refused until it is told whose accounts it sends (**D252**, **D254**)."""


class KeyClientOut(BaseModel):
    """A client a key may be tied to (**D252**, **D254**): one the website found, one the hub
    knows, or one a key already names."""

    tenant_id: str
    """Their Account ID on sabamobela.com, which is the hub's tenant (D188)."""
    label: str = ""
    """What the team calls them, from the newest key tied to them. The hub has no names."""
    status: str
    """At the hub: ``active`` · ``suspended`` (the hub takes nothing for them) · ``unknown``
    (not in the hub's list: one it has not met yet, or a list that could not be read)."""
    accounts: int = 0
    batches_30d: int = 0
    last_batch_at: str | None = None
    live_keys: int = 0
    email: str = ""
    """Their address on sabamobela.com, when the website was asked (**D254**)."""
    name: str = ""
    """Their name on sabamobela.com, when the website was asked and they gave one."""
    website_status: str = ""
    """On sabamobela.com: ``active`` · ``pending`` (email not confirmed yet) · ``suspended`` ·
    ``closed``; empty when the website was not asked."""
    source: Literal["website", "hub", "key"] = "hub"
    """Where this entry came from: found on the website, known to the hub, or named by a key."""


class KeyClientsOut(BaseModel):
    """The clients the key dialog offers, and whether it may offer any."""

    connected: bool
    """Whether this site hands deliveries to the hub. Off, no key needs a client."""
    may_tie: bool
    """Whether the person asking may tie a key to a client (``hub.manage``)."""
    items: list[KeyClientOut]
    error: str | None = None
    """Why something could not be read -- the hub's list, or the website -- in one sentence;
    what could be read is still here."""
    website: Literal["ok", "unreachable", "forbidden", "signed_out", "off"] = "off"
    """How asking sabamobela.com went (**D254**): ``off`` when nothing was searched for."""


class ApiKeyMintedOut(BaseModel):
    key: ApiKeyOut
    token: str
    """The whole credential, for the only time it exists outside the caller."""
    note: str


class TwoFactorRequest(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    """A 6-digit TOTP code, or a recovery code."""


class TwoFactorGateRequest(BaseModel):
    """What a person proves before their second factor is set up or turned off.

    A hijacked or unattended session could otherwise strip the factor silently, or enrol a
    phone the owner does not hold. The password is the one thing a session does not carry.
    Optional in the schema because an unclaimed installation's passphrase session has no
    password to give; the route decides who must send it.
    """

    password: str | None = Field(default=None, max_length=256)


class KeptSignInOut(BaseModel):
    """A sign-in this window was asked to keep (**D208**), as its holder is told of it."""

    name: str
    """What to call the person on the *welcome back* screen: their full name, or the part of
    their address before the ``@`` where there is none."""
    email: str
    pin_set: bool
    """They come back with their PIN. ``False`` for somebody who never chose one: then the
    password is the way back."""
    until: Utc
    """When it ends, whatever is done with it: after that, the form again."""


class SessionOut(BaseModel):
    initialised: bool
    unlocked: bool
    authenticated: bool
    role: str
    sessions: int
    code_required: bool = False
    """In the answer to a sign-in sent with no code, and in no other (**D207**): nobody is
    signed in yet, and the authenticator code is what the form asks for next. The form then
    sends the email, the password and the code together."""
    password_checked: bool = False
    """With ``code_required``: the sign-in server said the password is right. ``False`` only
    when it is a server from before D207, which checks nothing until it has all three — the
    form asks for the code all the same, and says nothing about the password it cannot know."""
    kept_sign_in: KeptSignInOut | None = None
    """This window holds no session but was asked to keep a sign-in (**D208**): whose it is.
    The gate draws *welcome back* and asks for the PIN; ``POST /auth/resume`` is what follows.
    A PC's only, and told to the holder of the kept sign-in's own cookie and nobody else."""
    twofa_enrolled: bool = False
    """A second factor is set up; a fresh unlock will require a code."""
    twofa_required: bool = False
    """The vault is open but this browser has not passed the code step yet."""
    twofa_pending_id: str | None = None
    """The sign-in waiting for its code, when there is one. Sent back with the code."""
    vault_required: bool = False
    """The password was right and the vault is shut: the passphrase screen is what is next."""
    vault_pending_id: str | None = None
    """The sign-in waiting for its passphrase. Sent back with it to ``/auth/vault``."""
    vault_openers: list[str] = []
    """For a sign-in stopped at the vault step, and for nobody else: the names of the people
    whose own sign-in opens the vault, so the step can say whom to ask. Names, never
    addresses; empty when only the recovery key opens it (``auth.who_can_open_the_vault``)."""
    vault_pending_until: Utc | None = None
    """With ``vault_required``: until when the step waits for its answer (thirty minutes from
    the password, ``auth.PENDING_LOGIN_TTL``). After that the sign-in starts again from the form,
    and the step says so before it happens (the vault review's A8)."""
    handoff_offered: bool = False
    """This installation can send the browser to the sign-in server to be vouched for
    (**D128**): a server, never a PC. What the gate reads to draw *Continue with your Saba
    MoBeLa account*; it says nothing about who is asking."""
    browser_sign_in_ready: bool = False
    """A PC that can send the person to their own browser to sign in (**D210**): somebody has
    signed in here before and this installation holds what opens its vault. What the gate reads
    to draw *Sign in with Saba MoBeLa*; the first sign-in on a PC is always the password."""
    password_reset_url: str | None = None
    """Where the sign-in form's *Forgot password?* goes: the website's own page, made of the
    sign-in server's address this app was given. The password is reset there, never here."""
    local_mode: bool = False
    """This run checks its sign-ins on this PC, because the sign-in server is closed (**D261**):
    a PC's only. The form says so, asks for no code, and lets the first person choose the
    password they will use."""
    on_a_server: bool = False
    """This is the copy on a server (**D125**): the screens leave out what needs the Windows PC
    the app is installed on — device access, the window, showing a folder (`todo.md`, V2b). The
    server refuses them there regardless. On a PC the screens leave out what is the site's:
    Account Lab since 2026-11-25, and changing one's own details."""
    installed_app: bool = False
    """This is the installed Windows app (**D237**): its own shell started the server and made
    the window, with Windows' frame and the app's own *Exit*, and there is no ``start.bat``. The
    screens leave out what is ``start.bat``'s — taking the frame off and the × that stops
    everything, *Start with Administrator rights*, *Restart as Administrator* — and the server
    refuses them there regardless. ``False`` started by ``start.bat``, and on the server."""
    account_url: str | None = None
    """On a PC, where the person's own details are changed: *My account* on
    center.sabamobela.com (2026-11-25). The desktop app shows them read-only and links here.
    ``None`` on the server, which changes them in place."""
    api_reference_url: str | None = None
    """On a PC, where Help's *API reference* opens: center.sabamobela.com's, where the keys a
    program uses are made (D219). Opened there directly, the installed app hands it to the
    person's browser (2026-11-25). ``None`` on the server, whose reference is its own
    ``/api/docs``."""
    website_url: str | None = None
    """The website's own address -- ``https://sabamobela.com`` -- for links to its pages: the
    key dialog's *Open in Admin Portal* for a client (**D254**). ``None`` without a usable
    sign-in server address."""
    password_known: bool = True
    """``False`` only for a signed-in person who came in from the website and has never signed
    in on the form here (**D128**): this app has not seen their password, so what asks for it
    — choosing the PIN first of all — cannot, until they sign in on the form once."""
    screen_locked: bool = False
    """This session's screen is covered and only its PIN takes it back (**D80**)."""
    screen_pin_set: bool = False
    """This person has a screen-lock PIN, so the rail's lock button can actually lock."""
    users_exist: bool = False
    """Somebody has claimed this installation. Until then the passphrase alone signs in."""
    login_required: bool = False
    """People exist and this browser holds no session: the sign-in form, not the passphrase."""
    claim_required: bool = False
    """No people yet. The holder of the passphrase session is invited to become the owner."""
    user: UserOut | None = None
    """Who this session belongs to. ``None`` for a passphrase-only session."""
    recovery_key: str | None = None
    """The vault's recovery key, in the answer to the sign-in that made it and in no other
    (**D112**): shown once, kept nowhere in the clear. It opens the vault when no password can."""
    recovery_key_made_at: Utc | None = None
    """When that key was made, beside it: what the screen showing it sends back to say it is
    saved (``POST /auth/vault/recovery-key/saved``), and what its file and printout say."""
    recovery_key_unsaved: Utc | None = None
    """When the vault's newest recovery key was made, while nobody has said it is saved
    (**D244**): the window that showed it closed, reloaded or crashed first, or a new key's
    dialog was closed. Told to an owner only, who is asked whether they saved it or want a new
    one; ``None`` for everybody else and once an owner says so
    (``POST /auth/vault/recovery-key/saved``)."""
    signed_in_offline: bool = False
    """This session was opened without Saba Center: it could not be reached, and the person
    had signed in here through it within the last seven days (**D115**)."""
    offline_until: datetime | None = None
    """When those seven days end for this person. Past it, without the gateway, they are
    signed out and cannot sign in again until it answers."""
    # Real facts about *this* connection, shown in the footer. For the loopback build they
    # say "you are connected locally"; deployed behind a proxy some day, the same fields
    # carry the real client. Never geo-invented — a loopback address has no city, and the
    # honest label for one is "Local".
    client_ip: str = ""
    client_label: str = ""
    """`Local` for loopback/private, otherwise the bare address."""
    device: str = ""
    """Browser and OS, parsed from the User-Agent. Best-effort, never required."""


class HealthOut(BaseModel):
    status: str
    """``ok`` or ``degraded`` (review W6). It was the constant ``"ok"``. The route still
    answers 200 either way — that is how the launchers know the server is up."""
    problems: list[str] = []
    """What is wrong, one sentence each, when ``status`` is ``degraded``
    (``work_report.health_problems``). Empty when it is ``ok``."""
    version: str
    safe_mode: bool
    vault_unlocked: bool
    data_dir: str
    backups_dir: str = ""
    """Where backup sets are written — ``data/backups`` unless ``TGSELL_BACKUPS_DIR`` moved it
    to another disk (**W1**). The screens name this folder instead of assuming the default."""
    logs_dir: str = ""
    """Where the log is: ``app.jsonl``, and in the installed app its service's console beside it
    (**D239**). What support asks for, shown in Diagnostics (install review, startup A8)."""
    accounts: int
    sellable: int
    """Numbers that are live stock right now — the count the rail badges Inventory with.

    ``accounts`` is everything this installation holds, dead and quarantined included, and it
    is not what an operator means by "how many have I got". They read the badge as the working
    figure, said so twice, and it was neither: it used to carry a count of offers wanting
    attention, which is a different thing about a different noun."""
    open_quarantine: int
    pending_tasks: int
    worker_running: bool
    telegram_fake: bool = False
    """True only in a development instance routed at the in-memory Telegram."""
    worker_stall_reason: str = ""
    """Why the worker is not claiming, when it is not. Empty is the normal answer.

    Added after §231 left the queue dead for an hour and a half with all three of this model's
    health fields reading green. The panel that needed it only needs ``worker_running``; this is
    for the person who then asks *why*, and whose only other copy of the answer was **6,152**
    identical lines in ``run.logs``."""
    worker_heartbeat_at: Utc | None = None
    """The scheduler's last tick (**D61**). ``worker_running`` is this process's own task.

    Not a proof that work is moving, which is what this line used to claim. The tick runs on
    its own path — ``loop`` calls ``tick_scheduler`` directly, outside the claim — so through
    the whole of §231's outage it kept writing a fresh timestamp over a queue that had claimed
    nothing for an hour and a half. It says the loop is turning. ``worker_running`` says the
    loop is working, and they are different questions."""
    schema_revision: str | None = None
    db_size_bytes: int = 0
    disk_free_bytes: int = 0
    backups_count: int = 0
    last_backup_at: Utc | None = None


class ShutdownOut(BaseModel):
    """What ``POST /system/shutdown`` answers before the server stops (**D238**). The window that
    asked waits for the process to end; this only says the stop has begun."""

    ok: bool
    action: Literal["stopping"]


class FromCenterWaitingOut(BaseModel):
    """A Telegram account center approved, waiting for its cloud password on this PC (D259)."""

    phone: str
    login_id: str
    hint: str = ""


class FromCenterPassOut(BaseModel):
    """What the last pass did: by phone and by provider, ``connected``, ``password_needed``,
    ``not_yet``, ``later`` or ``failed: <why>``. Empty until the first pass."""

    at: float | None = None
    sellers: dict[str, str] = Field(default_factory=dict)
    proxies: dict[str, str] = Field(default_factory=dict)


class FromCenterOut(BaseModel):
    awaiting_password: list[FromCenterWaitingOut]
    last_pass: FromCenterPassOut


class QueuedTaskOut(BaseModel):
    task_id: int


class CenterSellerOut(BaseModel):
    phone: str
    label: str = ""
    username: str = ""
    telegram_user_id: int | None = None


class CenterProxyOut(BaseModel):
    """A proxy account's credentials, sealed to the asking PC's delivery key (base64)."""

    provider: str
    sealed: str


class CenterConnectionsOut(BaseModel):
    """A member's connections on center, for their own desktop (D259)."""

    sellers: list[CenterSellerOut]
    proxies: list[CenterProxyOut]


class UpdateInstalledOut(BaseModel):
    """The update this run is the first start of, until the sign-in screen has said so."""

    version: str
    previous: str | None = None


class UpdateStateOut(BaseModel):
    """A newer Saba Center this PC's server downloaded and checked against the website's SHA-256
    (**D247**), as ``GET /system/update`` and ``POST /system/update/install`` answer it: the window
    installs the file at ``path`` once its server has stopped, after checking ``sha256`` again.
    ``install`` is *Restart to update* pressed. Only ``ready`` while none is."""

    ready: bool
    version: str | None = None
    path: str | None = None
    sha256: str | None = None
    size: int | None = None
    install: bool = False
    current: str | None = None
    """The version running now."""
    installed: UpdateInstalledOut | None = None
    """Set on the first start of an update, until the sign-in screen has said what it brought."""


class LogFolderOut(BaseModel):
    """What ``POST /system/logs/open-folder`` answers (**D239**): the folder it showed. A folder
    it could not show is the named refusal ``logs.folder_not_shown``, not an answer."""

    path: str


# --- what a program asked for, and a person's answer (`/approvals`) -----------


class LiveRunAsk(BaseModel):
    """A program's request for a live run. The same fields a run takes, less the
    confirmation — which is what the person's answer stands in for."""

    buyer: str
    phones: list[str] = Field(min_length=1, max_length=1000)
    limit: int | None = Field(default=None, ge=1, le=1000)
    seller_phone: str | None = None
    retry_tried: bool = False
    sign_out_at_end: bool = False
    note: str | None = Field(default=None, max_length=300)
    """Why now, in the program's words. Shown to the person beside the request."""


class ApprovalRefuse(BaseModel):
    reason: str = Field(default="", max_length=500)


class ApprovalOut(BaseModel):
    id: int
    action: str
    """``run.live`` — the one kind of request there is."""
    state: str
    """``pending`` · ``approved`` · ``refused`` · ``failed`` · ``expired``."""
    requested_by: str
    summary: str
    buyer: str
    buyer_name: str
    """The buyer as a person knows it — and what they type to approve a live run."""
    count: int
    phones_masked: list[str]
    sign_out_at_end: bool
    created_at: Utc
    expires_at: Utc
    decided_by: str | None = None
    decided_at: Utc | None = None
    note: str | None = None
    """The person's reason for a refusal, or why an approved request could not be done."""
    task_id: int | None = None
    """The run that was queued, once approved."""


# --- the whole installation in one answer (`GET /state`) ----------------------
#
# A response model drops whatever it does not declare, silently. So every key the route
# builds is declared here, and `test_nothing_the_route_builds_is_dropped_on_the_way_out` holds
# the two together. What is open-ended by nature — counts by state, rows by table — is a
# plain map, so a new lane, fate or table needs no edit here.


class StateAutomationOut(BaseModel):
    clear_cloud_passwords: bool
    sign_out_others_before_handover: bool
    sign_out_others_during_runs: bool
    offer_shared_accounts: bool


class StatePostureOut(BaseModel):
    """What the app will and will not do right now, before any number is read."""

    vault_unlocked: bool
    safe_mode: bool
    worker_running: bool
    telegram_fake: bool
    automation: StateAutomationOut


class StateStockOut(BaseModel):
    total: int
    by_availability: dict[str, int]
    by_disposition: dict[str, int]
    sellable: int
    waiting_2fa: int
    open_quarantine: int


class StateLedgerOut(BaseModel):
    sales: int
    cents: int
    verified: int
    refused: int
    pending: int
    open_offers: int


class StateLaneOut(BaseModel):
    name: str
    width: int


class StatePoolOut(BaseModel):
    kept_open: int
    limit: int
    in_use: int
    most_in_use: int


class StateTimingOut(BaseModel):
    kind: str
    runs: int
    average_seconds: float
    longest_seconds: float
    longest_wait_seconds: float


class StateRunOut(BaseModel):
    id: int
    state: str
    started_at: str | None


class StateWorkOut(BaseModel):
    tasks_by_state: dict[str, int]
    dead: int
    oldest_queued_seconds: int | None
    """How long the oldest piece of work that is **due and not yet started** has been
    waiting. ``None`` when nothing is. Seconds is a queue that is moving; minutes, with the
    lanes not full, is one that is stuck. Work set for later — a retry backing off, a job due
    on the hour — is on time and is not counted."""
    lanes: list[StateLaneOut]
    db_pool: StatePoolOut
    timing: list[StateTimingOut]
    runs_live: list[StateRunOut]
    runs_total: int
    runs_failed: int


class StateNoticeOut(BaseModel):
    """One thing asking for a person — the bell's own row (``GET /notifications``)."""

    key: str
    severity: str
    title: str
    detail: str
    to: str
    count: int = 0
    kind: str = "state"


class StateFindingOut(BaseModel):
    key: str
    label: str
    count: int
    fix: str
    money: bool


class StateSizeOut(BaseModel):
    db_bytes: int
    rows: dict[str, int]
    trimmed_daily: list[str]
    finished_tasks_kept_days: int


class StateDurabilityOut(BaseModel):
    backups: int
    backup_files: int
    newest_backup_at: str | None
    interval_seconds: int
    keep: int


class StateOut(BaseModel):
    """The whole installation in one answer, for a person's script or a program (§228).

    ``schema_version`` is the promise. Keys are **added** without changing it; it goes up only
    when a key is removed or comes to mean something else — so a program that checks the
    number it was written against can trust every key it reads.
    """

    schema_version: int
    version: str
    posture: StatePostureOut
    stock: StateStockOut
    ledger: StateLedgerOut
    work: StateWorkOut
    notices: list[StateNoticeOut]
    """Everything asking for a person, worst first — what the bell shows."""
    consistency: list[StateFindingOut]
    size: StateSizeOut
    durability: StateDurabilityOut


class BackupFileOut(BaseModel):
    """One file of a backup set in the backup folder. Names and sizes; never contents.

    ``kind`` is ``database`` or ``vault`` for the two encrypted artefacts, and ``key`` for the
    key file written beside them — the wrapped vault key, which is what lets the other two be
    opened without this installation's database (**W1**)."""

    name: str
    kind: str
    bytes: int
    at: Utc


# --- selling one account by hand ---------------------------------------------


class LoginCodeRequest(BaseModel):
    timeout_s: int | None = Field(default=None, ge=10, le=600)
    fresh_only: bool = False
    hand_sale: bool = False
    """This read is the hand-sale drawer's own step 2 — *the buyer asked, get the code* — and
    the open hand sale moves to ``otp_requested``. A read from the row drawer or TG Lab says
    nothing about the sale."""
    """Only a code that arrives after this request. TG Lab's *Open* starts listening before the
    operator has typed the number, so a code already in the chat is from another sign-in — the
    hand-sale reader, where the buyer may have asked first, keeps offering recent ones."""


class ManualSalePreviewRequest(BaseModel):
    buyer: str
    sign_out: bool = False


class ManualSaleReservationOut(BaseModel):
    """A hand-sale in progress, reserved on the server rather than held in a browser tab.

    Starting one moves the account out of `sellable` into `offered` — which is what `offered`
    means — so an automated run's pre-flight will not pick it up mid-sale and a second hand-sale
    cannot begin. It is idempotent: a reload or a second tab resumes *this* sale.
    """

    offer_id: int
    phone: str
    buyer: str | None = None
    stage: str | None = None
    stage_at: Utc | None = None
    started_at: Utc | None = None
    availability: str
    other_sessions: int | None = None
    sessions_endable_at: Utc | None = None
    possession_task_id: int | None = None
    possession_task_state: str | None = None
    possession: dict | None = None
    """What the sign-out of the other devices found and did, once the task has run: how many
    were ended, how many are left, whether the account is alone, or from when Telegram will
    allow it (``too_young_until``)."""


class ManualSaleCancelOut(BaseModel):
    cancelled: bool
    """False when there was nothing to give back — the sale was already recorded, or never
    started. Not an error: closing a drawer twice is not a failure."""
    availability: str
    detail: str | None = None
    """Set when a login code had been read for the sale, so the buyer may be signed in
    (**D98**): the number is **held**, or stays where a person put it, rather than given back.
    The sentence to show."""


class ManualSalePreviewOut(BaseModel):
    buyer: str
    display_name: str
    buyer_handle: str
    entry_hint: str
    ready: bool = True
    """Could this account be sold *right now*? Not a blocker — a sale agreed out of band is
    still worth recording, and recording never dials — but the panel leads with it, because
    the ritual sends the number to a buyer before it ever touches Telegram."""
    readiness_blocker: str | None = None
    readiness_checks: list[ReadinessCheckOut] = Field(default_factory=list)
    phone: str
    phone_masked: str
    country_iso: str | None
    country_name: str | None
    suggested_price_cents: int | None
    price_age_seconds: int | None
    requires_sign_out: bool
    verification_seconds: int | None
    can_sign_out_now: bool
    sign_out_blockers: list[str]
    twofa_present: bool
    twofa_password_stored: bool
    other_sessions: int | None = None
    sessions_endable_at: Utc | None = None
    sole_possession_policy: bool = True
    shared_allowed: bool = False
    warnings: list[str]
    blockers: list[str]
    confirm_token: str | None = None
    confirmation_phrase: str | None = None
    confirm_expires_at: Utc | None = None


class ManualSaleRequest(BaseModel):
    buyer: str
    price_cents: int = Field(ge=0, le=100_000)
    quoted_price_cents: int | None = Field(default=None, ge=0, le=100_000)
    note: str | None = Field(default=None, max_length=500)
    sign_out: bool = False
    confirm_token: str | None = None
    offer_id: int | None = None
    """The reservation this sale belongs to — from ``manual-sale/start``.

    It is the idempotency key. Without one, a double-click or a retried request could book the
    sale twice; with it, a second POST naming an offer that already sold **replays** the first
    answer rather than writing anything. Optional, so a sale recorded without ever opening the
    drawer still works.
    """


class ManualSaleOut(BaseModel):
    offer_id: int
    sale_id: int
    availability: str
    sign_out_task_id: int | None = None
    replayed: bool = False
    """True when this POST named an offer that was already sold: nothing was written and the
    original sale is what came back."""


class OnboardingOut(BaseModel):
    steps: list[dict]
    complete: bool
    telegram_fake: bool = False
    #: When a Telegram account and a proxy account were first connected together here — the end
    #: of the guided setup, kept whatever is connected later (D243). ``None`` until then.
    setup_done_at: str | None = None


# --- P1: verification, buyers, money ---------------------------------------


class VerifyResultOut(BaseModel):
    phone_masked: str
    outcome: str
    liveness: str
    availability: str
    detail: str = ""


class BuyerSalesByAccountOut(BaseModel):
    """Our sales and offers with one buyer through one connected account (or through none)."""

    phone: str | None
    phone_masked: str | None
    label: str
    authorized: bool
    is_default: bool = False
    sales: int
    revenue_cents: int
    revenue_display: str
    offers: int


class BuyerBookOut(BaseModel):
    """The buyer's own books for one connected account.

    A buyer keeps a separate account per operator Telegram, so the same buyer answers ``/account``
    with a different id and balance depending on which account asked. One of these per connected
    account that has read the buyer, so the Buyers card can show the account the operator picked
    from the "by account" menu rather than only the first account ever read. The buyer's word,
    never our ledger (D24).
    """

    seller_phone: str | None = None
    seller_label: str | None = None
    account_id: int | None = None
    balance_cents: int | None = None
    sold_count: int | None = None
    unverified_count: int | None = None
    rank: str | None = None
    fetched_at: Utc | None = None


class BuyerSourceOut(BaseModel):
    """A connected Telegram account that can actually reach this buyer.

    Derived, never stored: a buyer is pinned by ``peer_id``, and a seller's conversation scan
    records the peer ids that account can see. Where the two meet is a real, observed route to
    that buyer — not a configuration someone typed. A buyer with no sources is configured but
    unreachable, which is a thing the operator needs to be told rather than left to infer.
    """

    phone: str
    phone_masked: str
    label: str
    username: str | None = None
    has_photo: bool = False
    photo_at: Utc | None = None
    authorized: bool = True
    active: bool = True
    seen_at: Utc | None = None
    """When that account's scan last saw this chat."""


class BuyerChannelOut(BaseModel):
    """One of a buyer's price feeds — pinned by channel id, never by link (D22)."""

    id: int
    peer_id: int | None
    title: str
    username: str | None = None
    active: bool
    last_post_at: Utc | None = None
    posts: int = 0
    """Posts on record for this channel (`buyer_channel_posts`)."""


class BuyerOut(BaseModel):
    key: str
    display_name: str
    short_name: str | None = None
    """The buyer where there is no room for `display_name` — Inventory's *Best buyer* cell.
    ``None`` means there is no short form and the display name is what to draw."""
    bot_handle: str
    peer_id: int | None
    peer_pinned_at: Utc | None
    transport: str
    commands: dict
    active: bool
    live_runs_enabled: bool
    requires_sign_out: bool
    requires_2fa_password: bool
    supports_automated_settlement: bool
    verification_seconds: int | None
    notes: str | None
    sales_count: int
    """Every sale ever recorded with this buyer, through any connected account including ones
    since deleted. `sellers.delete_account` keeps them on purpose."""
    sales_count_here: int = 0
    """Only the sales earned through an account this app still holds."""
    revenue_cents_here: int = 0
    revenue_display_here: str = "$0.00"
    offers_count_here: int = 0
    revenue_cents: int
    revenue_display: str
    offers_count: int
    their_balance_cents: int | None = None
    """What the buyer says it owes us. Never authoritative for our books (D24)."""
    their_account_id: int | None = None
    """The buyer's own account number for us — TG GET's ID, TG-Lion's Account ID."""
    their_sold_count: int | None = None
    their_unverified_count: int | None = None
    their_rank: str | None = None
    their_balance_at: Utc | None = None
    their_books: list[BuyerBookOut] = []
    """The buyer's books per connected account — one entry per account that has read it. The
    ``their_*`` fields above are the most recent across all accounts, for the 'every account' view."""
    sales_by_account: list[BuyerSalesByAccountOut] = []
    """Our side of the books, per account: the sales and offers with this buyer that went
    through each connected account, and a ``phone = None`` entry for those traceable to none.
    What the card shows once an account is picked, so the figure is that account's trading
    rather than the installation's all-time total."""

    sources: list[BuyerSourceOut] = []
    """Which connected accounts can reach this buyer. Empty means no scan has proved a route."""
    price_countries: int = 0
    """Countries this buyer is currently quoting, delisted ones excluded."""
    best_price_cents: int | None = None
    prices_observed_at: Utc | None = None
    channels: list[BuyerChannelOut] = []
    refused_count: int = 0
    """Sales this buyer refused after the hand-over (``rejected_at``) — counted in
    ``sales_count``, void in money terms (**D62**)."""
    refused_cents: int = 0
    lately_messages: int = 0
    """What the buyer's bot said in the last twenty-four hours, across every connected
    account: how many messages, and how many of them were a receipt, a credit or a refusal —
    the day's trade with this buyer, from the record (**D63**)."""
    lately_received: int = 0
    lately_sold: int = 0
    lately_refused: int = 0
    last_message_at: Utc | None = None
    """The buyer's price feeds. The picker uses these to show a followed channel as already
    attached rather than offering to attach it again."""


class PassProgressOut(BaseModel):
    """How far a pass that asks each buyer in turn has got: the prices, the books, the history."""

    done: int
    """Buyers (and, for the history, channels) it is through."""
    total: int
    current: str
    """The one it is on, by name."""


class TaskStateOut(BaseModel):
    """Just enough of a task to draw a stage: what it is, where it got to, and once it has
    ended, what it did."""

    id: int
    kind: str
    state: str
    error: str | None = None
    outcome: Literal["ok", "partial", "skipped", "failed"] | None = None
    """What an ended task did, read from its own report; ``None`` while it waits or runs.

    *Done* says only that a task ended: a pass can decline because nothing is reachable yet,
    meet a problem with every buyer it asks, or find the account signed out, and still end done
    (the setup review's S2). ``ok`` did its work; ``partial`` did some of it and met
    ``problems``; ``skipped`` had nothing it could do yet; ``failed`` tried and did not get
    there."""
    note: str | None = None
    """In the task's own words: why it was skipped or failed, the first problem a partial pass
    met, or what an ``ok`` one found that the next stages depend on."""
    problems: int = 0
    """How many problems the pass met (its report's ``errors``)."""
    progress: PassProgressOut | None = None
    """While it runs, how far a pass that asks each buyer has got, from the pass itself."""
    running_s: int | None = None
    """While it runs, how long this try has been running, in seconds: counted by the server, so
    the screen's own clock does not matter. *Getting buyer prices* sat at *Working…* for
    minutes, naming no buyer and no time (the setup review's S5)."""


class FirstSyncRequest(BaseModel):
    """Which steps of a first sync to run. Absent or empty, every one of them."""

    kinds: list[str] | None = None
    """Kinds from ``FIRST_SYNC_KINDS``: the first sync's screen sends the steps that did not do
    their work when the person presses *Try again* (the setup review's S7). They run in the
    first sync's own order, whatever order they are named in."""


class FirstSyncOut(BaseModel):
    """The tasks a first synchronisation is made of, in the order they are shown.

    The ids are returned rather than looked up later so progress is *correlated*, not
    guessed: polling "the most recent task of this kind" would happily report a scheduled
    hourly price pull as this account's first sync.
    """

    tasks: list[TaskStateOut]
    requested_at: Utc | None = None
    """When it was last asked for, the start or a *Try again*. Only the newest first sync's
    answer (``…/first-sync/latest``) says it: the screens that open a sync again show one that
    did not go through for a day after."""


class ChatMessageOut(BaseModel):
    id: int
    at: str
    outgoing: bool
    sender: str
    text: str
    media: str
    media_label: str
    service: bool
    reply_to: int | None
    edited: bool


class ConversationReadOut(BaseModel):
    """One page of one chat, read live. Not from the database, and never written to it."""

    conversation_id: int
    title: str
    items: list[ChatMessageOut]
    has_more: bool


class PinPeerRequest(BaseModel):
    peer_id: int = Field(gt=0)


class ReconcileRequest(BaseModel):
    messages: list[str] = Field(min_length=1, max_length=5000)
    source: str = "buyer_history"


class ReconcileResultOut(BaseModel):
    buyer_key: str
    messages_read: int
    events_parsed: int
    sales_recorded: int
    revenue_cents: int
    accounts_marked_sold: list[str]
    #: Pending sales this paste just confirmed — the wait-time hand-offs the operator
    #: is watching for. Not "new", so they never showed up in any other count.
    sales_verified: list[str] = Field(default_factory=list)
    unknown_to_us: list[str]
    unreadable: list[str] = Field(default_factory=list)


class SaleOut(BaseModel):
    id: int
    phone: str = ""
    """The number itself, so the row can offer the same reveal-and-copy the Inventory table
    does. Masking is a display affordance here, not a boundary — `AccountSummary` has always
    sent both, and a sale the operator made is a number they already hold."""
    phone_masked: str
    country_iso: str | None
    country_name: str | None = None
    dial_code: str | None = None
    """So the country reads `🇵🇹 Portugal +351` as it does on Inventory, rather than the
    flag and name alone."""
    buyer: str
    price_cents: int
    price_display: str
    quoted_price_cents: int | None
    price_source: str
    sold_at: Utc
    verification_deadline_at: Utc | None
    verified_at: Utc | None
    blocked_at: Utc | None = None
    """When the buyer refused to verify while our session was still live (TG GET's active-session
    "wait 24 hours"). A blocked, unverified sale is pending on *our* sign-out, so its Window reads
    "blocked — sign out" rather than a countdown."""
    rejected_at: Utc | None = None
    """When the buyer refused this sale outright — TG GET's "Number verification expired ..
    Nothing was added to your balance.. Reason: Number deleted or withdrawn".

    A different fact from both `verified_at` and `blocked_at`: blocked is pending on *our*
    sign-out and can still pay, refused is over and never will. The column was read by
    `notifications` and `reporting` and written by nothing, so a refused sale showed as
    *pending* for ever and was chased daily for money that could not come."""
    source: str
    said: str | None = None
    """**What the buyer actually said about this number**, verbatim.

    The *Source* column used to print how the sale reached the books — *run · by hand ·
    buyer's chat* — which answers a question nobody was asking twice in a row; every row on a
    reconciled page said *buyer's chat*. What it could not say was the one thing behind every
    figure in the row: the sentence the bot sent. `raw_price_line` has carried it since P2 (it
    is on **all 972** sales on this installation) and reached exactly two places — the CSV
    export and a per-sale evidence endpoint nothing links to.

    A confirmed sale carries the confirmation — *"🎉 Congrats +14734059404 Add 0.60$"*,
    *"Congratulations, the number … has been verified and 0.65$ has been added"*. A refused one
    carries the refusal instead, because that is the sentence that matters once the money is
    not coming, and it is the reading this app made of the buyer's own message
    (`Offer.error_detail`, written by `services/refusals`). Never a guess: absent where nothing
    was recorded."""
    seller_label: str | None = None
    """Which of the operator's own connected accounts sold it — the accounts on `/profile`.

    The page has an account picker, and until now that was the only place this fact appeared:
    with *All accounts* chosen, two sales for the same buyer at the same price drew identically
    however different the accounts behind them were. `null` means the offer names no seller,
    which is the picker's own third choice — *Not traceable to an account* — and is never
    filled in by guessing."""
    seller_phone_masked: str | None = None
    """That account's number, masked, as the picker prints it beside the name."""
    adjustment_cents: int = 0
    """Signed total of this sale's corrections (**B19**). The sale itself is never edited,
    so without this the row shows the first figure the buyer gave for ever."""
    net_cents: int = 0
    """``price_cents + adjustment_cents`` — what this sale actually earned. The *summary*
    has always netted adjustments off the total; the rows did not, so a corrected sale made
    the column stop adding up to the total shown above it."""


class LiveSaleOut(BaseModel):
    """The money dimension, once a sale exists. Separate from the offer's own states because
    "the buyer is holding it" and "the money is ours" are different questions."""

    id: int
    price_cents: int
    verification_deadline_at: Utc | None = None
    verified_at: Utc | None = None
    blocked_at: Utc | None = None
    rejected_at: Utc | None = None
    """The buyer refused the sale after the hand-over (**D62**): the money is not coming.

    Not sent until 2026-11-18, so the console's *Money* fact read *Pending $0.40* under a sale
    the buyer had already handed back — the one fact that ends a sale, and the one missing."""


class LiveOfferOut(BaseModel):
    """One account's live position in a run, in its separate dimensions.

    Deliberately **not** one status field. `stage` is where the buyer's sequence has got to,
    `state` is the ledger's lifecycle, `verdict` is the buyer's answer, `handover_ack`/`signed_out`
    say what happened to the credential, and `sale` carries the money. A single word for the table
    is derived from these — it is never the only thing stored.
    """

    offer_id: int
    phone_masked: str
    phone: str = ""
    """The whole number, as Inventory prints it. The selling window shows it in full: the
    operator's word, 2026-11-18 (*"in the modal need show the number full"*)."""
    country_iso: str | None = None
    country_name: str | None = None
    buyer: str
    stage: str | None = None
    """The live position inside the buyer's own sequence (`OfferStage`) — `submitting_number`,
    `awaiting_otp_request`, `otp_requested`, `code_sent`, `account_received`, …"""
    stage_at: Utc | None = None
    state: str
    verdict: str | None = None
    quoted_price_cents: int | None = None
    price_cents: int | None = None
    otp_received: bool = False
    handover_ack: bool = False
    """The buyer named this number back to us — it is holding the account (**D29**).

    Also the difference between a reply nobody could read and a perfectly ordinary receipt.
    The dashboard's *unread replies* count has excluded an acknowledged offer since D29; the
    console had the flag and did not use it, so it put **Mark as read** on every successful
    hand-over — eleven of them on one run — and pressing it moved no number anywhere."""
    reviewed: bool = False
    """Whether somebody has said they read this one (`offers.reviewed_at`).

    The console tracked only a local flag, so a reload re-armed the button on offers already
    reviewed and there was no way to tell the two apart after a refresh."""
    sign_out_required: bool = False
    signed_out: bool = False
    contacted: bool = False
    """Whether a message ever reached the buyer about this account. An offer that failed at
    pre-flight — a dead exit, a revoked session — has a verdict and no conversation, and the
    console used to read it as *Buyer: Answered*."""
    detail: str | None = None
    dry_run: bool = False
    sale: LiveSaleOut | None = None
    timeline: list[dict] = Field(default_factory=list)
    """The transcript so far, written as the dialogue runs. The login code is **never** in it —
    it is recorded as `«login code»` at the moment it is sent."""


class LiveRunOut(BaseModel):
    """A run as it happens: the header figures, and every offer's separate states."""

    id: int
    buyer: str
    display_name: str | None = None
    state: str
    dry_run: bool
    candidate_count: int
    offered: int
    sold: int
    duplicate: int = 0
    failed: int = 0
    unknown: int = 0
    earned_cents: int
    booked: int = 0
    """Accounts handed over with a sale booked against them. See :class:`RunOut.booked`."""
    booked_cents: int = 0
    stop_reason: str | None = None
    started_at: Utc | None = None
    ended_at: Utc | None = None
    offers: list[LiveOfferOut] = Field(default_factory=list)
    skipped: list[SkippedOut] = Field(default_factory=list)
    """Ticked accounts the run never took, with the reason — so a console showing three rows
    for five ticked numbers can say where the other two went."""
    error: str | None = None
    """Why a `failed` run failed, in one line."""
    seller_phone: str | None = None
    """Which connected account this run speaks through.

    The console never said. With one run at a time that was merely missing; now that runs
    overlap one-per-connected-account (§148) it is the fact that tells two open consoles
    apart — same buyer, same minute, different account."""
    seller_label: str | None = None
    sign_out_at_end: bool = False
    """The run was started with *Sign out at the end of the batch* (`params.sign_out_at_end`):
    a received account is held, still signed in, until the last account has been offered. What
    a stop does to those accounts depends on it — an emergency stop leaves them held for a
    sign-out by hand (`bugs.md`, 2026-11-18, F1) — so the stop's dialog has to know."""


class SalesByAccountOut(BaseModel):
    """How much of the window went through one connected account — or through none.

    Computed over the whole window regardless of the ``seller`` filter, so the picker can
    print every choice with its count before it is chosen. ``phone`` is ``None`` for the sales
    traceable to no account at all; ``authorized`` says whether the account is still signed
    in, because a signed-out one keeps its history and its row and must not read as current.
    """

    phone: str | None
    phone_masked: str | None
    label: str
    authorized: bool
    is_default: bool = False
    count: int
    gross_cents: int


class SalesSummaryOut(BaseModel):
    from_: Utc
    to: Utc
    count: int
    gross_cents: int
    quoted_cents: int
    quoted_count: int = 0
    """How many sales in the window actually carry a quote. Without it, comparing
    ``quoted_cents`` to ``gross_cents`` compares different populations and reads as a
    shortfall the size of every unquoted sale."""
    quoted_paid_cents: int = 0
    """What those same quoted sales were paid. This is the honest other half of
    "promised vs paid"."""
    adjustments_cents: int
    elsewhere_count: int = 0
    """Sales in the window **not** traceable to an account this app still holds — a deleted
    account's takings, which stay on the books by design. Unfiltered totals include them."""
    unpriced_count: int = 0
    """Sales in the window whose buyer never stated an amount (``price_source="unstated"``).

    Without it every total on this page is ambiguous: a zero could mean the buyer paid
    nothing or that it said nothing, and only one of those is a fact about money."""
    unpriced_verified_count: int = 0
    """…of which have cleared their verification window. An unpriced sale still *settles* —
    BOT - STAR confirms without naming a figure — so "verified" and "carries money" are two
    different questions and the page must not answer one with the other."""

    # --- money by what has actually happened to it ------------------------------------
    #
    # `gross_cents` is every sale in the window added up — every one not refused, since the
    # money audit of 2026-11-18; `net_cents` is it plus their corrections — which was the only
    # figure this endpoint offered. It answers "what did we agree" and gets read as "what did we get".
    # Those differ by every sale still inside its verification window — money that is not
    # ours yet and that a buyer can still refuse. Split at the source, so the page cannot
    # add them back together by accident.
    verified_cents: int = 0
    """Money on sales the buyer has confirmed. This is the figure that is *received*."""
    verified_count: int = 0
    pending_cents: int = 0
    """Money on sales still inside their verification window — agreed, not yet ours."""
    pending_count: int = 0
    blocked_cents: int = 0
    """Money on sales the run could not finish (a frozen account, a refused hand-over)."""
    blocked_count: int = 0
    rejected_cents: int = 0
    """Money on sales the buyer refused outright."""
    rejected_count: int = 0
    by_account: list[SalesByAccountOut] = []
    """The window split by the account it went through, unfiltered — every choice the account
    picker offers, with its count, including *not traceable to an account*."""
    by_source: dict[str, int] = Field(default_factory=dict)
    """How each sale in the window came to be on the books: ``app`` (a run made it),
    ``manual`` (the operator recorded it) or ``buyer_history`` (reconciliation reconstructed
    it from a buyer's own chat).

    ``elsewhere_count`` says how many sales name no account this app still holds; this says
    **why**, and the two answers are not the same shape. On the operator's machine 642 of 659
    sales were read out of the ninety-day history of a Telegram account that has since been
    deleted — the numbers in them overlap the current accounts' by seven — so the page was
    97.8% another account's trading with nothing on screen saying so (§131). A scope control
    cannot separate them, because both populations have a NULL seller for different reasons.
    This is a typed column, not an inference."""
    net_cents: int
    net_display: str
    per_buyer: list[dict]
    """``{buyer, sales, gross_cents, net_cents, unpriced}`` — the sales not refused, and
    ``net_cents`` net of their corrections (**B19**): what each buyer *earned*, the same money
    the tiles count (the money audit, 2026-11-18)."""
    per_country: list[dict]
    """``{country, sales, gross_cents, net_cents, unpriced}``, by the same rule."""
    shortfall_count: int = 0
    """Sales that carried a quote and were paid **less** than it.

    Counted here rather than in the browser, which is what made the page fetch every row in
    the window: this is the figure the whole screen exists for — *"the only place a buyer
    quietly paying less than it promised becomes visible"* — so computing it from whatever
    rows happened to be loaded was the one thing this page could not afford to get wrong."""
    shortfall_cents: int = 0
    """How much less, added up. Only the shortfalls: an overpayment elsewhere in the window
    does not cancel one out, because they are two different buyers behaving two different
    ways and netting them hides both."""
    overdue_count: int = 0
    """Pending sales whose verification deadline has passed. *Inside the window* and *past
    it* are different problems — one is waiting, one needs a person — and both used to be
    counted as "pending"."""
    overdue_blocked_count: int = 0
    """Blocked sales whose deadline has passed too — the buyer would not verify while a
    session was live, named a new deadline, and that has gone by. Stuck all the same, and on
    the bell's overdue notice (**D142**); apart from ``overdue_count`` because a blocked sale is
    not one of the waiting ones the page subtracts that from."""
    daily: list[dict] = Field(default_factory=list)
    """``{day, net_cents, count}``, oldest first, one entry per calendar day that had a sale.

    The chart on the Sales page used to be computed in the browser, which is why the page
    fetched **every** row in the window page by page: 904 sales is five round trips and a
    megabyte to draw thirty points. Net, not gross -- it includes `sale_adjustments`, so the
    line agrees with the *Net* tile beside it rather than differing by every correction ever
    made. A refused sale is neither a point nor a count on it (2026-11-18)."""


class JobStatusOut(BaseModel):
    kind: str
    every_seconds: int
    description: str
    last_run: Utc | None
    """When it was last **queued** — the scheduler's own clock, not proof that it worked."""
    age_seconds: int | None
    due: bool
    enabled: bool = True
    """False when an operator has switched this job off from Site Settings. Only the jobs in
    ``jobs.SWITCHES`` can be off; everything else is always true."""
    last_outcome: str | None = None
    """How its newest task stands (review W6): ``ok`` · ``failed`` (gave up) · ``retrying``
    · ``running`` · ``queued``. ``None`` when there is no task of this kind on record."""
    last_ok_at: Utc | None = None
    """When it last finished well. A job that fails every time has a fresh ``last_run`` and
    an old — or empty — one of these."""
    last_error: str | None = None
    """Why its newest task failed or is being retried."""
    failing: bool = False
    """Its newest task gave up and nobody has dismissed it. What ``/health`` counts."""


# --- lanes (D74) -------------------------------------------------------------


class LaneOut(BaseModel):
    """One pool of workers, as it stands right now."""

    name: str
    label: str
    description: str
    setting: str
    """The Site Settings key that carries this lane's width, so the panel can link to it."""
    exclusive: bool
    """This lane drains every other before it runs. The backup and the shredder."""
    kinds: list[str]
    configured: int
    """The width the operator asked for."""
    width: int
    """What the lane may actually use right now. Below ``configured`` when the balancer has
    narrowed it — see ``note``."""
    running: int
    running_kinds: dict[str, int]
    queued: int
    """Due now, and waiting for a slot."""
    scheduled_later: int
    """Not due yet — a deferred retry, or a flood wait being sat out. Counted apart from
    ``queued`` because a lane with fifty of these is idle *correctly*, and a panel that
    called them the same thing would report a jam that is not there."""
    done_last_hour: int
    note: str
    """Why the lane is narrower than it was asked to be, in the operator's own words. Empty
    when it is running at the width it was given."""
    caps: dict[str, int]
    """Per-kind ceilings inside the lane — how many runs may start, given free accounts."""


class SellerCapacityOut(BaseModel):
    connected: int
    free: int
    busy: int
    note: str


class LanesOut(BaseModel):
    lanes: list[LaneOut]
    sellers: SellerCapacityOut
    """The sell lane's real bound. A width of four with one connected account is four slots
    and one run, and saying so is the difference between a number and an explanation."""
    worker_running: bool


# --- site settings ----------------------------------------------------------


class SiteSettingOut(BaseModel):
    """One operator-changeable setting, with enough context for the UI to render it alone.

    ``source`` is the honest part: ``environment`` means the code's default (or the process
    environment) is still deciding, ``database`` means somebody changed it here. There is no
    ``.env`` between them (**D101**). Nothing secret is ever
    described by this model — only the keys in ``services/app_settings.DEFINITIONS`` exist.
    """

    key: str
    kind: str
    section: str
    label: str
    description: str
    env_var: str
    unit: str
    minimum: float | None
    maximum: float | None
    danger_off: bool
    restart_required: bool
    owner_only: bool = False
    """Only the owner may change it at all — the backup folder, which is where a copy of
    every credential is written."""
    value: bool | float | int | str
    """A switch, a number, or — for ``kind: path`` — the folder in use, as text."""
    default: bool | float | int | str
    source: str
    updated_at: Utc | None
    updated_by: str | None


class SiteSettingUpdate(BaseModel):
    value: bool | float | int | str


# --- P2: prices, runs, markers ---------------------------------------------


class PriceIngestRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    source: str = Field(default="command", pattern="^(command|channel|manual)$")


class PricePointOut(BaseModel):
    at: Utc
    price_cents: int
    source: str


class PriceSeriesOut(BaseModel):
    """One buyer's price for one country as a step through time (**M13**)."""

    buyer: str
    display_name: str
    current_cents: int | None
    first_cents: int | None
    change_cents: int | None
    changed_at: Utc | None
    points: list[PricePointOut]


class SalePointOut(BaseModel):
    at: Utc
    buyer: str
    price_cents: int
    quoted_price_cents: int | None
    verified: bool


class PriceHistoryOut(BaseModel):
    country_iso: str
    country_name: str | None = None
    days: int
    since: Utc
    series: list[PriceSeriesOut]
    sales: list[SalePointOut] = Field(default_factory=list)
    """What we were actually paid there in the window — dots on the same axis."""


class PriceChangeOut(BaseModel):
    buyer: str
    country_iso: str
    from_cents: int
    to_cents: int
    at: Utc
    direction: str


class PriceMoveOut(BaseModel):
    """One beat of the pulse strip: a buyer moved a country's price (§169)."""

    buyer: str
    display_name: str
    country_iso: str
    country_name: str | None = None
    from_cents: int
    to_cents: int
    at: Utc
    direction: str
    source: str


class PriceRowOut(BaseModel):
    buyer: str
    country_iso: str
    country_name: str | None = None
    dial_code: str | None = None
    price_cents: int
    capacity: str
    qty_wanted: int | None = None
    source: str
    observed_at: Utc
    raw_line: str | None
    closed_by: str | None = None
    """``"operator"`` when the operator shut this country for this buyer (§242): the price
    stands, no run offers it, and the hourly sync cannot reopen it. ``None`` otherwise."""
    delisted_at: Utc | None = None
    """When the buyer stopped publishing this country. Only present with
    ``?include_delisted=true``; a row carrying it is not a price a run can route to."""


class SellOverviewRequest(BaseModel):
    countries: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)


class SellOverviewOut(BaseModel):
    countries: list[dict]
    expected_total_cents: int
    price_age_seconds: int | None
    unpriced_countries: list[str]
    sellable_total: int


class RunRequest(BaseModel):
    buyer: str
    phones: list[str] = Field(min_length=1, max_length=1000)
    dry_run: bool = True
    """No default at the database level either: a run's nature is always explicit (C1)."""
    limit: int | None = Field(default=None, ge=1, le=1000)
    confirm_token: str | None = None
    seller_phone: str | None = None
    """Which connected account does the talking. Omitted means the first able one, oldest
    first, which is what a single-account machine has always had. With two connected it is a
    choice, and one that was being made silently: `sellers_for` orders by `created_at`, so the
    newer account never sold anything and no screen said so."""
    retry_tried: bool = False
    """Offer numbers this buyer has already seen (**B6**'s deliberate re-offer). Off by
    default: a repeat costs an OTP and can hand over an account that is already gone."""
    sign_out_at_end: bool = False
    """Hold every sign-out until the whole batch has been handed over, then sign out the
    accounts the buyer received — and only those. Off: each account is signed out on its own
    receipt, the moment the buyer has it (**D29**). Live runs only."""


class SaleAdjustRequest(BaseModel):
    delta_cents: int = Field(ge=-1_000_000, le=1_000_000)
    """Signed. A correction is a new row, never an edit (**B19**)."""
    reason: str = Field(min_length=1, max_length=2000)


class SaleRefuseRequest(BaseModel):
    """A person marking a sale refused (**D142**): why, in one of four words, and a note."""

    reason: Literal["refused", "unpaid", "mistaken", "other"]
    """``refused`` — the buyer refused it where this app does not read · ``unpaid`` — the
    window passed and it will not pay · ``mistaken`` — recorded by mistake · ``other``, which
    the note has to say (`refusals.HAND_REASONS` holds the words)."""
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _other_says_what(self) -> SaleRefuseRequest:
        if self.reason == "other" and not (self.note or "").strip():
            raise ValueError("Say what happened: *something else* needs a note.")
        return self


class SaleRefusalOut(BaseModel):
    """A sale's refusal as it stands after ``/refuse`` or ``/unrefuse`` (**D142**)."""

    sale_id: int
    rejected_at: Utc | None = None
    """When it was refused — by the buyer or by a person — or ``None``: not refused."""
    reason: str | None = None
    """The reason a person gave, on ``/refuse``."""


class ReviewRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class CountryCloseRequest(BaseModel):
    """Why this country is being shut for this buyer — optional, kept on the row (§242)."""

    note: str | None = Field(default=None, max_length=200)


class BuyerCountryOut(BaseModel):
    """One buyer × country the operator has shut, or just reopened (§242)."""

    buyer: str
    country_iso: str
    closed_by: str | None
    note: str | None
    since: Utc | None


class BuyerCreate(BaseModel):
    key: str = Field(min_length=2, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")
    display_name: str = Field(min_length=2, max_length=120)
    bot_handle: str = Field(min_length=2, max_length=80)
    short_name: str | None = Field(default=None, max_length=40)
    transport: str = Field(default="bot_chat", pattern=r"^(bot_chat|mini_app)$")
    template_key: str | None = Field(default=None, max_length=40)
    commands: dict[str, str] = Field(default_factory=dict)
    dialogue: list[dict[str, Any]] | None = None
    requires_sign_out: bool = False
    requires_2fa_password: bool = False
    supports_automated_settlement: bool = False
    live_runs_enabled: bool = False
    active: bool = True
    verification_seconds: int | None = Field(default=None, ge=0)
    notes: str = Field(default="", max_length=8000)
    channel: str = Field(default="", max_length=120)
    channel_title: str = Field(default="", max_length=120)
    channel_peer_id: int | None = None
    channel_handle: str = Field(default="", max_length=80)


class BuyerPatch(BaseModel):
    """What the operator may change about a buyer without editing SQLite by hand."""

    display_name: str | None = Field(default=None, max_length=120)
    bot_handle: str | None = Field(default=None, max_length=80)
    active: bool | None = None
    live_runs_enabled: bool | None = None
    supports_automated_settlement: bool | None = None
    requires_sign_out: bool | None = None
    requires_2fa_password: bool | None = None
    short_name: str | None = Field(default=None, max_length=40)
    verification_seconds: int | None = Field(default=None, ge=0)
    commands: dict[str, str] | None = None
    notes: str | None = Field(default=None, max_length=8000)


class BuyerHealthCheckOut(BaseModel):
    key: str
    display_name: str
    bot_handle: str
    peer_id: int | None = None
    peer_pinned: bool
    peer_pinned_at: Utc | None = None
    connected: bool
    reachable_accounts_count: int = 0
    reachable_accounts: list[str] = Field(default_factory=list)
    last_message_at: Utc | None = None
    last_price_update_at: Utc | None = None
    status: str
    message: str


class BuyerTemplateOut(BaseModel):
    key: str
    name: str
    description: str
    transport: str
    commands: dict[str, str]
    requires_sign_out: bool
    verification_seconds: int | None = None


class RunOut(BaseModel):
    id: int
    buyer: str
    state: str
    dry_run: bool
    candidate_count: int
    offered: int
    sold: int
    duplicate: int
    failed: int
    unknown: int
    earned_cents: int
    booked: int = 0
    """Accounts this run actually handed over and booked a sale for.

    Not the same as ``sold``, and the difference is the whole reason this field exists.
    ``sold`` counts a **sold verdict** — the buyer saying it has *paid* — and TG-Lion says
    that eighteen hours after the receipt. So a run that offered an account, was given
    "Account Received completed … Sell price: 0.20 USD", signed the credential out and wrote
    a `sales` row scores `sold = 0` **until the credit is read**. Nine such runs on the
    operator's machine reported `0 sold · $0.00` over sixteen accounts and $7.55 (§131).

    Until §257 that zero was for ever: the run's counters were written while it was alive and
    never again, so the credit landed on the offer and not on the run. Reconciliation now
    recounts a finished run whenever the buyer's later word lands on one of its offers, so
    ``sold`` and ``earned_cents`` become what the buyer confirmed, when the buyer confirms it.

    Both numbers are true about different things and both are kept. A screen reporting what a
    run *did* wants this one; a screen reporting confirmed money wants ``sold``.
    """
    booked_cents: int = 0
    """What those sales were booked at, in cents. Pending until the buyer credits it."""
    stop_reason: str | None
    started_at: Utc
    ended_at: Utc | None
    seller_phone: str | None = None
    """Which connected account this run speaks through. Now that runs can overlap, two may
    differ in nothing else an operator can see — same buyer, same minute — so a list that omits
    this cannot tell them apart."""
    seller_label: str | None = None
    sign_out_at_end: bool = False
    """The run was started with *Sign out at the end of the batch* (`params.sign_out_at_end`):
    a received account is held, still signed in, until the last account has been offered. What
    a stop does to those accounts depends on it — an emergency stop leaves them held for a
    sign-out by hand (`bugs.md`, 2026-11-18, F1) — so the stop's dialog has to know."""


class RunCurrentOut(BaseModel):
    """The one account a run is talking about **right now**.

    A card the size of a postcard cannot list thirty offers, and the operator watching three
    workflows at once is not asking for thirty — they are asking *what is each one doing this
    second*. That is one offer per run: the first that has started and not finished, which is
    the same offer :class:`RunConsole` highlights, chosen here so the board and the console
    can never disagree about which account a run is on.
    """

    offer_id: int
    phone_masked: str
    country_iso: str | None = None
    country_name: str | None = None
    stage: str | None = None
    """A :class:`~...domain.states.OfferStage` value. The board prints the buyer's own step —
    *waiting for the buyer to ask*, *code sent* — never a spinner standing in for one (**D44**)."""
    stage_at: Utc | None = None
    """When it reached that stage, so the card can show how long it has been there. A run
    stuck for nine minutes at `awaiting_otp_request` and one that arrived there a second ago
    look identical without it."""


class RunCardOut(RunOut):
    """One selling workflow, as a card on the board.

    Everything :class:`RunOut` already carried, plus the three things a list of runs could not
    answer: which buyer this is in words, where the run has got to, and what it is doing now.
    It exists as its own shape so the board is **one poll for every card** — the alternative,
    a `/live` call per card, re-sends every offer's full transcript several times a second.
    """

    display_name: str | None = None
    """The buyer's name as the operator knows it. `buyer` is the key (`tglion`); a card headed
    by a key makes the reader translate."""
    done: int = 0
    """Offers that have finished, settled or aborted alike. `offered` counts what was *sent*,
    which on a live run is ahead of what has come back — a progress bar built on it reads
    complete while the last account is still mid-conversation."""
    current: RunCurrentOut | None = None
    """`None` before the run reaches its first account, and after the last one finishes."""


class MarkerRequest(BaseModel):
    kind: str = Field(pattern="^(duplicate|blocked|needs_2fa|country_full|failed|rejected|sold)$")
    pattern: str = Field(min_length=1, max_length=500)
    is_regex: bool = False


class MarkerOut(BaseModel):
    id: int
    kind: str
    pattern: str
    is_regex: bool
    enabled: bool
    source: str
    created_at: Utc
    retired_at: Utc | None


class MarkerTestResult(BaseModel):
    total_checked: int
    newly_destructive: int
    """How many past replies this edit would newly turn into a sale — accounts that would
    have been signed out."""
    is_dangerous: bool
    changed: list[dict]


# --- P3: the confirmed run --------------------------------------------------


class RunPreviewRequest(BaseModel):
    buyer: str
    phones: list[str] = Field(min_length=1, max_length=1000)
    dry_run: bool = True
    limit: int | None = Field(default=None, ge=1, le=1000)
    seller_phone: str | None = None
    """Which connected account would do the talking; omitted means the first able one."""
    retry_tried: bool = False
    """Offer numbers this buyer has already seen (**B6**). It must be here as well as on
    `RunRequest`: the preview mints the confirm token over the accounts it names, and a token
    for the un-retried set refuses the retried run."""


class SkippedOut(BaseModel):
    """A ticked account the run will not take, and the reason in the operator's words."""

    phone_masked: str
    phone: str = ""
    """The whole number; the selling window shows it in full (2026-11-18)."""
    reason: str
    kind: str = ""
    """The same reason as a stable word, for a screen that has to branch on it: the re-offer
    control has to know which of these an ``already_offered`` is. See `selling.SkipReason`."""


class SellerChoiceOut(BaseModel):
    """A connected account a run could speak through, and whether it can right now."""

    phone: str
    phone_masked: str
    label: str | None = None
    username: str | None = None
    eligible: bool
    reason: str | None = None
    """Why not, when `eligible` is false — a cooldown, a role, a lost authorisation."""
    is_default: bool = False
    """The operator's chosen account. The list is already ordered with it first; this lets the
    dialog say *why* the first row is the first row rather than leaving it to be inferred."""


class RunPreviewOut(BaseModel):
    buyer: str
    display_name: str
    dry_run: bool
    seller_phone: str | None = None
    """The account this run would actually talk through. Named even when the operator did not
    choose one, because "whichever the server picks" is not something a screen may leave
    unsaid before an irreversible action."""
    seller_label: str | None = None
    sellers: list[SellerChoiceOut] = Field(default_factory=list)
    """Every connected account, eligible or not, so the choice can be shown with its reasons
    rather than as a list that silently omits the ones that cannot."""
    candidates: list[str]
    """Masked. The server holds the real set; the token binds it."""
    count: int
    per_country: dict[str, int]
    expected_revenue_cents: int
    rules_version: str | None
    warnings: list[str]
    blockers: list[str]
    """Non-empty means no run — dry or live — can start; the UI shows these instead of the
    buttons."""
    live_blockers: list[str] = Field(default_factory=list)
    """What stops a *live* run only. A dry run is still available while these stand; the UI
    shows them as the next steps rather than as a wall."""
    skipped: list[SkippedOut] = Field(default_factory=list)
    """Ticked but not going, each with its reason — the set the token does *not* cover."""
    eligible_phones: list[str] = Field(default_factory=list)
    """Raw unmasked phone numbers of eligible candidates, allowing 1-click selection pruning."""
    confirm_token: str | None = None
    confirm_expires_at: Utc | None = None
    confirmation_phrase: str | None = None
    """What the operator must type. Present only for a live run."""


class SettlementOut(BaseModel):
    offer_id: int
    phone_masked: str
    signed_out: bool
    sale_id: int | None
    price_cents: int
    step_reached: str


class RecoveryOut(BaseModel):
    resumable: list[int]
    aborted: list[int]
    needs_attention: list[int]
    at: str | None = None
    """When the pass that found these ran. ``None`` until the first one has."""


class ReconcileInternalOut(BaseModel):
    sold_but_not_signed_out: list[int]
    signed_out_without_a_sale: list[int]
    needs_attention: list[int]


# --- P4: operations ---------------------------------------------------------


class ProxyHealthOut(BaseModel):
    id: int
    kind: str
    host: str
    port: int
    has_credentials: bool
    health: str
    last_code: str | None = None
    """Why, not just whether: reachable · no_telegram · auth_failed · refused · unreachable ·
    dns_failed."""
    last_detail: str | None = None
    fail_count: int
    last_check_at: Utc | None
    accounts: int
    saved: bool = False
    """Saved by the operator on *Connects → Proxy*: offered in *Change proxy*, and never
    retired for carrying no account."""


class ProxyCountsOut(BaseModel):
    """How many exits are in service, by health (D264). The list carries a page of them;
    these are of every one, and ``matching`` is how many the filters asked with match."""

    total: int
    ok: int
    degraded: int
    dead: int
    unknown: int
    saved: int
    matching: int


class ProxyCheckQueuedOut(BaseModel):
    """*Check exits* with more exits than one request can dial (D264): the check is queued in
    parts, the failing first, and this says how many. ``already_queued`` when an earlier
    press is still being worked through, and nothing more was queued."""

    queued: int
    exits: int
    already_queued: bool = False


class ProxyIn(BaseModel):
    """An exit typed into *Connects → Proxy*, box by box.

    Boxes rather than a line because a password may hold a colon, and a line cannot say where
    it ends. The password is sealed the moment it is saved and never sent back (**I7**).
    """

    kind: str = Field(default="socks5", pattern="^(socks5|socks4|http)$")
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=255)


class ProxyTestOut(BaseModel):
    """What Telegram's side of the exit answered: `reachable`, or why not — `no_telegram` (the exit
    opens a connection and does not carry Telegram), `auth_failed`, `refused`, `unreachable`, `dns_failed`, `unsupported`."""

    ok: bool
    code: str
    detail: str
    ms: int = 0


class ProviderIn(BaseModel):
    """kookeey's security identity, typed into *Connects → Proxy → Connect the proxy account*.

    Both halves are secret (docs/kookeey/SECURITY.md): sealed the moment they are kept, never
    sent back, never logged. The shapes are checked by the service, with what to fix."""

    security_name: str = Field(min_length=1, max_length=64)
    security_pass: str = Field(min_length=1, max_length=64)
    developer_id: str | None = Field(default=None, max_length=32)
    """Not a secret. Only needed while no kookeey exit is here to take it from."""
    developer_token: str | None = Field(default=None, max_length=128)
    """Secret: Kookeey Developer Token for API authentication."""


class NodeMavenIn(BaseModel):
    """NodeMaven proxy provider credentials and settings."""

    api_key: str = Field(min_length=1, max_length=2048)
    proxy_username: str | None = Field(default=None, max_length=128)
    proxy_password: str | None = Field(default=None, max_length=128)
    gateway_host: str = Field(default="gate.nodemaven.com", max_length=128)
    # No `gateway_port` / `gateway_scheme` since 2026-11-09: both doors (SOCKS5 1080, HTTP
    # 8080) are dialled and the one that answers is used (`proxy_provider.NODEMAVEN_DOORS`).
    # An older client that still sends them is not refused — the fields are ignored.
    ip_type: str = Field(default="residential", max_length=32)
    filter: str = Field(default="medium", max_length=32)


class ProviderExitsOut(BaseModel):
    total: int
    ok: int
    degraded: int
    dead: int
    unknown: int


class ProviderOut(BaseModel):
    """The proxy account card: where the identity comes from, a masked hint, and the state of
    the exits it opens. Neither half of the identity, ever."""

    provider: str
    connected: bool
    source: str | None = None
    """`app` — connected on Connects → Proxy; `env` — read from the process environment at startup (there is no `.env` file); null — none."""
    locked: bool = False
    """Connected here, but the vault is locked, so no dial can open it until it is unlocked."""
    security_name_hint: str | None = None
    developer_id: str | None = None
    developer_token_hint: str | None = None
    gateway: str
    connected_at: Utc | None = None
    connected_by: str | None = None
    env_too: bool = False
    """The process environment carries an identity as well — outranked while one is connected here."""
    exits: ProviderExitsOut
    unreachable_accounts: int = 0
    """Accounts whose last verdict through a kookeey exit was *unreachable*."""
    providers: list[dict] = Field(default_factory=list)
    """List of all supported & configured providers (Kookeey, NodeMaven, etc.)."""
    default: str | None = None
    """The proxy account the operator made the default (`kookeey` | `nodemaven`), while it is
    connected — offered first where one is picked; never put on an account by itself."""
    reverified: dict | None = None
    """On a connect: the accounts that provider's exits had left *unreachable*, asked again by the
    connect itself — `{provider, queued, skipped[]}` — or null when nothing was asked (a NodeMaven
    connect whose gateway did not carry a dial). Absent from every other answer."""


class ProviderReverifyOut(BaseModel):
    provider: str = "kookeey"
    """Whose accounts were asked again: `kookeey` | `nodemaven`."""
    queued: int
    skipped: list[dict]


# --- connecting the operator's own Telegram accounts ------------------------


class SellerStartRequest(BaseModel):
    phone: str = Field(min_length=6, max_length=20)

    @field_validator("phone", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class SellerCodeRequest(BaseModel):
    login_id: str
    code: str = Field(min_length=3, max_length=12)


class SellerResendRequest(BaseModel):
    login_id: str


class SellerPasswordRequest(BaseModel):
    login_id: str
    password: str = Field(min_length=1, max_length=256)


class DialogOut(BaseModel):
    peer_id: int
    kind: str
    title: str
    username: str | None = None
    participants: int | None = None
    verified: bool = False


class SellerDeleteOut(BaseModel):
    """What deleting a connected account removed, and where its session file went."""

    deleted: str
    removed: dict[str, int]
    """``conversations`` · ``scans`` · ``buyer_messages`` · ``buyer_books`` · ``sync_runs``
    · ``tasks`` — the rows that went with the account."""
    session_file: str
    """``quarantined`` (moved to ``data/quarantine/seller_session/``) · ``absent`` ·
    ``left_in_place`` (a live client held it open; it is orphaned, not active)."""


class SellerLoginOut(BaseModel):
    status: str
    """code_sent · password_needed · connected · already_authorized · qr_pending · qr_expired"""
    login_id: str | None = None
    phone: str | None = None
    username: str | None = None
    name: str | None = None
    telegram_user_id: int | None = None
    hint: str | None = None
    expires_in_s: int | None = None
    code_via: str | None = None
    code_length: int | None = None
    resend_after_s: int | None = None
    next_code_via: str | None = None
    delivery_detail: str | None = None
    qr_url: str | None = None
    dialogs: list[DialogOut] = Field(default_factory=list)


class SellerReachOut(BaseModel):
    """A buyer this connected account has an observed route to — its scan saw the buyer's
    bot — and how many of that buyer's price feeds the account follows."""

    key: str
    display_name: str
    bot_handle: str
    active: bool
    price_feeds: int = 0


class SellerBuyerBalance(BaseModel):
    buyer_key: str
    buyer_name: str
    balance_cents: int
    account_id: int | None = None
    fetched_at: Utc | None = None


class SellerOut(BaseModel):
    """One of the operator's own accounts, with its derived state and its counts.

    State is *derived* here from `authorized × active × last_error × cooldown_until` — never a
    stored status column, because two sources of truth for one fact is exactly what split
    *3 connected* from *2 connected*.
    """

    phone: str
    phone_masked: str
    label: str
    username: str
    telegram_user_id: int | None
    authorized: bool
    active: bool
    role: str
    is_default: bool = False
    """The account the app speaks through when nothing else is named. Ordering, not
    permission: a paused default is skipped like any other and the rest follow it."""

    state: str
    """`connected` · `paused` · `needs_reconnect` · `cooldown` · `error` — the one word the
    card's pill shows, computed from the four facts."""
    state_detail: str

    last_check_at: Utc | None
    next_sync_at: Utc | None
    sync_health: str
    """`healthy` · `paused` · `failing` · `never` — drives the card's colour without exposing
    the raw error."""
    last_error: str | None
    cooldown_until: Utc | None

    has_photo: bool
    photo_at: Utc | None
    dialogs: dict = Field(default_factory=dict)
    conversations: int
    bots: int
    groups: int
    channels: int
    created_at: Utc

    buyers_reached: list[SellerReachOut] = Field(default_factory=list)
    """The buyers this account can actually reach — observed, never assumed."""
    history_messages: int = 0
    """Buyer-bot messages on record for this account (`buyer_messages`)."""
    history_posts: int = 0
    """Price-channel posts on record from the channels this account follows."""
    history_synced_at: Utc | None = None
    total_balance_cents: int = 0
    buyer_balances: list[SellerBuyerBalance] = Field(default_factory=list)

    @classmethod
    def from_row(
        cls,
        row: Any,
        *,
        now: datetime,
        conversations_total: int | None = None,
        buyers_reached: list[SellerReachOut] | None = None,
        history: dict | None = None,
        total_balance_cents: int = 0,
        buyer_balances: list[SellerBuyerBalance] | None = None,
    ) -> SellerOut:
        dialogs = dict(row.dialogs or {})
        if not row.authorized:
            state, detail, health = (
                "needs_reconnect",
                "Signed out — reconnect it to read prices or send offers again.",
                "failing",
            )
        elif row.cooldown_until and row.cooldown_until > now:
            state, detail, health = (
                "cooldown",
                "Telegram is rate-limiting this account; it will retry itself.",
                "failing",
            )
        elif row.last_error:
            state, detail, health = "error", row.last_error, "failing"
        elif not row.active:
            state, detail, health = (
                "paused",
                "Paused — connected, but not reading prices or sending offers.",
                "paused",
            )
        elif row.last_check_at is None:
            state, detail, health = "connected", "Connected. Not health-checked yet.", "never"
        else:
            state, detail, health = "connected", "Signed in and active.", "healthy"

        def _n(key: str) -> int:
            return int(dialogs.get(key, 0) or 0)

        total = conversations_total if conversations_total is not None else _n("total")
        return cls(
            phone=row.phone,
            phone_masked=mask(row.phone),
            label=row.label or "",
            username=row.username or "",
            telegram_user_id=row.telegram_user_id,
            authorized=row.authorized,
            active=row.active,
            role=str(row.role),
            is_default=bool(row.is_default),
            state=state,
            state_detail=detail,
            last_check_at=row.last_check_at,
            next_sync_at=(row.last_check_at + _SELLER_HEALTH_INTERVAL)
            if row.last_check_at
            else None,
            sync_health=health,
            last_error=row.last_error,
            cooldown_until=row.cooldown_until,
            has_photo=bool(row.has_photo),
            photo_at=row.photo_at,
            dialogs=dialogs,
            conversations=total,
            bots=_n("bots"),
            groups=_n("groups"),
            channels=_n("channels"),
            created_at=row.created_at,
            buyers_reached=list(buyers_reached or []),
            history_messages=int((history or {}).get("messages", 0) or 0),
            history_posts=int((history or {}).get("posts", 0) or 0),
            history_synced_at=getattr(row, "history_synced_at", None),
            total_balance_cents=total_balance_cents,
            buyer_balances=list(buyer_balances or []),
        )


class SellerPatch(BaseModel):
    """What the operator may change about a connected account without editing SQLite by hand."""

    label: str | None = Field(default=None, max_length=80)
    role: str | None = Field(default=None, pattern="^(prices|offers|both)$")
    active: bool | None = None
    """The pause switch — reachable only by a DB edit before this."""
    is_default: bool | None = None
    """Make this the account the app speaks through when nothing else is named.

    Only `true` is meaningful. Clearing the default by hand would leave the app back where it
    started — picking the oldest account silently — so the way to change it is to name a
    different one, and the service clears the previous in the same transaction."""


class SyncRunOut(BaseModel):
    """One background synchronisation pass, as the Sync history tab renders it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    target_type: str
    target_id: str | None
    status: str
    started_at: Utc
    finished_at: Utc | None
    duration_ms: int | None
    discovered: int
    processed: int
    updated: int
    skipped: int
    failed: int
    error: str | None
    next_run_at: Utc | None


class BuyerMessageOut(BaseModel):
    """One message between a connected account and a buyer's bot, on record (D39)."""

    id: int
    buyer_key: str
    buyer_name: str
    peer_id: int
    message_id: int
    sent_at: Utc
    outgoing: bool
    text: str
    event_kind: str | None = None
    event_phone: str | None = None
    price_cents: int | None = None


class BuyerChannelPostOut(BaseModel):
    """One post of a buyer's price channel, with the prices it carried."""

    id: int
    channel_id: int
    buyer_key: str
    buyer_name: str
    channel_title: str
    message_id: int
    posted_at: Utc
    text: str
    quotes: list[dict] = Field(default_factory=list)
    quote_count: int = 0


class SellerHistoryBuyerOut(BaseModel):
    key: str
    display_name: str
    messages: int
    sold: int = 0
    received: int = 0
    rejected: int = 0
    oldest_at: Utc | None = None
    newest_at: Utc | None = None


class SellerHistoryChannelOut(BaseModel):
    id: int
    buyer_key: str
    buyer_name: str
    title: str
    posts: int
    prices: int = 0
    oldest_at: Utc | None = None
    newest_at: Utc | None = None


class SellerHistoryOut(BaseModel):
    """What is on record for one connected account: how much, from whom, and how far back."""

    phone: str
    days: int
    every_seconds: int = 21600
    """How often the record is topped up — the ``buyer_history_seconds`` setting (**D63**)."""
    synced_at: Utc | None = None
    messages: int = 0
    posts: int = 0
    buyers: list[SellerHistoryBuyerOut] = Field(default_factory=list)
    channels: list[SellerHistoryChannelOut] = Field(default_factory=list)


class HistorySyncRequest(BaseModel):
    days: int | None = Field(default=None, ge=1, le=365)
    """How far back to read. Unset means the configured window (90 days)."""


class AddBuyerFromDialogRequest(BaseModel):
    peer_id: int
    kind: str = Field(pattern="^(bot|channel|group)$")
    title: str = ""
    username: str | None = None
    buyer_key: str | None = None
    """When attaching a channel to a buyer that already exists."""
    prices_command: str | None = None


class PriceSyncOut(BaseModel):
    asked: list[str]
    listened: list[str]
    parsed: int
    updated: int
    unreadable: int
    skipped: list[str]
    errors: list[str]


# --- the activity log, and the one feed of things wanting attention ----------


class AuditOut(BaseModel):
    """One append-only record of a change, exactly as it was written."""

    id: int
    at: Utc
    actor: str
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    run_id: int | None = None
    before: dict | None = None
    after: dict | None = None
    note: str | None = None


class NoticeOut(BaseModel):
    key: str
    """Stable across polls, so the browser can remember what has been read."""
    severity: str
    """critical | warning | info"""
    title: str
    detail: str
    to: str
    """The screen that can act on it."""
    at: Utc | None = None
    count: int = 0
    kind: str = "state"
    """``state`` — standing until fixed; ``event`` — news with a time (D65)."""
    phones: list[str] = Field(default_factory=list)
    """The numbers a notice about accounts is about, so it can be checked against a row rather
    than believed. ``Notice`` has carried them since it was written; this model did not declare
    them, and pydantic drops what a model does not declare, so no response ever had them (§259)."""
    alert_ids: list[int] = Field(default_factory=list)
    """The price alerts a notice stands for. Reading the notice acknowledges them
    (``POST /prices/alerts:ack``) — the one kind of notice whose *read* is a fact (§259)."""


class AlertAckRequest(BaseModel):
    """The alerts a notice stood for, when the person reading it marked it read."""

    ids: list[int] = Field(min_length=1, max_length=200)


class UnreachableAccountOut(BaseModel):
    """One account the ladder has not been able to reach Telegram for, with the evidence (§260)."""

    phone: str
    phone_masked: str
    country_iso: str | None
    country_name: str | None = None
    availability: str
    since: Utc
    """The first dial of the streak — when Telegram last had a chance to answer and did not."""
    attempts: int
    """Dials through an exit that got no answer. A fresh exit that found no working exit at all
    is not counted: that is the provider's outage, not evidence about the account."""
    last_at: Utc | None = None
    exit: str | None = None
    """``host:port`` of the exit it dials through now. Never the credential (**I7**)."""
    exit_health: str | None = None


class UnreachableProposalOut(BaseModel):
    """The one question the ladder puts to a person: these have not answered for a week."""

    days: int
    min_attempts: int
    accounts: list[UnreachableAccountOut]


class MarkDeadRequest(BaseModel):
    phones: list[str] = Field(min_length=1, max_length=2000)


class WithABuyerAccountOut(BaseModel):
    """One number for sale that a buyer already has, and how that is known (**D263**)."""

    phone: str
    phone_masked: str
    country_iso: str | None
    country_name: str | None = None
    buyer: str
    at: Utc | None = None
    """When the buyer got it: the sale, the receipt, or its own message."""
    why: str
    """The reason in words: *sold to TG GET on 20 Dec 2026 (sale #12)*."""
    evidence: str
    """What this row was read from. *Keep for sale* sends it back, so that it is filed about what
    the person read and about nothing the buyer has said since."""


class WithABuyerProposalOut(BaseModel):
    accounts: list[WithABuyerAccountOut]


class WithABuyerRequest(BaseModel):
    phones: list[str] = Field(min_length=1, max_length=2000)


class WithABuyerKeep(BaseModel):
    class Row(BaseModel):
        phone: str
        evidence: str

    accounts: list[Row] = Field(min_length=1, max_length=2000)


class WithABuyerAnswerOut(BaseModel):
    """What the answer did. A number that is no longer on the list is skipped, with the reason."""

    class Skipped(BaseModel):
        phone: str
        reason: str

    changed: list[str]
    skipped: list[Skipped]


# --------------------------------------------------------------------------
# People: who is signed in, what they may do, and every time they tried.
#
# Nothing here carries a password, a hash, a sealed factor or a token. `UserOut` is what
# every screen gets; the request models take a password in and never hand one back — the
# one exception, a *temporary* password issued by a reset, is shown once and audited.
# --------------------------------------------------------------------------


class UserOut(BaseModel):
    """One person, as every response carries them. No secret of any kind."""

    id: int
    username: str
    email: str
    phone: str = ""
    full_name: str = ""
    role: str
    permissions: list[str]
    """The resolved set — role plus grants. What the browser draws from; never what decides."""
    extra_permissions: list[str] = []
    active: bool
    must_change_password: bool = False
    twofa_enrolled: bool = False
    avatar_at: Utc | None = None
    login_count: int = 0
    failed_login_count: int = 0
    first_login_at: Utc | None = None
    last_login_at: Utc | None = None
    last_login_ip: str | None = None
    last_failed_at: Utc | None = None
    locked_until: Utc | None = None
    password_changed_at: Utc | None = None
    created_at: Utc
    updated_at: Utc
    deleted_at: Utc | None = None
    team: str = ""
    """A label and nothing more — no permission, no scope (**D60**)."""
    website_account_id: str | None = None
    """The person's Saba MoBeLa account id, as the website last said it (**D254**); shown on My
    account. None until the website has sent it."""


class UserPatchRequest(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=32)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    full_name: str | None = Field(default=None, max_length=120)
    team: str | None = Field(default=None, max_length=60)
    role: str | None = None
    extra_permissions: list[str] | None = None
    active: bool | None = None


class ProfilePatchRequest(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=32)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    full_name: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=254)
    """The email address of the person's Saba MoBeLa account (**D115**)."""
    password: str = Field(min_length=1, max_length=1024)
    """Their Saba MoBeLa password. As long as the platform allows: its policy, not this
    app's, decides what a password is."""
    code: str | None = Field(default=None, max_length=16)
    """The six digits from their authenticator. Saba Center asks for it at every sign-in it
    answers; a sign-in without the gateway (the seven offline days) cannot check it.

    **Left out, this is the first half of a sign-in** (**D207**): the password is checked and
    the answer says ``code_required``. The form then asks for the code and sends all three."""
    passphrase: str | None = Field(default=None, max_length=256)
    """The vault's recovery key, needed only while the vault is shut and the person's own
    copy of its key cannot open it. The CLI and the tests send it here; the gate asks for it
    on a screen of its own."""
    remember: StrictBool = False
    """*Keep me signed in* (**D208**): on a PC, a sign-in the sign-in server accepted is kept,
    and the same person comes back with their PIN until it runs out. Strict, so that only a
    plain ``true`` keeps anything. Ignored on a server, and for a sign-in made without the
    sign-in server."""

    @field_validator("identifier", "code", "passphrase", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class DeviceStartIn(BaseModel):
    """*Sign in with Saba MoBeLa* (**D210**): ``keep`` is *Keep me signed in* (**D208**)."""

    keep: bool = False


class DeviceStartOut(BaseModel):
    state: str
    """What the window asks about afterwards. It travels through the system browser, so it
    names a sign-in and proves nothing: the window's own cookie is what it is asked with."""
    authorize_url: str
    """Where to send the system browser: the website's own page, never typed into here."""


class DeviceStatusOut(BaseModel):
    status: Literal["waiting", "completed", "failed", "unknown"]
    reason: str | None = None
    """With ``failed``: the gate's word for where it ended (``denied``, ``password_first``…)."""


class DeviceClaimIn(BaseModel):
    state: str = Field(max_length=256)


class ResumeRequest(BaseModel):
    """A kept sign-in coming back (**D208**): the PIN, or the account password when the PIN is
    forgotten or was never chosen. Which sign-in is the cookie's to say, never the body's."""

    pin: str = Field(default="", max_length=32)
    password: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def _one_of(self) -> ResumeRequest:
        if not self.pin and not self.password:
            raise ValueError("Enter your PIN, or your password.")
        return self


class PinRequest(BaseModel):
    """Unlock a covered screen: the PIN, or the account password when it is forgotten."""

    pin: str = Field(default="", max_length=32)
    password: str = Field(default="", max_length=256)

    @model_validator(mode="after")
    def _one_of(self) -> PinRequest:
        if not self.pin and not self.password:
            raise ValueError("Enter your PIN, or your password.")
        return self


class SetPinRequest(BaseModel):
    """Choose or change the screen-lock PIN, with the account password in hand.

    The password is asked for the same reason enrolling a second factor asks for it: a
    session found unattended must not be able to mint the secret that guards it."""

    password: str = Field(min_length=1, max_length=256)
    pin: str = Field(min_length=1, max_length=32)


class ProvePasswordRequest(BaseModel):
    """Give up the screen-lock PIN. The password again, for the same reason."""

    password: str = Field(min_length=1, max_length=256)


class RecoveryKeyOut(BaseModel):
    """A new recovery key, in the one answer that made it and in no other (**D127**)."""

    recovery_key: str
    """Shown once and kept nowhere in the clear. The recovery key before it opens nothing
    here from this answer on."""
    backups_rewrapped: int = 0
    """How many key files of the backups on this PC were brought under the new key, so that the
    one before opens none of them (the vault review's A3, **D245**)."""
    backups_left: list[str] = []
    """Where that could not be done, by path: a backup folder that could not be reached (a
    second disk, unplugged), or a key file that could not be read or written. What is there
    still opens with the key before."""
    old_row_wiped: bool = True
    """Whether the database file was rebuilt so that the row the key before opens is not in it.
    Not when another writer held it: the next new key, or time, does it."""
    made_at: Utc
    """When it was made: what the dialog sends back to say it is saved, and what its file and
    printout say, to the minute."""


class RecoveryKeySavedRequest(BaseModel):
    """*I saved it*, said of one key (**D244**): the one made at ``made_at``, as the answer that
    carried it, or the session's ``recovery_key_unsaved``, said. A newer key is not marked saved
    by a screen that showed an older one."""

    made_at: datetime


class ScreenLockOut(BaseModel):
    pin_set: bool
    pin_set_at: Utc | None = None
    locked: bool = False


class VaultStepRequest(BaseModel):
    """The second half of a two-step sign-in: the passphrase, for a password already proven."""

    passphrase: str = Field(min_length=8, max_length=256)
    pending_id: str | None = None
    """The sign-in this passphrase belongs to. Falls back to the pending cookie."""

    @field_validator("passphrase", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        # Same reason as UnlockRequest: a passphrase pasted from a note carries a space.
        return value.strip() if isinstance(value, str) else value


class PermissionOut(BaseModel):
    key: str
    label: str
    description: str
    owner_only: bool
    roles: list[str]


class SessionInfoOut(BaseModel):
    session_id: str
    created_at: Utc
    expires_at: Utc
    ip: str
    device: str
    current: bool


class RevokedOut(BaseModel):
    revoked: int


class LoginEventOut(BaseModel):
    id: int
    user_id: int | None
    identifier: str
    username: str
    email: str
    at: Utc
    status: str
    reason: str | None
    ip: str
    user_agent: str
    browser: str
    os: str
    device: str
    session_id: str | None
    logout_at: Utc | None
    logout_reason: str | None


class RecentDeviceOut(BaseModel):
    browser: str
    os: str
    device: str
    ip: str
    first_seen: Utc
    last_seen: Utc
    count: int


class DailyLoginOut(BaseModel):
    """One calendar day (UTC) of one person's attempts. Every day in the window is present."""

    day: str
    success: int
    failed: int
    locked: int


class LoginStatsOut(BaseModel):
    """One person's sign-in figures. Their own, or an owner's view of theirs."""

    user_id: int
    username: str
    total_success: int
    total_failed: int
    total_locked: int
    failed_last_24h: int
    success_last_7d: int
    last_success_at: Utc | None
    last_success_ip: str | None
    last_success_device: str
    last_failed_at: Utc | None
    last_failed_reason: str | None
    first_login_at: Utc | None
    account_created_at: Utc
    locked_until: Utc | None
    recent_devices: list[RecentDeviceOut]
    daily: list[DailyLoginOut] = []
    """The last thirty days, oldest first, zero days included — what the activity tab draws."""


class LoginActivityOut(BaseModel):
    """The account page's Login activity tab in one call: figures, recent rows, live sessions."""

    stats: LoginStatsOut
    recent: list[LoginEventOut]
    sessions: list[SessionInfoOut]


class LoginOverviewOut(BaseModel):
    success_24h: int
    failed_24h: int
    locked_24h: int
    success_7d: int
    failed_7d: int
    locked_7d: int
    success_total: int
    failed_total: int
    locked_total: int
    people_signed_in_7d: int
    unknown_names_7d: int


# `SessionOut` names `UserOut`, which is declared below it. Resolve the reference now.
SessionOut.model_rebuild()


class ImportBatchRequest(BaseModel):
    """Several folders to take delivery of, one import each, in the order given (**D264**)."""

    source_paths: list[str] = Field(min_length=1, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class ImportBatchItemOut(BaseModel):
    source_path: str
    """As it was typed."""
    task: TaskOut | None = None
    """The import queued for it — or the one already queued or running for the same folder."""
    already_queued: bool = False
    error: str | None = None
    """Why this folder was not queued, in words. The other folders are not held up by it."""


class ImportBatchOut(BaseModel):
    queued: int
    refused: int
    items: list[ImportBatchItemOut]
