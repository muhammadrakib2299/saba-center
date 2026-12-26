"""Lanes: what may run beside what, and how wide each kind of work is allowed to be.

**The problem this replaces.** The worker had two classes of work — ``PARALLEL_KINDS`` and
everything else — and *one* batch. It claimed a batch, ``gather``\\ ed it, and claimed nothing
more until the whole batch had finished. Two consequences, and the operator met both:

* An import is not a parallel kind, so while ``import_path`` ran, the loop claimed **nothing
  else at all**. A run pressed during an import could not start.
* A ``sell_run`` *is* a parallel kind, and it is minutes of buyer conversation. It held the
  batch window open, so an import queued behind it did not begin until the run ended.

So "import a folder while a run sells" was impossible in either order — not because anything
in it was unsafe, but because the queue had one door. The same flaw wasted slots inside a
batch: three verifications finishing in four seconds sat idle until the fourth one's
forty-five-second timeout expired.

**The shape now.** Every task kind belongs to exactly one lane, each lane has its own width,
and each lane claims and runs independently. A lane that is full **removes its kinds from the
claim**, which is the whole mechanism: a backlog of four hundred verifications cannot hide an
import behind it, because once four verifications are in flight the verify lane stops asking
for any. Head-of-line blocking is not mitigated here, it is structurally absent.

Lanes are named, never inferred. That is the same choice ``PARALLEL_KINDS`` made and for the
same reason: opting in by name is the difference between *"imports got faster"* and *"two runs
offered the same account"*. A kind with no lane is a test failure, not a default — see
:func:`lane_of` and ``test_every_kind_of_work_has_a_lane``.

Width is a *ceiling*, not a promise. What a lane may actually use at any moment is decided by
:mod:`app.server.services.balancer`, which knows about connected accounts, exits and flood
waits — the things that are genuinely scarce. This module knows only the shape.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The lane a kind falls into when nothing claims it. Deliberately the most cautious one:
#: a new task kind runs alone until somebody decides otherwise.
DEFAULT_LANE = "maintenance"


@dataclass(frozen=True, slots=True)
class Lane:
    """One pool of workers, and the kinds of work allowed into it."""

    name: str
    kinds: frozenset[str]
    width: int
    """How many of this lane's tasks may run at once, before the balancer narrows it."""
    setting: str
    """The :class:`app.server.config.Settings` field — and Site Settings key — that carries
    the operator's chosen width. ``width`` above is only the fallback shape."""
    label: str
    """What the lane is called on screen."""
    description: str
    exclusive: bool = False
    """This lane owns the machine while it runs: nothing new is claimed anywhere, and it
    waits for every other lane to drain before it starts. For work that touches the whole
    data directory, where "another task is writing a session file" is the failure."""


LANES: tuple[Lane, ...] = (
    Lane(
        name="interactive",
        kinds=frozenset(
            {
                "read_login_code",
                "settle_offer",
                "end_other_sessions",
                "scrub_account",
                "reset_cloud_password",
                "remove_cloud_password",
                "cancel_cloud_password_reset",
            }
        ),
        width=2,
        setting="lane_interactive_width",
        label="Standing over it",
        description=(
            "Work a person is watching a spinner for — a login code, a settlement, an exit "
            "typed by hand. It has its own slots so it is never behind a sweep."
        ),
    ),
    Lane(
        name="sell",
        kinds=frozenset({"sell_run", "watch_hand_sale"}),
        width=4,
        setting="lane_sell_width",
        label="Selling",
        description=(
            "A buyer conversation through a connected Telegram account. Safe several at a "
            "time because a run refuses a second live run on an account that already has "
            "one, so two runs are always two accounts holding two chats."
        ),
    ),
    Lane(
        name="import",
        kinds=frozenset({"import_path"}),
        width=1,
        setting="lane_import_width",
        label="Importing",
        description=(
            "Taking delivery of a folder. One at a time by default. With more, a number "
            "that is in two of the folders is taken by one import and found already held "
            "by the other — one number is one import's at a time."
        ),
    ),
    Lane(
        name="verify",
        kinds=frozenset(
            {
                "verify_account",
                "reproxy_and_verify",
                # *Change proxy → From a proxy account* (`services/provider_exits.py`): the
                # same minutes of one account's own network, so the same lane.
                "provider_exit_and_verify",
                "conversation_scan",
            }
        ),
        width=4,
        # Not a new key. `verify_concurrency` has been the name of this number since the
        # beginning, it is in `docs/env.md`, and renaming it would
        # silently reset every installation that had set it.
        setting="verify_concurrency",
        label="Proving stock",
        description=(
            "One stock account's own dial through its own exit — minutes of network and no "
            "shared state but its own row. The queue's bulk: a thousand-account import "
            "queues a thousand of these."
        ),
    ),
    Lane(
        name="sync",
        kinds=frozenset(
            {
                "sync_prices",
                "sync_prices_all",
                "sync_price_channels",
                "sync_buyer_books",
                "sync_buyer_history",
                "seller_sync",
                "seller_health",
                "seller_conversation_scan",
                "seller_conversation_rescan",
                "seller_history_sync",
                # D259: a member's Telegram accounts from center, signed in here one by one.
                "bring_connections",
            }
        ),
        width=1,
        setting="lane_sync_width",
        label="Reading the buyers",
        description=(
            "Prices, the buyers' own books, and the connected accounts' chats. One at a "
            "time by default because these all speak through the operator's own accounts, "
            "and a second pass on the same account is a second client on one session file."
        ),
    ),
    Lane(
        name="maintenance",
        kinds=frozenset(
            {
                "verify_sweep",
                # Was exclusive beside `backup`. It prunes old `sync_runs` rows and nothing
                # else — session files are kept for ever by operator policy — so owning the
                # machine bought nothing, and settlement enqueues one per sign-out: every
                # first sale of a run started a drain that starved every other lane for the
                # length of the run (2026-11-01 review, §5.1).
                "purge_sessions",
                "possession_sweep",
                # D115: one HTTPS question per person signed in, to Saba Center; nothing dials.
                "center_keep_alive",
                # One question to the website, and an installer fetched now and then; nothing
                # dials (the owner, 2026-11-29: the installed app updates itself).
                "check_for_update",
                # Both are sweeps in the same shape as `possession_sweep`: they read, decide,
                # and queue one task per account. Neither dials. Named here rather than left to
                # `DEFAULT_LANE`, because this module's rule is that falling through is a test
                # failure and not a default (§222, §224).
                "twofa_sweep",
                # §260's ladder: the same shape — it reads, decides and queues one
                # `reproxy_and_verify` per account; the dials run in their own lane.
                "unreachable_sweep",
                # §261's clear of new stock: reads, decides, queues one `scrub_account` each.
                "clear_sweep",
                # D216: reads the staged deliveries and queues one `import_path` each; the
                # imports run in their own lane.
                "delivery_sweep",
                # Removes the folders a pre-scan unpacked and no import came for. It touches the
                # disk and nothing else.
                "tidy_unpacked",
                # H-28: seals a client's delivery and sends it to the hub beside this copy. It
                # reads files and talks to the hub; nothing dials.
                "hub_handoff",
                # The rest of the hub's work, which had a job and a handler each and no lane:
                # the worker asks the queue for the kinds a lane names and for no other, so all
                # three were queued at the first start and never run (found on the owner's
                # installed app, 2026-11-29). With `hub_sync` went everything it does — the
                # leases of a desk that works from the hub (H-32) and every import a desk
                # sends up (H-36, **D235**). They read and write this copy's own database and
                # talk to the hub; nothing dials. `tests/test_every_task_kind_has_a_lane.py`
                # now fails for any kind left out, not only for these.
                "hub_sync",
                "hub_alerts_check",
                "hub_anchor_copy",
                # D221: one call to an AI provider a day, on the server alone; it reads, dials
                # nothing, and waits its turn here.
                "ai_brief",
                "triage_dead_tasks",
                "consistency_sweep",
                # Two or three HTTP reads of the providers' own APIs every half hour (2026-11-09);
                # nothing dials, so it waits its turn here rather than in a Telegram lane.
                "read_proxy_balances",
                "reconcile_buyer",
                "reconcile_all",
                # An aggregate over `offers` written to `buyers.sold_rate`; reads the ledger the
                # reconcilers rewrite, so it waits its turn behind them.
                "buyer_stats",
                "release_abandoned_sales",
                "prune_login_history",
                "cleanup_sold_accounts",
            }
        ),
        width=1,
        setting="lane_maintenance_width",
        label="Housekeeping",
        description=(
            "Sweeps and the reconcilers. The reconcilers rewrite the ledger, so they stay one "
            "at a time whatever else is running."
        ),
    ),
    Lane(
        name="exits",
        # It dials the exits themselves and writes each one's own row. *Check exits* on 40,000 is
        # eighty tasks of 500 (D264): in *Housekeeping* every hourly pass stood behind the last.
        kinds=frozenset({"check_proxies"}),
        width=1,
        setting="lane_exits_width",
        label="Checking exits",
        description=(
            "The check of the exits, 500 at a time. In a lane of its own, so that a long check "
            "never holds the hourly passes."
        ),
    ),
    Lane(
        name="hub_leases",
        kinds=frozenset({"hub_lease_renew"}),
        width=1,
        setting="lane_hub_leases_width",
        label="Hub leases",
        description=(
            "Keeps the accounts this desk holds from the hub its own: one call to the hub, no "
            "files. In a lane of its own, and let through a backup's drain, so that a long sweep "
            "or a backup never lets a ten-minute lease run out (H-INTAKE-10)."
        ),
    ),
    Lane(
        name="exclusive",
        kinds=frozenset({"backup"}),
        width=1,
        setting="lane_exclusive_width",
        label="Owns the machine",
        description=(
            "A snapshot of the whole data directory, and the shredder that walks it. Both "
            "wait for every other lane to empty and run alone — copying a session file "
            "another task is writing is how a backup becomes a corrupt one."
        ),
        exclusive=True,
    ),
)

BY_NAME: dict[str, Lane] = {lane.name: lane for lane in LANES}

#: kind → lane, built once. A kind in two lanes is a programming error, and building the map
#: eagerly is what turns it into an import-time crash rather than a scheduling mystery.
_BY_KIND: dict[str, Lane] = {}
for _lane in LANES:
    for _kind in _lane.kinds:
        if _kind in _BY_KIND:  # pragma: no cover - guarded at import, asserted by a test
            raise RuntimeError(f"task kind {_kind!r} is in two lanes")
        _BY_KIND[_kind] = _lane
del _lane, _kind


def lane_of(kind: str) -> Lane:
    """Which lane this kind of work runs in. Unnamed kinds fall to the cautious default."""
    return _BY_KIND.get(kind, BY_NAME[DEFAULT_LANE])


def named_kinds() -> frozenset[str]:
    """Every kind that has been given a lane deliberately. What the test asserts against."""
    return frozenset(_BY_KIND)


EXCLUSIVE_KINDS: frozenset[str] = frozenset(
    kind for lane in LANES if lane.exclusive for kind in lane.kinds
)


def configured_width(lane: Lane) -> int:
    """The operator's width for this lane, or the shape's own when they have not set one.

    Read through ``app_settings`` where the lane has a Site Settings key, so the database
    outranks the default and a change on the page is picked up by the next claim, with no
    restart (**D61**). The exclusive lane has no such key — a width above one is meaningless
    for work that waits for the machine to be quiet — so it falls through to the environment and
    the code's default like any other configuration field.
    """
    from .config import get_settings
    from .services import app_settings

    try:
        if lane.setting in app_settings.BY_KEY:
            raw = app_settings.value(lane.setting)
        else:
            raw = getattr(get_settings(), lane.setting, lane.width)
        return max(1, min(int(raw), 32))
    except Exception:  # pragma: no cover - a bad setting must never stop the scheduler
        return lane.width
