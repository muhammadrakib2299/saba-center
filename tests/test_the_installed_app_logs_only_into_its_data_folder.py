"""The installed app writes its log into its data folder, and nowhere else (install review,
startup A6 and installer A10).

`run.logs` is the log of a copy of the code: `start.bat` and `desktop.bat` append every run to
it at the copy's root, behind a banner, so the operator has one file to read after any launch.
Its place was worked out from this module's own path, three folders up. In the installed app
that is no copy's root: PyInstaller's bundle keeps the modules under `_internal`, so every start
wrote a second copy of the whole log into the program's folder, up to six files of 32 MB, where
nobody would look, which every update and uninstall deleted, and which an install for all users
could not write at all. The installed app's log is `data\\logs\\app.jsonl`, as for every way
of running it.

`serve` also sets logging up twice, in `cli.main` and again in the app's lifespan, and each
time wrote a banner: two for one start.

The app keeps `run.logs` off under pytest, so a start is made here in a process of its own.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _a_start(tmp_path: Path, *, frozen: bool) -> tuple[list[str], Path]:
    """Logging set up as `serve` sets it up, twice, in a process without pytest: the files its
    handlers write to, and where `run.logs` would be (a stand-in for the copy's root)."""
    run_log = tmp_path / "copy-of-the-code" / "run.logs"
    run_log.parent.mkdir()
    script = "\n".join(
        [
            "import json, logging, sys",
            "from pathlib import Path",
            # What PyInstaller's bootloader sets in the installed app.
            f"if {frozen!r}: sys.frozen = True",
            "from app.server.infra import logging as app_logging",
            f"app_logging.RUN_LOG = Path({str(run_log)!r})",
            "app_logging.configure_logging()",
            "app_logging.configure_logging()",
            "print(json.dumps([getattr(h, 'baseFilename', None)"
            " for h in logging.getLogger().handlers]))",
        ]
    )
    env = {**os.environ, "TGSELL_DATA_DIR": str(tmp_path / "data")}
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    files = json.loads(done.stdout.strip().splitlines()[-1])
    return [file for file in files if file], run_log


def test_the_installed_app_writes_its_log_into_its_data_folder_alone(tmp_path) -> None:
    files, run_log = _a_start(tmp_path, frozen=True)

    logs = (tmp_path / "data" / "logs").resolve()
    assert files, "it still writes app.jsonl"
    for file in files:
        assert Path(file).resolve().parent == logs, file
    assert not any(file.endswith("run.logs") for file in files)
    assert not run_log.exists(), "nothing at all is written beside the program"


def test_a_copy_of_the_code_keeps_run_logs_with_one_banner_a_start(tmp_path) -> None:
    files, run_log = _a_start(tmp_path, frozen=False)

    assert str(run_log) in files
    assert run_log.read_text(encoding="utf-8").count("===== run started") == 1
