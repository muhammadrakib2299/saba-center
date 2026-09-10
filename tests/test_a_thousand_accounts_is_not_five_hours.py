"""The two things that made a large import unusable: a folder it could not see, and a queue
it walked one item at a time.

Measured on the operator's own delivery before any of this changed. 42 real pairs:

    scan       0.1 ms/account
    preview    9.1 ms/account
    import    34.0 ms/account   (copy two files, encrypt, insert, commit)

That is **43 seconds** for a thousand accounts. The four-to-five hours were never the files —
they were the thousand proofs of sign-in queued afterwards, each one a Telegram dial through a
SOCKS5 exit, run strictly one at a time by a worker that claimed a single task per cycle.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from app.server import worker
from app.server.services.importing import scan
from tests.conftest import make_pair


def register(monkeypatch, kind: str, func) -> None:
    """Register a handler for one test only.

    ``worker.handler`` writes into a module-level dict and has no way back, so a fake
    ``verify_account`` registered here would still be registered for every test that ran
    after it — including the ones that verify accounts for real.
    """
    monkeypatch.setitem(worker._handlers, kind, func)


GOOD = "2385912118"
OTHER = "34643850914"
THIRD = "905376195445"


# ============================================================ the folder it could not see


def test_a_delivery_sorted_into_country_folders_is_found(tmp_path: Path) -> None:
    """`Batch-02-05-Sept-2026`, as it actually sits on the operator's disk.

    It was reorganised into 24 country folders holding 459 pairs. `scan` skipped every
    directory, so it returned **zero candidates and zero warnings** — and the import that
    followed reported success having done nothing. A thousand accounts one level below where
    the importer looked, and not one word on screen about it.
    """
    source = tmp_path / "Batch-02"
    make_pair(source / "France-FR", OTHER)
    make_pair(source / "Germany-DE", THIRD)
    make_pair(source / "Cape Verde-CV", GOOD)

    candidates, warnings = scan(source)

    assert len(candidates) == 3, "one per country folder"
    assert all(c.session and c.sidecar for c in candidates), "and each is a whole pair"
    assert {c.phone for c in candidates} == {OTHER, THIRD, GOOD}
    assert any("subfolder" in w for w in warnings), "found somewhere else, and says so"


def test_a_flat_delivery_reads_exactly_as_it_always_did(tmp_path: Path) -> None:
    """The shape the predecessor produced, unchanged — and no subfolder note when there are
    no subfolders."""
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    make_pair(source, OTHER)

    candidates, warnings = scan(source)

    assert len(candidates) == 2
    assert not any("subfolder" in w for w in warnings)


def test_pairs_are_grouped_by_folder_so_two_folders_cannot_be_spliced(tmp_path: Path) -> None:
    """The risk recursion introduces, closed as it is opened.

    Two folders may hold the same number — a batch split by country and re-sorted, the same
    account filed twice. Grouped by stem alone, one folder's session would be paired with the
    *other* folder's sidecar: a Frankenstein account built from two deliveries.
    """
    source = tmp_path / "Batch"
    make_pair(source / "first", GOOD)
    make_pair(source / "second", GOOD)

    candidates, _ = scan(source)

    assert len(candidates) == 2, "the same number in two folders is two candidates"
    for candidate in candidates:
        assert candidate.session is not None and candidate.sidecar is not None
        # The halves of each pair came out of the same directory.
        assert candidate.session.parent == candidate.sidecar.parent


def test_the_walk_does_not_descend_for_ever(tmp_path: Path) -> None:
    """A folder pointed at a whole drive must not walk it."""
    deep = tmp_path / "a" / "b" / "c" / "d" / "e" / "f"
    make_pair(deep, GOOD)
    make_pair(tmp_path / "a", OTHER)

    candidates, _ = scan(tmp_path)

    phones = {c.phone for c in candidates}
    assert OTHER in phones, "the shallow pair is found"
    assert GOOD not in phones, "and the one past MAX_SCAN_DEPTH is not"


def test_archive_and_tool_folders_are_skipped(tmp_path: Path) -> None:
    """`__MACOSX` is the folder-shaped sibling of the `._*` stubs §139 dropped."""
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    make_pair(source / "__MACOSX", OTHER)

    candidates, _ = scan(source)

    assert {c.phone for c in candidates} == {GOOD}


# ============================================================ the queue it walked one at a time


def test_the_kinds_that_may_share_a_worker_are_named_not_inferred() -> None:
    """Opting in by name is the difference between "imports got faster" and "two runs offered
    the same account". Backups and the reconcilers touch everything and stay alone.

    `sell_run` was on this list when it was written, and its removal is the point of §148
    rather than a relaxation: a run may now share a worker **because** `run_offers` refuses a
    second live run on a connected account that already has one. Two runs are therefore always
    two accounts holding two chats. The guard is asserted beside it, because without the guard
    this membership is the bug the original list existed to prevent.

    Since **D74** `PARALLEL_KINDS` is *derived* from the lane table rather than hand-written,
    and the name of this test survives that: the naming moved one level up. A kind is parallel
    exactly when the lane it was deliberately put in is more than one wide and does not own the
    machine — so nothing is inferred from a kind's behaviour, only read off a decision somebody
    made about it. What this test asserts is unchanged, which is the point of asserting it.
    """
    assert "verify_account" in worker.PARALLEL_KINDS
    assert "sell_run" in worker.PARALLEL_KINDS
    assert hasattr(__import__("app.server.services.selling", fromlist=["x"]), "sellers_running")
    for serial in ("backup", "purge_sessions", "reconcile_all", "import_path"):
        assert serial not in worker.PARALLEL_KINDS, f"{serial} must never share a worker"


def test_claiming_and_running_are_separable(data_dir: Path, monkeypatch) -> None:
    """The split the batch depends on: the claim is a short write and must stay serial, the
    run is a minute of network and is the part worth parallelising."""
    from app.server.infra.db import session_scope

    ran: list[str] = []

    def _noop(payload: dict) -> dict:
        ran.append(str(payload.get("tag")))
        return {"ok": True}

    register(monkeypatch, "bench_noop", _noop)

    with session_scope() as session:
        worker.enqueue(session, "bench_noop", {"tag": "one"})

    claimed = worker._claim("tester")
    assert claimed is not None
    assert claimed[1] == "bench_noop"
    assert ran == [], "claiming does not run it"

    assert worker._execute(*claimed) is True
    assert ran == ["one"]


def test_run_once_still_claims_and_runs_exactly_one(data_dir: Path, monkeypatch) -> None:
    """The single-task door every test and every caller uses. Unchanged."""
    from app.server.infra.db import session_scope

    ran: list[str] = []

    def _single(payload: dict) -> dict:
        ran.append(str(payload.get("tag")))
        return {}

    register(monkeypatch, "bench_single", _single)

    with session_scope() as session:
        worker.enqueue(session, "bench_single", {"tag": "a"})
        worker.enqueue(session, "bench_single", {"tag": "b"})

    assert worker.run_once("tester") is True
    assert len(ran) == 1, "one task, not the queue"


@pytest.mark.asyncio
async def test_the_loop_runs_parallel_kinds_beside_each_other(data_dir: Path, monkeypatch) -> None:
    """The whole point, measured rather than asserted — as **overlap**, not as a stopwatch.

    Four tasks that each wait a fifth of a second. What matters is that they were *running at
    the same time*: a later one began before an earlier one finished. That is the property,
    and it does not care how long the machine took to claim them.

    This first asserted total elapsed time under a threshold, which is a proxy for the same
    thing and a worse one — it passed alone and failed inside a loaded suite, where claiming
    four tasks (four thread hops and four database writes) is not free. A test that fails
    because the machine was busy is a test that teaches people to re-run it.
    """
    from app.server.infra.db import session_scope

    sleep_for = 0.2
    spans: list[tuple[float, float]] = []

    def _slow(_payload: dict) -> dict:
        began = time.perf_counter()
        time.sleep(sleep_for)
        spans.append((began, time.perf_counter()))
        return {"ok": True}

    register(monkeypatch, "verify_account", _slow)
    # The verify lane is four wide by default, and its width is what this needs. Patching
    # `_batch_size` used to be how you said that; since **D74** the loop reads the lane, so
    # the honest way to widen it in a test is the setting the lane actually reads.
    monkeypatch.setenv("TGSELL_VERIFY_CONCURRENCY", "4")

    with session_scope() as session:
        for index in range(4):
            worker.enqueue(session, "verify_account", {"n": index})

    stop = asyncio.Event()
    task = asyncio.create_task(worker.loop(stop))
    # Generous: the assertion below is about overlap, not about finishing by a deadline.
    await asyncio.sleep(sleep_for * 6)
    stop.set()
    await asyncio.wait_for(task, timeout=10)

    assert len(spans) == 4, "every task ran"
    # Two of them were in flight at once. Serially this is impossible however slow the machine:
    # each span would begin only after the previous had ended.
    overlaps = sum(
        1
        for i, (start_i, end_i) in enumerate(spans)
        for j, (start_j, end_j) in enumerate(spans)
        if i < j and start_j < end_i and start_i < end_j
    )
    assert overlaps > 0, f"no two tasks overlapped — still serial: {spans}"


@pytest.mark.asyncio
async def test_a_serial_kind_is_never_batched(data_dir: Path, monkeypatch) -> None:
    """A kind outside `PARALLEL_KINDS` claimed first runs on its own, which is exactly the
    behaviour the loop had before any of this."""
    from app.server.infra.db import session_scope

    live = 0
    peak = 0

    # `backup` rather than `sell_run`: runs share a worker now (one per connected account), and
    # this test needs a kind that genuinely still runs alone. `backup` touches the whole data
    # directory, so it always will.
    def _serial(_payload: dict) -> dict:
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        time.sleep(0.05)
        live -= 1
        return {}

    register(monkeypatch, "backup", _serial)

    with session_scope() as session:
        for index in range(3):
            worker.enqueue(session, "backup", {"n": index})

    stop = asyncio.Event()
    task = asyncio.create_task(worker.loop(stop))
    await asyncio.sleep(0.45)
    stop.set()
    await asyncio.wait_for(task, timeout=5)

    assert peak == 1, f"{peak} backups shared a worker; that must never happen"


@pytest.mark.asyncio
async def test_a_price_pass_runs_beside_a_run_instead_of_after_it(
    data_dir: Path, monkeypatch
) -> None:
    """This test used to assert the opposite, and the reversal is the point of **D74**.

    §187 made a serial kind wait for a parallel one, because a one-minute price pass was
    opening the operator's own ``.session`` file while a live run held it — two Telethon
    clients on one SQLite session. The fix worked. It was also the wrong place: it bought
    safety for *one* pair of kinds with a rule that stopped **every** unrelated workflow
    running beside every other, and that rule is what made "import numbers while a run sells"
    impossible.

    The guarantee has moved onto the resource, where the file's own docstring always said it
    belonged: opening a connected account takes a process-wide lock
    (``test_one_account_is_opened_once_at_a_time``). With that in place the scheduler is free
    to do the thing the operator asked for — a price pass and a selling run are two different
    lanes, and two different lanes run at the same time.
    """
    from app.server.infra.db import session_scope

    # A list, not a dict keyed by kind: the scheduler enqueues its own `sync_price_channels`
    # at startup, so the second one to run would quietly overwrite the span this test cares
    # about and the assertion would be about the wrong pair of numbers.
    spans: list[tuple[str, float, float]] = []

    def _timed(kind: str):
        def handler(_payload: dict) -> dict:
            began = time.perf_counter()
            time.sleep(0.25)
            spans.append((kind, began, time.perf_counter()))
            return {}

        return handler

    register(monkeypatch, "sell_run", _timed("sell_run"))
    register(monkeypatch, "sync_price_channels", _timed("sync_price_channels"))

    with session_scope() as session:
        worker.enqueue(session, "sell_run", {"buyer": "x"})
        worker.enqueue(session, "sync_price_channels", {})

    stop = asyncio.Event()
    task = asyncio.create_task(worker.loop(stop))
    await asyncio.sleep(1.5)
    stop.set()
    await asyncio.wait_for(task, timeout=10)

    run = next((s for s in spans if s[0] == "sell_run"), None)
    sync = next((s for s in spans if s[0] == "sync_price_channels"), None)
    assert run is not None and sync is not None, f"both must run: {spans}"
    assert sync[1] < run[2] and run[1] < sync[2], (
        f"the price pass still waited for the run to end: {spans}"
    )


def test_account_exclusivity_sees_every_live_lease(data_dir: Path) -> None:
    """A leased task past the twentieth candidate — or outside the kinds being claimed — was
    invisible to the guard, and its account could be handed out again."""
    from datetime import timedelta

    from app.server.domain.states import TaskState
    from app.server.infra.db import session_scope, utcnow

    with session_scope() as session:
        held = worker.enqueue(session, "read_login_code", {"phone": "1"}, account_id=7)
        held.state = TaskState.LEASED
        held.lease_owner = "somebody-else"
        held.lease_until = utcnow() + timedelta(minutes=5)
        # Enough other work that the held task is not among the first twenty candidates.
        for index in range(25):
            worker.enqueue(session, "verify_account", {"n": index}, account_id=100 + index)
        worker.enqueue(session, "verify_account", {"phone": "1"}, account_id=7)

    with session_scope() as session:
        claimed = worker.claim_one(session, "tester", kinds=frozenset({"verify_account"}))
        assert claimed is not None and claimed.account_id != 7
        for _ in range(30):
            nxt = worker.claim_one(session, "tester", kinds=frozenset({"verify_account"}))
            if nxt is None:
                break
            assert nxt.account_id != 7, "the held account was handed out a second time"


# ============================================================ which provider an exit is on


def test_the_provider_is_named_rather_than_left_to_the_eye() -> None:
    """There is no `provider` column — it is inferred from the hostname, and every one of the
    70 pool rows on this machine is kookeey. Naming the inference in one function is what makes
    a second provider a change here rather than a hunt through `is_kookeey` call sites."""
    from app.server.services import proxies as proxy_service

    assert proxy_service.provider_of("gate.kookeey.info") == "kookeey"
    assert proxy_service.provider_of("proxy.someone-else.net") == proxy_service.OTHER_PROVIDER
    assert proxy_service.provider_of(None) == proxy_service.NO_PROVIDER
    assert proxy_service.provider_of("") == proxy_service.NO_PROVIDER


def test_an_exit_on_another_provider_is_reported_not_refused(
    data_dir: Path, tmp_path: Path
) -> None:
    """It imports and dials like any other — what it cannot do is be rescued by *Fresh exit*,
    because that path composes kookeey's own password grammar. Worth seeing before the import,
    not discovering afterwards."""
    from app.server.services.importing import preview
    from tests.conftest import make_session_file, make_sidecar

    source = tmp_path / "delivery"
    make_session_file(source / f"{GOOD}.session")
    make_sidecar(
        source / f"{GOOD}.json",
        GOOD,
        proxy=[2, "proxy.some-other-provider.net", 8080, True, "user", "pass"],
    )

    report = preview(source, check_proxies=False)

    assert report.found == 1
    assert report.new == 1, "another provider is not a reason to refuse the account"
