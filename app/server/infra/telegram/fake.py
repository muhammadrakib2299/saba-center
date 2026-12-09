"""An in-memory Telegram, for tests.

Everything the suite exercises — verification outcomes, buyer dialogues, OTP handover,
crash recovery, even the sign-out — runs against this. That is the point of the port: the
rules that decide whether a credential is destroyed can be tested exhaustively without
touching a live account.

``log_out`` here records the call and marks the account dead rather than deleting anything.
A test that asserts "this must not sign out" is therefore a real assertion, not a mock's
opinion.

**It also enforces the safety guard**, exactly as :class:`TelethonAccountSession` does, and
that is not decoration. The guard is the last thing standing between a mistake and an account
that cannot be got back, and it lives in the adapter — the layer the suite replaces. Until
2026-09-05 this fake signed out unconditionally, so the check in the real gateway could have
been deleted and the whole suite would have stayed green. A port that models everything about
sign-out except the one rule that can refuse it is not a port, it is a hole.

The operator's own accounts are scripted the same way (:class:`FakeSeller`): who they are,
whether they still sign in, what they can reach, and how a sign-in should go. The seller
path used to be the one place the suite had to monkeypatch Telethon itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ...services import safety
from .gateway import (
    AccountCredential,
    AccountSnapshot,
    Authorization,
    CallTimedOut,
    ChatMessage,
    DialogMeta,
    ExitCheck,
    FloodWait,
    Identity,
    LoginOutcome,
    LoginStep,
    Message,
    PasswordRemoval,
    PasswordReset,
    PinnedPeer,
    ProxySpec,
    SafeModeError,
    ScrubReport,
    ScrubStep,
    ServiceChatState,
    SessionTooYoung,
    TelegramError,
    VerifyOutcome,
    VerifyResult,
    refuse_placeholder,
    refuse_placeholder_exit,
)

#: "Telegram reports the number that was dialled" — a value no real number can be, so that
#: ``None`` stays free to mean *Telegram did not say*.
AS_DIALLED = "\x00as dialled"


@dataclass
class FakeAccount:
    outcome: VerifyOutcome = VerifyOutcome.ALIVE
    user_id: int = 1000
    first_name: str = ""
    last_name: str = ""
    """The names Telegram answers ``get_me`` with. A scrub clears the last one and keeps the
    first, because Telegram refuses an empty first name."""
    username: str = ""
    login_code: str | None = "12345"
    recent_login_code: str | None = None
    """What is already in the service chat when we start listening. None by default so
    tests that assert on the *wait* path keep meaning what they say."""
    recent_login_code_age_s: int = 0
    """How long ago ``recent_login_code`` arrived. A read asking for younger codes than this
    does not get it — which is how a code from an earlier sign-in is told from this one."""
    service_chat: ServiceChatState = field(default_factory=lambda: ServiceChatState())
    """What the service chat holds when no code is found — the evidence a miss reports."""
    other_authorizations: list[str] = field(default_factory=list)
    """The other devices, as ``device / app / ip`` labels. ``end_other_sessions()`` empties it."""
    authorizations_raise: str | None = None
    """Make ``authorizations()`` fail. Telegram does refuse this call sometimes, and a fact the
    verifier could not read must never become a verdict about the account."""
    session_created_at: datetime | None = None
    """When our own session was created, as Telegram would list it. What the 24-hour rule
    counts from; ``None`` is a session Telegram gives no date for."""
    reset_forbidden: bool = False
    """Refuse ``end_other_sessions()`` the way Telegram refuses a session under a day old."""
    cloud_password: bool | None = None
    """Whether a cloud password stands on the account. ``None`` is "not modelled" — the
    verifier then leaves the sidecar's word alone, as it does when Telegram will not say."""
    cloud_password_value: str | None = None
    """The real cloud password on Telegram when modelled. ``None`` accepts any non-empty password
    in ``remove_cloud_password``; set to a string to test wrong-password rejection."""
    removal_retry_at: datetime | None = None
    """Make ``remove_cloud_password()`` answer *retry* until this time (e.g. fresh session)."""
    reset_until: datetime | None = None
    """A reset already requested, and when it completes. ``reset_cloud_password()`` starts
    one seven days out when there is none, repeats the date while it runs, and completes it
    once the date has passed."""
    reset_retry_at: datetime | None = None
    """Make ``reset_cloud_password()`` answer *retry later*, the way Telegram does after a
    decline."""
    account_frozen: bool = False
    """Make ``reset_cloud_password()`` raise the way Telegram does on a frozen account — there
    is no typed answer for it, only the server's own sentence, and on the operator's machine it
    is what killed all 17 dead reset tasks."""
    detail: str = ""
    retry_after_s: int | None = None
    connect_flood_s: int | None = None
    """Answer the **connect** with a wait of this many seconds, the way the real adapter
    raises it (:class:`~.gateway.FloodWait`). Apart from ``retry_after_s`` above, which is the
    wait met one call later, on *who am I?* — the two reach the caller by different roads
    (review T3)."""
    connect_error: BaseException | None = None
    """Raise this at the connect, as the real adapter would: ``SessionEnded`` for a key
    Telegram has revoked, ``TelegramError`` for an exit that did not answer (review T7)."""
    unanswered: set[str] = field(default_factory=set)
    """Calls nobody answers, by name — ``"sessions"``, ``"log_out"``, ``"scrub"``… Each does
    what the real adapter does at its deadline (review T4), without the wait: most raise
    ``CallTimedOut``; *who am I?* answers *unreachable*; the service chat answers
    *unreadable*; the picture comes back empty."""
    scrub_fails: str = ""
    """Make one named scrub step fail — ``"username"``, ``"contacts"``, … — the way Telethon
    refuses a call this account cannot make. The rest of the pass must still run."""
    scrub_revokes: bool = False
    """A scrub that leaves the account unauthorised. Nothing in the real adapter does this on
    purpose, and the report exists to catch it if the API ever starts to."""
    scrub_revoked: bool = False
    """A session somebody else already ended, met by a clear: every step refused with Telegram's
    *the key is not registered*, and not signed in at the end — the shape the operator's laptop
    recorded on 2026-09-11. Unlike ``scrub_revokes``, the clear did not do this (§258)."""
    scrubbed: bool = False
    """Set by ``scrub()``. What a test asserts when it wants to know the pass reached the end."""
    photo: bytes | None = None
    """What ``snapshot`` hands back as the profile photo. ``None`` is an account with none,
    which is a real case the UI has to draw."""
    dialogs: dict[str, int] | None = None
    """Chat counts. ``None`` means the scan did not run — different from an account whose
    every count is zero, and the drawer says so."""
    conversations: list[DialogMeta] = field(default_factory=list)
    """What ``dialogs()`` hands back — the classification scan's input."""
    deleted: bool = False
    restricted: bool = False
    restriction_reason: str = ""
    scam: bool = False
    fake: bool = False
    """Telegram's own flags on the account. An account carrying one of these answers the
    health check perfectly and will never deliver a login code, which is the whole product."""

    reports_phone: str | None = AS_DIALLED
    """The number Telegram answers *who am I?* with. By default the one that was dialled, as
    it is for every pair saved under its own name; set it to another to model a pair saved
    under the wrong one, or a number changed since (review I7). ``None`` and ``""`` are a
    Telegram that does not say."""

    def identity(self, phone: str) -> Identity:
        return Identity(
            user_id=self.user_id,
            first_name=self.first_name,
            last_name=self.last_name,
            username=self.username,
            phone=phone if self.reports_phone == AS_DIALLED else (self.reports_phone or ""),
            deleted=self.deleted,
            restricted=self.restricted,
            restriction_reason=self.restriction_reason,
            scam=self.scam,
            fake=self.fake,
        )

    def whoami(self, phone: str) -> VerifyResult:
        if self.outcome is not VerifyOutcome.ALIVE:
            return VerifyResult(self.outcome, detail=self.detail, retry_after_s=self.retry_after_s)
        identity = self.identity(phone)
        # Mirror the real gateway: a flagged account is authorised and still unsellable.
        blocked = identity.unsellable_reason
        if blocked:
            return VerifyResult(VerifyOutcome.BANNED, identity=identity, detail=blocked)
        return VerifyResult(VerifyOutcome.ALIVE, identity=identity)


@dataclass
class FakeSeller:
    """One of the operator's own accounts, scripted.

    ``login`` decides how a sign-in goes: ``ok`` · ``needs_password`` · ``bad_code`` ·
    ``expired`` · ``bad_password`` · ``phone_invalid`` · ``flood`` · ``refused``. It is
    mutable, so a test can make the first code wrong and the second right.
    """

    outcome: VerifyOutcome = VerifyOutcome.ALIVE
    user_id: int = 4242
    username: str = "operator"
    first_name: str = "Md."
    last_name: str = "Rakib"
    detail: str = ""
    retry_after_s: int | None = None
    photo: bytes | None = None
    dialogs: dict[str, int] | None = None
    conversations: list[DialogMeta] = field(default_factory=list)
    login: str = "ok"
    authorized: bool = False
    """Whether the session file already signs in when a login starts."""
    password_hint: str = "the usual one"
    code_via: str = "app"
    code_length: int | None = 5
    resend_after_s: int | None = 60
    next_code_via: str | None = "sms"
    delivery_detail: str = ""
    resend_code_via: str = "sms"
    resends: int = 0
    codes_seen: list[str] = field(default_factory=list)
    passwords_seen: list[str] = field(default_factory=list)
    closed: int = 0
    """How many sessions on this account have been closed — the tests assert the client is
    always put down when a conversation ends."""
    web_views: int = 0
    """How many mini-app launch blobs this account has been asked for. Each one differs."""
    web_view_refused: bool = False
    """Set when the bot has no app to open, which is every buyer but the mini-app one."""

    def identity(self, phone: str) -> Identity:
        return Identity(
            user_id=self.user_id,
            first_name=self.first_name,
            last_name=self.last_name,
            username=self.username,
            phone=phone,
        )

    def whoami(self, phone: str) -> VerifyResult:
        if self.outcome is VerifyOutcome.ALIVE:
            return VerifyResult(VerifyOutcome.ALIVE, identity=self.identity(phone))
        return VerifyResult(self.outcome, detail=self.detail, retry_after_s=self.retry_after_s)


@dataclass
class FakeChat:
    """A scripted buyer. ``replies`` maps what we send to what comes back; ``unprompted``
    is delivered on the next await regardless (TG-Lion confirms without being asked).

    ``message_buttons`` attaches inline buttons to a *specific reply's text*: the key is
    the message text, the value is the button labels, so a prompt like *Select price list
    type: Sell | Buy* can carry a ``Sell`` button for ``click``."""

    peer: PinnedPeer
    replies: dict[str, list[str]] = field(default_factory=dict)
    unprompted: list[str] = field(default_factory=list)
    default_reply: list[str] = field(default_factory=list)
    history: list[Message] = field(default_factory=list)
    message_buttons: dict[str, tuple[str, ...]] = field(default_factory=dict)
    messages: list[ChatMessage] = field(default_factory=list)
    """What `read` returns for this chat. Empty falls back to `history`, as plain text."""
    edits: dict[str, str] = field(default_factory=dict)
    """A reply that the bot later *edits*: ``{original text: new text}``. The edit lands the
    next time the chat is read through `history`, on the bubble that carried the original —
    one id, a new text — which is how TG GET's spam refusal reaches a run that has already
    signed out and moved on (D62)."""
    edits_after: int = 0
    """How many `history` reads pass unchanged before the edits land — so a test can put the
    edit *between* two read-backs, which is where it lands in practice."""


class FakeAccountSession:
    def __init__(self, gateway: FakeGateway, credential: AccountCredential) -> None:
        self._gateway = gateway
        self._credential = credential
        self._state = gateway.accounts.setdefault(credential.phone, FakeAccount())
        self._open = True

    def _silence(self, call: str) -> CallTimedOut:
        """The real adapter's own sentence for a call that was not answered (review T4)."""
        return CallTimedOut(
            f"{self._credential.phone}: Telegram did not answer {call} within 45s after the "
            "exit had connected — the exit may have stopped carrying the connection"
        )

    def _asked(self, call: str) -> None:
        """Record a call — and, when the test has said nobody answers it, raise what the real
        adapter raises at its deadline."""
        self._gateway.calls.append((call, self._credential.phone))
        if call in self._state.unanswered:
            raise self._silence(call)

    def _put_down(self) -> None:
        if self._open:
            self._open = False
            self._gateway._closed(self._credential.phone)

    async def whoami(self) -> VerifyResult:
        self._gateway.calls.append(("whoami", self._credential.phone))
        if "whoami" in self._state.unanswered:
            # Never an exception from this call, and never a verdict: not reached.
            return VerifyResult(
                VerifyOutcome.UNREACHABLE, detail=f"connection failed: {self._silence('who it is')}"
            )
        # One implementation, on the state object. This used to build its own VerifyResult and
        # so quietly drifted from `FakeAccount.whoami` — it dropped the first and last name,
        # and then the restriction flags, which meant a test could set `restricted=True` and
        # the fake would cheerfully answer ALIVE.
        return self._state.whoami(self._credential.phone)

    async def snapshot(self) -> AccountSnapshot:
        self._gateway.calls.append(("snapshot", self._credential.phone))
        state = self._state
        if "snapshot" in state.unanswered:
            return AccountSnapshot(photo=None, dialogs={}, scanned=False)
        return AccountSnapshot(
            photo=state.photo,
            dialogs=dict(state.dialogs or {}),
            scanned=state.dialogs is not None,
        )

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        self._asked("dialogs")
        return list(self._state.conversations[:limit])

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        self._gateway.calls.append(("wait_for_login_code", self._credential.phone))
        return self._state.login_code

    async def recent_login_code(self, max_age_s: int) -> str | None:
        self._gateway.calls.append(("recent_login_code", self._credential.phone))
        if "recent_login_code" in self._state.unanswered:
            return None  # a code that could not be read is *no code*
        if self._state.recent_login_code_age_s > max_age_s:
            return None
        return self._state.recent_login_code

    async def service_chat_state(self) -> ServiceChatState:
        self._gateway.calls.append(("service_chat_state", self._credential.phone))
        if "service_chat_state" in self._state.unanswered:
            return ServiceChatState(unreadable=True, error=str(self._silence("its service chat")))
        return self._state.service_chat

    async def authorizations(self) -> list[str]:
        self._asked("authorizations")
        if self._state.authorizations_raise:
            raise RuntimeError(self._state.authorizations_raise)
        return list(self._state.other_authorizations)

    async def sessions(self) -> list[Authorization]:
        self._asked("sessions")
        if self._state.authorizations_raise:
            raise RuntimeError(self._state.authorizations_raise)
        mine = Authorization(
            device="this app",
            app="tg-sell",
            ip="127.0.0.1",
            created_at=self._state.session_created_at,
            current=True,
        )
        return [mine] + [
            _authorization_from_label(label) for label in self._state.other_authorizations
        ]

    async def end_other_sessions(self) -> int:
        self._asked("end_other_sessions")
        others = list(self._state.other_authorizations)
        if not others:
            return 0
        if self._state.account_frozen:
            # Telegram refuses `ResetAuthorizationsRequest` on a frozen account, exactly as it
            # refuses `ResetPasswordRequest` — 19 of the 21 dead sign-outs on the operator's
            # machine were this sentence.
            raise TelegramError(
                "You tried to use a method that is not available for frozen accounts "
                "(caused by ResetAuthorizationsRequest)"
            )
        if self._state.reset_forbidden:
            created = self._state.session_created_at
            raise SessionTooYoung(
                f"{self._credential.phone}: the session is under a day old",
                until=created + timedelta(hours=24) if created is not None else None,
            )
        self._state.other_authorizations = []
        return len(others)

    async def has_cloud_password(self) -> bool | None:
        self._asked("has_cloud_password")
        return self._state.cloud_password

    async def reset_cloud_password(self) -> PasswordReset:
        self._asked("reset_cloud_password")
        state = self._state
        if state.account_frozen:
            raise TelegramError(
                "You tried to use a method that is not available for frozen accounts "
                "(caused by ResetPasswordRequest)"
            )
        if state.reset_retry_at is not None:
            return PasswordReset("retry", until=state.reset_retry_at)
        if not state.cloud_password:
            return PasswordReset("ok")
        now = datetime.now(UTC)
        if state.reset_until is None:
            state.reset_until = now + timedelta(days=7)
            return PasswordReset("wait", until=state.reset_until)
        if state.reset_until > now:
            return PasswordReset("wait", until=state.reset_until)
        state.cloud_password = False
        state.reset_until = None
        return PasswordReset("ok")

    async def cancel_cloud_password_reset(self) -> None:
        self._asked("cancel_cloud_password_reset")
        self._state.reset_until = None

    async def remove_cloud_password(self, current: str) -> PasswordRemoval:
        self._asked("remove_cloud_password")
        state = self._state
        if state.account_frozen:
            raise TelegramError(
                "You tried to use a method that is not available for frozen accounts "
                "(caused by UpdatePasswordSettingsRequest)"
            )
        if state.removal_retry_at is not None:
            return PasswordRemoval("retry", until=state.removal_retry_at)
        if not state.cloud_password:
            return PasswordRemoval("none")
        if state.cloud_password_value is not None and current != state.cloud_password_value:
            return PasswordRemoval("wrong_password")
        state.cloud_password = False
        state.cloud_password_value = None
        state.reset_until = None
        return PasswordRemoval("ok")

    async def scrub(self) -> ScrubReport:
        """Clear the account the way the adapter does, and keep it signed in.

        The state it changes is the state the rest of the fake answers from — photo, username,
        chat counts, other devices — so a test can assert the account *looks* new afterwards
        rather than trusting the report about it.
        """
        # Silence ends the pass, as it does on the real one: a refusal is about a step, and
        # a call nobody answers is about the connection (review T4).
        self._asked("scrub")
        state = self._state
        report = ScrubReport()
        #: Each step and the request Telethon names when Telegram refuses it — the adapter
        #: records a refusal as ``f"{type(exc).__name__}: {exc}"``, and so does this.
        steps = {
            "photos": "GetUserPhotosRequest",
            "bio and last name": "UpdateProfileRequest",
            "username": "GetUsersRequest",
            "contacts": "GetContactsRequest",
            "drafts": "ClearAllDraftsRequest",
            "conversations": "GetDialogsRequest",
            "block list": "GetBlockedRequest",
        }
        for name, request in steps.items():
            if state.scrub_revoked:
                said = f"The key is not registered in the system (caused by {request})"
                report.steps.append(ScrubStep(name, False, f"AuthKeyUnregisteredError: {said}"))
                continue
            if state.account_frozen:
                said = (
                    "You tried to use a method that is not available for frozen accounts "
                    f"(caused by {request})"
                )
                report.steps.append(ScrubStep(name, False, f"FrozenMethodInvalidError: {said}"))
                continue
            if state.scrub_fails == name:
                report.steps.append(ScrubStep(name, False, "refused by Telegram"))
                continue
            report.steps.append(ScrubStep(name, True))
            if name == "photos" and state.photo is not None:
                report.photos_deleted = 1
                state.photo = None
            if name == "bio and last name":
                state.last_name = ""
            if name == "username":
                state.username = ""
            if name == "conversations":
                counts = state.dialogs or {}
                report.chats_cleared = int(counts.get("private", 0) or 0)
                report.chats_left = int(counts.get("groups", 0) or 0) + int(
                    counts.get("channels", 0) or 0
                )
                state.dialogs = dict.fromkeys(counts, 0) if counts else state.dialogs
                state.conversations = []

        try:
            if state.scrub_revoked:
                raise TelegramError(
                    "The key is not registered in the system (caused by ResetAuthorizationsRequest)"
                )
            report.sessions_ended = await self.end_other_sessions()
            report.steps.append(ScrubStep("other devices", True))
        except SessionTooYoung as exc:
            report.sessions_too_young_until = exc.until
            report.steps.append(
                ScrubStep("other devices", True, "Telegram refuses this within a day of signup")
            )
        except Exception as exc:
            # As the adapter does: the last step's refusal is recorded, not raised — a frozen
            # account's `ResetAuthorizationsRequest` used to escape the fake's pass entirely.
            report.steps.append(
                ScrubStep("other devices", False, f"{type(exc).__name__}: {exc}"[:200])
            )

        state.scrubbed = not state.scrub_revoked
        report.still_signed_in = not (state.scrub_revokes or state.scrub_revoked)
        return report

    async def log_out(self) -> None:
        # The same guard, asked the same question with the same phone, as the real adapter.
        # Settlement checks safe mode too, well before here; this is the second lock on the
        # one door in this system that cannot be reopened, and it is the one a refactor of
        # settlement could silently walk past.
        if safety.active(self._credential.phone):
            raise SafeModeError(
                "Safe mode is on: refusing to sign an account out. A manual sign-out "
                "opens a short release window around the operation; none is open for "
                "this account right now."
            )
        # The real adapter puts the connection down whether or not Telegram answered, and a
        # sign-out that was not answered raises like any other that did not happen.
        self._put_down()
        if "log_out" in self._state.unanswered:
            raise self._silence("the sign-out")
        self._gateway.logged_out.append(self._credential.phone)
        self._state.outcome = VerifyOutcome.DEAD
        self._state.detail = "signed out"

    async def close(self) -> None:
        self._gateway.calls.append(("close", self._credential.phone))
        self._put_down()


def _authorization_from_label(label: str) -> Authorization:
    """The fake's sessions are strings of the shape ``device / app / ip``; keep them readable."""
    parts = [part.strip() for part in label.split("/")]
    parts += [""] * (3 - len(parts))
    return Authorization(device=parts[0], app=parts[1], ip=parts[2])


def _message_time(message: Message) -> datetime | None:
    """The fake stamps nothing by default; a test that cares about time stamps its own."""
    if not message.at:
        return None
    try:
        return datetime.fromisoformat(message.at.replace("Z", "+00:00"))
    except ValueError:
        return None


class FakeSellerSession:
    def __init__(self, gateway: FakeGateway, phone: str = "") -> None:
        self._gateway = gateway
        self._phone = phone
        self._next_id = 1

    @property
    def _seller(self) -> FakeSeller:
        return self._gateway.sellers.setdefault(self._phone, FakeSeller())

    async def approve_login(self, token: bytes) -> None:
        """The QR session whose token this is goes on as signed in to this account (D259)."""
        self._gateway.seller_calls.append(("approve_login", self._phone))
        for qr in self._gateway.qr_sessions:
            if qr.token == token:
                if qr.approved_by is not None:
                    raise TelegramError("That sign-in was already approved.")
                qr.approved_by = self._phone
                return
        raise TelegramError("Telegram did not accept that sign-in to approve.")

    async def whoami(self) -> VerifyResult:
        self._gateway.seller_calls.append(("whoami", self._phone))
        return self._seller.whoami(self._phone)

    async def snapshot(self, *, chats: bool = True) -> AccountSnapshot:
        seller = self._seller
        if not chats:
            # The photo alone, recorded as its own call so a test can tell it from a walk.
            self._gateway.seller_calls.append(("photo", self._phone))
            return AccountSnapshot(photo=seller.photo, dialogs={}, scanned=False)
        self._gateway.seller_calls.append(("snapshot", self._phone))
        return AccountSnapshot(
            photo=seller.photo,
            dialogs=dict(seller.dialogs or {}),
            scanned=seller.dialogs is not None,
        )

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        self._gateway.seller_calls.append(("dialogs", self._phone))
        return list(self._seller.conversations[:limit])

    async def send(self, peer: PinnedPeer, text: str) -> Message:
        self._gateway.sent.append((peer.peer_id, text))
        chat = self._gateway.chat(peer.peer_id)
        message = Message(id=self._next_id, peer_id=peer.peer_id, text=text, at="", outgoing=True)
        self._next_id += 1
        chat.history.append(message)

        for trigger, replies in chat.replies.items():
            if trigger in text:
                self._gateway.pending.setdefault(peer.peer_id, []).extend(replies)
                break
        else:
            if chat.default_reply:
                self._gateway.pending.setdefault(peer.peer_id, []).extend(chat.default_reply)
        return message

    async def send_chat_message(
        self,
        peer_id: int,
        kind: str,
        *,
        text: str = "",
        file_bytes: bytes | None = None,
        file_name: str | None = None,
        handle: str = "",
        reply_to: int | None = None,
    ) -> ChatMessage:
        self._gateway.calls.append(("send_chat_message", self._phone, peer_id))
        self._gateway.sent.append((peer_id, text))
        chat = self._gateway.chat(peer_id)
        message = ChatMessage(
            id=self._next_id,
            at="",
            outgoing=True,
            text=text,
            media="file" if file_bytes else "",
            media_label=file_name or "",
            reply_to=reply_to,
        )
        self._next_id += 1
        chat.messages.append(message)
        return message

    async def read(
        self,
        peer_id: int,
        kind: str,
        *,
        limit: int = 50,
        before_id: int | None = None,
        query: str = "",
        handle: str = "",
    ) -> list[ChatMessage]:
        self._gateway.calls.append(("read", self._phone, peer_id))
        chat = self._gateway.chat(peer_id)
        source = list(chat.messages) or [
            ChatMessage(id=m.id, at=m.at, outgoing=m.outgoing, text=m.text) for m in chat.history
        ]
        needle = query.strip().lower()
        rows = [
            m
            for m in source
            if (before_id is None or m.id < before_id) and (not needle or needle in m.text.lower())
        ]
        rows.sort(key=lambda m: m.id, reverse=True)
        return rows[:limit]

    async def history(
        self,
        peer: PinnedPeer,
        limit: int = 100,
        since: datetime | None = None,
        after_id: int | None = None,
    ) -> list[Message]:
        self._gateway.seller_calls.append(("history", self._phone, after_id))
        chat = self._gateway.chat(peer.peer_id)
        if chat.edits and chat.edits_after > 0:
            chat.edits_after -= 1
        elif chat.edits:
            for index, message in enumerate(chat.history):
                if not message.outgoing and message.text in chat.edits:
                    chat.history[index] = replace(message, text=chat.edits.pop(message.text))
        messages = list(chat.history)
        if after_id:
            messages = [m for m in messages if int(m.id) > int(after_id)]
        if since is not None:
            # An unstamped message is kept: the bound is a floor on age, not a demand for
            # a timestamp, and most scripted chats do not bother with one.
            messages = [
                m for m in messages if (stamp := _message_time(m)) is None or stamp >= since
            ]
        return messages[-limit:]

    async def await_reply(
        self, peer: PinnedPeer, after_id: int, timeout_s: int, *, quiet_s: float | None = None
    ) -> list[Message]:
        # The fake has no wire and no timing, so it already drains every queued message at
        # once — which is exactly what the real gateway's `quiet_s` collection produces. The
        # parameter is accepted so both signatures match and the price path can pass it.
        chat = self._gateway.chat(peer.peer_id)
        queued = self._gateway.pending.pop(peer.peer_id, []) + chat.unprompted
        chat.unprompted = []
        out: list[Message] = []
        for text in queued:
            message = Message(
                id=self._next_id,
                peer_id=peer.peer_id,
                text=text,
                at="",
                buttons=chat.message_buttons.get(text, ()),
            )
            self._next_id += 1
            chat.history.append(message)
            out.append(message)
        return out

    async def click(self, peer: PinnedPeer, message_id: int, button_label: str) -> Message | None:
        chat = self._gateway.chat(peer.peer_id)
        target = next((m for m in chat.history if m.id == message_id), None)
        if target is None or button_label not in target.buttons:
            return None
        self._gateway.clicked.append((peer.peer_id, message_id, button_label))
        replies = self._gateway.button_responses.get((peer.peer_id, button_label), [])
        latest: Message | None = None
        for text in replies:
            message = Message(id=self._next_id, peer_id=peer.peer_id, text=text, at="")
            self._next_id += 1
            chat.history.append(message)
            latest = message
        return latest

    async def mini_app_init_data(self, peer: PinnedPeer) -> str:
        """A blob that is *different every time*, on purpose.

        The real one is signed and short-lived, and a caller that cached it would work here
        and fail against the buyer minutes later. Counting up makes that caller's test fail
        instead: two passes cannot present the same blob.
        """
        self._gateway.seller_calls.append(("mini_app_init_data", str(peer.peer_id)))
        seller = self._seller
        seller.web_views += 1
        if seller.web_view_refused:
            raise TelegramError("This bot has no app to open.")
        return f"fake_init_data_{peer.peer_id}_{seller.web_views}"

    async def resolve(self, handle: str) -> PinnedPeer:
        for chat in self._gateway.chats.values():
            if chat.peer.handle == handle:
                return chat.peer
        return PinnedPeer(peer_id=abs(hash(handle)) % 10_000_000, handle=handle)

    async def close(self) -> None:
        self._gateway.seller_calls.append(("close", self._phone))
        self._seller.closed += 1


class FakeLoginSession:
    """A scripted sign-in. What the operator types is recorded on the :class:`FakeSeller`
    so a test can assert the code was used exactly once — and that it went nowhere else."""

    def __init__(self, gateway: FakeGateway, phone: str) -> None:
        self._gateway = gateway
        self._phone = phone
        self._seller = gateway.sellers.setdefault(phone, FakeSeller())

    async def is_authorized(self) -> bool:
        return self._seller.authorized

    async def request_code(self) -> LoginStep:
        self._gateway.seller_calls.append(("request_code", self._phone))
        script = self._seller.login
        if script == "phone_invalid":
            return LoginStep(LoginOutcome.PHONE_INVALID, detail="PHONE_NUMBER_INVALID")
        if script == "flood":
            return LoginStep(LoginOutcome.FLOOD_WAIT, detail="FLOOD_WAIT_30", retry_after_s=30)
        if script == "refused":
            return LoginStep(LoginOutcome.REFUSED, detail="the fake said no")
        return LoginStep(
            LoginOutcome.CODE_SENT,
            code_via=self._seller.code_via,
            code_length=self._seller.code_length,
            resend_after_s=self._seller.resend_after_s,
            next_code_via=self._seller.next_code_via,
            delivery_detail=self._seller.delivery_detail,
        )

    async def resend_code(self) -> LoginStep:
        self._gateway.seller_calls.append(("resend_code", self._phone))
        self._seller.resends += 1
        script = self._seller.login
        if script == "flood":
            return LoginStep(LoginOutcome.FLOOD_WAIT, detail="FLOOD_WAIT_30", retry_after_s=30)
        if script == "expired":
            return LoginStep(LoginOutcome.CODE_EXPIRED, detail="PHONE_CODE_EXPIRED")
        if script == "refused":
            return LoginStep(LoginOutcome.REFUSED, detail="the fake said no")
        return LoginStep(
            LoginOutcome.CODE_SENT,
            code_via=self._seller.resend_code_via,
            code_length=self._seller.code_length,
            resend_after_s=self._seller.resend_after_s,
            next_code_via=None,
            delivery_detail=self._seller.delivery_detail
            or f"Sent via {self._seller.resend_code_via}.",
        )

    async def submit_code(self, code: str) -> LoginStep:
        self._seller.codes_seen.append(code)
        script = self._seller.login
        if script == "needs_password":
            return LoginStep(LoginOutcome.PASSWORD_NEEDED, hint=self._seller.password_hint)
        if script == "bad_code":
            return LoginStep(LoginOutcome.CODE_INVALID, detail="PHONE_CODE_INVALID")
        if script == "expired":
            return LoginStep(LoginOutcome.CODE_EXPIRED, detail="PHONE_CODE_EXPIRED")
        if script == "refused":
            return LoginStep(LoginOutcome.REFUSED, detail="the fake said no")
        self._seller.authorized = True
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def submit_password(self, password: str) -> LoginStep:
        self._seller.passwords_seen.append(password)
        if self._seller.login == "bad_password":
            return LoginStep(LoginOutcome.PASSWORD_INVALID, detail="PASSWORD_HASH_INVALID")
        self._seller.authorized = True
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def whoami(self) -> VerifyResult:
        self._gateway.seller_calls.append(("whoami", self._phone))
        return self._seller.whoami(self._phone)

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        self._gateway.seller_calls.append(("dialogs", self._phone))
        return list(self._seller.conversations[:limit])

    async def close(self) -> None:
        self._gateway.seller_calls.append(("close", self._phone))
        self._seller.closed += 1


class FakeQrLoginSession:
    """In-memory scriptable QR login session paired with ``FakeGateway.qr_outcome``."""

    def __init__(self, gateway: FakeGateway, session_path: Path, seq: int) -> None:
        self._gateway = gateway
        self._session_path = session_path
        self._id = seq
        self.closed = 0
        #: The connected account that approved this sign-in from another copy (D259), if any.
        self.approved_by: str | None = None

    @property
    def _phone(self) -> str:
        return self.approved_by or self._gateway.qr_phone

    def _seller(self) -> FakeSeller:
        return self._gateway.sellers.setdefault(self._phone, FakeSeller())

    @property
    def token(self) -> bytes:
        return f"fake-qr-token-{self._id}".encode()

    @property
    def qr_url(self) -> str:
        import base64

        return "tg://login?token=" + base64.urlsafe_b64encode(self.token).decode().rstrip("=")

    @property
    def expires_in_s(self) -> int:
        return 0 if self._gateway.qr_outcome == "expired" else 30

    async def poll(self) -> LoginStep:
        self._gateway.seller_calls.append(("qr_poll", str(self._id)))
        outcome = self._gateway.qr_outcome
        if self.approved_by is not None:
            # Approved by a copy's connected account: its own login says what follows.
            if self._seller().login == "needs_password":
                return LoginStep(LoginOutcome.PASSWORD_NEEDED, hint=self._seller().password_hint)
            self._seller().authorized = True
            return LoginStep(LoginOutcome.SIGNED_IN)
        if outcome == "pending":
            return LoginStep(LoginOutcome.QR_PENDING)
        if outcome == "expired":
            return LoginStep(
                LoginOutcome.QR_EXPIRED, detail="That QR code expired before it was scanned."
            )
        if outcome == "needs_password":
            return LoginStep(LoginOutcome.PASSWORD_NEEDED, hint=self._seller().password_hint)
        if outcome == "flood":
            return LoginStep(LoginOutcome.FLOOD_WAIT, detail="FLOOD_WAIT_30", retry_after_s=30)
        if outcome == "refused":
            return LoginStep(LoginOutcome.REFUSED, detail="the fake said no")
        self._seller().authorized = True
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def submit_password(self, password: str) -> LoginStep:
        seller = self._seller()
        seller.passwords_seen.append(password)
        if seller.login == "bad_password":
            return LoginStep(LoginOutcome.PASSWORD_INVALID, detail="PASSWORD_HASH_INVALID")
        seller.authorized = True
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def whoami(self) -> VerifyResult:
        self._gateway.seller_calls.append(("whoami", self._phone))
        return self._seller().whoami(self._phone)

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        self._gateway.seller_calls.append(("dialogs", self._phone))
        return list(self._seller().conversations[:limit])

    async def close(self) -> None:
        self._gateway.seller_calls.append(("qr_close", str(self._id)))
        self.closed += 1
        self._seller().closed += 1


class FakeGateway:
    """Test double for :class:`~.gateway.TelegramGateway`."""

    def __init__(self) -> None:
        self.accounts: dict[str, FakeAccount] = {}
        self.sellers: dict[str, FakeSeller] = {}
        self.qr_phone: str = "8801700000099"
        self.qr_outcome: str = "signed_in"
        self._qr_seq: int = 0
        self.qr_sessions: list[FakeQrLoginSession] = []
        self.chats: dict[int, FakeChat] = {}
        self.pending: dict[int, list[str]] = {}
        self.sent: list[tuple[int, str]] = []
        self.logged_out: list[str] = []
        self.calls: list[tuple[str, str]] = []
        #: The phone of every stock account a connection was asked for, in order, whether or
        #: not it opened — so a test can say *nothing dialled it* about the connect itself,
        #: which ``calls`` (what was asked over an open connection) cannot (review T3, T7).
        self.opens: list[str] = []
        #: The same, with the exit each one was asked to go through — so a test can say *the
        #: exit it dialled through is the one on its row* (review T1, T2, T7).
        self.opened_through: list[tuple[str, ProxySpec | None]] = []
        #: And whether each one was asked to redial by itself when it drops — so a test can
        #: say *a verification asked for none* and *nothing else did* (review T5).
        self.opened_with_redial: list[tuple[str, bool]] = []
        self._open: dict[str, int] = {}
        self._most_open: dict[str, int] = {}
        #: What the operator's own accounts were asked to do — kept apart from ``calls``
        #: so a test counting inventory dials is not confused by a seller health check.
        self.seller_calls: list[tuple[str, str]] = []
        #: What pressing an inline button returns. ``(peer_id, button_label) -> replies``.
        self.button_responses: dict[tuple[int, str], list[str]] = {}
        #: Record of button clicks: ``(peer_id, message_id, button_label)``.
        self.clicked: list[tuple[int, int, str]] = []
        #: The exit check's answer for an exit (``exit_carries_telegram``): a callable given the
        #: exit, returning an ``ExitCheck`` — or an exception, which is raised. Unset, every exit
        #: carries Telegram.
        self.exit_answer = None
        #: Every exit the check was asked about, in order — so a test can say *nothing was asked*.
        self.exits_checked: list[ProxySpec] = []

    # -- scripting ---------------------------------------------------------
    def set_account(self, phone: str, **kwargs) -> FakeAccount:
        state = self.accounts.setdefault(phone, FakeAccount())
        for key, value in kwargs.items():
            setattr(state, key, value)
        return state

    def set_seller(self, phone: str, **kwargs) -> FakeSeller:
        state = self.sellers.setdefault(phone, FakeSeller())
        for key, value in kwargs.items():
            setattr(state, key, value)
        return state

    def add_chat(self, peer_id: int, handle: str = "", **kwargs) -> FakeChat:
        chat = FakeChat(peer=PinnedPeer(peer_id=peer_id, handle=handle), **kwargs)
        self.chats[peer_id] = chat
        return chat

    def chat(self, peer_id: int) -> FakeChat:
        return self.chats.setdefault(peer_id, FakeChat(peer=PinnedPeer(peer_id=peer_id)))

    def add_button(
        self,
        peer_id: int,
        prompt_text: str,
        buttons: tuple[str, ...],
        responses: dict[str, list[str]],
    ) -> FakeChat:
        """Set up an inline-keyboard step.

        ``prompt_text`` is what the bot replies before showing the buttons; ``responses``
        maps each button label to what the bot sends after it is pressed.
        """
        chat = self.chat(peer_id)
        chat.message_buttons[prompt_text] = buttons
        for label, replies in responses.items():
            self.button_responses[(peer_id, label)] = replies
        return chat

    # -- what was dialled --------------------------------------------------
    def open_now(self, phone: str) -> int:
        """How many connections are open on this number at this moment."""
        return self._open.get(phone, 0)

    def most_open_at_once(self, phone: str) -> int:
        """The most that were ever open on it together. One, or something is wrong (B23)."""
        return self._most_open.get(phone, 0)

    def _closed(self, phone: str) -> None:
        self._open[phone] = max(0, self._open.get(phone, 0) - 1)

    # -- the port ----------------------------------------------------------
    async def account_session(
        self, credential: AccountCredential, *, redial: bool = True
    ) -> FakeAccountSession:
        # The real adapter's refusal, kept here so that a path which builds a credential by
        # hand meets it in a test before it meets it in the operator's stock (review T2).
        if credential.proxy is None:
            raise TelegramError(
                f"{credential.phone} has no exit; refusing to dial Telegram directly from this "
                "machine's own IP"
            )
        # And a provider's password placeholder, as the real adapter refuses it (bugs.md,
        # 2026-11-18): a path that sends one meets it here first. Before `opens`, because a
        # refused connection was never asked of the provider.
        refuse_placeholder(credential)
        phone = credential.phone
        self.opens.append(phone)
        self.opened_through.append((phone, credential.proxy))
        self.opened_with_redial.append((phone, redial))
        # **One ``.session`` file carries one client** (**B23**, **I6**). The real one is
        # SQLite, which answers a second client *database is locked* — and the race can leave
        # the file corrupt, which loses the account. Refused here the same way, so every test
        # that dials holds the rule, not only the ones written to ask (review T7).
        if self._open.get(phone, 0):
            raise TelegramError(
                f"{phone}: database is locked — another client is already open on this "
                "account's session file"
            )
        state = self.accounts.get(phone)
        if state is not None and state.connect_error is not None:
            raise state.connect_error
        if state is not None and state.connect_flood_s:
            # The real adapter's own sentence and shape (`TelethonGateway.account_session`).
            raise FloodWait(
                f"Telegram is asking us to wait {state.connect_flood_s}s before using "
                f"{credential.phone} again.",
                retry_after_s=int(state.connect_flood_s),
            )
        self._open[phone] = self._open.get(phone, 0) + 1
        self._most_open[phone] = max(self._most_open.get(phone, 0), self._open[phone])
        return FakeAccountSession(self, credential)

    async def seller_session(self, phone: str, session_path: Path) -> FakeSellerSession:
        return FakeSellerSession(self, phone)

    async def exit_carries_telegram(
        self, session_path: Path, proxy: ProxySpec, *, timeout_s: float
    ) -> ExitCheck:
        """The exit check, scripted per exit (``exit_answer``). A placeholder is refused before
        it is recorded, as the real adapter refuses it before it dials."""
        refuse_placeholder_exit(proxy)
        self.exits_checked.append(proxy)
        if self.exit_answer is None:
            return ExitCheck(
                True,
                "answered",
                "Telegram's data centre 2 answered through the exit in 120 ms",
                dc_id=2,
                ms=120,
            )
        answer = self.exit_answer(proxy)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def login_session(self, phone: str, session_path: Path) -> FakeLoginSession:
        return FakeLoginSession(self, phone)

    async def qr_login_session(self, session_path: Path) -> FakeQrLoginSession:
        self._qr_seq += 1
        session = FakeQrLoginSession(self, session_path, self._qr_seq)
        self.qr_sessions.append(session)
        return session
