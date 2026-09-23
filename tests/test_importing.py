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


def test_reimporting_a_soft_deleted_number_is_a_clean_duplicate_not_a_crash(
    data_dir: Path, tmp_path: Path
) -> None:
    """A deleted account still owns the UNIQUE phone and its vault directory.

    Before the fix the duplicate check filtered ``deleted_at IS NULL``, so a soft-deleted
    row fell through to ``store_pair`` (overwriting its vault dir) and then to an INSERT that
    trips the unique constraint — whose cleanup deletes the dir it just overwrote. Delete is
    not yet exposed in the product, so this guards a latent data-loss path rather than a
    reachable one; the assertion is that re-import is reported, never a raw IntegrityError.
    """
    from datetime import UTC, datetime

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        vault_dir = Path(account.vault_path)
        account.deleted_at = datetime.now(UTC)
    assert vault_dir.is_dir(), "the deleted account still has its vault directory"

    report = Importer().run(source)

    assert (report.imported, report.duplicates_skipped, report.quarantined) == (0, 1, 0)
    assert report.reconciles
    assert "deleted" in (report.items[0].detail or "")
    # The soft-deleted account's vault directory was neither overwritten nor removed.
    assert vault_dir.is_dir(), "the deleted account's vault files survived the re-import"
    with session_scope() as session:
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
    """F1/F2: the predecessor's orphans were invisible by design.

    **The two halves stopped being symmetrical on 2026-09-10 (§209).** A sidecar with no
    session is still an orphan — there is no account in a JSON file, and nothing can make one.
    A *session* with no sidecar is an account: the auth key is right there, and the only thing
    missing is the api credentials, which the delivery's own sidecars supply. So this delivery
    now imports one and shelves the other, and what this test is *about* — that neither one
    silently disappears — holds for both.
    """
    source = tmp_path / "delivery"
    make_session_file(source / f"{PHONE_A}.session")  # session, no sidecar → rebuilt
    make_sidecar(source / f"{PHONE_B}.json", PHONE_B)  # sidecar, no session → still an orphan

    report = Importer().run(source)

    assert (report.found, report.imported, report.quarantined) == (2, 1, 1)
    with session_scope() as session:
        rows = session.scalars(select(QuarantineItem)).all()
        assert {r.reason for r in rows} == {QuarantineReason.ORPHAN_SIDECAR}
        assert all(r.resolved_at is None for r in rows)
        # Nothing was deleted: the artefact is on disk where the operator can see it.
        assert all(Path(r.stored_path).is_file() for r in rows)
        # And the half that *is* an account is on the books, saying where its sidecar came from.
        rebuilt = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert rebuilt is not None
        assert "Sidecar rebuilt" in (rebuilt.notes or "")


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
    """Nothing in the folder is left out of the report, whatever became of it.

    The quarantined half is a lone **sidecar** since §209: a lone session is rebuilt and
    imported now, so using one here would have tested a mix that no longer exists.
    """
    source = tmp_path / "mixed"
    make_pair(source, PHONE_A)
    make_sidecar(source / f"{PHONE_B}.json", PHONE_B)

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


# ---------------------------------------------------------------- admission checks
#
# Two questions the preview could not answer before: is the sidecar complete enough to
# build a Telegram client from, and does its SOCKS5 exit still take our credentials?
# Both are settled without copying a byte and without dialling Telegram.


def test_a_sidecar_without_api_credentials_is_incomplete_not_new(
    data_dir: Path, tmp_path: Path
) -> None:
    """`build_credential` refuses an account with no api_id/api_hash, so such a pair could
    never be dialled. It used to preview as "new — ready to import"."""
    from app.server.services.importing import preview

    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B, api_id=None, app_id=None, api_hash=None, app_hash=None)

    report = preview(source, check_proxies=False)

    by_stem = {item.stem: item for item in report.items}
    assert by_stem[PHONE_A].status == "new"
    assert by_stem[PHONE_B].status == "incomplete"
    assert set(by_stem[PHONE_B].missing_required) == {"api_id", "api_hash"}
    assert "api_id" in by_stem[PHONE_B].detail
    assert report.incomplete == 1
    assert report.new == 1


def test_an_undialable_pair_is_quarantined_rather_than_imported(
    data_dir: Path, tmp_path: Path
) -> None:
    """It is a broken pair, not inventory. Quarantine keeps it, and keeps it resolvable."""
    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B, api_id=None, app_id=None, api_hash=None, app_hash=None)

    report = Importer().run(source)

    assert report.imported == 1
    assert report.quarantined == 1
    assert report.reconciles
    with session_scope() as session:
        phones = [a.phone for a in session.scalars(select(Account))]
        assert phones == [PHONE_A], "the undialable pair must not reach inventory"
        held = session.scalars(select(QuarantineItem).where(QuarantineItem.phone == PHONE_B)).all()
        assert held, "both halves are held"
        assert all(q.reason is QuarantineReason.BAD_SIDECAR for q in held)


def test_a_missing_proxy_is_reported_but_never_blocks(data_dir: Path, tmp_path: Path) -> None:
    """No proxy means dialling over the operator's own IP (R5) — worth seeing, not fatal."""
    from app.server.services.importing import preview

    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE_A, proxy=None)

    report = preview(source)
    item = report.items[0]

    assert item.status == "new", "still importable"
    assert item.proxy_code == "no_proxy"
    assert "proxy" in item.missing_recommended
    assert report.proxy_failing == 1


def test_a_failing_exit_is_reported_against_every_pair_that_uses_it(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One probe per distinct exit, and its verdict lands on all of that exit's pairs.

    Every sidecar in this stock names the same provider, so 500 pairs must be one probe.
    """
    from app.server.services import proxies as proxy_service
    from app.server.services.importing import preview

    probed: list[tuple] = []

    def fake_probe(proxy, *, timeout_s=0):
        probed.append(proxy.identity)
        return proxy_service.ProxyProbe(False, "auth_failed", "the exit rejected the credentials")

    monkeypatch.setattr(proxy_service, "probe", fake_probe)

    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)

    report = preview(source)

    assert len(probed) == 1, f"one exit, one probe — got {probed}"
    assert report.proxy_failing == 2, "both pairs carry the verdict"
    for item in report.items:
        assert item.proxy_code == "auth_failed"
        assert item.proxy_label and ":" in item.proxy_label
    assert any("rejected the credentials" in w for w in report.warnings)


def test_the_preview_never_shows_a_proxy_credential(data_dir: Path, tmp_path: Path) -> None:
    """I7: host and port are shown, the credentials never are."""
    from app.server.services.importing import preview

    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE_A)

    rendered = repr(preview(source, check_proxies=False).items)
    assert "secret" not in rendered.lower()
    with session_scope() as _:
        pass
    raw = json.loads((source / f"{PHONE_A}.json").read_text(encoding="utf-8"))
    username, password = raw["proxy"][4], raw["proxy"][5]
    assert password not in rendered
    assert username not in rendered


def test_a_rename_that_windows_briefly_refuses_is_retried(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows `os.replace` raises WinError 32 if anything holds the target open — an
    antivirus scanner, the indexer, a handle the OS has not finished releasing. The rename
    is still atomic; it just occasionally has to be asked twice."""
    from app.server.infra import vault as vault_module

    calls = {"n": 0}
    real = vault_module.os.replace

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(32, "The process cannot access the file")
        return real(src, dst)

    monkeypatch.setattr(vault_module.os, "replace", flaky_replace)
    monkeypatch.setattr(vault_module, "REPLACE_BACKOFF_S", 0)

    target = tmp_path / "out" / "thing.bin"
    vault_module.atomic_write_bytes(target, b"payload")

    assert calls["n"] == 2, "it should have been retried exactly once"
    assert target.read_bytes() == b"payload"


def test_a_rename_that_keeps_failing_still_raises(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A genuine lock must not be swallowed — retrying forever would hide a real fault."""
    from app.server.infra import vault as vault_module

    def always_locked(src, dst):
        raise PermissionError(32, "The process cannot access the file")

    monkeypatch.setattr(vault_module.os, "replace", always_locked)
    monkeypatch.setattr(vault_module, "REPLACE_BACKOFF_S", 0)

    with pytest.raises(PermissionError):
        vault_module.atomic_write_bytes(tmp_path / "out" / "thing.bin", b"payload")


def test_a_dead_account_is_reimported_not_skipped(data_dir: Path, tmp_path: Path) -> None:
    """A number filed dead is the registrator's to re-make, and the import takes it again.

    The operator's workflow: a number arrives, verification files it dead (it stays in the
    Dead tab), and the registrator later hands over a fresh session for the same phone.
    Re-importing that pair must go through the ordinary workflow — copy, verify, exit
    check, conversation scan — instead of answering *already held*.
    """
    from app.server.domain.states import AccountDisposition

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.DEAD
        account.liveness = Liveness.DEAD
        account.verify_result = "dead"

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PHONE_A}.session", dc_id=4)
    make_sidecar(fresh / f"{PHONE_A}.json", PHONE_A)
    report = Importer().run(fresh)

    assert (report.imported, report.duplicates_skipped, report.quarantined) == (1, 0, 0)
    assert "re-imported" in (report.items[0].detail or "")
    assert report.reconciles

    with session_scope() as session:
        rows = session.scalars(select(Account)).all()
        assert len(rows) == 1, "re-import refreshes the row, never creates a second"
        account = rows[0]
        # The fresh pair overwrote the dead one, and the row is back to *unverified*.
        assert account.availability is Availability.UNVERIFIED
        assert account.liveness is Liveness.UNKNOWN
        assert account.disposition is None
        assert account.verify_result is None
        assert account.last_verified_at is None
        assert account.import_id == report.import_id
        assert (account.notes or "").startswith("Re-imported on")
        assert Path(account.vault_path).is_dir()
        # The vault holds the *new* session, not the dead one.
        assert (
            Vault().session_path(PHONE_A).read_bytes()
            == (fresh / f"{PHONE_A}.session").read_bytes()
        )


def test_preview_says_reimport_for_a_dead_account(data_dir: Path, tmp_path: Path) -> None:
    """The pre-scan says what will happen before the import, in the operator's words."""
    from app.server.domain.states import AccountDisposition
    from app.server.services.importing import preview

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.DEAD

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PHONE_A}.session", dc_id=4)
    make_sidecar(fresh / f"{PHONE_A}.json", PHONE_A)
    report = preview(fresh, check_proxies=False)

    assert report.items[0].status == "reimport"
    assert report.new == 1
    assert report.duplicates == 0
    assert "previous session is dead" in report.items[0].detail


def test_a_frozen_account_is_not_reimported(data_dir: Path, tmp_path: Path) -> None:
    """Only Telegram's own session verdicts (dead, banned) are the importer's to reverse.

    A *frozen* account is a buyer's refusal (**D62**); a fresh session file does not change
    that, so re-importing it stays a duplicate.
    """
    from app.server.domain.states import AccountDisposition

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.FROZEN

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PHONE_A}.session", dc_id=4)
    make_sidecar(fresh / f"{PHONE_A}.json", PHONE_A)
    report = Importer().run(fresh)

    assert (report.imported, report.duplicates_skipped) == (0, 1)
    assert "already in inventory" in (report.items[0].detail or "")


def test_a_failed_reimport_leaves_the_accounts_vault_pair_alone(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-import that breaks halfway must not delete the row's whole vault directory.

    `store_pair` has already copied the fresh pair over the dead one when the rest of the
    step runs. On a *new* import the rollback is right: the directory was created moments
    ago and nothing else owns it. On a **re-import** the directory belongs to a row that
    survives the rollback — the transaction puts it back to dead — so removing it destroys
    a held account's session, sidecar and credential, and the row then points at nothing.
    """
    from app.server.domain.states import AccountDisposition
    from app.server.services import importing as importing_service

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.DEAD
        account.liveness = Liveness.DEAD

    # The step breaks after the pair is in the vault, the way a locked vault or a bad
    # flush would break it.
    def _explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the vault went away mid-copy")

    monkeypatch.setattr(Importer, "_update_account", _explode)

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PHONE_A}.session", dc_id=4)
    make_sidecar(fresh / f"{PHONE_A}.json", PHONE_A)
    report = Importer().run(fresh)

    assert report.failed == 1, "the item is reported, not swallowed"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None, "the row survives the rollback"
        assert account.availability is Availability.QUARANTINED
    vault = Vault()
    assert vault.account_dir(PHONE_A).is_dir(), "the account's vault directory survives"
    assert vault.session_path(PHONE_A).is_file(), "and so does its session"
    assert vault.sidecar_path(PHONE_A).is_file(), "and its sidecar"
    assert vault.credential_path(PHONE_A).is_file(), "and its credential"
    assert importing_service is not None


def test_a_reimport_records_the_verdict_it_reversed(data_dir: Path, tmp_path: Path) -> None:
    """The audit line says *which* session verdict the importer undid, not a blank.

    `_reimportable` admits exactly two dispositions, so "which one was it" is the only
    fact the line carries that is not already on the row — and the row no longer has it,
    because the re-import cleared it.
    """
    from app.server.domain.states import AccountDisposition
    from app.server.infra.models import AuditEvent

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account is not None
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.BANNED
        account.liveness = Liveness.DEAD

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PHONE_A}.session", dc_id=4)
    make_sidecar(fresh / f"{PHONE_A}.json", PHONE_A)
    Importer().run(fresh)

    with session_scope() as session:
        row = session.scalar(select(AuditEvent).where(AuditEvent.action == "account.reimported"))
        assert row is not None
        assert (row.after or {}).get("from_disposition") == "banned"
        assert (row.after or {}).get("from_availability") == "quarantined"
