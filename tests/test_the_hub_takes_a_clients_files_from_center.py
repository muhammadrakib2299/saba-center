"""H-27, D234: center hands a client's files to the hub (the owner, 25 Nov 2026).

Files a client sends to center.sabamobela.com/upload with a key used to stay on center. They
come to the hub now, through the staff process, for the one client staff tied the key to.

What is held here is the door, since it is a second way in:

- **who may use it**: center, and of center only its hand-off job (``hub.deliver``) -- a person
  signed in at center, with every other permission, is refused;
- **whose the files are**: the tenant center named and no other. A tenant the hub does not know
  is not made by sending files, a suspended one takes none, and what is written is invisible
  under another tenant -- checked as the hub's own role, where row-level security applies;
- **that it is the same batch**: sent in pieces, hashed, committed once, the same id with the
  same manifest being the same batch -- and after it, a client's own program still sends as it
  did, and is still told that only a client's program may.

Against PostgreSQL (skipped without `SABA_HUB_TEST_DATABASE_URL`), the hub connected as its own
role.
"""

from __future__ import annotations

import base64
import hashlib
import time
import uuid
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub.config import HubSettings
from app.hub.db import HubDatabase, as_staff, as_tenant
from app.hub.main import create_staff_app
from app.hub.staff import DASHBOARD_ISSUER, STAFF_AUDIENCE
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database

pytestmark = needs_database

STAFF = "/hub/v1/staff"
#: What center calls its hand-off job when it speaks for a key.
JOB = "key:tgk_a1b2c3d4"
INTAKE_PUBLIC_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii").rstrip("=")


class Center:
    """center.sabamobela.com's server as the hub sees it: a key, and assertions signed with it."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()

    def public_b64(self) -> str:
        pem = self.private.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        )
        return base64.b64encode(pem).decode("ascii")

    def headers(self, *may: str, person: str = JOB, **more: str) -> dict[str, str]:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": DASHBOARD_ISSUER,
            "aud": STAFF_AUDIENCE,
            "sub": person,
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
            "may": list(may),
        }
        token = jwt.encode(claims, self.private, algorithm="EdDSA")
        return {"Authorization": f"Bearer {token}", **more}


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def center() -> Center:
    return Center()


@pytest.fixture
def database(engine: Engine) -> Iterator[HubDatabase]:
    made = HubDatabase(as_the_hubs_role())
    try:
        yield made
    finally:
        made.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in ("alerts", "accounts", "intake_files", "intake_batches", "tenants"):
                connection.execute(text(f"delete from {table}"))
            connection.execute(text("delete from proof_ids"))


@pytest.fixture
def staff(database: HubDatabase, center: Center, tmp_path) -> Iterator[TestClient]:
    settings = HubSettings(
        dashboard_public_key=center.public_b64(),
        intake_dir=tmp_path / "intake",
        intake_public_key=INTAKE_PUBLIC_KEY,
    )
    with TestClient(create_staff_app(settings, database=database)) as client:
        yield client


def a_client(staff: TestClient, center: Center) -> str:
    """A client the hub knows, made known the way staff tie a key to one."""
    tenant = str(uuid.uuid4())
    made = staff.put(f"{STAFF}/tenants/{tenant}", headers=center.headers("hub.manage", person="p7"))
    assert made.status_code == 200, made.text
    assert made.json() == {"tenant_id": tenant, "status": "active", "created": True}
    return tenant


def manifest(*files: bytes) -> dict[str, Any]:
    return {
        "batch_id": str(uuid.uuid4()),
        "files": [
            {"name": f"{place:06d}", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
            for place, body in enumerate(files)
        ],
    }


def send(
    staff: TestClient, center: Center, tenant: str, body: dict[str, Any], *files: bytes
) -> Any:
    """Open, send every file whole, and commit: what center's hand-off does."""
    batches = f"{STAFF}/intake/{tenant}/batches"
    opened = staff.post(batches, json=body, headers=center.headers("hub.deliver"))
    assert opened.status_code in (200, 201), opened.text
    for place, content in enumerate(files):
        if not content:
            continue
        piece = staff.put(
            f"{batches}/{body['batch_id']}/files/{place}",
            content=content,
            headers=center.headers(
                "hub.deliver",
                **{"Content-Range": f"bytes 0-{len(content) - 1}/{len(content)}"},
            ),
        )
        assert piece.status_code == 200, piece.text
    return staff.post(f"{batches}/{body['batch_id']}/commit", headers=center.headers("hub.deliver"))


# ------------------------------------------------------------------ what it is for


def test_center_hands_a_clients_files_over_and_they_are_that_clients(
    staff: TestClient, center: Center, database: HubDatabase
) -> None:
    tenant = a_client(staff, center)
    first, second = b"sealed bytes of one account", b"and of another, longer than the first"
    body = manifest(first, second)

    committed = send(staff, center, tenant, body, first, second)

    assert committed.status_code == 200, committed.text
    assert committed.json()["state"] == "received"
    assert committed.json()["files"]["received"] == 2
    with database.session() as db:
        as_staff(db)
        row = db.execute(
            text(
                "select cast(tenant_id as text) as tenant, source, sender, installation_id, "
                "account_id, state from intake_batches where batch_id = :id"
            ),
            {"id": body["batch_id"]},
        ).one()
    # The client's, by center's word; from center, by the key; from no computer and nobody
    # signed in, because there was none.
    assert (row.tenant, row.source, row.sender) == (tenant, "center", JOB)
    assert (row.installation_id, row.account_id, row.state) == (None, None, "received")


def test_the_same_hand_off_sent_again_is_the_same_batch(staff: TestClient, center: Center) -> None:
    """A dropped answer: center sends the whole of it again, and nothing is there twice."""
    tenant = a_client(staff, center)
    content = b"sealed once, sent twice"
    body = manifest(content)
    batches = f"{STAFF}/intake/{tenant}/batches"

    assert send(staff, center, tenant, body, content).status_code == 200
    again = staff.post(batches, json=body, headers=center.headers("hub.deliver"))
    other = staff.post(
        batches,
        json={**manifest(b"another delivery"), "batch_id": body["batch_id"]},
        headers=center.headers("hub.deliver"),
    )

    assert (again.status_code, again.json()["state"]) == (200, "received")
    assert (other.status_code, other.json()["error"]["code"]) == (409, "CONFLICT")


def test_a_file_that_arrives_wrong_is_thrown_away_and_said_so(
    staff: TestClient, center: Center
) -> None:
    tenant = a_client(staff, center)
    body = manifest(b"what the manifest promised")
    batches = f"{STAFF}/intake/{tenant}/batches"
    assert staff.post(batches, json=body, headers=center.headers("hub.deliver")).status_code == 201
    wrong = b"what arrived instead, same len"[:26]

    refused = staff.put(
        f"{batches}/{body['batch_id']}/files/0",
        content=wrong,
        headers=center.headers("hub.deliver", **{"Content-Range": f"bytes 0-25/{len(wrong)}"}),
    )
    left = staff.get(f"{batches}/{body['batch_id']}/files/0", headers=center.headers("hub.deliver"))
    early = staff.post(
        f"{batches}/{body['batch_id']}/commit", headers=center.headers("hub.deliver")
    )

    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "CHECKSUM")
    assert (left.json()["received"], left.json()["state"]) == (0, "pending")
    assert (early.status_code, early.json()["error"]["code"]) == (409, "INCOMPLETE")


# ------------------------------------------------------------------ who may use it


def test_only_centers_hand_off_job_may_send_files(staff: TestClient, center: Center) -> None:
    """A person signed in at center may read the hub, assign and stop: none of that sends a
    file. ``hub.deliver`` is the job's, and without it every one of these routes refuses."""
    tenant = a_client(staff, center)
    body = manifest(b"x")
    batches = f"{STAFF}/intake/{tenant}/batches"
    a_person = ("hub.manage", "hub.assign", "hub.stop")

    refused = [
        staff.post(batches, json=body, headers=center.headers(*a_person)),
        staff.put(
            f"{batches}/{body['batch_id']}/files/0",
            content=b"x",
            headers=center.headers(*a_person, **{"Content-Range": "bytes 0-0/1"}),
        ),
        staff.get(f"{batches}/{body['batch_id']}/files/0", headers=center.headers(*a_person)),
        staff.post(f"{batches}/{body['batch_id']}/commit", headers=center.headers(*a_person)),
        staff.post(f"{batches}/{body['batch_id']}/abandon", headers=center.headers(*a_person)),
        staff.get(f"{batches}/{body['batch_id']}", headers=center.headers(*a_person)),
        staff.get(f"{STAFF}/intake/key", headers=center.headers(*a_person)),
    ]

    assert [answer.status_code for answer in refused] == [403] * len(refused)
    # And with no assertion at all, nobody is asked what they may do.
    assert staff.post(batches, json=body).status_code == 401
    # A permission the hub has no name for is not one: it is dropped, not honoured.
    made_up = staff.post(batches, json=body, headers=center.headers("hub.everything"))
    assert made_up.status_code == 403


def test_another_servers_assertion_sends_nothing(staff: TestClient, center: Center) -> None:
    tenant = a_client(staff, center)
    stranger = Center()

    answer = staff.post(
        f"{STAFF}/intake/{tenant}/batches",
        json=manifest(b"x"),
        headers=stranger.headers("hub.deliver"),
    )

    assert answer.status_code == 401


def test_making_a_client_known_takes_hub_manage(staff: TestClient, center: Center) -> None:
    tenant = str(uuid.uuid4())

    by_the_job = staff.put(f"{STAFF}/tenants/{tenant}", headers=center.headers("hub.deliver"))
    not_an_id = staff.put(f"{STAFF}/tenants/not-a-client", headers=center.headers("hub.manage"))
    made = staff.put(f"{STAFF}/tenants/{tenant}", headers=center.headers("hub.manage"))
    again = staff.put(f"{STAFF}/tenants/{tenant}", headers=center.headers("hub.manage"))

    assert (by_the_job.status_code, not_an_id.status_code) == (403, 404)
    assert made.json()["created"] is True
    assert again.json() == {"tenant_id": tenant, "status": "active", "created": False}


# ------------------------------------------------------------------ whose the files are


def test_files_are_not_taken_for_a_client_the_hub_does_not_know(
    staff: TestClient, center: Center, database: HubDatabase
) -> None:
    """Sending files makes no client. One is made known first, by a person who may."""
    nobody = str(uuid.uuid4())

    answer = staff.post(
        f"{STAFF}/intake/{nobody}/batches",
        json=manifest(b"x"),
        headers=center.headers("hub.deliver"),
    )

    assert answer.status_code == 404
    with database.session() as db:
        as_staff(db)
        assert db.execute(text("select count(*) from tenants")).scalar_one() == 0
        assert db.execute(text("select count(*) from intake_batches")).scalar_one() == 0


def test_a_suspended_client_takes_no_files(
    staff: TestClient, center: Center, engine: Engine
) -> None:
    tenant = a_client(staff, center)
    with engine.begin() as connection:
        connection.execute(
            text("update tenants set status = 'suspended' where tenant_id = :tenant"),
            {"tenant": tenant},
        )

    answer = staff.post(
        f"{STAFF}/intake/{tenant}/batches",
        json=manifest(b"x"),
        headers=center.headers("hub.deliver"),
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "SUSPENDED")


def test_one_clients_batch_is_not_there_for_another(
    staff: TestClient, center: Center, database: HubDatabase
) -> None:
    """The tenant in the path is the only one a request touches: another client's batch is as
    absent as one never sent, to read, to add to, to commit and to let go -- and under
    row-level security as the hub's own role, it is not in the table at all."""
    theirs, other = a_client(staff, center), a_client(staff, center)
    content = b"one client's sealed file"
    body = manifest(content)
    assert send(staff, center, theirs, body, content).status_code == 200
    across = f"{STAFF}/intake/{other}/batches/{body['batch_id']}"

    reached = [
        staff.get(across, headers=center.headers("hub.deliver")),
        staff.get(f"{across}/files/0", headers=center.headers("hub.deliver")),
        staff.put(
            f"{across}/files/0",
            content=content,
            headers=center.headers(
                "hub.deliver", **{"Content-Range": f"bytes 0-{len(content) - 1}/{len(content)}"}
            ),
        ),
        staff.post(f"{across}/commit", headers=center.headers("hub.deliver")),
        staff.post(f"{across}/abandon", headers=center.headers("hub.deliver")),
    ]

    assert [answer.status_code for answer in reached] == [404] * len(reached)
    # The same id, opened for the other client, is refused: it is taken, by a batch that
    # client cannot see.
    taken = staff.post(
        f"{STAFF}/intake/{other}/batches", json=body, headers=center.headers("hub.deliver")
    )
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "CONFLICT")
    with database.session() as db:
        as_tenant(db, other)
        assert db.execute(text("select count(*) from intake_batches")).scalar_one() == 0
        assert db.execute(text("select count(*) from intake_files")).scalar_one() == 0
        db.rollback()
        as_tenant(db, theirs)
        assert db.execute(text("select count(*) from intake_batches")).scalar_one() == 1


def test_a_clients_limits_hold_for_what_center_hands_over(
    staff: TestClient, center: Center
) -> None:
    """Staff's limits for a client (H-24) are the client's, whichever way the files come."""
    tenant = a_client(staff, center)
    limited = staff.put(
        f"{STAFF}/tenants/{tenant}/limits",
        json={"limits": {"files_per_batch": 1, "open_batches_per_computer": 1}},
        headers=center.headers("hub.manage", person="p7"),
    )
    assert limited.status_code == 200, limited.text
    batches = f"{STAFF}/intake/{tenant}/batches"

    too_many = staff.post(batches, json=manifest(b"a", b"b"), headers=center.headers("hub.deliver"))
    one_open = staff.post(batches, json=manifest(b"a"), headers=center.headers("hub.deliver"))
    a_second = staff.post(batches, json=manifest(b"b"), headers=center.headers("hub.deliver"))

    assert (too_many.status_code, too_many.json()["error"]["code"]) == (413, "TOO_MANY_FILES")
    assert one_open.status_code == 201
    assert (a_second.status_code, a_second.json()["error"]["code"]) == (429, "TOO_MANY_OPEN")


# ------------------------------------------------------------------ the rest of the door


def test_the_intake_key_is_given_to_the_job_that_seals_to_it(
    staff: TestClient, center: Center
) -> None:
    answer = staff.get(f"{STAFF}/intake/key", headers=center.headers("hub.deliver"))

    assert answer.status_code == 200
    assert answer.json() == {"kid": "i1", "public_key": INTAKE_PUBLIC_KEY}
    assert answer.headers["cache-control"] == "no-store"


def test_a_staff_process_without_the_intakes_folder_takes_no_files(
    database: HubDatabase, center: Center
) -> None:
    """As it is deployed until it is given the volume: it reads, and says it cannot take."""
    settings = HubSettings(dashboard_public_key=center.public_b64())
    with TestClient(create_staff_app(settings, database=database)) as reading_only:
        tenant = a_client(reading_only, center)
        answer = reading_only.post(
            f"{STAFF}/intake/{tenant}/batches",
            json=manifest(b"x"),
            headers=center.headers("hub.deliver"),
        )
        key = reading_only.get(f"{STAFF}/intake/key", headers=center.headers("hub.deliver"))

    assert (answer.status_code, key.status_code) == (503, 503)


def test_centers_door_puts_no_clients_files_in_the_house(
    staff: TestClient, center: Center, engine: Engine
) -> None:
    """The house is the team's own (D235). A key tied to its id by mistake hands nothing over:
    the door takes files for clients."""
    house = str(uuid.uuid4())
    with engine.begin() as connection:
        connection.execute(
            text("insert into tenants (tenant_id, kind) values (:house, 'house')"), {"house": house}
        )

    refused = staff.post(
        f"{STAFF}/intake/{house}/batches",
        json=manifest(b"sealed"),
        headers=center.headers("hub.deliver"),
    )

    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "NOT_A_CLIENT"


# ------------------------------------------------- D254: a key made for the team's own stock


def test_center_hands_the_teams_own_files_to_the_house_by_its_word(
    staff: TestClient, center: Center, database: HubDatabase
) -> None:
    """D254 (the owner, 30 Nov 2026): staff may make a key on purpose for the team's own stock.
    Center names it by the word ``house``, never an id; the hub finds or makes its house, and the
    batch is center's (the key named, no computer, nobody signed in), under the house."""
    first = b"sealed bytes of the team's own account"
    body = manifest(first)

    committed = send(staff, center, "house", body, first)

    assert committed.status_code == 200, committed.text
    with database.session() as db:
        as_staff(db)
        row = db.execute(
            text(
                "select t.kind, b.source, b.sender, b.installation_id, b.account_id "
                "from intake_batches b join tenants t on t.tenant_id = b.tenant_id "
                "where b.batch_id = :id"
            ),
            {"id": body["batch_id"]},
        ).one()
    assert (row.kind, row.source, row.sender) == ("house", "center", JOB)
    assert (row.installation_id, row.account_id) == (None, None)


def test_a_suspended_house_takes_nothing_from_center(
    staff: TestClient, center: Center, engine: Engine
) -> None:
    house = str(uuid.uuid4())
    with engine.begin() as connection:
        connection.execute(
            text(
                "insert into tenants (tenant_id, kind, status) values (:house, 'house', 'suspended')"
            ),
            {"house": house},
        )

    answer = staff.post(
        f"{STAFF}/intake/house/batches",
        json=manifest(b"x"),
        headers=center.headers("hub.deliver"),
    )

    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "SUSPENDED")
