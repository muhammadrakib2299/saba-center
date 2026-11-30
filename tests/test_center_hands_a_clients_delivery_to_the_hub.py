"""H-28, D234: center hands a client's delivery to the hub (the owner, 25 Nov 2026).

He asked that a client who sends account files to center.sabamobela.com/upload has them "upload
in database", and that an admin can pull them. So a delivery sent with a key that staff tied to
a client no longer waits on center for somebody to accept it into center's own stock: center
seals it and hands it to the hub, where every client's files are kept, assigned and leased from.

Nothing here stands in for either side. The sender is a partner on the internet, at center's
real routes, with a real key. Center's own hand-off runs. The hub is its real staff process on
PostgreSQL, as its own role, reached through the one transport center uses for it. And the
hub's real worker opens what center sealed -- which is the proof that center seals as a
client's program does.

Held:

- **the whole way**: sent to center, handed over, opened, kept as that client's accounts, and
  center's manifest says how they came out -- with nothing of the files left on center **once
  the hub's worker has stored them**, and not a moment before;
- **what the hub's worker refuses is kept on center**, and so is a part it gave up on, which a
  person sends again;
- **a delivery that cannot be read is parked and says why**, and stands in nobody's way;
- **it is not imported here too**: no *Accept*, no automatic import;
- **cut short, it is the same batch**: the answer to the commit lost, the next pass finds the
  batch it made and sends nothing twice;
- **out of reach, it waits and goes on**: longer each time, files untouched;
- **refused by the hub, it is parked** with the hub's sentence, and a person sends it again;
- **an archive, and a delivery in several parts**, go the same way;
- **a delivery with no key's client** waits on center as it always did.
"""

from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub import make_keys, worker
from app.hub.config import HubSettings
from app.hub.db import HubDatabase, as_staff, as_tenant
from app.hub.intake import IntakeStore
from app.hub.main import create_staff_app
from app.server.config import get_settings
from app.server.domain.errors import ValidationError
from app.server.infra import hub_staff
from app.server.infra.db import session_scope
from app.server.services import api_keys, delivery_sweep, hub_handoff, incoming_deliveries
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.the_site import LOCAL, REMOTE

pytestmark = needs_database

API = "/api/v1/imports/uploads"
#: What a Telethon session is to the hub's checks: an SQLite file.
SESSION = b"SQLite format 3\x00" + b"\x01" * 48


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return dict(line.split("=", 1) for line in make_keys.made(set()))


class Hub:
    """The hub beside center: its staff process, its worker, and the line between the two --
    which a test may cut, or cut just after the hub has acted."""

    def __init__(self, staff: TestClient, database: HubDatabase, settings: HubSettings) -> None:
        self.staff, self.database, self.settings = staff, database, settings
        self.reachable = True
        #: Paths whose answer is lost on the way back, once each: the hub did it, center
        #: never heard.
        self.lose_answer_to: list[str] = []
        self.calls: list[tuple[str, str]] = []

    def transport(self) -> httpx.MockTransport:
        def forward(request: httpx.Request) -> httpx.Response:
            if not self.reachable:
                raise httpx.ConnectError("the hub is out of reach", request=request)
            path = request.url.raw_path.decode()
            self.calls.append((request.method, path))
            carried = {
                name: request.headers[name]
                for name in ("authorization", "content-type", "content-range")
                if name in request.headers
            }
            answer = self.staff.request(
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
        """One pass of the hub's worker over the next batch that waits."""
        claimed = worker.claim(self.database)
        assert claimed is not None, "no batch is waiting for the worker"
        batch, tenant = claimed
        return worker.process(
            self.database,
            batch,
            tenant,
            IntakeStore(self.settings.intake_dir),
            worker.FileStore(self.settings.files_dir),
            worker.WorkerKeys.from_settings(self.settings),
        )

    def batches(self) -> list[Any]:
        with self.database.session() as db:
            as_staff(db)
            return list(
                db.execute(
                    text(
                        "select cast(batch_id as text) as batch_id, cast(tenant_id as text) as "
                        "tenant, source, sender, state, file_count from intake_batches "
                        "order by created_at, batch_id"
                    )
                ).all()
            )

    def accounts_of(self, tenant: str) -> int:
        with self.database.session() as db:
            as_tenant(db, tenant)
            return int(db.execute(text("select count(*) from accounts")).scalar_one())


@pytest.fixture
def hub(site, engine: Engine, keys: dict[str, str], tmp_path, monkeypatch) -> Iterator[Hub]:
    """Center, connected to a hub of its own: the keys made as a deploy makes them."""
    dashboard = Ed25519PrivateKey.generate()
    private = base64.b64encode(
        dashboard.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    ).decode("ascii")
    public = base64.b64encode(
        dashboard.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    ).decode("ascii")
    monkeypatch.setenv("TGSELL_HUB_STAFF_URL", "http://hub-staff:8771")
    monkeypatch.setenv("TGSELL_HUB_DASHBOARD_KEY", private)
    get_settings.cache_clear()
    settings = HubSettings(
        dashboard_public_key=public,
        intake_dir=tmp_path / "hub-intake",
        files_dir=tmp_path / "hub-files",
        intake_public_key=keys["HUB_INTAKE_PUBLIC_KEY"],
        intake_private_key=keys["HUB_INTAKE_PRIVATE_KEY"],
        master_key=keys["HUB_MASTER_KEY"],
        blind_key=keys["HUB_BLIND_KEY"],
    )
    database = HubDatabase(as_the_hubs_role())
    try:
        with TestClient(create_staff_app(settings, database=database)) as staff:
            made = Hub(staff, database, settings)
            hub_staff.use_transport_for_tests(made.transport())
            yield made
    finally:
        hub_staff.use_transport_for_tests(None)
        database.dispose()
        get_settings.cache_clear()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in ("alerts", "accounts", "intake_files", "intake_batches", "tenants"):
                connection.execute(text(f"delete from {table}"))
            connection.execute(text("delete from proof_ids"))


def a_client() -> str:
    """A client the hub knows, made known as tying a key to one does."""
    tenant = str(uuid.uuid4())
    hub_staff.change("PUT", f"tenants/{tenant}", person="user:1", may=("hub.manage",))
    return tenant


def a_key(client: str | None) -> str:
    with session_scope() as session:
        return api_keys.mint(
            session, name="uploader", scopes=["imports.run"], client=client, client_label="Asha"
        ).token


def _as(token: str, where: dict[str, str] = REMOTE) -> dict[str, str]:
    return {**where, "x-api-key": token}


def pair(phone: str, folder: str = "BD") -> list[tuple[str, bytes]]:
    return [
        (f"{folder}/{phone}.session", SESSION),
        (f"{folder}/{phone}.json", json.dumps({"phone": phone}).encode()),
    ]


def numbers(count: int, start: int = 0) -> list[str]:
    return [f"88017{n:08d}" for n in range(start, start + count)]


def deliver(site, token: str, files: list[tuple[str, bytes]], *, note: str = "Batch 12") -> str:
    """A partner sends a folder of account files to center, and finishes: the delivery's id."""
    opened = site.post(API, json={"kind": "files", "note": note}, headers=_as(token))
    assert opened.status_code == 201, opened.text
    upload = opened.json()["upload_id"]
    sent = site.post(
        f"{API}/{upload}/files",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
        headers=_as(token),
    )
    assert sent.status_code == 200, sent.text
    finished = site.post(f"{API}/{upload}/finish", headers=_as(token))
    assert finished.status_code == 202, finished.text
    return str(finished.json()["delivery_id"])


def manifest_of(delivery_id: str) -> dict[str, Any]:
    return incoming_deliveries.get_incoming_delivery(delivery_id)


def left_on_center(delivery_id: str) -> list[str]:
    folder = incoming_deliveries.get_incoming_dir() / delivery_id
    return sorted(path.name for path in folder.iterdir())


# ------------------------------------------------------------------ the whole way


def test_a_clients_delivery_goes_to_the_hub_and_becomes_their_accounts(site, hub: Hub) -> None:
    tenant = a_client()
    token = a_key(tenant)
    phones = numbers(3)
    files = [part for phone in phones for part in pair(phone)]
    # A sidecar with no session is no account: the importer never paired one either.
    files.append(("BD/8801799999999.json", b'{"phone": "8801799999999"}'))

    delivery = deliver(site, token, files)

    staged = manifest_of(delivery)
    assert (staged["status"], staged["hub"]["state"], staged["hub"]["tenant"]) == (
        "pending",
        "waiting",
        tenant,
    )
    assert hub.batches() == [], "nothing reaches the hub by being received"

    assert hub_handoff.sweep()["sent"] == [delivery]

    sent = manifest_of(delivery)
    assert (sent["status"], sent["hub"]["state"]) == ("pending", "sent")
    (batch,) = hub.batches()
    prefix = token.split("_")[1]
    assert (batch.tenant, batch.source, batch.sender) == (tenant, "center", f"key:{prefix}")
    assert (batch.state, batch.file_count) == ("received", 3)
    # The hub has them sealed and has opened none: center's copy is still the only one that
    # could be sent again, and it stays -- and is not dismissed from under the hub.
    assert left_on_center(delivery) == ["files", "manifest.json"]
    early = site.delete(f"/api/v1/imports/incoming/{delivery}", headers=_as(token, LOCAL))
    assert early.status_code == 409 and "on its way to the hub" in early.json()["detail"]

    assert hub.work() == {"accepted": 3, "duplicate": 0, "rejected": 0, "quarantined": 0}
    assert hub.accounts_of(tenant) == 3
    assert hub.accounts_of(str(uuid.uuid4())) == 0

    assert hub_handoff.sweep()["asked"] == [delivery]
    finished = manifest_of(delivery)
    done = finished["hub"]
    assert (done["state"], done["accounts"]["accepted"]) == ("done", 3)
    # Stored by the hub's worker, every one: now center keeps the manifest and nothing else.
    assert (finished["status"], left_on_center(delivery)) == ("sent_to_hub", ["manifest.json"])
    assert hub_handoff.sweep() == {"sent": [], "waiting": [], "parked": [], "asked": []}


def test_a_clients_delivery_is_not_imported_on_center_as_well(site, hub: Hub) -> None:
    """One store: what goes to the hub is not also taken into center's own stock, by the
    button or by the automatic import."""
    token = a_key(a_client())
    delivery = deliver(site, token, pair("8801700000001"))

    accept = site.post(f"/api/v1/imports/incoming/{delivery}/accept", headers=_as(token, LOCAL))
    with pytest.raises(ValidationError, match="sent to the hub"):
        incoming_deliveries.extract_and_accept_delivery(delivery)

    assert accept.status_code == 422, accept.text
    assert delivery_sweep.eligible(manifest_of(delivery)) is False
    assert manifest_of(delivery)["status"] == "pending"


def test_a_delivery_with_no_client_waits_on_center_as_it_did(site, hub: Hub, monkeypatch) -> None:
    """A copy with no hub keeps what arrives, and so does a delivery nobody tied to a client:
    this is the path a signed-in person's own upload still takes."""
    monkeypatch.setattr(hub_staff, "connected", lambda: False)
    delivery = deliver(site, a_key(None), pair("8801700000002"))
    monkeypatch.undo()

    assert "hub" not in manifest_of(delivery)
    assert hub_handoff.sweep()["sent"] == []
    assert hub.batches() == []
    assert delivery_sweep.eligible(manifest_of(delivery)) is True


# ------------------------------------------------------------------ cut short, out of reach


def test_a_hand_off_cut_after_the_commit_is_the_same_batch(site, hub: Hub) -> None:
    """The hub committed and center never heard. The next pass finds the batch it made, by the
    id it wrote down before sending, and nothing is at the hub twice."""
    tenant = a_client()
    delivery = deliver(site, a_key(tenant), [p for n in numbers(2) for p in pair(n)])
    hub.lose_answer_to.append("/commit")

    first = hub_handoff.sweep()

    assert first["waiting"] == [delivery]
    kept = manifest_of(delivery)
    assert (kept["status"], kept["hub"]["attempts"], kept["hub"]["batches"]) == ("pending", 1, [])
    assert "files" in left_on_center(delivery), (
        "nothing is removed until the hub is known to have it"
    )
    (batch,) = hub.batches()
    assert batch.state == "received"

    hub_handoff.send_again(delivery)  # as the wait running out does
    sent_before = len([call for call in hub.calls if call[0] == "PUT"])
    assert hub_handoff.sweep()["sent"] == [delivery]

    assert [row.batch_id for row in hub.batches()] == [batch.batch_id]
    assert len([call for call in hub.calls if call[0] == "PUT"]) == sent_before, (
        "no file sent twice"
    )
    assert manifest_of(delivery)["hub"]["batches"][0]["batch_id"] == batch.batch_id
    assert "hub" not in left_on_center(delivery), "the sealed copies go once the hub has them"


def test_a_hub_out_of_reach_is_waited_for(site, hub: Hub) -> None:
    tenant = a_client()
    delivery = deliver(site, a_key(tenant), pair("8801700000003"))
    hub.reachable = False

    assert hub_handoff.sweep()["waiting"] == [delivery]
    once = manifest_of(delivery)["hub"]
    # Not due yet: a second pass at once does not try, and does not count another failure.
    assert hub_handoff.sweep() == {"sent": [], "waiting": [], "parked": [], "asked": []}

    assert (once["state"], once["attempts"]) == ("waiting", 1)
    assert once["next_try_at"] and "did not answer" in once["error"]
    assert manifest_of(delivery)["hub"]["attempts"] == 1
    assert "files" in left_on_center(delivery)

    hub.reachable = True
    hub_handoff.send_again(delivery)
    assert hub_handoff.sweep()["sent"] == [delivery]
    assert hub.work()["accepted"] == 1


def test_what_the_hub_refuses_is_parked_for_a_person(site, hub: Hub, engine: Engine) -> None:
    tenant = a_client()
    token = a_key(tenant)
    delivery = deliver(site, token, pair("8801700000004"))
    with engine.begin() as connection:
        connection.execute(
            text("update tenants set status = 'suspended' where tenant_id = :t"), {"t": tenant}
        )

    assert hub_handoff.sweep()["parked"] == [delivery]

    parked = manifest_of(delivery)["hub"]
    assert (parked["state"], parked["error"]) == ("parked", "This client is suspended at the hub.")
    assert hub_handoff.sweep()["sent"] == [], "a parked delivery is not tried until a person says"
    with engine.begin() as connection:
        connection.execute(
            text("update tenants set status = 'active' where tenant_id = :t"), {"t": tenant}
        )
    # A person, on Imports, once it is put right: the button's own route.
    again = site.post(f"/api/v1/imports/incoming/{delivery}/send-again", headers=_as(token, LOCAL))
    assert again.status_code == 200, again.text
    assert again.json() == {"id": delivery, "status": "pending", "hub_state": "waiting"}
    assert hub_handoff.sweep()["sent"] == [delivery]


# ------------------------------------------------------------------ other shapes


def test_an_archive_goes_the_same_way(site, hub: Hub) -> None:
    tenant = a_client()
    token = a_key(tenant)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for phone in numbers(4, start=100):
            for name, data in pair(phone, folder="partner"):
                zf.writestr(name, data)
    data = archive.getvalue()
    opened = site.post(API, json={"kind": "zip", "filename": "batch-7.zip"}, headers=_as(token))
    upload = opened.json()["upload_id"]
    assert (
        site.put(f"{API}/{upload}/zip?offset=0", content=data, headers=_as(token)).status_code
        == 200
    )
    delivery = site.post(f"{API}/{upload}/finish", headers=_as(token)).json()["delivery_id"]

    assert hub_handoff.sweep()["sent"] == [delivery]

    assert "batch-7.zip" in left_on_center(delivery)
    assert hub.work()["accepted"] == 4
    assert hub.accounts_of(tenant) == 4
    hub_handoff.sweep()
    assert left_on_center(delivery) == ["manifest.json"]


def test_a_large_delivery_is_several_batches(site, hub: Hub, monkeypatch) -> None:
    monkeypatch.setattr(hub_handoff, "PART_ACCOUNTS", 2)
    tenant = a_client()
    delivery = deliver(site, a_key(tenant), [p for n in numbers(5, start=200) for p in pair(n)])

    assert hub_handoff.sweep()["sent"] == [delivery]

    assert [row.file_count for row in hub.batches()] == [2, 2, 1]
    assert [entry["part"] for entry in manifest_of(delivery)["hub"]["batches"]] == [0, 1, 2]
    for _ in range(3):
        hub.work()
    assert hub.accounts_of(tenant) == 5
    hub_handoff.sweep()
    assert manifest_of(delivery)["hub"]["accounts"]["accepted"] == 5


def test_a_delivery_with_no_session_in_it_is_parked_and_says_why(site, hub: Hub) -> None:
    token = a_key(a_client())
    delivery = deliver(site, token, [("BD/8801700000009.json", b'{"phone": "8801700000009"}')])

    assert hub_handoff.sweep()["parked"] == [delivery]

    assert "no .session file" in manifest_of(delivery)["hub"]["error"]
    assert hub.batches() == []


# ------------------------------------------------------------------ what the hub did not keep


def test_what_the_hubs_worker_refuses_is_kept_on_center(site, hub: Hub) -> None:
    """The hub's worker throws away a file it refuses. Center's copy is then the only one, so
    the delivery's files stay, the card says how many were refused, and a person dismisses it."""
    token = a_key(a_client())
    files = [
        *pair("8801700000021"),
        ("BD/8801700000022.session", b"this is not a Telethon session"),
        ("BD/8801700000022.json", b'{"phone": "8801700000022"}'),
    ]
    delivery = deliver(site, token, files)
    hub_handoff.sweep()

    assert hub.work() == {"accepted": 1, "duplicate": 0, "rejected": 1, "quarantined": 0}
    hub_handoff.sweep()

    kept = manifest_of(delivery)
    assert (kept["status"], kept["hub"]["state"], kept["hub"]["kept"]) == ("pending", "done", 1)
    assert "files" in left_on_center(delivery)
    assert hub_handoff.sweep() == {"sent": [], "waiting": [], "parked": [], "asked": []}
    # Looked at, it is dismissed like any delivery.
    gone = site.delete(f"/api/v1/imports/incoming/{delivery}", headers=_as(token, LOCAL))
    assert gone.status_code == 200, gone.text


def test_a_number_the_hub_already_holds_keeps_the_files_on_center(site, hub: Hub) -> None:
    """The hub keeps the account it has for a number -- gone, done or a dead session as it may
    be -- and throws the fresh files away: center's copy is the only one, so it stays until a
    person has looked (the audit of 2026-11-30, H-INTAKE-1)."""
    token = a_key(a_client())
    first = deliver(site, token, pair("8801700000031"), note="First")
    hub_handoff.sweep()
    hub.work()
    hub_handoff.sweep()
    assert "files" not in left_on_center(first)

    again = deliver(site, token, pair("8801700000031"), note="Again")
    hub_handoff.sweep()
    assert hub.work() == {"accepted": 0, "duplicate": 1, "rejected": 0, "quarantined": 0}
    hub_handoff.sweep()

    kept = manifest_of(again)
    assert (kept["status"], kept["hub"]["state"], kept["hub"]["kept"]) == ("pending", "done", 1)
    assert "files" in left_on_center(again)


def test_a_part_the_hubs_worker_gave_up_on_is_sent_again(site, hub: Hub, engine: Engine) -> None:
    """A full disk at the hub, a statement that failed: the worker marks the batch failed and
    never takes it again. That is not *done*. The files are still on center, the delivery is
    parked with the hub's sentence, and sent again it goes as a new batch."""
    tenant = a_client()
    delivery = deliver(site, a_key(tenant), pair("8801700000023") + pair("8801700000024"))
    hub_handoff.sweep()
    with engine.begin() as connection:
        connection.execute(
            text(
                "update intake_batches set state = 'failed', finished_at = now(), "
                "error = 'The hub could not finish this batch (OSError).'"
            )
        )

    assert hub_handoff.sweep()["asked"] == [delivery]

    parked = manifest_of(delivery)
    assert (parked["status"], parked["hub"]["state"]) == ("pending", "parked")
    assert parked["hub"]["error"] == (
        "The hub could not finish this batch (OSError). The files are still on center: "
        "send it again."
    )
    assert "files" in left_on_center(delivery)

    hub_handoff.send_again(delivery)
    assert hub_handoff.sweep()["sent"] == [delivery]

    assert sorted(row.state for row in hub.batches()) == ["failed", "received"]
    assert hub.work()["accepted"] == 2
    hub_handoff.sweep()
    assert manifest_of(delivery)["hub"]["state"] == "done"
    assert left_on_center(delivery) == ["manifest.json"]
    assert hub.accounts_of(tenant) == 2


def test_what_a_part_sent_again_had_already_given_the_hub_is_not_kept_as_already_there(
    site, hub: Hub, engine: Engine
) -> None:
    """The worker kept the accounts, then failed the batch: sent again, they come back as
    *already there*. They are this delivery's own -- no reason to keep its files (the review
    of H-INTAKE-1)."""
    tenant = a_client()
    delivery = deliver(site, a_key(tenant), pair("8801700000041") + pair("8801700000042"))
    hub_handoff.sweep()
    assert hub.work()["accepted"] == 2
    with engine.begin() as connection:
        connection.execute(
            text(
                "update intake_batches set state = 'failed', finished_at = now(), "
                "error = 'The hub could not finish this batch (OSError).'"
            )
        )
    assert hub_handoff.sweep()["asked"] == [delivery]
    assert manifest_of(delivery)["hub"]["state"] == "parked"

    hub_handoff.send_again(delivery)
    hub_handoff.sweep()
    assert hub.work()["duplicate"] == 2
    hub_handoff.sweep()

    finished = manifest_of(delivery)
    assert finished["hub"]["state"] == "done"
    assert "kept" not in finished["hub"]
    assert left_on_center(delivery) == ["manifest.json"]


def test_a_delivery_that_cannot_be_read_is_parked_and_stands_in_nobodys_way(
    site, hub: Hub, monkeypatch
) -> None:
    """An archive with a password is taken in -- only its list of names is read then -- and
    cannot be opened when it is sealed. It is parked with what is wrong, and the delivery that
    came after it goes to the hub all the same."""
    first = deliver(site, a_key(a_client()), pair("8801700000025"))
    second = deliver(site, a_key(a_client()), pair("8801700000026"))
    real = hub_handoff._hand_over

    def with_a_password(delivery_id: str) -> None:
        if delivery_id == first:
            raise RuntimeError("File 'a.session' is encrypted, password required for extraction")
        real(delivery_id)

    monkeypatch.setattr(hub_handoff, "_hand_over", with_a_password)

    said = hub_handoff.sweep()

    assert (said["parked"], said["sent"]) == ([first], [second])
    assert "protected by a password, or damaged" in manifest_of(first)["hub"]["error"]
    assert manifest_of(second)["hub"]["state"] == "sent"


def test_a_session_named_with_spaces_and_dashes_is_named_as_the_hub_reads_one() -> None:
    """Center's importer takes `+90 537 619 54 45.session`. The hub's worker takes a name that
    is the number's digits. The name is put right when it is sealed; one that is no number is
    left for the hub to refuse -- and what the hub refuses is kept."""
    name = hub_handoff._as_the_hub_names_it
    assert name("+90 537 619 54 45") == "905376195445"
    assert name("90-537-6195445") == "905376195445"
    assert name("905376195445") == "905376195445"
    assert name("account_0") == "account_0"
    assert name("acc1") == "acc1"
    assert name("12345") == "12345", "too short to be a number: left as it is"


def test_a_part_found_already_finished_is_still_asked_how_it_came_out(site, hub: Hub) -> None:
    """The commit's answer is lost; the hub's worker finishes the batch meanwhile, and throws
    away the file it refused. Sent again, the part is found *done*. That word alone says
    nothing of what was refused: the counts are asked for, and the files are kept."""
    token = a_key(a_client())
    files = [
        *pair("8801700000031"),
        ("BD/8801700000032.session", b"this is not a Telethon session"),
        ("BD/8801700000032.json", b'{"phone": "8801700000032"}'),
    ]
    delivery = deliver(site, token, files)
    hub.lose_answer_to.append("/commit")
    assert hub_handoff.sweep()["waiting"] == [delivery]
    assert hub.work() == {"accepted": 1, "duplicate": 0, "rejected": 1, "quarantined": 0}

    hub_handoff.send_again(delivery)
    assert hub_handoff.sweep()["sent"] == [delivery]
    assert hub_handoff.sweep()["asked"] == [delivery]

    kept = manifest_of(delivery)
    assert (kept["hub"]["state"], kept["hub"]["kept"], kept["status"]) == ("done", 1, "pending")
    assert "files" in left_on_center(delivery), "what the hub refused is still here"


def test_files_left_by_a_stop_after_the_hub_stored_them_are_removed(site, hub: Hub) -> None:
    """*Sent to the hub* is written down, then the files are removed. A restart between the
    two left readable session files of accounts the hub now owns, for good: no later pass
    looked at a delivery that was done."""
    delivery = deliver(site, a_key(a_client()), pair("8801700000033"))
    hub_handoff.sweep()
    hub.work()
    hub_handoff.sweep()
    assert left_on_center(delivery) == ["manifest.json"]
    left = incoming_deliveries.get_incoming_dir() / delivery / "files" / "BD"
    left.mkdir(parents=True)
    (left / "8801700000033.session").write_bytes(SESSION)

    hub_handoff.sweep()

    assert left_on_center(delivery) == ["manifest.json"]


def test_a_delivery_whose_first_part_is_being_sent_is_not_dismissed(site, hub: Hub) -> None:
    token = a_key(a_client())
    delivery = deliver(site, token, pair("8801700000034"))
    (incoming_deliveries.get_incoming_dir() / delivery / "hub" / "0000").mkdir(parents=True)

    refused = site.delete(f"/api/v1/imports/incoming/{delivery}", headers=_as(token, LOCAL))

    assert refused.status_code == 409, refused.text
    assert "files" in left_on_center(delivery)
