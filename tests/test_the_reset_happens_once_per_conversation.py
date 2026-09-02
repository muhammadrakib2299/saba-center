"""A reset is worth doing once, not once per number.

TG GET's dialogue opens with `/start` and waits for the menu. `/start` is a **reset**: it puts
the bot back at the top of its own flow so a number cannot land in whatever the bot was left
in. That guard earned its place on 2026-09-01, when this bot was sitting in its withdraw flow
and answered a phone number with *"Sorry, this is not a valid address USDT"*.

On the operator's first fully automated three-account run, every offer opened with those same
two steps against a bot the run had already greeted — 2 seconds at best, 11 on one of them,
three times over, to re-read a menu that had not changed.

Marked `once_per_run`, they now run for the first account of a run and are skipped for the
rest. Skipping is safe in a *specific* way rather than a hopeful one, and the last test here
is the proof: if the bot has drifted, the number is answered with something the markers do not
know, `buyer_acknowledged` stays false and **no login code is sent**, so the account is not
handed over.

TG-Lion is untouched on purpose. Its opener is `/sell`, the command that starts one sale, and
it is needed every time — which is why this is dialogue data (**D17**) and not a rule.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.server.infra.telegram import PinnedPeer
from app.server.infra.telegram.gateway import Message
from app.server.services import selling

pytestmark = pytest.mark.asyncio

PEER = PinnedPeer(peer_id=7727979280, handle="@tg_get2_bot")
PHONE = "584142942507"
MENU = "Welcome to the account receiving bot!\n\n- To start, send the default account"
ASKED = "\U0001f1fb\U0001f1ea The code sent to number +584142942507\n\n/cancel"

#: TG GET's opening, as seeded.
OPENING = [
    {"step": "send", "text": "/start", "once_per_run": True},
    {"step": "await", "kind": "prompt", "timeout_s": 20, "once_per_run": True},
    {"step": "submit_account"},
]


class Bot:
    def __init__(self, replies: list[str] | None = None) -> None:
        self.sent: list[str] = []
        self.replies = list(replies or [MENU, ASKED])
        self._id = 100

    async def send(self, peer, text):
        self.sent.append(text)
        self._id += 1
        return Message(id=self._id, peer_id=peer.peer_id, text=text, at="", outgoing=True)

    async def await_reply(self, peer, after_id: int, timeout_s: int):
        if not self.replies:
            return []
        self._id += 1
        return [Message(id=self._id, peer_id=peer.peer_id, text=self.replies.pop(0), at="")]


class Account:
    def __init__(self, code: str | None = "62046") -> None:
        self.code = code
        self.reads = 0

    async def recent_login_code(self, max_age_s: int):
        self.reads += 1
        return self.code

    async def wait_for_login_code(self, wait_s: int):
        return self.code

    async def service_chat_state(self):
        from app.server.infra.telegram.gateway import ServiceChatState

        return ServiceChatState()


def _run(bot: Bot, *, already_open: bool, account: Account | None = None):
    return selling.DialogueInterpreter(
        bot,
        account or Account(),
        PEER,
        SimpleNamespace(code_attempts=1, code_wait_seconds=1),
        dry_run=False,
        chat_already_open=already_open,
    )


# --- the first number, and the rest ------------------------------------------------------


async def test_the_first_number_of_a_run_still_resets_the_bot():
    bot = Bot()
    await _run(bot, already_open=False).run(OPENING, PHONE)

    assert bot.sent[0] == "/start", "the reset happens, and happens first"
    assert bot.sent[1] == f"+{PHONE}", "then the number"


async def test_every_number_after_the_first_skips_the_reset():
    bot = Bot()
    await _run(bot, already_open=True).run(OPENING, PHONE)

    assert "/start" not in bot.sent
    assert bot.sent == [f"+{PHONE}"], "the number, and nothing else"


async def test_skipping_the_reset_skips_its_wait_too():
    """The menu read is half the cost, and it is as pointless the second time."""
    bot = Bot([MENU])
    await _run(bot, already_open=True).run(OPENING, PHONE)

    assert MENU not in bot.sent
    # The wait never ran, so the menu was never consumed off the bot's script.
    assert bot.replies == [MENU]


async def test_a_step_with_no_flag_always_runs():
    """TG-Lion's `/sell` is not a reset. It carries no flag and must run every time."""
    tglion = [
        {"step": "send", "text": "/sell"},
        {"step": "await", "kind": "prompt", "timeout_s": 60},
        {"step": "submit_account"},
    ]
    bot = Bot(["Send phone number", ASKED])
    await _run(bot, already_open=True).run(tglion, PHONE)

    assert bot.sent[0] == "/sell", "an unflagged opener runs whatever the run has done before"


# --- why skipping it is safe --------------------------------------------------------------


async def test_a_bot_in_the_wrong_flow_still_costs_no_account():
    """The withdraw-flow reply from 2026-09-01, against a run that skipped the reset.

    The number goes over, the bot says something no marker knows, and the code is never read
    or sent — so the account is not handed over. That is the guard the reset was insurance
    for, and it holds without it.
    """
    bot = Bot(["Sorry, this is not a valid address USDT"])
    account = Account()
    interpreter = _run(bot, already_open=True, account=account)

    await interpreter.run(
        [
            *OPENING,
            {"step": "await", "kind": "code_requested", "timeout_s": 5},
            {"step": "read_otp"},
        ],
        PHONE,
    )

    assert interpreter.buyer_acknowledged is False
    assert interpreter.otp_submitted is False, "no code was sent"
    assert account.reads == 0, "and none was even read"


async def test_the_number_still_reaches_the_buyer_when_the_reset_is_skipped():
    """The point of the change is fewer round trips, not fewer sales."""
    bot = Bot([ASKED])
    interpreter = _run(bot, already_open=True)

    await interpreter.run(
        [
            *OPENING,
            # The wait that hears the buyer ask. Without it nothing has acknowledged the
            # number, and a code is never read on a maybe.
            {"step": "await", "kind": "code_requested", "timeout_s": 5},
            {"step": "read_otp"},
        ],
        PHONE,
    )

    assert f"+{PHONE}" in bot.sent
    assert interpreter.otp_submitted is True


# --- the seed says so ---------------------------------------------------------------------


def test_tg_get_is_seeded_with_the_flag_and_tg_lion_is_not(data_dir):
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import Buyer
    from app.server.services.buyers import seed_buyers

    with session_scope() as session:
        seed_buyers(session)
    with session_scope() as session:
        buyers = {b.key: b.dialogue for b in session.scalars(select(Buyer))}

    tg_get = buyers["tg_get2"]
    flagged = [step for step in tg_get if step.get("once_per_run")]
    assert len(flagged) == 2, "the reset and its wait"
    assert flagged[0]["text"] == "/start"

    assert not any(step.get("once_per_run") for step in buyers["tglion"]), (
        "`/sell` starts one sale; it is not a reset and must run for every number"
    )
