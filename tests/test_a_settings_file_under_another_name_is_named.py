"""A settings file saved under a near-miss name is said out loud, not ignored in silence.

On 2026-10-07 the operator placed this machine's settings as `env` — Windows Explorer will not
start a file name with a dot — and the app, which reads only `.env`, ran on its defaults without
a word. The kookeey identity in it went unused and a dozen freshly imported accounts sat
unreachable on `auth_failed`. Git would also have committed the file: `.env` is ignored, `env`
was not.

Now `run.cmd` names the file at every start (`preflight settings`), the bell says it for as long
as it lasts, and `.gitignore` keeps the near-misses out of the repository. Nothing renames the
file: it is the operator's, and so is the rename.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.server import preflight

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(preflight, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(preflight, "SETTINGS_DIR", tmp_path)
    return tmp_path


@pytest.mark.parametrize("name", ["env", "env.txt", ".env.txt"])
def test_a_near_miss_is_named(repo: Path, capsys, name: str) -> None:
    (repo / name).write_text("TGSELL_SAFE_MODE=true\n", encoding="utf-8")

    assert [path.name for path in preflight.misnamed_settings()] == [name]
    assert preflight.main(["settings"]) == 1
    out = capsys.readouterr().out
    assert name in out and ".env" in out


def test_a_real_env_beside_it_is_what_counts(repo: Path) -> None:
    """Once `.env` exists the app reads it; a stray copy beside it is not this check's business."""
    (repo / "env").write_text("x=1\n", encoding="utf-8")
    (repo / ".env").write_text("x=1\n", encoding="utf-8")
    assert preflight.misnamed_settings() == []
    assert preflight.main(["settings"]) == 0


def test_no_settings_file_at_all_is_not_a_complaint(repo: Path) -> None:
    """Defaults are a valid way to run; only a file the operator *meant* to be read is news."""
    assert preflight.main(["settings"]) == 0


def test_the_bell_says_it(repo: Path, data_dir) -> None:
    from app.server.infra.db import session_scope
    from app.server.services import notifications

    (repo / "env").write_text("x=1\n", encoding="utf-8")
    with session_scope() as session:
        notices = {notice["key"]: notice for notice in notifications.collect(session)}

    notice = notices["settings_file_misnamed"]
    assert notice["severity"] == "warning"
    assert "env" in notice["detail"] and ".env" in notice["detail"]
    assert notice["to"].startswith("/")


def test_the_bell_is_quiet_when_the_name_is_right(repo: Path, data_dir) -> None:
    from app.server.infra.db import session_scope
    from app.server.services import notifications

    (repo / ".env").write_text("x=1\n", encoding="utf-8")
    with session_scope() as session:
        keys = {notice["key"] for notice in notifications.collect(session)}
    assert "settings_file_misnamed" not in keys


@pytest.mark.parametrize("name", ["env", "env.txt", ".env.txt", ".env"])
def test_git_keeps_every_one_of_them_out(name: str) -> None:
    done = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", name], cwd=ROOT, capture_output=True
    )
    assert done.returncode == 0, f"{name} is not ignored — a settings file would be committed"


def test_run_cmd_says_it_at_every_start() -> None:
    script = (ROOT / "run.cmd").read_text(encoding="utf-8")
    assert "app.server.preflight settings" in script
    assert script.index("app.server.preflight settings") < script.index("app.server.cli serve")
