"""H-21, H-22 (D223): the worker opens what clients delivered, judges it, keeps what is an account.

A client's program seals real bundles to the hub's intake key and sends them through the door;
the worker takes the batch and every file comes out as it should -- accepted (kept encrypted,
its data key wrapped by the master key, its number sealed and indexed), a duplicate of a number
already in the hub (another client's, which nobody reads), quarantined, or rejected with the
reason. On PostgreSQL, the hub as its own role; skipped without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub import make_keys, worker
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase, as_staff, as_tenant
from app.hub.intake import IntakeStore, intake_key_message
from app.hub.main import create_app
from app.hub.sealing import (
    MasterKey,
    _b64,
    bundle,
    decrypt_file,
    seal,
    secret_key,
    x25519_private,
)
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

BATCHES = "/hub/v1/intake/batches"
SESSION = b"SQLite format 3\x00" + b"\x01" * 48


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return dict(line.split("=", 1) for line in make_keys.made(set()))


@pytest.fixture
def setup(engine: Engine, keys: dict[str, str], tmp_path: Path) -> Iterator[dict[str, Any]]:
    website = Website()
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks",
        public_url=HUB,
        database_url=None,
        intake_dir=tmp_path / "intake",
        files_dir=tmp_path / "files",
        intake_public_key=keys["HUB_INTAKE_PUBLIC_KEY"],
        intake_private_key=keys["HUB_INTAKE_PRIVATE_KEY"],
        signing_key=keys["HUB_SIGNING_KEY"],
        master_key=keys["HUB_MASTER_KEY"],
        blind_key=keys["HUB_BLIND_KEY"],
    )
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    try:
        with TestClient(app) as client:
            yield {
                "hub": client,
                "website": website,
                "database": database,
                "settings": settings,
                "intake": IntakeStore(settings.intake_dir),
                "files": worker.FileStore(settings.files_dir),
                "keys": worker.WorkerKeys.from_settings(settings),
            }
    finally:
        database.dispose()
        with engine.begin() as connection:
            for table in (
                "accounts",
                "intake_files",
                "intake_batches",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


class Client:
    def __init__(self, setup: dict[str, Any]) -> None:
        self.hub, self.website, self.installation = setup["hub"], setup["website"], Installation()
        self.tenant = str(uuid.uuid4())
        self.claims = {
            "did": f"CL-{uuid.uuid4().hex[:12]}",
            "knd": "client",
            "ten": self.tenant,
            "scope": "hub:intake hub:intake.read",
        }

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.website.token(self.installation, **self.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
            **kwargs.pop("headers", {}),
        }
        return self.hub.request(method, path, headers=headers, **kwargs)

    def intake_key(self, signing_public: str) -> tuple[str, X25519PublicKey]:
        """As the clients' app does: the key, checked against the signing key built into it."""
        answer = self.call("GET", "/hub/v1/intake/key").json()
        Ed25519PublicKey.from_public_bytes(_b64(signing_public)).verify(
            _b64(answer["signature"]), intake_key_message(answer["kid"], answer["public_key"])
        )
        return answer["kid"], X25519PublicKey.from_public_bytes(_b64(answer["public_key"]))

    def deliver(self, sealed: list[bytes]) -> uuid.UUID:
        batch = uuid.uuid4()
        manifest = [
            {
                "name": f"f{n:04d}.sealed",
                "size": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest(),
            }
            for n, blob in enumerate(sealed)
        ]
        assert (
            self.call("POST", BATCHES, json={"batch_id": str(batch), "files": manifest}).status_code
            == 201
        )
        for position, blob in enumerate(sealed):
            answer = self.call(
                "PUT",
                f"{BATCHES}/{batch}/files/{position}",
                content=blob,
                headers={"Content-Range": f"bytes 0-{len(blob) - 1}/{len(blob)}"},
            )
            assert answer.status_code == 200, answer.text
        assert self.call("POST", f"{BATCHES}/{batch}/commit").json()["state"] == "received"
        return batch


def _account(phone: str, sidecar_phone: str | None = None) -> bytes:
    files = [(f"{phone}.session", SESSION)]
    if sidecar_phone is not None:
        files.append((f"{phone}.json", json.dumps({"phone": sidecar_phone}).encode()))
    return bundle(files)


def _work(setup: dict[str, Any]) -> dict[str, int]:
    claimed = worker.claim(setup["database"])
    assert claimed is not None
    batch, tenant = claimed
    return worker.process(
        setup["database"], batch, tenant, setup["intake"], setup["files"], setup["keys"]
    )


def test_a_delivery_is_opened_judged_and_kept_encrypted(
    setup: dict[str, Any], keys: dict[str, str], engine: Engine
) -> None:
    client = Client(setup)
    kid, intake = client.intake_key(keys["HUB_SIGNING_PUBLIC_KEY"])
    other_key = X25519PrivateKey.generate().public_key()
    sealed = [
        seal(_account("8801712345678", "8801712345678"), intake, kid),  # an account
        seal(_account("8801712345679", "4479001234567"), intake, kid),  # its sidecar disagrees
        seal(bundle([("notes.session", SESSION)]), intake, kid),  # no number
        seal(_account("8801712345670"), other_key, kid),  # sealed to another key
        b"a file nobody sealed",
    ]
    batch = client.deliver(sealed)

    totals = _work(setup)

    assert totals == {"accepted": 1, "duplicate": 0, "rejected": 3, "quarantined": 1}
    status = client.call("GET", f"{BATCHES}/{batch}").json()
    assert status["state"] == "done" and status["accounts"]["accepted"] == 1
    reasons = {row["position"]: row["reason"] for row in status["problems"]}
    assert set(reasons) == {1, 2, 3, 4}
    assert "another number" in reasons[1]
    # Nothing is left waiting on the intake volume.
    assert not (setup["intake"].staging(uuid.UUID(client.tenant), batch)).exists()

    with setup["database"].session() as db:
        as_tenant(db, client.tenant)
        rows = db.execute(
            text(
                "select account_id, country, phone_tail, phone_sealed, blind_index, state, storage_key, wrapped_key from accounts order by state"
            )
        ).all()
    assert [(row.state, row.country, row.phone_tail) for row in rows] == [
        ("available", "BD", "678"),
        ("quarantined", "BD", "679"),
    ]
    kept = rows[0]
    master = MasterKey("m1", secret_key(keys["HUB_MASTER_KEY"]))
    assert master.open_number(kept.phone_sealed, account=str(kept.account_id)) == "8801712345678"
    stored = (setup["files"].root / kept.storage_key).read_bytes()
    assert b"8801712345678" not in stored
    data_key = master.unwrap(kept.wrapped_key, account=str(kept.account_id))
    assert decrypt_file(stored, data_key, account=str(kept.account_id)) == _account(
        "8801712345678", "8801712345678"
    )


def test_a_number_already_in_the_hub_is_a_duplicate_whoever_sent_it(
    setup: dict[str, Any], keys: dict[str, str]
) -> None:
    first, second = Client(setup), Client(setup)
    kid, intake = first.intake_key(keys["HUB_SIGNING_PUBLIC_KEY"])
    first.deliver([seal(_account("8801712345678"), intake, kid)])
    assert _work(setup)["accepted"] == 1

    batch = second.deliver([seal(_account("8801712345678"), intake, kid)])
    assert _work(setup) == {"accepted": 0, "duplicate": 1, "rejected": 0, "quarantined": 0}

    status = second.call("GET", f"{BATCHES}/{batch}").json()
    assert status["files"]["duplicate"] == 1
    with setup["database"].session() as db:
        as_tenant(db, second.tenant)
        assert (
            db.execute(text("select count(*) from accounts")).scalar_one() == 0
        )  # nothing of the first's
        as_staff(db)
        assert db.execute(text("select count(*) from accounts")).scalar_one() == 1
    # The duplicate's copy went with it.
    assert sum(1 for _ in setup["files"].root.rglob("*.enc")) == 1


def test_a_worker_stopped_in_the_middle_gives_its_batch_back(
    setup: dict[str, Any], keys: dict[str, str]
) -> None:
    client = Client(setup)
    kid, intake = client.intake_key(keys["HUB_SIGNING_PUBLIC_KEY"])
    client.deliver([seal(_account("8801712345678"), intake, kid)])
    assert worker.claim(setup["database"]) is not None  # taken, then the worker "stops"
    assert worker.claim(setup["database"]) is None

    assert worker.recover(setup["database"]) == 1
    assert _work(setup)["accepted"] == 1


def test_the_intake_key_is_signed_by_the_door(setup: dict[str, Any], keys: dict[str, str]) -> None:
    client = Client(setup)
    kid, intake = client.intake_key(keys["HUB_SIGNING_PUBLIC_KEY"])
    assert kid == "i1"
    expected = x25519_private(keys["HUB_INTAKE_PRIVATE_KEY"]).public_key()
    from app.hub.sealing import x25519_public_raw

    assert x25519_public_raw(intake) == x25519_public_raw(expected)
    # A signing key the app does not hold does not vouch for it.
    stranger = Ed25519PrivateKey.generate().public_key()
    answer = client.call("GET", "/hub/v1/intake/key").json()
    with pytest.raises(Exception):  # noqa: B017 -- cryptography's InvalidSignature
        stranger.verify(
            _b64(answer["signature"]), intake_key_message(answer["kid"], answer["public_key"])
        )
