"""How wide a lane may actually be, right now — the difference between a limit and a plan.

:mod:`app.server.lanes` says how much work of each kind is *allowed* to run at once. That is
a static shape, and a static shape is the wrong answer to three questions this app meets
every day:

* **Selling.** A run needs a connected Telegram account nobody else is using, and
  ``run_offers`` refuses one that is already mid-run. Claim four ``sell_run`` tasks with two
  accounts free and two of them fail on ``run.seller_busy``, burn an attempt each, and come
  back on an exponential backoff. The queue was never the constraint; the accounts were.
* **Exits.** Several stock accounts can share one exit row. Dialling six of them through it at
  once is six connections from one residential IP, which is the shape that gets an exit
  throttled.
* **Flood waits.** Every account in this stock shares one official ``api_id`` (**V5**), so
  flood behaviour is a property of the *installation*, not of an account. A run died three
  times in half an hour on *"a wait of 517 seconds"* having reached no account at all. Running
  four wide into a wall is four times as fast at hitting it.

So the balancer sits between the lane and the claim, and answers with an :class:`Admission`:
how many slots, which kinds may fill them, and — in words the operator can read on the panel —
why that is less than what they asked for.

**The feedback half is AIMD**, the same control law that runs congestion on every network
this app talks over: a flood wait *halves* the lane it was met in, and the lane widens back
one slot at a time once the wait is over. Multiplicative decrease reacts at the speed the
problem arrives; additive increase makes sure recovering does not immediately re-cause it.
The state is in memory on purpose — it describes what Telegram thinks of *this process in
this hour*, and a restart is exactly when that should be forgotten.
"""

from __future__ import annotations

import threading
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..lanes import Lane

log = get_logger("balancer")

#: How long after a flood wait ends before the lane takes its next slot back, and then the
#: one after that. Long enough that "the wait expired" and "the wait expired and the next
#: call worked" are different moments.
RECOVER_STEP = timedelta(seconds=30)


@dataclass(frozen=True, slots=True)
class Admission:
    """What one lane may do on this pass of the loop."""

    lane: str
    configured: int
    """The width the operator asked for."""
    width: int
    """The slots the lane may actually use. Never above ``configured``."""
    caps: dict[str, int]
    """Per-kind ceilings inside the lane. A kind absent from this map is bounded only by
    ``width``; a kind mapped to ``0`` may not be claimed at all this pass."""
    note: str
    """Why ``width`` or ``caps`` is narrower than ``configured``, in the operator's words.
    Empty when the lane is running at the width it was given."""

    def room_for(self, kind: str, in_flight: Mapping[str, int]) -> bool:
        """May one more task of ``kind`` start, given what is already running in this lane?"""
        if sum(in_flight.values()) >= self.width:
            return False
        cap = self.caps.get(kind)
        return True if cap is None else in_flight.get(kind, 0) < cap

    def claimable(self, lane_kinds: Iterable[str], in_flight: Mapping[str, int]) -> frozenset[str]:
        """The kinds worth naming in the next claim. Empty means "do not ask"."""
        return frozenset(k for k in lane_kinds if self.room_for(k, in_flight))


# ----------------------------------------------------------------- the feedback state


@dataclass
class _Pressure:
    """One lane's memory of being told to wait."""

    ceiling: int
    recover_at: datetime
    reason: str
    met_at: datetime = field(default_factory=utcnow)


_lock = threading.Lock()
_pressure: dict[str, _Pressure] = {}


def met_flood_wait(lane: str, seconds: int, *, detail: str = "") -> None:
    """Telegram asked this lane to wait. Halve it, and hold it there until the wait is over.

    Called from the worker's own failure path, so it catches a wait met anywhere in a
    handler — not only the four places that happen to catch :class:`FloodWait` themselves.

    Never *widens*: two tasks can meet the same wall a second apart, and the second one's
    remaining seconds are the smaller number. The same rule ``_note_flood_wait`` keeps about
    ``cooldown_until``, for the same reason.
    """
    if seconds <= 0:
        return
    now = utcnow()
    with _lock:
        current = _pressure.get(lane)
        halved = max(1, (current.ceiling if current else _last_width.get(lane, 2)) // 2)
        recover_at = now + timedelta(seconds=seconds)
        if current is not None:
            halved = min(halved, current.ceiling)
            recover_at = max(recover_at, current.recover_at)
        _pressure[lane] = _Pressure(
            ceiling=halved,
            recover_at=recover_at,
            reason=detail or f"Telegram asked us to wait {seconds}s",
        )
    log.warning("balancer.narrowed", lane=lane, to=halved, seconds=seconds)


def relieved(lane: str) -> None:
    """Forget a lane's pressure entirely. The operator widening it by hand says so."""
    with _lock:
        _pressure.pop(lane, None)


def reset() -> None:
    """Drop every lane's memory. Tests, and the CLI's ``worker reset``."""
    with _lock:
        _pressure.clear()
        _last_width.clear()


#: The last width each lane was admitted at, so a flood wait met by a lane with no pressure
#: yet halves *what it was actually running*, not the number in the settings table.
_last_width: dict[str, int] = {}


def _ceiling(lane: str, configured: int) -> tuple[int, str]:
    """The lane's width after whatever Telegram has said about it lately."""
    with _lock:
        pressure = _pressure.get(lane)
        if pressure is None:
            return configured, ""
        now = utcnow()
        while now >= pressure.recover_at and pressure.ceiling < configured:
            pressure.ceiling += 1
            pressure.recover_at = now + RECOVER_STEP
        if pressure.ceiling >= configured:
            _pressure.pop(lane, None)
            log.info("balancer.recovered", lane=lane, width=configured)
            return configured, ""
        waiting = max(0, int((pressure.recover_at - now).total_seconds()))
        return (
            pressure.ceiling,
            f"narrowed to {pressure.ceiling} of {configured} — {pressure.reason}; "
            f"takes a slot back in {waiting}s",
        )


# ----------------------------------------------------------------- admission


def admit(
    session: Session,
    lane: Lane,
    *,
    configured: int,
    running: Mapping[str, int] | None = None,
    promised: Collection[str] = (),
) -> Admission:
    """What ``lane`` may do this pass, and why it is not more.

    ``running`` is what the lane is carrying now, by kind, and ``promised`` the connected
    accounts the runs among it were given (:func:`promised_to_runs`) — the sell lane's cap is
    counted against both.
    """
    width, note = _ceiling(lane.name, configured)
    caps: dict[str, int] = {}

    if lane.name == "sell":
        free, able, carrying, sell_note = _seller_room(session, promised)
        if able:
            # Hold a run back only while the shortage is one that will end by itself. Every
            # connected account being mid-run is transient — the first to finish takes this
            # run, which is what "whichever is free" has always promised.
            #
            # Not a narrowing of the lane: `watch_hand_sale` needs no free account of its own
            # and is the thing that advances an operator's open hand sale.
            #
            # **Free accounts plus the runs already going** (D151, 2026-11-18). `room_for`
            # counts the runs in flight against this cap, and `free` has already left out the
            # accounts those runs hold (a run row without an ending) or were given (their
            # task names one). The cap used to be `free` alone, so every run was counted
            # twice: with two connected accounts and one run going, `free` was 1 and so was
            # the run in flight, and the second run waited for the first to finish — one run
            # at a time, where WORKFLOWS §4 promises one per connected account.
            #
            # **And never more than the accounts there are to carry them** (the review of the
            # merge, 2026-11-18, finding 8). `free + running` reckons every run going holds an
            # account, and two kinds do not: a run let through below to be refused by name,
            # which takes the first free account itself if one connects meanwhile; and every
            # run while the read of who is mid-run fails, when `_seller_room` guesses one free.
            # Past the accounts, a second run was admitted for the one the first would take —
            # refused *already selling*, its confirmation spent. `carrying` is the accounts
            # able to sell plus any still held mid-run (one gone into a cooldown carries its
            # run to the end).
            caps["sell_run"] = min(carrying, free + int((running or {}).get("sell_run", 0)))
            if free == 0:
                note = note or sell_note
        # And **never** while there is no connected account at all. That shortage does not
        # end by itself: nothing frees up, so the run would sit `pending` for ever with no
        # error and nothing on any screen to explain it — which is precisely the silence
        # `test_a_run_does_not_queue_behind_an_import` was written about. Let it through, and
        # let `run_offers` refuse it by name: *"Connect one on Connects → Telegram Accounts
        # first"* is a sentence the operator can act on, and a spinner that never resolves is
        # not.

    with _lock:
        _last_width[lane.name] = width
    return Admission(lane=lane.name, configured=configured, width=width, caps=caps, note=note)


def _free_sellers(session: Session, promised: Collection[str] = ()) -> tuple[int, int, str]:
    """``(free, able, why)`` — :func:`_seller_room` without the accounts carrying runs."""
    free, able, _carrying, why = _seller_room(session, promised)
    return free, able, why


def _seller_room(session: Session, promised: Collection[str] = ()) -> tuple[int, int, int, str]:
    """``(free, able, carrying, why)`` — how many connected accounts could take a run right now.

    ``carrying`` is how many could carry one at all: the able ones and any account still held
    mid-run (a run whose account went into a cooldown keeps it to the end) — the most runs the
    sell lane may have going (finding 8 of the merge review, 2026-11-18). When the read fails it
    is the guess's own one: one run at a time until it reads again.

    ``sellers_for`` already excludes the paused, the unauthorised and anything in a flood-wait
    cooldown; ``sellers_running`` excludes the ones mid-run, and ``promised`` the ones a run
    already claimed was given and has not yet written its row for. What is left is the number
    of runs that can actually start, which is the number worth claiming.

    ``able`` is reported separately because the two shortages need opposite answers. *Every
    account is busy* ends by itself, so a run may wait for it. *No account can sell* does not,
    so a run must not: it is let through to be refused by name.
    """
    from ..domain.states import SellerRole
    from .price_sync import sellers_for
    from .selling import sellers_running

    try:
        able = sellers_for(session, SellerRole.OFFERS)
        busy = sellers_running(session)
    except Exception:  # a read that fails must not stop the scheduler
        return 1, 1, 1, ""
    free = sum(1 for row in able if row.id not in busy and row.phone not in promised)
    carrying = len({row.id for row in able} | set(busy))
    if free:
        return free, len(able), carrying, ""
    if not able:
        # Composing the busy sentence here would print *"all 0 connected accounts are
        # mid-run"* on an installation that has none — a number that is true and a claim that
        # is nonsense. `admit` never reads this branch (it only holds a run while accounts
        # exist), but `GET /lanes` does, and a panel that says something absurd about an empty
        # installation is one nobody reads the rest of.
        return (
            0,
            0,
            carrying,
            "no connected Telegram account can sell — connect one on Connects → Telegram Accounts",
        )
    return 0, len(able), carrying, f"all {len(able)} connected accounts are mid-run"


# ----------------------------------------------------------------- one account per run
#
# **The fill chooses the account** (D151, 2026-11-18). With the cap counting each run once,
# two runs can be claimed in one pass with two accounts free — and `run_offers`, left to pick
# *whichever is free* on its own, picked the same one for both: each thread asked
# `sellers_running` before either had written its row. The second then waited on the
# account's lock and failed, its confirmation already spent at the click. So a run is given
# its account at the moment it is claimed, on its own task row — `seller_phone`, exactly as
# though the operator had named it — and the next claim, in this pass or the next, counts it
# as taken. A run the operator did name waits, while that account is taken, rather than
# being claimed into a refusal.
#
# **A choice, not a name** (the review of the merge of 2026-11-18, finding 4). Written as a
# name, the queue's choice outlived the claim it was made for: a run put back on the queue —
# its account in use (`SellerBusyError`, the audit's K), Telegram's wait, a locked vault — was
# claimed next as a run *named* to that account, held back while it was taken with another one
# free, and refused once it went into a flood-wait cooldown, the confirmation spent at the
# click. D151's own *Reconsider if* named this. So the task says the queue chose it
# (:data:`GIVEN_BY_THE_QUEUE`), a put-back takes the choice away
# (:func:`take_back_the_account_it_was_given`), and only the operator's word is waited for.

#: Beside ``seller_phone`` on a run's task when the queue chose that account, not the operator.
GIVEN_BY_THE_QUEUE = "seller_given_by_the_queue"


def _named(payload: object) -> str | None:
    """The account the operator named for this run — never one the queue chose for it."""
    if not isinstance(payload, dict) or payload.get(GIVEN_BY_THE_QUEUE):
        return None
    named = payload.get("seller_phone")
    return str(named) if named else None


def take_back_the_account_it_was_given(task) -> bool:
    """A run going back to the queue gives back the account the queue chose for it.

    Called wherever a claimed run is put back to wait (`worker._execute`), so the next claim
    chooses again from what is free then. An account the operator named is theirs and stays.
    Returns whether a choice was taken back.
    """
    payload = dict(task.payload or {})
    if task.kind != "sell_run" or not payload.get(GIVEN_BY_THE_QUEUE):
        return False
    payload.pop(GIVEN_BY_THE_QUEUE, None)
    payload["seller_phone"] = None
    task.payload = payload  # a new dict, so the JSON column is written
    return True


def promised_to_runs(session: Session, task_ids: Collection[int]) -> set[str]:
    """The connected accounts the runs among ``task_ids`` were given, by phone.

    ``task_ids`` is what the worker is running. A run holds its account from the moment it is
    claimed, while its row is not written yet: this is what says so in the meantime.
    """
    from ..infra.models import Task

    if not task_ids:
        return set()
    payloads = session.scalars(
        select(Task.payload).where(Task.id.in_(sorted(task_ids)), Task.kind == "sell_run")
    )
    return {
        str(payload["seller_phone"])
        for payload in payloads
        if isinstance(payload, dict) and payload.get("seller_phone")
    }


def _taken(session: Session, promised: Collection[str]) -> set[str]:
    """Every connected account a new run may not have: mid-run, or promised to one."""
    from ..infra.models import SellerAccount
    from .selling import sellers_running

    busy = set(sellers_running(session))
    held = (
        set(session.scalars(select(SellerAccount.phone).where(SellerAccount.id.in_(busy))))
        if busy
        else set()
    )
    return held | set(promised)


def runs_waiting_for_their_account(session: Session, promised: Collection[str]) -> frozenset[int]:
    """Queued runs whose operator named an account that is taken right now.

    Claimed, such a run would meet `run_offers`' refusal — *already selling — run #N* — and a
    run is tried once, so the operator's confirmation would be spent on a refusal. Left on the
    queue it starts the moment the account is free, which is what the cap did by accident
    while it counted every run twice.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task

    taken = _taken(session, promised)
    if not taken:
        return frozenset()
    rows = session.execute(
        select(Task.id, Task.payload).where(
            Task.kind == "sell_run", Task.state == TaskState.PENDING
        )
    )
    # The operator's word only: an account the queue once chose is not waited for (finding 4).
    return frozenset(
        int(task_id) for task_id, payload in rows if (named := _named(payload)) and named in taken
    )


def give_a_run_its_account(session: Session, task_id: int, promised: set[str]) -> str | None:
    """Name the connected account a run just claimed will sell through, on its task row.

    The account the operator named stands. A run left to *whichever is free* gets the first
    free account in the order `sellers_for` gives them — the default first, which is the one
    `run_offers` would have picked itself — marked as the queue's choice
    (:data:`GIVEN_BY_THE_QUEUE`), so a put-back can take it away again. ``promised`` gains it,
    so the next claim counts it. A choice the queue made for an earlier claim is not kept: it
    chooses again from what is free now.

    ``None`` when nothing is free: the run goes on to `run_offers` unnamed, to be refused
    there by name if no account can sell at all (`admit` lets exactly that case through).
    """
    from ..domain.states import SellerRole
    from ..infra.models import Task
    from .price_sync import sellers_for

    task = session.get(Task, task_id)
    if task is None:  # pragma: no cover - claimed in this very transaction
        return None
    payload = dict(task.payload or {})
    named = _named(payload)
    if named:
        promised.add(named)
        return named
    payload.pop(GIVEN_BY_THE_QUEUE, None)
    payload["seller_phone"] = None
    taken = _taken(session, promised)
    given = None
    for row in sellers_for(session, SellerRole.OFFERS):
        if row.phone in taken:
            continue
        given = row.phone
        payload["seller_phone"] = given
        payload[GIVEN_BY_THE_QUEUE] = True
        promised.add(given)
        break
    if payload != (task.payload or {}):
        task.payload = payload  # a new dict, so the JSON column is written
    return given


# ----------------------------------------------------------------- spreading over exits


def crowded_exits(proxy_ids: Sequence[int | None], *, per_exit: int) -> set[int]:
    """Exit rows already carrying their share of in-flight dials.

    Passed to the claim so a candidate whose account sits behind one of them is skipped over
    rather than started — the account is not *blocked*, it simply goes after the ones whose
    exit is idle. With one exit per account this is a no-op, which is the common case; it
    earns its keep on a delivery where a dozen numbers came in behind the same IP.

    A task whose account has no exit on record is not counted and never excluded: an unknown
    exit is not a busy one, and refusing to schedule what we cannot measure would stall the
    lane rather than spread it.
    """
    if per_exit <= 0:
        return set()
    counts: dict[int, int] = {}
    for proxy_id in proxy_ids:
        if proxy_id is None:
            continue
        counts[int(proxy_id)] = counts.get(int(proxy_id), 0) + 1
    return {proxy_id for proxy_id, count in counts.items() if count >= per_exit}


# ----------------------------------------------------------------- what the panel reads


def pressure_snapshot() -> dict[str, dict]:
    """Every lane Telegram is currently holding back, for ``GET /lanes``."""
    now = utcnow()
    with _lock:
        return {
            name: {
                "ceiling": p.ceiling,
                "reason": p.reason,
                "met_at": p.met_at,
                "recovers_in_s": max(0, int((p.recover_at - now).total_seconds())),
            }
            for name, p in _pressure.items()
        }


def lane_status(session: Session) -> list[dict]:
    """Every lane, what is in it, and what it is waiting for — the panel's one request.

    Read entirely off the ``tasks`` table rather than from the worker's own memory, and
    deliberately: the worker is a task on one event loop and this is an HTTP request on
    another, so anything held in the scheduler would have to be published somewhere to be
    read here. The lease *is* that publication — a task is in flight exactly when its lease
    is live — and it survives a restart, which a counter in memory does not.

    ``done_last_hour`` is the only figure here that is not instantaneous. It is what makes
    the panel answer *"is this moving?"* rather than only *"is this busy?"*, and those are
    different questions when a lane is four wide and every slot is stuck on a dead exit.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task
    from ..lanes import LANES, configured_width, lane_of

    now = utcnow()
    hour_ago = now - timedelta(hours=1)

    running: dict[str, dict[str, int]] = {}
    for kind, count in session.execute(
        select(Task.kind, func.count(Task.id))
        .where(Task.state == TaskState.LEASED, Task.lease_until > now)
        .group_by(Task.kind)
    ):
        running.setdefault(lane_of(kind).name, {})[kind] = int(count)

    queued: dict[str, int] = {}
    for kind, count in session.execute(
        select(Task.kind, func.count(Task.id))
        .where(Task.state == TaskState.PENDING, Task.next_run_at <= now)
        .group_by(Task.kind)
    ):
        name = lane_of(kind).name
        queued[name] = queued.get(name, 0) + int(count)

    later: dict[str, int] = {}
    for kind, count in session.execute(
        select(Task.kind, func.count(Task.id))
        .where(Task.state == TaskState.PENDING, Task.next_run_at > now)
        .group_by(Task.kind)
    ):
        name = lane_of(kind).name
        later[name] = later.get(name, 0) + int(count)

    recent: dict[str, int] = {}
    for kind, count in session.execute(
        select(Task.kind, func.count(Task.id))
        .where(Task.state == TaskState.DONE, Task.updated_at >= hour_ago)
        .group_by(Task.kind)
    ):
        name = lane_of(kind).name
        recent[name] = recent.get(name, 0) + int(count)

    # The runs on a live lease, and the accounts they were given — so the panel's cap is the
    # one the fill uses (`admit`, D151), counted from the same two things.
    runs_going = session.scalars(
        select(Task.id).where(
            Task.kind == "sell_run", Task.state == TaskState.LEASED, Task.lease_until > now
        )
    ).all()
    promised = promised_to_runs(session, runs_going)

    rows: list[dict] = []
    for lane in LANES:
        configured = configured_width(lane)
        in_lane = running.get(lane.name, {})
        admission = admit(
            session,
            lane,
            configured=configured,
            running=in_lane,
            promised=promised if lane.name == "sell" else (),
        )
        rows.append(
            {
                "name": lane.name,
                "label": lane.label,
                "description": lane.description,
                "setting": lane.setting,
                "exclusive": lane.exclusive,
                "kinds": sorted(lane.kinds),
                "configured": configured,
                "width": admission.width,
                "running": sum(in_lane.values()),
                "running_kinds": dict(sorted(in_lane.items())),
                "queued": queued.get(lane.name, 0),
                "scheduled_later": later.get(lane.name, 0),
                "done_last_hour": recent.get(lane.name, 0),
                "note": admission.note,
                "caps": dict(admission.caps),
            }
        )
    return rows


def seller_capacity(session: Session) -> dict:
    """The sell lane's real bound, named — what the panel puts under it."""
    free, able, why = _free_sellers(session)
    return {"connected": able, "free": free, "busy": max(0, able - free), "note": why}
