"""A key of this app, pasted into a file, is not committed.

`scripts/scan_secrets.py` is what looks at a commit before it is made, and at every tracked
file in CI. It knew a GitHub token and an AWS key id, and not the one credential this app
makes itself: its own API key (`services/api_keys.py`).

Until 2026-11-12 there was no reason to write one down. Now there is — an MCP client is told
where the app is and given a key, in a settings file (`docs/MCP.md`) — and a file in this
folder is what `git add` picks up. This project has committed a secret once already
(`3de426f`), and what was learnt from it is this scanner.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib

import pytest

from app.server.infra.db import session_scope
from app.server.schema import ensure_schema
from app.server.services import api_keys

REPO = pathlib.Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("scan_secrets", REPO / "scripts" / "scan_secrets.py")
scan_secrets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan_secrets)


@pytest.fixture
def token() -> str:
    """A key as the app really makes one, so this follows the format wherever it goes."""
    ensure_schema()
    with session_scope() as session:
        return api_keys.mint(session, name="a key that got written down", scopes=[]).token


def _scan(monkeypatch, files: dict[str, str]) -> list[str]:
    """What the scanner says about these files, were they about to be committed."""
    monkeypatch.setattr(scan_secrets, "_paths", lambda mode, rev: list(files))
    monkeypatch.setattr(scan_secrets, "_content", lambda path, mode, rev: files[path])
    return scan_secrets.scan("staged")


def test_an_api_key_of_this_app_is_caught_wherever_it_is_written(monkeypatch, token) -> None:
    files = {
        # An MCP client's project settings: the file `docs/MCP.md` is about.
        ".mcp.json": json.dumps({"mcpServers": {"tg-sell": {"env": {"TGSELL_API_KEY": token}}}}),
        "docs/notes.md": f"I ran it with the key {token} and it worked.",
        "scripts/ask_the_app.py": f'KEY = "{token}"\n',
        "start-agent.cmd": f"set TGSELL_API_KEY={token}\n",
    }

    findings = _scan(monkeypatch, files)

    for path in files:
        assert any(finding.startswith(path + ":") for finding in findings), (
            f"{path} was let through"
        )
    assert token not in "\n".join(findings), "the scanner printed what it found"


@pytest.mark.parametrize(
    "line",
    [
        "A key is `tgs_<prefix>_<secret>`; the prefix is public.",
        '"TGSELL_API_KEY": "tgs_…the token you copied…"',
        'mcp.Config(url=url, key="tgs_abc_def")',
        '"TGSELL_API_KEY": "${TGSELL_API_KEY}"',
    ],
)
def test_the_shape_of_a_key_is_not_a_key(monkeypatch, line) -> None:
    """Documentation shows what one looks like, and a test names a made-up one."""
    assert _scan(monkeypatch, {"docs/MCP.md": line}) == []
