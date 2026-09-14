"""One document that says how this installation is (§228).

`/health`, `/jobs`, `/lanes`, `/accounts/stats` and `/runs` each answer a slice. A caller that
wants to know *how is this doing* has to make five calls and join five shapes — a nuisance for a
person, and a real obstacle for a program, whose first act every time would be that same join.

This is the join, done once, server-side. It is also the first thing the assessment named as
blocking agents (gap **A2**): an agent needs machine-readable system state, not a screen.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.services import inventory
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "34643850914"


def _world(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    source = tmp_path / "src"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)


def _state(client: TestClient) -> dict:
    response = client.get("/api/v1/state")
    assert response.status_code == 200, response.text
    return response.json()


def test_it_answers_in_one_call(client: TestClient, data_dir: Path, tmp_path: Path) -> None:
    _world(client, tmp_path)

    state = _state(client)

    assert set(state) == {
        "version",
        "posture",
        "stock",
        "ledger",
        "work",
        "consistency",
        "durability",
    }
    assert state["stock"]["total"] == 1


def test_posture_says_what_the_app_will_do_before_any_count_is_read(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    """A number is meaningless without it: `sellable: 40` means nothing if the vault is locked
    or the worker is stopped."""
    _world(client, tmp_path)

    posture = _state(client)["posture"]

    assert posture["vault_unlocked"] is True
    assert set(posture["automation"]) == {
        "clear_cloud_passwords",
        "sign_out_others_before_handover",
        "sign_out_others_during_runs",
        "offer_shared_accounts",
    }
    assert posture["automation"]["sign_out_others_during_runs"] is False, "§227's default"


def test_it_reports_where_the_installation_is_wrong_about_itself(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    """The most useful section for anything deciding what to do next."""
    _world(client, tmp_path)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        account.liveness = Liveness.ALIVE
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.DEAD,
        )

    findings = _state(client)["consistency"]

    keys = {f["key"] for f in findings}
    assert "fate_contradicts_liveness" in keys
    assert all("fix" in f for f in findings), "every finding names what settles it"


def test_reading_the_state_changes_nothing(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    """It reuses `consistency.check`, which reads — not the nightly `sweep`, which may queue a
    verification. A snapshot that acts is not a snapshot."""
    from sqlalchemy import select

    from app.server.infra.models import Task

    _world(client, tmp_path)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        account.liveness = Liveness.ALIVE
        inventory.set_availability(
            session, account, Availability.QUARANTINED, disposition=AccountDisposition.DEAD
        )

    _state(client)
    _state(client)

    with session_scope() as session:
        assert session.scalars(select(Task)).all() == []


def test_it_needs_a_caller_we_know(client: TestClient, data_dir: Path) -> None:
    assert client.get("/api/v1/state").status_code == 401


def test_the_ledger_is_in_cents_like_everything_else(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    _world(client, tmp_path)

    ledger = _state(client)["ledger"]

    assert ledger["sales"] == 0 and ledger["cents"] == 0
    assert set(ledger) >= {"sales", "cents", "verified", "refused", "pending", "open_offers"}
