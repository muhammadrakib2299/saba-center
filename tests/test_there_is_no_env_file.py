"""There is no `.env` (**D101**).

Asked on 2026-11-12: *"when user click the start.bat file then our project will be
automatically download and install and setup and everything and don't keep any env, make
automatically handle all the things — you can use db file or something you feel better."*

The first half was already so (`test_start_installs_what_is_missing_by_itself.py`). The second
half had been true by accident for a month, which is worse than not true: `b8cbf50`
(2026-10-13) deleted `env_file=".env"` from `Settings.model_config`, so the server stopped
reading the file while every document, the launchers and a bell notice went on saying it did.
The launchers still read three keys from it, so a port written there moved where `start.bat`
looked and not where the server listened.

What is pinned here:

* the server reads no file, on purpose, and a `.env` in the folder decides nothing;
* the launchers read no file either — the port is this window's or the default, and whether
  to ask Windows for Administrator rights is asked of the app (`preflight launcher`), which
  reads what the operator chose on Site Settings;
* the two things an operator did keep in that file have a place in the app: the backup
  folder, and the Administrator question. Both are rows in the database;
* a `.env` that is still in the folder is **said** — by name, and by the names of what is in
  it, never a value — and is neither read nor imported. A file ignored for a month does not
  get to decide the passphrase, the data folder or the proxy identity because a version
  number changed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.server import preflight
from app.server.config import Settings, get_settings
from app.server.domain.errors import ValidationError
from app.server.infra.db import session_scope
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import app_settings, auth, backup, notifications

ROOT = Path(__file__).resolve().parents[1]
PASSPHRASE = "a-vault-key-for-the-test"


def _launcher(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8", errors="replace")


def _section(text: str, label: str) -> str:
    """The lines of one ``:label`` block, up to the next label or the end of the file."""
    match = re.search(rf"^:{label}\r?\n(.*?)(?=^:[A-Za-z_]+\r?\n|\Z)", text, re.S | re.M)
    assert match, f":{label} is not in the file"
    return match.group(1)


def _code(block: str) -> str:
    """A block without its remarks: what cmd.exe runs, not what it is told about it."""
    return "\n".join(
        line for line in block.splitlines() if not line.strip().upper().startswith("REM")
    )


def _set(key: str, value: object) -> None:
    with session_scope() as session:
        app_settings.set_value(session, key, value)


def _vault() -> None:
    ensure_schema()
    with session_scope() as session:
        auth.setup(session, PASSPHRASE)


def _notice(key: str) -> dict | None:
    with session_scope() as session:
        for row in notifications.collect(session):
            if row["key"] == key:
                return row
    return None


# ------------------------------------------------------------------------------ the server


def test_the_server_reads_no_file_and_that_is_now_on_purpose(tmp_path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(
        "TGSELL_PORT=9999\nTGSELL_SAFE_MODE=false\nTGSELL_PASSPHRASE=the-passphrase-in-the-file\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    settings = Settings()

    assert Settings.model_config.get("env_file") is None
    assert settings.port == 8765
    assert settings.safe_mode is True
    assert settings.passphrase is None, "a file in the folder would unlock the vault at start"


def test_the_template_that_asked_for_a_file_is_gone() -> None:
    assert not (ROOT / ".env.example").exists(), "it invites a file nothing reads"


# --------------------------------------------------------------------------- the launchers


@pytest.mark.parametrize("name", ["start.bat", "tunnel.bat", "desktop.bat"])
def test_no_launcher_reads_a_file_of_settings(name) -> None:
    code = _code(_launcher(name))
    assert '(".env")' not in code, f"{name} still reads .env"
    assert 'exist ".env"' not in code


def test_the_port_is_this_windows_or_the_default() -> None:
    for name in ("start.bat", "tunnel.bat"):
        block = _code(_section(_launcher(name), "resolve_port"))
        assert 'set "PORT=8765"' in block
        assert "if defined TGSELL_PORT" in block
        assert ".env" not in block


def test_whether_to_install_without_asking_is_this_windows_or_yes() -> None:
    block = _code(_section(_launcher("start.bat"), "resolve_auto_install"))
    assert 'set "AUTO_INSTALL=true"' in block
    assert "if defined TGSELL_AUTO_INSTALL" in block
    assert ".env" not in block


def test_the_administrator_question_is_asked_of_the_app_not_of_a_file() -> None:
    block = _code(_section(_launcher("start.bat"), "resolve_run_as_admin"))
    # On by default, this window's word first — as it always was.
    assert 'set "RUN_AS_ADMIN=true"' in block
    assert "if defined TGSELL_RUN_AS_ADMIN" in block
    # Then the app's, through the one module that runs on a machine with nothing installed.
    assert "-m app.server.preflight launcher" in block
    assert 'if not exist ".venv\\Scripts\\python.exe" goto :eof' in block
    assert ".env" not in block


def test_the_launchers_no_longer_tell_anyone_to_edit_a_file() -> None:
    for name in ("start.bat", "tunnel.bat"):
        said = [
            line
            for line in _launcher(name).splitlines()
            if line.lstrip().lower().startswith("echo") and ".env" in line
        ]
        assert said == [], f"{name} still says: {said}"


# ------------------------------------------------------------ what the launcher asks the app


def _asked_by_the_launcher(capsys) -> str:
    """What `preflight launcher` prints, and nothing the set-up before it logged."""
    capsys.readouterr()
    assert preflight.main(["launcher"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    return captured.out


def test_the_launcher_is_told_what_the_operator_chose(capsys) -> None:
    ensure_schema()
    _set("run_as_admin", False)
    assert _asked_by_the_launcher(capsys).splitlines() == ["RUN_AS_ADMIN=false"]

    _set("run_as_admin", True)
    assert _asked_by_the_launcher(capsys).splitlines() == ["RUN_AS_ADMIN=true"]


def test_the_launcher_is_told_nothing_nobody_chose(capsys) -> None:
    """No row, no line: the launcher's own default stands, and it is the launcher's to keep."""
    ensure_schema()
    assert _asked_by_the_launcher(capsys) == ""


def test_a_choice_taken_back_is_no_longer_told(capsys) -> None:
    ensure_schema()
    _set("run_as_admin", False)
    with session_scope() as session:
        app_settings.clear(session, "run_as_admin")

    assert _asked_by_the_launcher(capsys) == ""


def test_the_question_is_answered_on_a_machine_with_no_database(capsys) -> None:
    """The first click on a new PC: nothing to read, and nothing to complain about.

    The data folder is already there — logging made it — and the database is not, which is
    the state in which a careless open would create one.
    """
    get_settings().ensure_dirs()
    assert not get_settings().db_path.exists()

    assert _asked_by_the_launcher(capsys) == ""
    assert not get_settings().db_path.exists(), "asking made a database"


def test_a_file_that_is_not_a_database_does_not_stop_a_start(capsys) -> None:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.db_path.write_bytes(b"this is not a database, it is what a power cut left")

    assert _asked_by_the_launcher(capsys) == ""


# ------------------------------------------------------------ the two settings, in the app


def test_starting_as_administrator_is_a_switch_on_site_settings() -> None:
    ensure_schema()
    with session_scope() as session:
        rows = {row["key"]: row for row in app_settings.describe(session)}

    row = rows["run_as_admin"]
    assert row["kind"] == "bool"
    assert row["value"] is True, "full access from the first click is the default (2026-10-21)"
    assert row["restart_required"] is True


def test_the_backup_folder_is_chosen_in_the_app(tmp_path) -> None:
    _vault()
    folder = tmp_path / "second-disk" / "tgsell"

    _set("backups_dir", str(folder))
    report = backup.run_backup()

    assert backup.folder() == folder.resolve()
    assert Path(report["database"]).parent == folder.resolve()
    assert list((get_settings().data_dir / "backups").glob("*")) == []


def test_the_folder_chosen_in_the_app_outranks_the_one_in_the_environment(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(tmp_path / "from-the-environment"))
    get_settings.cache_clear()
    ensure_schema()
    assert backup.folder() == (tmp_path / "from-the-environment").resolve()

    _set("backups_dir", str(tmp_path / "chosen-in-the-app"))
    assert backup.folder() == (tmp_path / "chosen-in-the-app").resolve()


def test_taking_the_choice_back_goes_back_to_the_data_folder(tmp_path) -> None:
    ensure_schema()
    _set("backups_dir", str(tmp_path / "second-disk"))

    with session_scope() as session:
        row = app_settings.clear(session, "backups_dir")

    assert backup.folder() == get_settings().data_dir / "backups"
    assert row["source"] != "database"


def test_the_site_settings_row_shows_the_folder_in_use_and_the_one_it_would_go_back_to(
    tmp_path,
) -> None:
    ensure_schema()
    default = str(get_settings().data_dir / "backups")
    with session_scope() as session:
        before = {r["key"]: r for r in app_settings.describe(session)}["backups_dir"]
    assert before["kind"] == "path"
    assert (before["value"], before["default"]) == (default, default)

    _set("backups_dir", str(tmp_path / "second-disk"))
    with session_scope() as session:
        after = {r["key"]: r for r in app_settings.describe(session)}["backups_dir"]
    assert after["value"] == str((tmp_path / "second-disk").resolve())
    assert after["default"] == default
    assert after["source"] == "database"
    assert after["owner_only"] is True, "the page cannot say whose it is to change"


@pytest.mark.parametrize("not_a_whole_path", ["backups", "second-disk/tgsell", ".", "  "])
def test_a_folder_that_is_not_a_whole_path_is_refused(not_a_whole_path) -> None:
    """`backups` would be wherever the app happened to be started from."""
    ensure_schema()
    with pytest.raises(ValidationError):
        _set("backups_dir", not_a_whole_path)
    assert backup.folder() == get_settings().data_dir / "backups"


def test_a_folder_that_cannot_be_written_is_refused_when_it_is_chosen(tmp_path) -> None:
    """Said at the moment of choosing, not an hour later by a backup that did not arrive."""
    ensure_schema()
    in_the_way = tmp_path / "a-file"
    in_the_way.write_text("not a folder", encoding="utf-8")

    with pytest.raises(ValidationError) as refused:
        _set("backups_dir", str(in_the_way / "backups"))

    assert str(in_the_way / "backups") in refused.value.message
    assert backup.folder() == get_settings().data_dir / "backups"


def test_choosing_a_folder_leaves_no_test_file_in_it(tmp_path) -> None:
    ensure_schema()
    folder = tmp_path / "second-disk"
    _set("backups_dir", str(folder))
    assert list(folder.iterdir()) == []


def test_a_number_is_still_not_a_folder_and_a_folder_is_not_a_number() -> None:
    ensure_schema()
    with pytest.raises(ValidationError):
        _set("backups_dir", 7)
    with pytest.raises(ValidationError):
        _set("backup_keep", "/somewhere")


def test_only_the_owner_moves_where_every_credential_is_copied_to() -> None:
    from app.server.api.deps import ForbiddenError
    from app.server.api.routes import site_settings

    with pytest.raises(ForbiddenError):
        site_settings._guard_owner(_person("settings.manage"), "backups_dir")
    site_settings._guard_owner(_person("settings.manage", "safety.override"), "backups_dir")
    # And it is this setting's lock, not every setting's.
    site_settings._guard_owner(_person("settings.manage"), "backup_keep")


def _person(*permissions: str):
    from app.server.services.auth import Principal

    return Principal(
        kind="user",
        user_id=2,
        username="someone",
        role="admin",
        permissions=frozenset(permissions),
        session_id="s",
        token="t",
    )


def test_the_route_itself_refuses_anyone_but_the_owner_and_changes_nothing(tmp_path) -> None:
    """The lock is on the door a browser comes through, not only in a helper beside it."""
    from app.server.api.deps import ForbiddenError
    from app.server.api.routes import site_settings
    from app.server.api.schemas import SiteSettingUpdate

    ensure_schema()
    chosen = SiteSettingUpdate(value=str(tmp_path / "somewhere-else"))
    admin = _person("settings.manage")
    owner = _person("settings.manage", "safety.override")

    with session_scope() as session, pytest.raises(ForbiddenError):
        site_settings.update_setting("backups_dir", chosen, session, admin)
    assert backup.folder() == get_settings().data_dir / "backups"
    assert not (tmp_path / "somewhere-else").exists(), "refused, and the folder was made anyway"

    with session_scope() as session:
        site_settings.update_setting("backups_dir", chosen, session, owner)
    assert backup.folder() == (tmp_path / "somewhere-else").resolve()

    # Taking it back is a move too.
    with session_scope() as session, pytest.raises(ForbiddenError):
        site_settings.reset_setting("backups_dir", session, admin)
    assert backup.folder() == (tmp_path / "somewhere-else").resolve()
    with session_scope() as session:
        site_settings.reset_setting("backups_dir", session, owner)
    assert backup.folder() == get_settings().data_dir / "backups"


def test_the_health_panel_names_the_folder_chosen_in_the_app(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from app.server.main import create_app

    _vault()
    _set("backups_dir", str(tmp_path / "second-disk"))
    backup.run_backup()

    body = TestClient(create_app(), base_url="http://127.0.0.1:8765").get("/api/v1/health").json()
    assert body["backups_dir"] == str((tmp_path / "second-disk").resolve())
    assert body["backups_count"] == 2


def test_the_bell_reads_the_folder_chosen_in_the_app(tmp_path, monkeypatch) -> None:
    from datetime import timedelta

    from app.server.infra.db import utcnow

    _vault()
    in_the_way = tmp_path / "unplugged"
    _set("backups_dir", str(tmp_path / "second-disk"))
    backup.run_backup()
    # The disk goes away after it was chosen: the choice stands, and the bell says so.
    (tmp_path / "second-disk").rename(in_the_way)
    real = utcnow
    monkeypatch.setattr(notifications, "utcnow", lambda: real() + timedelta(hours=9))

    notice = _notice("backup_folder_unreachable")
    assert notice is not None
    assert str((tmp_path / "second-disk").resolve()) in notice["detail"]


def test_a_change_is_true_for_this_process_before_its_transaction_commits() -> None:
    """`set_value` writes through the cache so that the very next read is right, and meant to
    stamp the cache fresh as it did. It stamped a local variable. So a change that arrived
    just before the two seconds ran out was read back, a moment later, from the database —
    on another connection, which cannot see a row that is not committed yet."""
    import time

    ensure_schema()
    with session_scope() as session:
        assert app_settings.value("backup_keep") == 72
        # The cache is almost at the end of its two seconds when the change arrives.
        app_settings._cache_at = time.monotonic() - (app_settings.CACHE_TTL - 0.05)
        app_settings.set_value(session, "backup_keep", 5)
        time.sleep(0.1)
        assert app_settings.value("backup_keep") == 5, "read back from before the change"


# ------------------------------------------------------------- a file that is still there


@pytest.fixture
def project_folder(tmp_path, monkeypatch) -> Path:
    """The project folder, as `preflight` sees it, somewhere a test may write."""
    monkeypatch.setattr(preflight, "SETTINGS_DIR", tmp_path)
    return tmp_path


def test_a_dotenv_left_in_the_folder_is_said_by_what_it_holds_never_by_its_values(
    project_folder,
) -> None:
    (project_folder / ".env").write_text(
        "# the proxy account\n"
        "TGSELL_KOOKEEY_MASTER_PASSWORD=the-real-one-hunter2\n"
        "TGSELL_SAFE_MODE=false\n"
        "\n"
        "TGSELL_PORT = 9001\n"
        "NOT_OURS=1\n"
        "# TGSELL_COMMENTED_OUT=true\n"
        "TGSELL_EMPTY=\n",
        encoding="utf-8",
    )
    ensure_schema()

    notice = _notice("settings_file_not_read")

    assert notice is not None, "a file the operator believes in was passed over in silence"
    assert notice["severity"] == "warning"
    for name in ("TGSELL_KOOKEEY_MASTER_PASSWORD", "TGSELL_SAFE_MODE", "TGSELL_PORT"):
        assert name in notice["detail"]
    for absent in ("NOT_OURS", "TGSELL_COMMENTED_OUT", "TGSELL_EMPTY"):
        assert absent not in notice["detail"]
    assert "hunter2" not in json.dumps(notice, default=str)
    assert "9001" not in json.dumps(notice, default=str)
    assert notice["to"].startswith("/settings")


@pytest.mark.parametrize("name", ["env", "env.txt", ".env.txt"])
def test_a_file_saved_under_a_near_miss_name_is_said_the_same_way(project_folder, name) -> None:
    (project_folder / name).write_text("TGSELL_SAFE_MODE=false\n", encoding="utf-8")
    ensure_schema()

    notice = _notice("settings_file_not_read")
    assert notice is not None
    assert name in notice["detail"]
    assert "Rename" not in notice["detail"], "renaming it would change nothing now"


def test_no_file_no_notice(project_folder) -> None:
    ensure_schema()
    assert _notice("settings_file_not_read") is None
    assert _notice("settings_file_misnamed") is None


def test_a_file_with_nothing_of_ours_in_it_is_nobodys_business(project_folder) -> None:
    (project_folder / ".env").write_text("# nothing here\nOTHER_TOOL=1\n", encoding="utf-8")
    ensure_schema()
    assert _notice("settings_file_not_read") is None


def test_a_file_that_cannot_be_read_does_not_break_the_bell(project_folder) -> None:
    (project_folder / ".env").write_bytes(b"\xff\xfe\x00TGSELL_\x00\xff not text at all")
    ensure_schema()
    with session_scope() as session:
        notifications.collect(session)  # must not raise


def test_the_start_says_the_file_is_not_read_and_does_not_say_to_rename_it(
    project_folder, capsys
) -> None:
    (project_folder / "env.txt").write_text("TGSELL_SAFE_MODE=false\n", encoding="utf-8")

    assert preflight.main(["settings"]) == 1
    said = capsys.readouterr().out
    assert "env.txt" in said and "not read" in said
    assert "Rename" not in said and "reads only .env" not in said
    assert "false" not in said, "a value was printed"


def test_the_start_says_nothing_when_there_is_no_file(project_folder, capsys) -> None:
    assert preflight.main(["settings"]) == 0
    assert capsys.readouterr().out == ""


# -------------------------------------------------------------------------------- the guards


def test_the_environment_of_the_process_is_still_read() -> None:
    """Not a file: the window the app was started from, a test, CI. `TGSELL_DATA_DIR` is how
    this very test has a folder of its own."""
    assert "pytest" in str(get_settings().data_dir)


def test_a_locked_vault_still_does_not_back_up_wherever_the_folder_is(tmp_path) -> None:
    _vault()
    _set("backups_dir", str(tmp_path / "second-disk"))
    secret_box.lock()

    assert backup.run_backup()["skipped"] is True
    assert list((tmp_path / "second-disk").iterdir()) == []
