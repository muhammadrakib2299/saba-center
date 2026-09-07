"""Dead stock, as numbers.

**D41** takes custody of every readable pair and then lets Telegram decide. A session it
refuses is not inventory: the pair goes to ``data/quarantine/`` with the verdict on it and
the account row is removed. That is right for every total the operator reads — a revoked
session is not stock — and it left a population with no screen.

The only place they appeared was the Imports page's *Dead & broken* list, and rejection files
one quarantine row per **artefact**: a ``.session`` and a ``.json`` per phone. So thirty-eight
refused numbers read as seventy-six lines, under filenames, with no country and nothing to
sort by. These tests pin the shape that replaced it.
"""

from __future__ import annotations

from app.server.domain.states import QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import ImportItem, ImportRun, QuarantineItem
from app.server.services.importing import refused_numbers
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _refusal(phone: str, reason: QuarantineReason, *, country: str | None, note: str) -> int:
    """What a rejection leaves behind: two quarantine rows, and the import's own line."""
    with session_scope() as session:
        run = ImportRun(source_path=f"D:/deliveries/{phone}", source_kind="folder")
        session.add(run)
        session.flush()
        session.add(
            ImportItem(
                import_id=run.id,
                phone=phone,
                outcome="imported",
                detail="imported",
                country_iso=country,
            )
        )
        for suffix in (".session", ".json"):
            session.add(
                QuarantineItem(
                    import_id=run.id,
                    reason=reason,
                    phone=phone,
                    filename=f"{phone}{suffix}",
                    stored_path=f"D:/quarantine/{reason.value}/{phone}{suffix}",
                    note=note,
                )
            )
        return run.id


def test_two_files_are_one_number(data_dir) -> None:
    """The count an operator reads is numbers, never artefacts."""
    _refusal(
        "447700900001", QuarantineReason.DEAD_SESSION, country="gb", note="Telegram answered dead"
    )

    with session_scope() as session:
        out = refused_numbers(session)

    assert out["total"] == 1, "one number, though two files were quarantined for it"
    (row,) = out["items"]
    assert [f["filename"] for f in row["files"]] == [
        "447700900001.json",
        "447700900001.session",
    ], "and it still names both halves, with the path to each"
    assert all(f["stored_path"] for f in row["files"])
    assert row["phone"] == "447700900001", "in full: this table lives on Inventory"


def test_the_delivery_folder_rides_along(data_dir) -> None:
    """The import id alone is a number to look up somewhere else. The folder is what an
    operator recognises, and the drawer says it without a second request."""
    import_id = _refusal(
        "447700900008", QuarantineReason.DEAD_SESSION, country="gb", note="Telegram answered dead"
    )

    with session_scope() as session:
        (row,) = refused_numbers(session)["items"]

    assert row["import_id"] == import_id
    assert row["import_path"] == "D:/deliveries/447700900008"


def test_the_country_survives_the_deleted_row(data_dir) -> None:
    """The quarantine row has never carried a country. The import's line for that number is
    the only place it survives, so it is joined back from there."""
    _refusal(
        "380671234501", QuarantineReason.DEAD_SESSION, country="ua", note="Telegram answered dead"
    )

    with session_scope() as session:
        (row,) = refused_numbers(session)["items"]

    assert row["country_iso"] == "ua"


def test_the_note_written_at_the_rejection_is_carried(data_dir) -> None:
    """``reject_account`` writes Telegram's own words at the moment it refuses. They have been
    in the database since D41 and on no screen until this."""
    _refusal(
        "989121234502",
        QuarantineReason.BANNED_ACCOUNT,
        country="ir",
        note="Telegram answered banned: account is banned",
    )

    with session_scope() as session:
        (row,) = refused_numbers(session)["items"]

    assert row["reason"] == "banned_account"
    assert row["note"] == "Telegram answered banned: account is banned"


def test_a_broken_file_is_not_a_refused_number(data_dir) -> None:
    """Only the two reasons that are about a *number*. An orphan, an unreadable sidecar or a
    collision is an artefact that never became an account — it belongs to the import that
    could not read it, not to Inventory."""
    _refusal("447700900002", QuarantineReason.DEAD_SESSION, country="gb", note="dead")
    with session_scope() as session:
        session.add(
            QuarantineItem(
                reason=QuarantineReason.ORPHAN_SESSION,
                phone="447700900003",
                filename="447700900003.session",
                stored_path="D:/quarantine/orphan_session/447700900003.session",
                note="no sidecar arrived with it",
            )
        )

    with session_scope() as session:
        out = refused_numbers(session)

    assert out["total"] == 1
    assert out["items"][0]["reason"] == "dead_session"


def test_a_resolved_refusal_leaves_the_list(data_dir) -> None:
    """Resolving is how an artefact stops being owed work. It must stop being dead stock too."""
    import_id = _refusal("447700900004", QuarantineReason.DEAD_SESSION, country="gb", note="dead")
    with session_scope() as session:
        assert refused_numbers(session)["total"] == 1
        for row in session.query(QuarantineItem).filter_by(import_id=import_id):
            row.resolved_at = row.created_at

    with session_scope() as session:
        assert refused_numbers(session)["total"] == 0


def test_the_endpoint_is_not_swallowed_by_the_phone_route(client) -> None:
    """``/accounts/refused`` is declared above ``/accounts/{phone}``. Declared after it, FastAPI
    matched the catch-all and answered *"No account with the number refused."* — a 404 that
    looks like empty data and is not."""
    _unlock(client)
    _refusal(
        "447700900005", QuarantineReason.DEAD_SESSION, country="gb", note="Telegram answered dead"
    )

    response = client.get("/api/v1/accounts/refused")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["country_iso"] == "gb"
    assert (
        body["items"][0]["phone_masked"] and "447700900005" not in body["items"][0]["phone_masked"]
    )


def test_it_narrows_to_one_import(client) -> None:
    """The report dialog asks only about the delivery it is showing."""
    _unlock(client)
    mine = _refusal("447700900006", QuarantineReason.DEAD_SESSION, country="gb", note="dead")
    _refusal("447700900007", QuarantineReason.DEAD_SESSION, country="gb", note="dead")

    body = client.get(f"/api/v1/accounts/refused?import_id={mine}").json()

    assert body["total"] == 1
    assert body["items"][0]["import_id"] == mine
