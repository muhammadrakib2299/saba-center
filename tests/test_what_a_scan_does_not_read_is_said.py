"""What the scan of a folder leaves out is said, in one line for each reason.

Found on 2026-12-26 (``todo.md`` §52, 4 and 10). Files more than four folders down were skipped,
and so was a folder that could not be opened, both without a word: of two pairs one was found and
nothing said that there was another. And every unrelated file was a warning of its own: 3,000
photos beside the accounts were 3,000 lines on the pre-scan.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from a_pair import pair

from app.server.schema import ensure_schema
from app.server.services import importing


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    made = tmp_path / "delivery"
    made.mkdir()
    return made


def test_a_folder_too_deep_is_named(folder):
    pair(folder / "a" / "b" / "c" / "d", "19998887770")
    pair(folder / "a" / "b" / "c" / "d" / "e", "19998887771")
    found, warnings = importing.scan(folder)
    assert [candidate.phone for candidate in found] == ["19998887770"]
    (said,) = [line for line in warnings if "not read" in line]
    assert "a/b/c/d/e" in said and "four folders" in said


def test_a_folder_that_cannot_be_opened_is_named(folder, monkeypatch):
    pair(folder, "19998887770")
    pair(folder / "shut", "19998887771")
    opens = Path.iterdir

    def iterdir(self):
        if self.name == "shut":
            raise PermissionError(13, "Access is denied")
        return opens(self)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    found, warnings = importing.scan(folder)
    assert [candidate.phone for candidate in found] == ["19998887770"]
    (said,) = [line for line in warnings if "not be opened" in line]
    assert "shut" in said


def test_a_folder_read_whole_says_neither(folder):
    pair(folder / "BD", "19998887770")
    _, warnings = importing.scan(folder)
    assert not [line for line in warnings if "not read" in line or "not be opened" in line]


def test_unrelated_files_are_one_line(folder):
    pair(folder, "19998887770")
    for number in range(300):
        (folder / f"photo-{number:03}.jpg").write_bytes(b"x")
    _, warnings = importing.scan(folder)
    (said,) = [line for line in warnings if "photo-" in line]
    assert "300" in said
    assert len(said) < 300


def test_one_unrelated_file_is_named(folder):
    (folder / "readme.txt").write_text("hello")
    _, warnings = importing.scan(folder)
    assert any("readme.txt" in line for line in warnings)
