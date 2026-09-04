"""What a real delivery folder holds besides clean pairs — and what the importer does with it.

Four things found on the operator's own machine, each of which the importer either crashed on
or reported in a way nobody could act on. None is exotic: the first is the ordinary shape of a
folder from the predecessor, the next two are what a registrator writes when it emits JSON
without quoting a number, and the fourth is what any folder looks like after it has passed
through a Mac (`Batch-02-05-Sept-2026`, 2026-09-05 — 84 stubs, 456 real pairs, a 500).
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import QuarantineItem
from app.server.services.importing import Importer, preview, scan
from tests.conftest import make_pair, make_session_file

GOOD = "2385912118"  # +238 Cape Verde
OTHER = "34643850914"  # +34 Spain


# --------------------------------------------------------------- legacy markers


def test_a_lone_legacy_marker_is_evidence_not_a_failure(data_dir: Path, tmp_path: Path) -> None:
    """`<phone>.dead_session` with no pair beside it.

    The predecessor encoded state in the extension, so a folder of its dead accounts is
    exactly this and nothing else. It used to reach the orphan branch with neither half
    present and raise a bare `AssertionError`, which surfaced to the operator as
    "unexpected failure: " — an empty message — and counted under `failed`.
    """
    source = tmp_path / "delivery"
    source.mkdir()
    (source / f"{GOOD}.dead_session").write_bytes(b"whatever the old tool wrote")

    report = Importer().run(source, verify_after=False, check_proxies=False)

    assert report.failed == 0, "a legacy marker is an expected input, not an unexpected failure"
    assert report.legacy == 1
    assert report.found == 0, "a marker is not a pair and can never become an account"
    assert report.imported == 0
    assert report.items == []
    assert report.reconciles


def test_preview_and_import_agree_about_a_marker_beside_a_pair(
    data_dir: Path, tmp_path: Path
) -> None:
    """The realistic folder: one live pair, one account the old tool marked dead.

    The two reports used to disagree — preview `found=1`, import `found=2` — so the number
    the operator read before importing was not the number they were shown afterwards.
    """
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    (source / f"{OTHER}.dead_session").write_bytes(b"whatever")

    before = preview(source, check_proxies=False)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    assert (before.found, before.legacy, before.new) == (1, 1, 1)
    assert (report.found, report.legacy, report.imported) == (1, 1, 1)
    assert report.total == before.found, "the progress bar counts what the preview promised"
    assert report.failed == 0
    assert report.reconciles


def test_the_marker_itself_is_kept(data_dir: Path, tmp_path: Path) -> None:
    """Quarantined, not ignored: it is evidence about an account, and B20 forbids deleting
    from the source, so the only way to keep it is to take a copy."""
    from sqlalchemy import select

    from app.server.domain.states import QuarantineReason
    from app.server.infra.db import session_scope
    from app.server.infra.models import QuarantineItem

    source = tmp_path / "delivery"
    source.mkdir()
    (source / f"{GOOD}.dead_session").write_bytes(b"evidence")

    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        held = session.scalars(
            select(QuarantineItem).where(QuarantineItem.reason == QuarantineReason.LEGACY_MARKER)
        ).all()
        assert len(held) == 1
        assert Path(held[0].stored_path).is_file()
    assert (source / f"{GOOD}.dead_session").exists(), "B20: the source is never modified"


# ------------------------------------------------- numbers a registrator did not quote


def _sidecar_with(path: Path, phone: str, **overrides: object) -> None:
    body: dict[str, object] = {
        "phone": phone,
        "api_id": 123456,
        "api_hash": "0123456789abcdef0123456789abcdef",
    }
    body.update(overrides)
    path.write_text(json.dumps(body), encoding="utf-8")


def test_a_numeric_api_hash_does_not_take_the_folder_down_with_it(
    data_dir: Path, tmp_path: Path
) -> None:
    """`"api_hash": 99999` used to raise AttributeError out of `missing_required`.

    That is not a `SidecarError`, so it escaped the parser's own handler and `preview()`
    failed for the **whole folder** — every good pair beside it became unpreviewable, and
    the endpoint returned a 500 with no indication of which file was at fault.
    """
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    make_session_file(source / f"{OTHER}.session")
    _sidecar_with(source / f"{OTHER}.json", OTHER, api_hash=99999)

    report = preview(source, check_proxies=False)

    assert report.found == 2, "the good pair is still previewable"
    statuses = {item.phone: item.status for item in report.items}
    assert statuses[GOOD] == "new"
    # A number that is a hash is still a hash; it is read as text, not rejected.
    assert statuses[OTHER] == "new"


def test_a_numeric_cloud_password_is_imported_not_mysteriously_dropped(
    data_dir: Path, tmp_path: Path
) -> None:
    """`"twoFA": 12345678` — an all-digit Telegram password, written unquoted.

    Preview said "ready to import" and the import then failed the pair with
    "unexpected failure: 'int' object has no attribute 'strip'". Preview promising one
    thing and the import doing another is the bug; the digits are perfectly valid.
    """
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import Account

    source = tmp_path / "delivery"
    make_session_file(source / f"{GOOD}.session")
    _sidecar_with(source / f"{GOOD}.json", GOOD, twoFA=12345678)

    before = preview(source, check_proxies=False)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    assert before.new == 1
    assert (report.imported, report.failed, report.quarantined) == (1, 0, 0)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == GOOD))
        assert account is not None
        assert account.twofa_present is True, "a numeric password is still a password"


def test_a_blank_field_still_reads_as_absent(data_dir: Path, tmp_path: Path) -> None:
    """Coercing to text must not turn a missing value into a present empty string."""
    from app.server.domain.sidecar import parse_sidecar

    thin = parse_sidecar({"phone": GOOD, "api_id": 0, "api_hash": "   ", "twoFA": ""})

    assert thin.api_hash is None
    assert thin.twofa is None
    assert thin.twofa_present is False
    assert thin.missing_required == ("api_id", "api_hash")


def test_scan_still_groups_a_marker_with_its_pair(tmp_path: Path) -> None:
    """A stem with all three files is one candidate, not two."""
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    (source / f"{GOOD}.code_hash").write_bytes(b"x")

    candidates, warnings = scan(source)

    assert len(candidates) == 1
    assert candidates[0].session is not None
    assert candidates[0].sidecar is not None
    assert len(candidates[0].extras) == 1
    assert warnings == []


# ------------------------------------------------- what a trip through a Mac leaves behind

#: The first bytes macOS writes into an AppleDouble stub: the magic number, the version, and
#: the filler it pads the header with. Byte 37 is 0xB0 in the real files — the exact byte that
#: took `/imports/preview` down, so it is the byte the fixture reproduces.
APPLEDOUBLE = (
    bytes.fromhex("0005160700020000")
    + b"Mac OS X        "
    + bytes.fromhex("0002000000090000003200000eb00000000200000ee20000011e")
    + bytes(4000)
)


def test_an_appledouble_stub_does_not_shadow_the_pair_it_was_copied_beside(
    data_dir: Path, tmp_path: Path
) -> None:
    """`._905376195445.json` beside `905376195445.json`.

    macOS writes one of these next to every file it copies onto a non-Apple volume, so a
    delivery that ever sat on a Mac or a phone carries one per file. Stripped of punctuation
    the stub's stem normalises to *the same phone* as the real pair. The account itself was
    never at risk — a stub can never parse, so it can never become one — but it was counted
    as a candidate and then quarantined **under the live account's own number**, which is the
    app telling the operator that a number it just imported cleanly has an unreadable file.
    """
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    (source / f"._{GOOD}.json").write_bytes(APPLEDOUBLE)
    (source / f"._{GOOD}.session").write_bytes(APPLEDOUBLE)

    candidates, warnings = scan(source)
    before = preview(source, check_proxies=False)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    assert [c.stem for c in candidates] == [GOOD], "the stub is not a candidate for anything"
    assert any("metadata" in w for w in warnings), "dropped, but said out loud"
    assert (before.found, before.new, before.unreadable) == (1, 1, 0), "one pair, not two"
    assert (report.found, report.imported, report.quarantined) == (1, 1, 0)
    assert report.failed == 0
    assert report.reconciles

    with session_scope() as session:
        held = session.scalars(select(QuarantineItem)).all()
    assert held == [], "nothing is filed against a number that imported cleanly"


def test_a_sidecar_that_is_not_text_fails_one_pair_not_the_folder(
    data_dir: Path, tmp_path: Path
) -> None:
    """A `<phone>.json` holding bytes that are not UTF-8 at all.

    `read_text` raises `UnicodeDecodeError`, which is a `ValueError` but not a
    `JSONDecodeError` — so it escaped the handler and `preview()` raised out of the endpoint.
    One 4 KB stub returned a 500 titled "The operation failed" and took 456 good pairs with
    it; the operator's only clue was a correlation id. Now it is one pair's verdict.
    """
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    make_session_file(source / f"{OTHER}.session")
    (source / f"{OTHER}.json").write_bytes(APPLEDOUBLE)

    before = preview(source, check_proxies=False)

    assert before.found == 2, "the good pair is still previewable"
    verdicts = {item.phone: (item.status, item.detail) for item in before.items}
    assert verdicts[GOOD][0] == "new"
    status, detail = verdicts[OTHER]
    assert status == "unreadable"
    assert "not text" in detail, f"the reason names the file's problem, not ours: {detail!r}"


def test_the_import_quarantines_that_pair_rather_than_failing_it(
    data_dir: Path, tmp_path: Path
) -> None:
    """The same file down the import path: quarantined as a bad sidecar, and `failed` stays 0.

    The import loop's defensive handler would have caught the decode error, but as an
    *unexpected* failure — the same wrong answer the numeric `api_hash` bug gave.
    """
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    make_session_file(source / f"{OTHER}.session")
    (source / f"{OTHER}.json").write_bytes(APPLEDOUBLE)

    report = Importer().run(source, verify_after=False, check_proxies=False)

    assert (report.found, report.imported, report.quarantined) == (2, 1, 1)
    assert report.failed == 0, "a file that is not text is an expected input, not a surprise"
    assert report.reconciles


def test_the_noise_a_windows_folder_carries_is_dropped_too(tmp_path: Path) -> None:
    """`.DS_Store` and `Thumbs.db` are not accounts either, and neither is a phone."""
    source = tmp_path / "delivery"
    make_pair(source, GOOD)
    (source / ".DS_Store").write_bytes(b"noise")
    (source / "Thumbs.db").write_bytes(b"noise")

    candidates, warnings = scan(source)

    assert [c.stem for c in candidates] == [GOOD]
    assert sum("unrelated file" in w for w in warnings) == 0, "noise is not an unrelated file"
    assert any("metadata" in w for w in warnings)
