"""An in-memory Telegram, for tests.

Everything the suite exercises — verification outcomes, buyer dialogues, OTP handover,
crash recovery, even the sign-out — runs against this. That is the point of the port: the
rules that decide whether a credential is destroyed can be tested exhaustively without
touching a live account.

``log_out`` here records the call and marks the account dead rather than deleting anything.
A test that asserts "this must not sign out" is therefore a real assertion, not a mock's
opinion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .gateway import (
    AccountCredential,
    AccountSnapshot,
    DialogMeta,
    Identity,
    Message,
    PinnedPeer,
    VerifyOutcome,
    VerifyResult,
)


@dataclass
class FakeAccount:
    outcome: VerifyOutcome = VerifyOutcome.ALIVE
    user_id: int = 1000
    username: str = ""
    login_code: str | None = "12345"
    recent_login_code: str | None = None
    """What is already in the service chat when we start listening. None by default so
    tests that assert on the *wait* path keep meaning what they say."""
    other_authorizations: list[str] = field(default_factory=list)
    detail: str = ""
    retry_after_s: int | None = None
    photo: bytes | None = None
    """What ``snapshot`` hands back as the profile photo. ``None`` is an account with none,
    which is a real case the UI has to draw."""
    dialogs: dict[str, int] | None = None
    """Chat counts. ``None`` means the scan did not run — different from an account whose
    every count is zero, and the drawer says so."""
    conversations: list[DialogMeta] = field(default_factory=list)
    """What ``dialogs()`` hands back — the classification scan's input."""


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


class FakeAccountSession:
    def __init__(self, gateway: FakeGateway, credential: AccountCredential) -> None:
        self._gateway = gateway
        self._credential = credential
        self._state = gateway.accounts.setdefault(credential.phone, FakeAccount())

    async def whoami(self) -> VerifyResult:
        self._gateway.calls.append(("whoami", self._credential.phone))
        state = self._state
        if state.outcome is VerifyOutcome.ALIVE:
            return VerifyResult(
                VerifyOutcome.ALIVE,
                identity=Identity(
                    user_id=state.user_id,
                    username=state.username,
                    phone=self._credential.phone,
                ),
            )
        return VerifyResult(state.outcome, detail=state.detail, retry_after_s=state.retry_after_s)

    async def snapshot(self) -> AccountSnapshot:
        self._gateway.calls.append(("snapshot", self._credential.phone))
        state = self._state
        return AccountSnapshot(
            photo=state.photo,
            dialogs=dict(state.dialogs or {}),
            scanned=state.dialogs is not None,
        )

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        self._gateway.calls.append(("dialogs", self._credential.phone))
        return list(self._state.conversations[:limit])

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        self._gateway.calls.append(("wait_for_login_code", self._credential.phone))
        return self._state.login_code

    async def recent_login_code(self, max_age_s: int) -> str | None:
        self._gateway.calls.append(("recent_login_code", self._credential.phone))
        return self._state.recent_login_code

    async def authorizations(self) -> list[str]:
        return list(self._state.other_authorizations)

    async def log_out(self) -> None:
        self._gateway.logged_out.append(self._credential.phone)
        self._state.outcome = VerifyOutcome.DEAD
        self._state.detail = "signed out"

    async def close(self) -> None:
        self._gateway.calls.append(("close", self._credential.phone))


class FakeSellerSession:
    def __init__(self, gateway: FakeGateway) -> None:
        self._gateway = gateway
        self._next_id = 1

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

    async def history(self, peer: PinnedPeer, limit: int = 100) -> list[Message]:
        return list(self._gateway.chat(peer.peer_id).history)[-limit:]

    async def await_reply(self, peer: PinnedPeer, after_id: int, timeout_s: int) -> list[Message]:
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

    async def resolve(self, handle: str) -> PinnedPeer:
        for chat in self._gateway.chats.values():
            if chat.peer.handle == handle:
                return chat.peer
        return PinnedPeer(peer_id=abs(hash(handle)) % 10_000_000, handle=handle)

    async def close(self) -> None:
        return None


class FakeGateway:
    """Test double for :class:`~.gateway.TelegramGateway`."""

    def __init__(self) -> None:
        self.accounts: dict[str, FakeAccount] = {}
        self.chats: dict[int, FakeChat] = {}
        self.pending: dict[int, list[str]] = {}
        self.sent: list[tuple[int, str]] = []
        self.logged_out: list[str] = []
        self.calls: list[tuple[str, str]] = []
        #: What pressing an inline button returns. ``(peer_id, button_label) -> replies``.
        self.button_responses: dict[tuple[int, str], list[str]] = {}
        #: Record of button clicks: ``(peer_id, message_id, button_label)``.
        self.clicked: list[tuple[int, int, str]] = []

    # -- scripting ---------------------------------------------------------
    def set_account(self, phone: str, **kwargs) -> FakeAccount:
        state = self.accounts.setdefault(phone, FakeAccount())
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

    # -- the port ----------------------------------------------------------
    async def account_session(self, credential: AccountCredential) -> FakeAccountSession:
        return FakeAccountSession(self, credential)

    async def seller_session(self, phone: str, session_path: Path) -> FakeSellerSession:
        return FakeSellerSession(self)
