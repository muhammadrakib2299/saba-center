"""The importer: duplicates, orphans, auto-resolution, secrets, provenance.

These are the P0 acceptance behaviours from docs/WORKFLOWS.md §3, exercised on synthetic
pairs built with the real sidecar and session shapes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import ImportPathError
from app.server.domain.states import Availability, CountrySource, Liveness, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, Proxy, QuarantineItem
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.services.importing import Importer, validate_source
from tests.conftest import make_pair, make_session_file, make_sidecar

PHONE_A = "2385912118"  # +238 Cape Verde
PHONE_B = "34643850914"  # +34 Spain
PHONE_C = "963992400915"  # +963 Syria


def test_imports_a_clean_pair(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)

    report = Importer().run(source)

    assert (report.found, report.imported, report.quarantined) == (1, 1, 0)
    assert report.reconciles
    assert report.by_country == {"cv": 1}

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        # B3: nothing arrives sellable.
        assert account.availability is Availability.UNVERIFIED
        assert account.liveness is Liveness.UNKNOWN
        # B4: country from the number, sidecar kept only as provenance.
        assert account.country_iso == "cv"
        assert account.country_source is CountrySource.E164
        assert account.dial_code == "+238"


def test_source_tree_is_never_modified(data_dir: Path, tmp_path: Path) -> None:
    """B20: the importer copies. A wrong migration must always be re-runnable."""
    source = tmp_path / "delivery"
    session_file, sidecar_file = make_pair(source, PHONE_A)
    before = {p: p.read_bytes() for p in (session_file, sidecar_file)}

    Importer().run(source)

    assert {p: p.read_bytes() for p in (session_file, sidecar_file)} == before
    assert sorted(p.name for p in source.iterdir()) == [f"{PHONE_A}.json", f"{PHONE_A}.session"]


def test_duplicates_are_skipped_not_errors(data_dir: Path, tmp_path: Path) -> None:
    """B1: re-running an import over the same folder is the intended way to work."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)

    first = Importer().run(source)
    second = Importer().run(source)

    assert (first.imported, first.duplicates_skipped) == (1, 0)
    assert (second.imported, second.duplicates_skipped, second.quarantined) == (0, 1, 0)
    assert second.reconciles

    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == PHONE_A)) is not None
        assert len(session.scalars(select(Account)).all()) == 1


def test_duplicate_check_happens_before_any_copy(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    vault = Vault()
    stored_before = vault.session_path(PHONE_A).read_bytes()

    # A different file for the same phone must not overwrite what is already held.
    second = tmp_path / "delivery2"
    make_session_file(second / f"{PHONE_A}.session", dc_id=2)
    make_sidecar(second / f"{PHONE_A}.json", PHONE_A)
    Importer().run(second)

    assert vault.session_path(PHONE_A).read_bytes() == stored_before


def test_orphans_are_quarantined_and_visible(data_dir: Path, tmp_path: Path) -> None:
    """F1/F2: the predecessor's orphans were invisible by design."""
    source = tmp_path / "delivery"
    make_session_file(source / f"{PHONE_A}.session")  # session, no sidecar
    make_sidecar(source / f"{PHONE_B}.json", PHONE_B)  # sidecar, no session

    report = Importer().run(source)

    assert (report.found, report.imported, report.quarantined) == (2, 0, 2)
    with session_scope() as session:
        rows = session.scalars(select(QuarantineItem)).all()
        assert {r.reason for r in rows} == {
            QuarantineReason.ORPHAN_SESSION,
            QuarantineReason.ORPHAN_SIDECAR,
        }
        assert all(r.resolved_at is None for r in rows)
        # Nothing was deleted: the artefact is on disk where the operator can see it.
        assert all(Path(r.stored_path).is_file() for r in rows)


def test_an_orphan_resolves_when_its_other_half_arrives(data_dir: Path, tmp_path: Path) -> None:
    """B2: quarantine is a waiting room, not a bin."""
    first = tmp_path / "first"
    make_session_file(first / f"{PHONE_C}.session")
    report_one = Importer().run(first)
    assert (report_one.quarantined, report_one.imported) == (1, 0)

    second = tmp_path / "second"
    make_sidecar(second / f"{PHONE_C}.json", PHONE_C)
    report_two = Importer().run(second)

    assert report_two.imported == 1
    assert report_two.orphans_resolved == 1
    assert report_two.quarantined == 0

    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == PHONE_C)) is not None
        item = session.scalar(select(QuarantineItem).where(QuarantineItem.phone == PHONE_C))
        assert item is not None and item.resolved_at is not None


def test_a_broken_sidecar_quarantines_the_whole_pair(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_session_file(source / f"{PHONE_A}.session")
    (source / f"{PHONE_A}.json").write_text("{ not json", encoding="utf-8")

    report = Importer().run(source)

    assert (report.imported, report.quarantined) == (0, 1)
    with session_scope() as session:
        reasons = {r.reason for r in session.scalars(select(QuarantineItem)).all()}
        assert reasons == {QuarantineReason.BAD_SIDECAR}
        assert session.scalar(select(Account)) is None


def test_a_broken_session_quarantines_the_whole_pair(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    (source).mkdir(parents=True, exist_ok=True)
    (source / f"{PHONE_A}.session").write_bytes(b"not a database")
    make_sidecar(source / f"{PHONE_A}.json", PHONE_A)

    report = Importer().run(source)

    assert (report.imported, report.quarantined) == (0, 1)
    with session_scope() as session:
        assert session.scalar(select(Account)) is None


def test_counts_always_reconcile(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "mixed"
    make_pair(source, PHONE_A)
    make_session_file(source / f"{PHONE_B}.session")
    make_sidecar(source / f"{PHONE_C}.json", PHONE_C)

    report = Importer().run(source)

    assert report.found == report.imported + report.duplicates_skipped + report.quarantined
    assert report.reconciles


def test_secrets_are_encrypted_at_rest(data_dir: Path, tmp_path: Path) -> None:
    """I7: the api_hash, the 2FA password and the proxy password never sit in plaintext."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A, twoFA="cloud-password-secret", api_hash="b" * 32)

    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        assert account.twofa_present is True
        assert account.api_hash_enc is not None
        assert b"b" * 32 not in account.api_hash_enc
        assert b"cloud-password-secret" not in (account.twofa_password_enc or b"")

        # …and they still decrypt to the right values.
        assert (
            secret_box.decrypt(
                account.api_hash_enc, table="accounts", column="api_hash", row=PHONE_A
            )
            == b"b" * 32
        )

        proxy = session.scalar(select(Proxy))
        assert proxy is not None and proxy.password_enc is not None
        assert b"proxy-password-secret" not in proxy.password_enc


def test_the_canonical_credential_is_written_and_encrypted(data_dir: Path, tmp_path: Path) -> None:
    """D2: the credential is stored in a library-neutral form, so Telethon is replaceable."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    blob = Vault().credential_path(PHONE_A).read_bytes()
    assert blob and b"dc_id" not in blob  # encrypted, not JSON on disk

    payload = json.loads(
        secret_box.decrypt(blob, table="vault", column="credential", row=PHONE_A).decode()
    )
    assert payload["dc_id"] == 4
    assert len(payload["auth_key_hex"]) == 512


def test_proxies_are_deduplicated(data_dir: Path, tmp_path: Path) -> None:
    """R5: one provider for the whole stock is a concentration risk worth seeing."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)
    make_pair(source, PHONE_C)

    Importer().run(source)

    with session_scope() as session:
        assert len(session.scalars(select(Proxy)).all()) == 1
        assert len(session.scalars(select(Account)).all()) == 3


def test_every_artefact_appears_in_the_report(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "mixed"
    make_pair(source, PHONE_A)
    make_session_file(source / f"{PHONE_B}.session")

    report = Importer().run(source)

    with session_scope() as session:
        items = session.scalars(
            select(ImportItem).where(ImportItem.import_id == report.import_id)
        ).all()
        assert len(items) == 2
        assert {i.outcome.value for i in items} == {"imported", "quarantined"}


def test_legacy_markers_are_quarantined_not_interpreted(data_dir: Path, tmp_path: Path) -> None:
    """State encoded in a file extension does not survive the migration."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    (source / f"{PHONE_A}.dead_session").write_text("x", encoding="utf-8")

    Importer().run(source)

    with session_scope() as session:
        rows = session.scalars(
            select(QuarantineItem).where(QuarantineItem.reason == QuarantineReason.LEGACY_MARKER)
        ).all()
        assert len(rows) == 1


class TestValidateSource:
    def test_rejects_a_missing_folder(self, data_dir: Path, tmp_path: Path) -> None:
        with pytest.raises(ImportPathError):
            validate_source(str(tmp_path / "nope"))

    def test_rejects_a_file(self, data_dir: Path, tmp_path: Path) -> None:
        target = tmp_path / "a.txt"
        target.write_text("x", encoding="utf-8")
        with pytest.raises(ImportPathError):
            validate_source(str(target))

    def test_refuses_to_import_the_vault_into_itself(self, data_dir: Path) -> None:
        from app.server.config import get_settings

        with pytest.raises(ImportPathError):
            validate_source(str(get_settings().accounts_dir))

    def test_rejects_an_empty_path(self, data_dir: Path) -> None:
        with pytest.raises(ImportPathError):
            validate_source("   ")
