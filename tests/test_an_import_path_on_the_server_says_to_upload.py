"""A PC's folder typed into the copy on the server says to upload it (the operator, 2026-11-18).

On center.sabamobela.com the operator typed the folder the PC app imports from —
``D:\\SABA MoBeLa V0.1\\sessions\\active``, then a path under ``C:\\Users\\…`` — and was told
*"That path could not be opened"*, twice. The copy on the server (**D125**) runs on Linux and has
no D: drive: a path on the operator's PC can never open there. The page's own upload box —
*Choose folder*, *Choose ZIP/files* — is the way in, and nothing said so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.config import Settings
from app.server.domain.errors import ImportPathError
from app.server.services.importing import validate_source

#: A folder on a PC, the shape the operator typed; no machine running the suite has it.
PC_FOLDER = r"D:\no-such-delivery-for-this-test\sessions\active"


def _settings(tmp_path: Path, **extra) -> Settings:
    return Settings(data_dir=tmp_path, vault_dir=tmp_path / "vault", **extra)


def test_on_the_server_a_pc_folder_says_to_upload_it(tmp_path):
    settings = _settings(
        tmp_path,
        public_url="https://center.example.com",
        trusted_proxy="172.28.0.10",
        pepper="a-test-pepper-that-is-long-enough-0123456789",
    )
    with pytest.raises(ImportPathError) as refused:
        validate_source(PC_FOLDER, settings)
    words = str(refused.value)
    assert "Choose folder" in words, f"the way in was not named: {words}"
    assert "server" in words
    assert PC_FOLDER in words, "the path the operator typed is said back"


def test_on_a_pc_a_missing_folder_reads_as_before(tmp_path):
    """The guard: on the PC the app *can* open D:\\, so a missing folder is just missing."""
    with pytest.raises(ImportPathError) as refused:
        validate_source(str(tmp_path / "not-there"), _settings(tmp_path))
    assert str(refused.value).startswith("That path could not be opened")
