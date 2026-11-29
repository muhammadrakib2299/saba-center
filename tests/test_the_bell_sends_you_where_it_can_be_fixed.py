"""A notice names the screen that can act on it. Five named a screen that could not.

Asked on 2026-11-12: *"backend workflows — is the frontend part updated? frontend and backend
fully aligned? if the frontend has any gap, update the frontend workflow."* Read from the
bell outwards, because the bell is where the server tells a person to go somewhere:

* **Background work gave up** sent the operator to `/settings`, which opens on Site
  Settings. No screen listed the tasks, and `POST /tasks/{id}/dismiss` — built for exactly
  this notice (§113) — was called from nothing. The one dead conversation scan on the
  operator's own machine was dismissed by hand, over the API.
* It also counted work that had not given up at all. Six places take a task out of the queue
  **on purpose** — *Cancel* on an import, *Stop importing*, a cancelled chat scan, a deleted
  account, a closed hand-sale, the health checks switched off — and each writes ``dead``
  with a sentence. Nothing marked them as seen, so the operator's own cancellation read
  *"1 task(s) failed past their retries"* until somebody called an API no screen calls.
* **The worker has gone quiet** opened `?tab=jobs`. The tab has been `schedule` since the
  Settings page was folded to four; an unknown tab lands on Site Settings.
* Four notices about a sale opened `/sell`. There is no such page: the web app redirects it
  to Inventory, unfiltered. The Dashboard's tile for the same two counts opens *Live runs*.
* **Files that could not become accounts** opened Imports, where the open list is fetched
  and drawn nowhere, and `POST /quarantine/resolve` — the other half of §113 — had no
  caller either. (The screen is read by `app/web`'s own tests; the route's half is here.)

What is pinned: every destination is a page the web app has, with a tab that page has and
filters that page reads; a task withdrawn on purpose is not one that gave up; and what did
give up can be listed, retried where the server will retry it, and dismissed.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server import jobs, schema, worker
from app.server.domain.states import (
    Availability,
    Liveness,
    OfferState,
    QuarantineReason,
    RunState,
    TaskState,
    Verdict,
)
from app.server.infra.db import get_engine, session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    ImportRun,
    Offer,
    QuarantineItem,
    SellRun,
    SettingRow,
    Task,
)
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import importing, notifications

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web" / "src"
LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(scopes: list[str]) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="-".join(scopes) or "reader", scopes=scopes).token
    return {**LOCAL, "x-api-key": token}


def _notice(key: str) -> dict | None:
    with session_scope() as session:
        for row in notifications.collect(session):
            if row["key"] == key:
                return row
    return None


def _dead(kind: str = "verify_account", *, error: str = "the exit refused", **payload) -> int:
    """A task the worker gave up on: its last attempt spent, and nobody has looked."""
    with session_scope() as session:
        task = Task(
            kind=kind,
            payload=payload,
            state=TaskState.DEAD,
            attempts=3,
            last_error=error,
        )
        session.add(task)
        session.flush()
        return task.id


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).order_by(Buyer.id))
    if buyer is None:
        buyer = Buyer(key="a_buyer", display_name="A Buyer", bot_handle="a_buyer_bot")
        session.add(buyer)
        session.flush()
    return buyer


def _account(session, phone: str, availability: Availability) -> Account:
    account = Account(
        phone=phone,
        vault_path=f"accounts/{phone}",
        availability=availability,
        liveness=Liveness.ALIVE,
    )
    session.add(account)
    session.flush()
    return account


def _run(session, buyer: Buyer) -> SellRun:
    run = SellRun(buyer_id=buyer.id, dry_run=False, state=RunState.COMPLETED, params={})
    session.add(run)
    session.flush()
    return run


# ----------------------------------------------------------- where a notice sends you


def _routes() -> tuple[set[str], set[str]]:
    """The paths `App.tsx` draws a page for, and the ones it only redirects."""
    source = (WEB / "App.tsx").read_text(encoding="utf-8")
    pages: set[str] = set()
    redirects: set[str] = set()
    for match in re.finditer(r'<Route\s+path="([^"]+)"\s*(?:element=\{([^\n]*))?', source):
        path, element = match.group(1), match.group(2) or ""
        if element.lstrip().startswith("<Navigate"):
            redirects.add(path)
        else:
            pages.add(path)
    assert "/inventory" in pages and "/sell" in redirects, "App.tsx is not being read"
    return pages, redirects


def _written_destinations() -> list[str]:
    """Every ``to=`` in `notifications.py` that is a plain string, constants resolved."""
    source = (ROOT / "app/server/services/notifications.py").read_text(encoding="utf-8")
    constants = dict(re.findall(r'^([A-Z_]+_SCREEN) = "([^"]+)"', source, re.M))
    found: list[str] = []
    for match in re.finditer(r'\bto=(?:f?"([^"]+)"|([A-Z][A-Z_]*)\b|([a-z_]+)\()', source):
        literal, constant, helper = match.groups()
        if literal is not None:
            found.append(literal)
        elif constant is not None:
            assert constant in constants, f"to={constant} is not a destination defined here"
            found.append(constants[constant])
        else:
            assert helper in {"_runs_screen", "_inventory_for"}, (
                f"to={helper}(…) builds a destination this test does not know how to check"
            )
    assert len(found) >= 25, "notifications.py is not being read"
    return found


def test_every_notice_opens_a_page_the_app_draws_and_none_opens_a_redirect() -> None:
    pages, redirects = _routes()
    for to in _written_destinations():
        path = urlsplit(to).path
        assert path not in redirects, f"{to} is redirected away — the operator lands elsewhere"
        assert path in pages, f"{to} is not a page of the web app"


def test_a_tab_a_notice_names_is_a_tab_that_page_has() -> None:
    settings = (WEB / "features/settings/SettingsPage.tsx").read_text(encoding="utf-8")
    tabs = set(
        re.findall(r'"(\w+)"', re.search(r"const TABS: Tab\[\] = \[([^\]]+)\]", settings).group(1))
    )
    moved = set(
        re.findall(r"(\w+):", re.search(r"const MOVED[^=]*= \{([^}]+)\}", settings).group(1))
    )
    profile = (WEB / "features/profile/ProfilePage.tsx").read_text(encoding="utf-8")
    known = {
        "/settings": tabs | moved,
        "/profile": set(re.findall(r'params\.get\("tab"\) === "(\w+)"', profile)) | {"accounts"},
    }
    assert {"site", "lanes", "schedule"} <= tabs, "SettingsPage.tsx is not being read"

    named = [
        (urlsplit(to).path, dict(parse_qsl(urlsplit(to).query))) for to in _written_destinations()
    ]
    checked = 0
    for path, query in named:
        if "tab" not in query:
            continue
        assert path in known, f"{path}?tab= is not a page this test knows the tabs of"
        assert query["tab"] in known[path], (
            f"{path}?tab={query['tab']} is not a tab of that page; it opens on the first one"
        )
        checked += 1
    assert checked >= 5


def test_a_filter_a_notice_names_is_one_the_page_reads() -> None:
    # The page, its tabs, and the module its filters are read in since they moved into the
    # column headers (`inventoryFilters.ts`, 56f83cf1): a filter a notice names is read there.
    inventory = "".join(
        (WEB / "features/inventory" / name).read_text(encoding="utf-8")
        for name in ("InventoryPage.tsx", "inventoryTabs.ts", "inventoryFilters.ts")
    )
    # The unreachable review is drawn on Inventory and reads its own parameter by name.
    review = (WEB / "features/inventory/UnreachableReview.tsx").read_text(encoding="utf-8")
    runs = (WEB / "features/inventory/RunsPage.tsx").read_text(encoding="utf-8")
    reads = {
        "/inventory": set(re.findall(r'params\.get(?:All)?\("([\w.]+)"\)', inventory))
        | set(re.findall(r'^const PARAM = "(\w+)"', review, re.M)),
        "/runs": set(re.findall(r'params\.get\("(\w+)"\)', runs)),
    }
    assert {"availability", "disposition", "q", "run", "review"} <= reads["/inventory"]
    assert "run" in reads["/runs"]

    built = ["/inventory?availability=held&q=1", "/runs?run=1"]  # what the two helpers make
    for to in _written_destinations() + built:
        path, query = urlsplit(to).path, dict(parse_qsl(urlsplit(to).query))
        for name in query:
            if name == "tab" or path not in reads:
                continue
            assert name in reads[path], f"{to}: {path} never reads ?{name}="


def test_offers_that_asked_for_a_person_open_the_run_they_were_made_in() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = _buyer(session)
        run = _run(session, buyer)
        session.add(
            Offer(
                run_id=run.id,
                buyer_id=buyer.id,
                account_phone="4915550000001",
                dry_run=False,
                state=OfferState.NEEDS_ATTENTION,
            )
        )
        run_id = run.id

    notice = _notice("offers_need_attention")
    assert notice is not None
    assert notice["to"] == f"/runs?run={run_id}", "the console of that run is where it is read"


def test_offers_from_several_runs_open_the_board_that_shows_them_all() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = _buyer(session)
        for phone in ("4915550000001", "4915550000002"):
            session.add(
                Offer(
                    run_id=_run(session, buyer).id,
                    buyer_id=buyer.id,
                    account_phone=phone,
                    dry_run=False,
                    state=OfferState.NEEDS_ATTENTION,
                )
            )

    assert _notice("offers_need_attention")["to"] == "/runs"


def test_a_reply_nobody_has_read_opens_the_run_it_came_in() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = _buyer(session)
        run = _run(session, buyer)
        session.add(
            Offer(
                run_id=run.id,
                buyer_id=buyer.id,
                account_phone="4915550000003",
                dry_run=False,
                state=OfferState.CLASSIFIED,
                verdict=Verdict.UNKNOWN,
            )
        )
        run_id = run.id

    notice = _notice("unknown_replies")
    assert notice is not None
    assert notice["to"] == f"/runs?run={run_id}"


def _owed_a_sign_out(session, phone: str, availability: Availability) -> None:
    buyer = _buyer(session)
    _account(session, phone, availability)
    session.add(
        Offer(
            run_id=_run(session, buyer).id,
            buyer_id=buyer.id,
            account_phone=phone,
            dry_run=False,
            state=OfferState.NEEDS_ATTENTION,
            sign_out_required=True,
            signed_out=False,
            handover_ack_at=utcnow(),
        )
    )


def test_a_sale_still_signed_in_opens_the_tab_its_account_is_on() -> None:
    ensure_schema()
    with session_scope() as session:
        _owed_a_sign_out(session, "4915550000004", Availability.HELD)

    notice = _notice("sold_not_signed_out")
    assert notice is not None
    path, query = urlsplit(notice["to"]).path, parse_qsl(urlsplit(notice["to"]).query)
    assert path == "/inventory"
    assert ("availability", "held") in query, "Inventory opens on Sellable unless a tab is named"
    assert ("q", "4915550000004") in query, "one account: the row itself"


def test_several_sales_still_signed_in_open_every_tab_they_are_on_and_name_no_one_row() -> None:
    ensure_schema()
    with session_scope() as session:
        _owed_a_sign_out(session, "4915550000005", Availability.HELD)
        _owed_a_sign_out(session, "4915550000006", Availability.SOLD)

    query = parse_qsl(urlsplit(_notice("sold_not_signed_out")["to"]).query)
    assert sorted(value for name, value in query if name == "availability") == ["held", "sold"]
    assert not [value for name, value in query if name == "q"]


def test_the_worker_gone_quiet_opens_scheduled_work() -> None:
    ensure_schema()
    with session_scope() as session:
        stale = (utcnow() - timedelta(hours=2)).isoformat()
        session.add(SettingRow(key=jobs.HEARTBEAT_KEY, value=stale, updated_by="system"))

    notice = _notice("worker_silent")
    assert notice is not None
    assert notice["to"] == "/settings?tab=schedule"


def test_work_that_gave_up_opens_the_list_of_it() -> None:
    ensure_schema()
    _dead(phone="4915550000007")

    notice = _notice("dead_tasks")
    assert notice is not None
    assert notice["to"] == "/settings?tab=lanes"


# -------------------------------------------------- withdrawn is not the same as gave up


def test_an_import_the_operator_cancelled_is_not_work_that_gave_up(client, tmp_path) -> None:
    with session_scope() as session:
        task_id = worker.enqueue(session, "import_path", {"source_path": str(tmp_path)}).id

    answer = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key(["imports.run"]))
    assert answer.status_code == 200, answer.text
    assert answer.json()["state"] == "dead"
    assert answer.json()["acknowledged_at"] is not None, "the person who cancelled it has seen it"

    assert _notice("dead_tasks") is None, "the bell called the operator's own Cancel a failure"


def test_stopping_an_import_withdraws_its_scan_without_ringing_the_bell() -> None:
    ensure_schema()
    with session_scope() as session:
        run = ImportRun(source_path="/somewhere/batch-12")
        session.add(run)
        session.flush()
        account = _account(session, "4915550000008", Availability.UNVERIFIED)
        account.import_id = run.id
        session.flush()
        worker.enqueue(session, "verify_account", {"phone": account.phone}, account_id=account.id)
        worker.enqueue(session, "check_proxies", {"import_id": run.id})
        import_id = run.id

    with session_scope() as session:
        stopped = importing.stop_scan(session, import_id, actor="owner")
    assert stopped["stopped"] == 1 and stopped["exit_checks"] == 1

    with session_scope() as session:
        dead = session.scalars(select(Task).where(Task.state == TaskState.DEAD)).all()
        assert len(dead) == 2
        assert all(task.acknowledged_at is not None for task in dead)
    assert _notice("dead_tasks") is None


def test_a_task_withdrawn_on_purpose_is_dead_seen_and_keeps_its_sentence() -> None:
    ensure_schema()
    with session_scope() as session:
        task = worker.enqueue(session, "verify_account", {"phone": "4915550000009"})
        task.state = TaskState.LEASED
        task.lease_owner = "w1"
        task.lease_until = utcnow() + timedelta(minutes=5)
        task.withdraw("account deleted")
        session.flush()

        assert task.state is TaskState.DEAD, "the worker never starts a dead task"
        assert task.lease_owner is None and task.lease_until is None
        assert task.last_error == "account deleted"
        assert task.acknowledged_at is not None


#: The worker's own six ways of giving up, and ``Task.withdraw``, and nothing else, may
#: write ``dead``. The fifth is startup's (review W2, 2026-11-12): a lease lost with its
#: process on the task's last attempt. It is giving up, not a withdrawal — nobody decided
#: it, so it is news and stays unacknowledged for the bell. The sixth is a day of waiting for
#: a connected account something else holds (the setup review's S6), news for the same reason.
GIVES_UP = {"app/server/worker.py": 6, "app/server/infra/models.py": 1}


def test_nothing_else_writes_dead_except_the_worker_giving_up() -> None:
    """A seventh place that takes work out of the queue must go through ``withdraw``.

    Six did it by hand and each forgot the same thing. The count is exact on purpose: a new
    assignment anywhere is a decision somebody has to make, here.
    """
    found: dict[str, int] = {}
    for path in sorted((ROOT / "app/server").rglob("*.py")):
        if "migrations" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        writes = len(re.findall(r"\bstate\s*=\s*TaskState\.DEAD\b", text))
        if writes:
            found[path.relative_to(ROOT).as_posix()] = writes
    startup = (ROOT / "app/server/main.py").read_text(encoding="utf-8")
    assert found.pop("app/server/main.py", 0) == 1, "the startup's one bulk update"
    assert "acknowledged_at=" in startup[startup.index("checks_off_now()),") :][:400], (
        "checks switched off at startup are withdrawn, and the bulk update must say so"
    )
    assert found == GIVES_UP


def test_a_retry_takes_the_acknowledgement_back(client, tmp_path) -> None:
    with session_scope() as session:
        task_id = worker.enqueue(session, "import_path", {"source_path": str(tmp_path)}).id
    headers = _key(["imports.run"])
    client.post(f"/api/v1/tasks/{task_id}/cancel", headers=headers)

    retried = client.post(f"/api/v1/tasks/{task_id}/retry", headers=headers)
    assert retried.status_code == 200, retried.text
    assert retried.json()["acknowledged_at"] is None, "queued again: if it dies now, it is news"


# --------------------------------------------------------------- the list of what gave up


def test_work_that_gave_up_is_listed_with_what_it_was_about(client) -> None:
    older = _dead("verify_account", error="the exit refused the dial", phone="4915550000010")
    newer = _dead("import_path", error="the folder went away", source_path="/deliveries/batch-12")

    answer = client.get("/api/v1/tasks:dead", headers=_key([]))
    assert answer.status_code == 200, answer.text
    rows = answer.json()
    assert [row["id"] for row in rows] == [newer, older], "newest first"

    by_id = {row["id"]: row for row in rows}
    assert by_id[older]["kind"] == "verify_account"
    assert by_id[older]["phone"] == "4915550000010"
    assert by_id[older]["last_error"] == "the exit refused the dial"
    assert by_id[older]["attempts"] == 3
    assert by_id[older]["gave_up_at"] is not None
    assert by_id[newer]["phone"] is None
    assert by_id[newer]["about"] == "batch-12", "an import is known by its folder"


def test_only_what_the_server_will_queue_again_is_offered_a_retry(client) -> None:
    from app.server.api.routes.imports import _CANCELLABLE_KINDS

    ids = {kind: _dead(kind) for kind in ("import_path", "conversation_scan", "settle_offer")}
    rows = {row["id"]: row for row in client.get("/api/v1/tasks:dead", headers=_key([])).json()}

    stock = _key(["inventory.write"])
    for kind, task_id in ids.items():
        offered = rows[task_id]["retryable"]
        assert offered is (kind in _CANCELLABLE_KINDS)
        answer = client.post(f"/api/v1/tasks/{task_id}/retry", headers=stock)
        assert (answer.status_code == 200) is offered, (
            f"{kind}: the list offered a retry the route {'takes' if answer.status_code == 200 else 'refuses'}"
        )


def test_work_that_was_withdrawn_or_dismissed_is_not_on_the_list(client, tmp_path) -> None:
    gave_up = _dead(phone="4915550000011")
    dismissed = _dead(phone="4915550000012")
    with session_scope() as session:
        withdrawn = worker.enqueue(session, "import_path", {"source_path": str(tmp_path)}).id
        pending = worker.enqueue(session, "verify_account", {"phone": "4915550000013"}).id
    stock = _key(["inventory.write"])
    assert client.post(f"/api/v1/tasks/{withdrawn}/cancel", headers=stock).status_code == 200
    assert client.post(f"/api/v1/tasks/{dismissed}/dismiss", headers=stock).status_code == 200

    listed = [row["id"] for row in client.get("/api/v1/tasks:dead", headers=_key([])).json()]
    assert listed == [gave_up]
    assert pending not in listed


def test_dismissing_the_last_one_clears_the_notice(client) -> None:
    task_id = _dead(phone="4915550000014")
    assert _notice("dead_tasks") is not None

    answer = client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=_key(["inventory.write"]))
    assert answer.status_code == 200, answer.text
    assert answer.json()["state"] == "dead", "dismissing changes nothing about the task"

    assert _notice("dead_tasks") is None
    assert client.get("/api/v1/tasks:dead", headers=_key([])).json() == []


def test_the_bell_counts_what_the_list_shows_however_many(client) -> None:
    for index in range(25):
        _dead(phone=f"49155500001{index:02d}")

    listed = client.get("/api/v1/tasks:dead", headers=_key([])).json()
    notice = _notice("dead_tasks")
    assert len(listed) == 25
    assert notice["count"] == 25, "the bell stopped counting at twenty and the list did not"
    assert "25 task(s)" in notice["detail"]


def test_the_list_needs_a_signed_in_caller(client) -> None:
    _dead()
    assert client.get("/api/v1/tasks:dead", headers=LOCAL).status_code == 401


# ------------------------------------------------- the rows that were already in the table


def test_the_migration_marks_what_was_withdrawn_before_and_nothing_that_gave_up() -> None:
    """On the operator's machine those rows are already there, ringing the bell."""
    config = schema.alembic_config()
    schema.run_upgrade(config, "e1f6a9c3b7d2")
    sentences = [
        "cancelled by operator",
        "stopped by the operator",
        "account deleted",
        "the hand-sale was closed before the code was needed",
        "Automated background health check disabled; operator handles manually from UI.",
    ]
    with get_engine().begin() as connection:
        for sentence in [*sentences, "the exit refused the dial", None]:
            connection.exec_driver_sql(
                "INSERT INTO tasks (kind, payload, state, attempts, max_attempts, next_run_at, "
                "last_error, created_at, updated_at) VALUES "
                "('verify_account', '{}', 'dead', 3, 3, '2026-11-01T00:00:00.000Z', ?, "
                "'2026-11-01T00:00:00.000Z', '2026-11-02T08:30:00.000Z')",
                (sentence,),
            )
        connection.exec_driver_sql(
            "INSERT INTO tasks (kind, payload, state, attempts, max_attempts, next_run_at, "
            "last_error, created_at, updated_at) VALUES "
            "('verify_account', '{}', 'pending', 0, 3, '2026-11-01T00:00:00.000Z', "
            "'cancelled by operator', '2026-11-01T00:00:00.000Z', '2026-11-02T08:30:00.000Z')"
        )

    schema.run_upgrade(config, "head")

    with session_scope() as session:
        rows = session.scalars(select(Task).order_by(Task.id)).all()
        seen = {
            task.last_error: task.acknowledged_at for task in rows if task.state is TaskState.DEAD
        }
        for sentence in sentences:
            assert seen[sentence] is not None, f"{sentence!r} still reads as work that gave up"
            assert seen[sentence].isoformat().startswith("2026-11-02T08:30"), (
                "seen when it was withdrawn, not when the app was updated"
            )
        assert seen["the exit refused the dial"] is None, "that one did give up"
        assert seen[None] is None
        pending = next(task for task in rows if task.state is TaskState.PENDING)
        assert pending.acknowledged_at is None, "a task still queued has nothing to acknowledge"
    assert _notice("dead_tasks")["count"] == 2


# ----------------------------------------------------- files that could not become accounts


def _held_aside(session, reason: QuarantineReason, phone: str | None, filename: str) -> int:
    item = QuarantineItem(
        reason=reason,
        phone=phone,
        filename=filename,
        stored_path=f"quarantine/{filename}",
    )
    session.add(item)
    session.flush()
    return item.id


def test_marking_the_listed_files_as_seen_clears_the_notice_and_deletes_nothing(client) -> None:
    with session_scope() as session:
        ids = [
            _held_aside(session, QuarantineReason.ORPHAN_SESSION, "4915550000020", "a.session"),
            _held_aside(session, QuarantineReason.BAD_SIDECAR, "4915550000021", "b.json"),
        ]
    assert _notice("quarantine")["count"] == 2
    listed = client.get("/api/v1/quarantine", headers=_key([])).json()
    assert sorted(row["id"] for row in listed) == ids

    answer = client.post(
        "/api/v1/quarantine/resolve", json={"ids": ids}, headers=_key(["inventory.write"])
    )
    assert answer.status_code == 200, answer.text
    assert len(answer.json()) == 2

    assert _notice("quarantine") is None
    assert client.get("/api/v1/quarantine", headers=_key([])).json() == []
    with session_scope() as session:
        assert len(session.scalars(select(QuarantineItem)).all()) == 2, "seen, not deleted"


def test_marking_as_seen_is_refused_without_saying_which(client) -> None:
    with session_scope() as session:
        _held_aside(session, QuarantineReason.ORPHAN_SESSION, "4915550000022", "c.session")

    answer = client.post("/api/v1/quarantine/resolve", json={}, headers=_key(["inventory.write"]))
    assert answer.status_code >= 400, "clearing everything is not a thing to do by accident"
    assert _notice("quarantine") is not None
