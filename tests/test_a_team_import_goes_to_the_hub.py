"""H-36, D235: a team member's desktop sends what it imports to the hub (the owner, 25 Nov 2026).

He asked that when a team member imports account files with the desktop program, "the imports
record and imports account files must be upload in the database".

Nothing stands in for either side. The desktop's own code runs -- the queue after an import,
the hub turn, its real installation key making a real DPoP proof for every request. The hub is
its real program process on PostgreSQL, as its own role, reached through the one transport the
desktop uses for it; and the hub's real worker opens what the desktop sealed, which is the
proof that the desktop seals as a client's program does.

Held:

- **the whole way**: an import's new accounts are sent, opened, kept as the house's and as this
  computer's, the import's record is in the hub's log, and the desk still has its files;
- **what was sold or is gone is said**, and a quiet desk asks nobody for anything;
- **cut short, it is the same batch**; **out of reach, it waits and goes on**;
- **a sign-in that may not send yet is waited for**, never parked: the website gives the right;
- **refused by the hub, it is parked** with the hub's sentence, and a person sends it again;
- **nothing that came from the hub is sent back**, and off sends nothing;
- **this computer never fetches its own import back** when it works from the hub;
- **a session file in use is copied whole.**
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text

from app.hub import make_keys, worker
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.intake import IntakeStore
from app.hub.main import create_app
from app.server import worker as desktop_worker
from app.server.config import get_settings
from app.server.domain.states import AccountDisposition, Availability, ImportItemOutcome
from app.server.infra import delivery_key, hub_client, installation_key
from app.server.infra.db import session_scope
from app.server.infra.models import (
    Account,
    HubLease,
    HubOutboxEvent,
    HubUpload,
    HubUploadedAccount,
    ImportItem,
    ImportRun,
)
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.main import create_app as create_desktop_app
from app.server.schema import ensure_schema
from app.server.services import api_keys, app_settings, hub_mode, hub_upload
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Website

pytestmark = needs_database

MAY_SEND = "hub:events hub:assignments hub:intake hub:intake.read"
#: A desk that sends its imports and has none waiting did its turn: it says so, and is not
#: *off* -- ``{"skipped": ...}`` is a decline to the worker, a warning a minute (2026-11-29).
QUIET = {"uploads": "nothing to send"}


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return dict(line.split("=", 1) for line in make_keys.made(set()))


class Desk:
    """This desktop and the hub beside it: the line between them, which a test may cut; the
    sign-in, whose rights a test may change; and the hub's worker."""

    def __init__(self, hub: TestClient, database: HubDatabase, settings: HubSettings) -> None:
        self.hub, self.database, self.settings = hub, database, settings
        self.website = Website()
        self.did = f"DV-{uuid.uuid4().hex[:12]}"
        self.member, self.sid = str(uuid.uuid4()), str(uuid.uuid4())
        self.scope = MAY_SEND
        #: The next token handed out has already run out, as one does ten minutes on.
        self.next_token_is_spent = False
        self.reachable = True
        #: Paths whose answer is lost on the way back, once each.
        self.lose_answer_to: list[str] = []
        self.calls: list[tuple[str, str]] = []

    def token(self, _session: Any = None) -> str:
        """A bound token as the website gives this computer's signed-in member."""
        bound = SimpleNamespace(jkt=installation_key.thumbprint())
        claims: dict[str, Any] = {}
        if self.next_token_is_spent:
            self.next_token_is_spent = False
            claims = {"iat": int(time.time()) - 700, "exp": int(time.time()) - 100}
        return self.website.token(
            bound,
            did=self.did,
            sub=self.member,
            sid=self.sid,
            knd="team",
            scope=self.scope,
            **claims,
        )

    def transport(self) -> httpx.MockTransport:
        def forward(request: httpx.Request) -> httpx.Response:
            if not self.reachable:
                raise httpx.ConnectError("the hub is out of reach", request=request)
            path = request.url.raw_path.decode()
            self.calls.append((request.method, path))
            carried = {
                name: request.headers[name]
                for name in ("authorization", "dpop", "content-type", "content-range")
                if name in request.headers
            }
            answer = self.hub.request(
                request.method, path, content=request.content, headers=carried
            )
            for lost in self.lose_answer_to:
                if path.endswith(lost):
                    self.lose_answer_to.remove(lost)
                    raise httpx.ReadError("the answer was lost", request=request)
            return httpx.Response(
                answer.status_code,
                content=answer.content,
                headers={"content-type": answer.headers.get("content-type", "application/json")},
            )

        return httpx.MockTransport(forward)

    def work(self) -> dict[str, int]:
        claimed = worker.claim(self.database)
        assert claimed is not None, "no batch waits for the worker"
        batch, tenant = claimed
        return worker.process(
            self.database,
            batch,
            tenant,
            IntakeStore(self.settings.intake_dir),
            worker.FileStore(self.settings.files_dir),
            worker.WorkerKeys.from_settings(self.settings),
        )

    def rows(self, sql: str, **params: Any) -> list[Any]:
        with self.engine.connect() as connection:
            return list(connection.execute(text(sql), params).all())

    engine: Engine


@pytest.fixture
def desk(engine: Engine, keys: dict[str, str], tmp_path: Path, monkeypatch) -> Iterator[Desk]:
    ensure_schema()
    monkeypatch.setenv("TGSELL_HUB_URL", HUB)
    get_settings.cache_clear()
    app_settings.reset_cache()
    delivery_key.reset_for_tests()
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks",
        public_url=HUB,
        database_url=None,
        intake_dir=tmp_path / "hub-intake",
        files_dir=tmp_path / "hub-files",
        intake_public_key=keys["HUB_INTAKE_PUBLIC_KEY"],
        intake_private_key=keys["HUB_INTAKE_PRIVATE_KEY"],
        signing_key=keys["HUB_SIGNING_KEY"],
        master_key=keys["HUB_MASTER_KEY"],
        blind_key=keys["HUB_BLIND_KEY"],
    )
    database = HubDatabase(as_the_hubs_role())
    try:
        made = Desk.__new__(Desk)
        website_keys = Website()
        with TestClient(
            create_app(settings, keys=WebsiteKeys(website_keys.jwks), database=database)
        ) as hub:
            Desk.__init__(made, hub, database, settings)
            made.website, made.engine = website_keys, engine
            hub_client.use_transport_for_tests(made.transport())
            monkeypatch.setattr(hub_mode, "_token", made.token)
            yield made
    finally:
        hub_client.use_transport_for_tests(None)
        database.dispose()
        get_settings.cache_clear()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in (
                "alerts",
                "leases",
                "accounts",
                "intake_files",
                "intake_batches",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


# ------------------------------------------------------------------ an import, as the importer leaves it


def numbers(count: int, start: int = 0) -> list[str]:
    return [f"88018{n:08d}" for n in range(start, start + count)]


def in_the_vault(phone: str) -> None:
    """The account's files where the importer puts them: a real session database, its sidecar."""
    vault = Vault()
    vault.account_dir(phone).mkdir(parents=True, exist_ok=True)
    made = sqlite3.connect(vault.session_path(phone))
    try:
        made.execute("create table if not exists sessions (dc_id integer, auth_key blob)")
        made.execute("insert into sessions values (2, ?)", (phone.encode() * 8,))
        made.commit()
    finally:
        made.close()
    vault.sidecar_path(phone).write_text(json.dumps({"phone": phone}), encoding="utf-8")


def an_import(phones: list[str], *, source: str = "C:/work/partner", duplicates: int = 0) -> int:
    """An import that has just finished: its run, its items, its files in the vault -- and the
    queue the import task calls when it ends. The import's id."""
    for phone in phones:
        in_the_vault(phone)
    with session_scope() as session:
        run = ImportRun(
            source_path=source,
            found_pairs=len(phones) + duplicates,
            imported=len(phones),
            duplicates_skipped=duplicates,
            operator_note="Batch 12",
        )
        session.add(run)
        session.flush()
        for phone in phones:
            session.add(
                ImportItem(import_id=run.id, phone=phone, outcome=ImportItemOutcome.IMPORTED)
            )
        for n in range(duplicates):
            session.add(
                ImportItem(
                    import_id=run.id, phone=f"8801999{n:06d}", outcome=ImportItemOutcome.DUPLICATE
                )
            )
        session.flush()
        hub_upload.queue(session, run.id)
        return int(run.id)


def turn() -> dict[str, Any]:
    with session_scope() as session:
        return hub_mode.sync_once(session)


def upload(import_id: int) -> HubUpload | None:
    with session_scope() as session:
        row = session.scalar(select(HubUpload).where(HubUpload.import_id == import_id))
        if row is not None:
            session.expunge(row)
        return row


def again(import_id: int) -> None:
    with session_scope() as session:
        hub_upload.send_again(session, import_id)


def sent_accounts() -> list[tuple[str, int, str | None]]:
    with session_scope() as session:
        return [
            (row.phone, row.position, row.reported)
            for row in session.scalars(
                select(HubUploadedAccount).order_by(HubUploadedAccount.phone)
            )
        ]


# ------------------------------------------------------------------ the whole way


def test_an_import_goes_to_the_hub_as_this_computers(desk: Desk) -> None:
    phones = numbers(3)
    made = an_import(phones, duplicates=2)

    waiting = upload(made)
    assert (waiting.state, waiting.phones) == ("waiting", phones), "only what the import added"
    assert desk.calls == [], "nothing leaves the desk by being imported"

    first = turn()

    assert first["uploads"]["sent"] == [made]
    assert first["sent"] >= 1, "the import's record is in the hub's log"
    (batch,) = desk.rows(
        "select cast(batch_id as text) as id, source, installation_id, state, file_count, note "
        "from intake_batches"
    )
    assert (batch.source, batch.installation_id, batch.state, batch.file_count) == (
        "team",
        desk.did,
        "received",
        3,
    )
    assert batch.note == f"Batch 12 · desktop batch {10_000 + made}"
    assert sent_accounts() == [(phone, place, None) for place, phone in enumerate(phones)]
    assert upload(made).state == "sent"
    assert not (get_settings().data_dir / "hub-upload" / str(made)).exists()

    assert desk.work() == {"accepted": 3, "duplicate": 0, "rejected": 0, "quarantined": 0}
    kept = desk.rows("select state, assigned_installation, assigned_by from accounts")
    assert {(a.state, a.assigned_installation, a.assigned_by) for a in kept} == {
        ("available", desk.did, "import")
    }

    assert turn()["uploads"]["asked"] == [made]
    done = upload(made)
    assert (done.state, done.accounts["accepted"]) == ("done", 3)
    # The desk works them: its files are where they were.
    assert all(Vault().exists(phone) for phone in phones)
    # And with nothing left to send or say, it asks nobody for anything.
    asked = len(desk.calls)
    assert turn() == QUIET
    assert len(desk.calls) == asked


def test_what_was_sold_or_is_gone_is_said_to_the_hub(desk: Desk) -> None:
    sold, banned, kept = numbers(3, start=10)
    made = an_import([sold, banned, kept])
    turn()
    desk.work()
    turn()
    with session_scope() as session:
        session.add(
            Account(
                phone=sold, country_iso="BD", vault_path="unused", availability=Availability.SOLD
            )
        )
        session.add(
            Account(
                phone=banned,
                country_iso="BD",
                vault_path="unused",
                availability=Availability.QUARANTINED,
                disposition=AccountDisposition.BANNED,
            )
        )
        session.add(Account(phone=kept, country_iso="BD", vault_path="unused"))

    said = turn()

    assert said["uploads"]["reported"] == 2
    assert sorted(row.state for row in desk.rows("select state from accounts")) == [
        "available",
        "done",
        "gone",
    ]
    assert {phone: reported for phone, _, reported in sent_accounts()} == {
        sold: "done",
        banned: "gone",
        kept: None,
    }
    assert upload(made).state == "done"
    assert turn() == QUIET, "said once"


# ------------------------------------------------------------------ cut short, out of reach


def test_an_upload_cut_after_the_commit_is_the_same_batch(desk: Desk) -> None:
    made = an_import(numbers(2, start=20))
    desk.lose_answer_to.append("/commit")

    first = turn()

    assert first["uploads"]["waiting"] == [made]
    kept = upload(made)
    assert (kept.state, kept.attempts, kept.batches) == ("waiting", 1, [])
    assert kept.next_try_at is not None and "could not be reached" in kept.error
    (batch,) = desk.rows("select cast(batch_id as text) as id, state from intake_batches")
    assert batch.state == "received"
    assert turn() == QUIET, "not due yet: it is not tried, and no failure is counted"

    again(made)
    puts = len([call for call in desk.calls if call[0] == "PUT"])
    assert turn()["uploads"]["sent"] == [made]

    assert [
        row.id for row in desk.rows("select cast(batch_id as text) as id from intake_batches")
    ] == [batch.id]
    assert len([call for call in desk.calls if call[0] == "PUT"]) == puts, "no file sent twice"
    assert upload(made).batches[0]["batch_id"] == batch.id


def test_a_hub_out_of_reach_is_waited_for(desk: Desk) -> None:
    made = an_import(numbers(1, start=30))
    desk.reachable = False

    assert turn()["uploads"]["waiting"] == [made]
    assert upload(made).attempts == 1

    desk.reachable = True
    again(made)
    assert turn()["uploads"]["sent"] == [made]
    assert desk.work()["accepted"] == 1


def test_a_sign_in_that_may_not_send_yet_is_waited_for_not_parked(desk: Desk) -> None:
    """The website gives a team token the right to send (its HB-20). A desk signed in before
    it did, or ahead of the website, waits: the next token has it."""
    made = an_import(numbers(1, start=40))
    desk.scope = "hub:events hub:assignments"

    assert turn()["uploads"]["waiting"] == [made]
    waiting = upload(made)
    assert waiting.state == "waiting"
    assert waiting.error == "This computer's sign-in does not let it send files to the hub yet."

    desk.scope = MAY_SEND
    again(made)
    assert turn()["uploads"]["sent"] == [made]


def test_what_the_hub_refuses_is_parked_for_a_person(desk: Desk, engine: Engine) -> None:
    turn_one = an_import(numbers(1, start=50))
    turn()
    made = an_import(numbers(1, start=51))
    with engine.begin() as connection:
        connection.execute(text("update tenants set status = 'suspended' where kind = 'house'"))

    assert turn()["uploads"]["parked"] == [made]

    parked = upload(made)
    assert (parked.state, parked.error) == (
        "parked",
        "The team's own store is suspended at the hub.",
    )
    assert upload(turn_one).state == "sent"
    with engine.begin() as connection:
        connection.execute(text("update tenants set status = 'active' where kind = 'house'"))
    again(made)
    assert made in turn()["uploads"]["sent"]


def test_a_file_that_cannot_be_sent_waits_and_never_stops_the_turn(desk: Desk, monkeypatch) -> None:
    """A full disk, a file that cannot be read, an answer that is not what it should be: the
    upload waits, longer each time, and the turn goes on to its end."""
    made = an_import(numbers(1, start=110))

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(hub_upload, "_send", broken)

    first = turn()

    assert first["uploads"]["waiting"] == [made]
    assert "sent" in first, "the turn went on to send its log"
    waiting = upload(made)
    assert (waiting.state, waiting.attempts) == ("waiting", 1)
    assert waiting.error == "This computer could not send it (OSError)."
    assert waiting.next_try_at is not None


def test_a_failed_upload_does_not_undo_what_the_leases_did(desk: Desk, monkeypatch) -> None:
    """The leases' work and the upload share the turn's session, and the upload rolls back
    when it fails. A lease the hub has already granted must still be written down here."""
    made = an_import(numbers(1, start=120))
    with session_scope() as session:
        app_settings.set_value(session, hub_mode.SETTING, True, actor="test")
    app_settings.reset_cache()
    lease_id = str(uuid.uuid4())

    def took_a_lease(session: Any, _token: str) -> dict[str, Any]:
        session.add(
            HubLease(lease_id=lease_id, account_id=str(uuid.uuid4()), fencing=7, state="live")
        )
        session.flush()
        return {"taken": 1}

    monkeypatch.setattr(hub_mode, "_work", took_a_lease)
    desk.reachable = False  # the upload fails, and rolls back as it puts itself off

    said = turn()

    assert said["taken"] == 1
    with session_scope() as session:
        assert session.get(HubLease, lease_id) is not None, "the granted lease was forgotten"
    assert upload(made).attempts == 1


def test_a_part_the_hubs_worker_gave_up_on_is_not_done_and_is_sent_again(
    desk: Desk, engine: Engine
) -> None:
    """The hub's worker marks a batch failed and never takes it again. That is not *at the
    hub*: the upload is parked with the hub's sentence, and sent again it is a new batch."""
    phones = numbers(2, start=130)
    made = an_import(phones)
    turn()
    with engine.begin() as connection:
        connection.execute(
            text(
                "update intake_batches set state = 'failed', finished_at = now(), "
                "error = 'The hub could not finish this batch (OSError).'"
            )
        )
    (first,) = desk.rows("select cast(batch_id as text) as id from intake_batches")

    turn()

    parked = upload(made)
    assert parked.state == "parked"
    assert parked.error == (
        "The hub could not finish this batch (OSError). The files are still on this "
        "computer: send it again."
    )

    again(made)
    assert turn()["uploads"]["sent"] == [made]

    assert desk.work()["accepted"] == 2
    turn()
    done = upload(made)
    assert (done.state, done.accounts["accepted"], done.error) == ("done", 2, None)
    with session_scope() as session:
        where = {row.batch_id for row in session.scalars(select(HubUploadedAccount))}
    assert len(where) == 1 and first.id not in where, "each account is where it was sent last"


def test_every_imports_record_reaches_the_hubs_log(desk: Desk) -> None:
    """The outbox is emptied as the hub acknowledges it, and SQLite numbers a new row one above
    the highest that is *there*: the second import's record took a number the hub already held
    and was never sent. An event's number is now one more than any this computer has used."""
    seen: list[int] = []
    for start in (140, 150, 160):
        an_import(numbers(1, start=start))
        said = turn()
        assert said["sent"] == 1, f"the record of the import at {start} did not go"
        seen.append(said["sent"])

    logged = desk.rows(
        "select sequence from events where type = 'import.sent_to_hub' "
        "and installation_id = :did order by sequence",
        did=desk.did,
    )
    assert [row.sequence for row in logged] == [1, 2, 3]
    with session_scope() as session:
        assert session.scalars(select(HubOutboxEvent)).all() == [], "nothing is left behind"


def test_a_sign_in_that_runs_out_while_sending_is_renewed_and_nothing_is_counted(
    desk: Desk,
) -> None:
    """An access token lasts ten minutes and a large import takes longer to send. The hub's
    *this token has run out* is not a failure of the upload: a newer one is asked for, and
    the same request goes again."""
    made = an_import(numbers(2, start=170))
    desk.next_token_is_spent = True

    said = turn()

    assert said["uploads"]["sent"] == [made]
    sent = upload(made)
    assert (sent.state, sent.attempts, sent.error) == ("sent", 0, None)


def test_a_pass_sends_for_so_long_and_leaves_the_rest_to_the_next_turn(
    desk: Desk, monkeypatch
) -> None:
    """The hub turn is one task: while it sends, nothing else of it runs -- the leases this
    computer holds are renewed by it, and last ten minutes. So a pass stops between two parts
    when its time is up, with nothing counted as failed, and the next turn goes on."""
    monkeypatch.setattr(hub_upload, "PART_ACCOUNTS", 2)
    monkeypatch.setattr(hub_upload, "PASS_SECONDS", 150.0)
    clock = {"now": 0.0}
    monkeypatch.setattr(hub_upload, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    real = hub_upload.hub_sending.send_part

    def a_part_takes_a_while(*args: Any, **kwargs: Any) -> Any:
        clock["now"] += 100.0
        return real(*args, **kwargs)

    monkeypatch.setattr(hub_upload.hub_sending, "send_part", a_part_takes_a_while)
    made = an_import(numbers(5, start=180))

    first = turn()

    assert (first["uploads"]["sent"], first["uploads"]["going"]) == ([], [made])
    part_way = upload(made)
    assert (part_way.state, part_way.attempts, part_way.error) == ("waiting", 0, None)
    assert [entry["part"] for entry in part_way.batches] == [0, 1]

    clock["now"] = 1000.0
    assert turn()["uploads"]["sent"] == [made]
    assert [entry["part"] for entry in upload(made).batches] == [0, 1, 2]
    assert len(desk.rows("select 1 from intake_batches")) == 3


def test_an_account_in_review_at_the_hub_is_asked_about_again_later_not_given_up(
    desk: Desk, engine: Engine
) -> None:
    """A lease taken and not completed in time leaves the account in review at the hub. The
    desk's word that it was sold is not thrown away: it is said again once staff settle it,
    and meanwhile not every minute."""
    (sold,) = numbers(1, start=190)
    an_import([sold])
    turn()
    desk.work()
    turn()
    with engine.begin() as connection:
        connection.execute(text("update accounts set state = 'review', review_reason = 'silent'"))
    with session_scope() as session:
        session.add(
            Account(
                phone=sold, country_iso="BD", vault_path="unused", availability=Availability.SOLD
            )
        )

    assert turn()["uploads"]["reported"] == 0

    assert sent_accounts() == [(sold, 0, None)], "not given up"
    assert turn() == QUIET, "and not asked again within the hour"
    with engine.begin() as connection:
        connection.execute(text("update accounts set state = 'available', review_reason = null"))
    with session_scope() as session:
        session.get(HubUploadedAccount, sold).reported_at -= hub_upload.REPORT_AGAIN
    assert turn()["uploads"]["reported"] == 1
    assert sent_accounts() == [(sold, 0, "done")]


def test_what_the_hub_kept_before_it_gave_up_is_still_found_after_it_is_sent_again(
    desk: Desk, engine: Engine
) -> None:
    """The hub's worker keeps accounts file by file. A batch it gives up on part-way has kept
    some, under that batch; sent again, those come back *already there* in the new one. The
    desk remembers the earlier batch, so one of them sold is still said to the hub."""
    first, second = numbers(2, start=200)
    made = an_import([first, second])
    turn()
    desk.work()
    with engine.begin() as connection:
        connection.execute(
            text(
                "update intake_batches set state = 'failed', "
                "error = 'The hub could not finish this batch (OSError).'"
            )
        )
    turn()
    assert upload(made).state == "parked"

    again(made)
    assert turn()["uploads"]["sent"] == [made]
    assert desk.work() == {"accepted": 0, "duplicate": 2, "rejected": 0, "quarantined": 0}
    turn()
    done = upload(made)
    assert done.state == "done" and len(done.batches) == 1 and len(done.batches[0]["earlier"]) == 1
    with session_scope() as session:
        session.add(
            Account(
                phone=first, country_iso="BD", vault_path="unused", availability=Availability.SOLD
            )
        )

    assert turn()["uploads"]["reported"] == 1
    assert sorted(row.state for row in desk.rows("select state from accounts")) == [
        "available",
        "done",
    ]


# ------------------------------------------------------------------ what is never sent


def test_what_came_from_the_hub_is_not_sent_back(desk: Desk) -> None:
    leased, own = numbers(2, start=60)
    from_the_hub = an_import([leased], source=str(hub_mode._inbox() / "a-lease"))
    assert upload(from_the_hub) is None

    with session_scope() as session:
        session.add(
            HubLease(
                lease_id=str(uuid.uuid4()),
                account_id=str(uuid.uuid4()),
                fencing=1,
                state="completed",
                phone=leased,
            )
        )
    mixed = an_import([leased, own])

    assert upload(mixed).phones == [own]


def test_off_sends_nothing(desk: Desk, monkeypatch) -> None:
    """Off is a developer's environment alone since D257: no switch a person can leave off."""
    monkeypatch.setenv("TGSELL_SEND_IMPORTS_TO_THE_HUB", "false")
    get_settings.cache_clear()

    made = an_import(numbers(2, start=70))

    assert upload(made) is None
    assert turn() == {"skipped": "off"}
    assert desk.calls == []


def test_a_server_copy_sends_nothing(desk: Desk, monkeypatch) -> None:
    assert hub_upload.enabled() is True
    monkeypatch.setattr(hub_upload, "get_settings", lambda: type("S", (), {"server_mode": True})())

    assert hub_upload.enabled() is False


def test_this_computer_never_fetches_its_own_import_back(desk: Desk) -> None:
    made = an_import(numbers(2, start=80))
    turn()
    desk.work()
    turn()
    with session_scope() as session:
        app_settings.set_value(session, hub_mode.SETTING, True, actor="test")
    app_settings.reset_cache()

    working = turn()

    assert (working["taken"], working["fetched"]) == (0, 0)
    with session_scope() as session:
        assert session.scalars(select(HubLease)).all() == []
    assert upload(made).state == "done"


# ------------------------------------------------------------------ other shapes


def test_a_large_import_is_several_batches(desk: Desk, monkeypatch) -> None:
    monkeypatch.setattr(hub_upload, "PART_ACCOUNTS", 2)
    phones = numbers(5, start=90)
    made = an_import(phones)

    assert turn()["uploads"]["sent"] == [made]

    assert sorted(row.file_count for row in desk.rows("select file_count from intake_batches")) == [
        1,
        2,
        2,
    ]
    assert [(phone, place) for phone, place, _ in sent_accounts()] == [
        (phones[0], 0),
        (phones[1], 1),
        (phones[2], 0),
        (phones[3], 1),
        (phones[4], 0),
    ]
    for _ in range(3):
        desk.work()
    turn()
    assert upload(made).accounts["accepted"] == 5


def test_an_account_whose_files_are_gone_is_left_out(desk: Desk) -> None:
    here, gone = numbers(2, start=100)
    made = an_import([here, gone])
    Vault().session_path(gone).unlink()

    assert turn()["uploads"]["sent"] == [made]

    assert [phone for phone, _, _ in sent_accounts()] == [here]
    assert desk.work()["accepted"] == 1


def test_a_session_in_use_is_copied_whole(tmp_path: Path) -> None:
    """Telethon keeps a session file open and writes to it. Read as bytes in the middle of a
    write it can be half of two states; SQLite's own backup gives one of them, whole."""
    path = tmp_path / "account.session"
    writer = sqlite3.connect(path)
    writer.execute("create table sessions (auth_key blob)")
    writer.execute("insert into sessions values (?)", (b"k" * 256,))
    writer.commit()
    writer.execute("insert into sessions values (?)", (b"not committed",))  # still open

    copied = hub_upload._session_bytes(path)
    writer.close()

    assert copied.startswith(b"SQLite format 3\x00")
    (tmp_path / "copy.session").write_bytes(copied)
    reader = sqlite3.connect(tmp_path / "copy.session")
    try:
        assert reader.execute("select auth_key from sessions").fetchall() == [(b"k" * 256,)]
    finally:
        reader.close()
    # A file that is no database is sent as it lies: the hub's worker judges it.
    plain = tmp_path / "plain.session"
    plain.write_bytes(b"SQLite format 3\x00" + b"\x01" * 48)
    assert hub_upload._session_bytes(plain) == plain.read_bytes()


# ------------------------------------------------------------------ the importer itself, and the page

LOCAL = {"host": "127.0.0.1:8765"}
SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}


def a_pair(folder: Path, phone: str) -> None:
    """A session file the importer can read, and its sidecar."""
    made = sqlite3.connect(folder / f"{phone}.session")
    made.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    made.execute("CREATE TABLE version (version INTEGER)")
    made.execute("INSERT INTO version VALUES (7)")
    made.execute(
        "INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (bytes(range(256)),)
    )
    made.commit()
    made.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR}))


def test_a_real_import_is_queued_sent_and_shown_on_imports(desk: Desk, tmp_path: Path) -> None:
    """The import task itself writes the upload down when it ends; the Imports page says where
    it is; and a person may put it back at the front."""
    folder = tmp_path / "delivery"
    folder.mkdir()
    phones = ["8801811100001", "8801811100002"]
    for phone in phones:
        a_pair(folder, phone)
    secret_box.unlock(b"12345678901234567890123456789012")
    try:
        with session_scope() as session:
            desktop_worker.enqueue(
                session,
                "import_path",
                {
                    "source_path": str(folder),
                    "note": "From Rahim",
                    "verify_after": False,
                    "check_proxies": False,
                    "scan_conversations": False,
                },
            )
            token = api_keys.mint(session, name="importer", scopes=["imports.run"]).token
        assert desktop_worker.run_once("w1") is True
        with session_scope() as session:
            made = session.scalar(select(HubUpload.import_id))
        assert upload(made).phones == phones

        page = TestClient(create_desktop_app(), base_url="http://127.0.0.1:8765")
        as_importer = {**LOCAL, "x-api-key": token}
        (row,) = page.get("/api/v1/imports", headers=as_importer).json()
        assert (row["hub"]["state"], row["hub"]["to_send"]) == ("waiting", 2)

        assert turn()["uploads"]["sent"] == [made]
        assert desk.work() == {"accepted": 2, "duplicate": 0, "rejected": 0, "quarantined": 0}
        turn()

        (row,) = page.get("/api/v1/imports", headers=as_importer).json()
        assert (row["hub"]["state"], row["hub"]["accounts"]["accepted"]) == ("done", 2)
        again_answer = page.post(f"/api/v1/imports/{made}/hub/send-again", headers=as_importer)
        assert again_answer.status_code == 200 and again_answer.json()["state"] == "done"
        missing = page.post("/api/v1/imports/999999/hub/send-again", headers=as_importer)
        assert missing.status_code == 404
    finally:
        secret_box.lock()
