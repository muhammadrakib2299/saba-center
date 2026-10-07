"""Test fixtures.

Every test runs against a throwaway data directory, so nothing here can touch the real
vault. The one exception is the acceptance test, which *reads* the operator's real
folders — it never writes to them, because the importer copies (B20).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The operator's live folders. Present on the workstation, absent in CI.
REAL_DELIVERY = Path(r"D:\SB Pro\TG AC - Session & Json")
REAL_FIXTURE = REPO_ROOT / "Accounts files"

TEST_PASSPHRASE = "test-passphrase-123"


@pytest.fixture(autouse=True, scope="session")
def _ignore_operator_env_file() -> None:
    """Keep the operator's real `.env` out of the suite.

    `Settings` reads `.env` by default, and that file is machine-local truth — a real
    kookeey master password, a real passphrase. A dotenv value outranks nothing a test
    can do with the process environment: `monkeypatch.delenv` unsets the variable, the
    file supplies it again, and a test asserting behaviour *without* a setting silently
    asserts the operator's value instead. It fails only on the machine that is
    configured, which is the machine least able to trust the result.
    """
    from app.server.config import Settings

    Settings.model_config["env_file"] = None


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the whole app at a temporary directory and rebuild its schema."""
    target = tmp_path / "data"
    monkeypatch.setenv("TGSELL_DATA_DIR", str(target))
    monkeypatch.setenv("TGSELL_PASSPHRASE", TEST_PASSPHRASE)
    monkeypatch.setenv("TGSELL_WORKER_ENABLED", "false")
    # A live run listens for a late refusal after its last account (D62). Sixty real seconds
    # per run would be the whole suite's budget; the read-back itself still happens once.
    monkeypatch.setenv("TGSELL_RUN_LISTEN_SECONDS", "0")
    monkeypatch.delenv("TGSELL_IMPORT_ALLOWED_ROOTS", raising=False)

    from app.server import config
    from app.server.infra import db
    from app.server.services import app_settings, auth, balancer, proxy_provider, safety, sellers

    config.reset_settings_cache()
    db.reset_engine()
    auth.reset_for_tests()
    safety.reset()
    app_settings.reset_cache()
    # Both of these outlive a test on purpose (**D74**): the account locks are
    # process-wide so they span the worker's per-task event loops, and the balancer's
    # memory of a flood wait is about the process rather than the database. Which means
    # a test can inherit either one from the test before it — a leaked lock would make an
    # unrelated file wait thirty seconds and then fail on a busy account.
    sellers.reset_locks()
    balancer.reset()
    proxy_provider.reset()

    settings = config.get_settings()
    settings.ensure_dirs()

    from app.server.schema import ensure_schema

    ensure_schema()

    with db.session_scope() as session:
        auth.autounlock_from_settings(session)

    yield target

    db.reset_engine()
    config.reset_settings_cache()
    auth.reset_for_tests()
    safety.reset()
    app_settings.reset_cache()
    sellers.reset_locks()
    balancer.reset()
    proxy_provider.reset()


@pytest.fixture()
def client(data_dir: Path):
    """A TestClient with the worker loop disabled — tests drive tasks explicitly."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1:8765") as test_client:
        yield test_client


def make_session_file(path: Path, *, dc_id: int = 4, auth_key: bytes | None = None) -> Path:
    """Build a minimal Telethon-shaped session database.

    Same schema version (8) and same 256-byte auth key length as the real files, so the
    credential reader is exercised against the real shape rather than a mock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE version (version integer primary key)")
        con.execute("INSERT INTO version VALUES (8)")
        con.execute(
            "CREATE TABLE sessions (dc_id integer primary key, server_address text, "
            "port integer, auth_key blob, takeout_id integer)"
        )
        con.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?)",
            (dc_id, "149.154.167.92", 443, auth_key or os.urandom(256), None),
        )
        con.execute("CREATE TABLE entities (id integer primary key, hash integer)")
        con.execute("CREATE TABLE sent_files (md5_digest blob)")
        con.execute("CREATE TABLE update_state (id integer primary key, pts integer)")
        con.commit()
    finally:
        con.close()
    return path


def make_sidecar(path: Path, phone: str, **overrides) -> Path:
    """A sidecar with the real 37-key shape, including the six-element proxy array."""
    import json

    payload = {
        "phone": phone,
        "session_file": phone,
        "user_id": 8788869583,
        "first_name": "Custódio",
        "last_name": "Sá",
        "username": "",
        "api_id": 6,
        "api_hash": "0" * 32,
        "app_id": 6,
        "app_hash": "0" * 32,
        "app_version": "12.9.1 (69799)",
        "device": "Motorola Moto G51 5G",
        "sdk": "SDK 33",
        "lang_code": "pt-pt",
        "system_lang_code": "pt-cv",
        "lang_pack": "android",
        "tz_offset": -3600,
        "perf_cat": 3,
        "twoFA": "",
        "register_time": 1787111031,
        "last_check_time": 1787111031,
        "time": "05:43:51(19.08.26)",
        "status": "Free",
        "sex": "m",
        "work": 0,
        "avatar": "img/default.png",
        "ipv6": False,
        "module": "Registrator",
        "program": "SABA MoBeLa V0.1",
        "reg_country": "cv",
        "reg_operator": "any",
        "reg_service": "0257",
        "reg_outcome": "registered",
        "sessions_reset_due": 0,
        "proxy": [2, "203.0.113.10", 1000, True, "proxy-user", "proxy-password-secret"],
        "reg_provider": "durianrcs.com",
        "reg_activation_id": f"+{phone}|0257|2",
    }
    payload.update(overrides)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def make_pair(folder: Path, phone: str, **sidecar_overrides) -> tuple[Path, Path]:
    return (
        make_session_file(folder / f"{phone}.session"),
        make_sidecar(folder / f"{phone}.json", phone, **sidecar_overrides),
    )


# --------------------------------------------------------------- the selling world

#: The buyers' real pinned peer ids (docs/BUYERS.md §1).
TGLION_PEER = 7407502440
TGGET_PEER = 7727979280

#: The account every selling test sells. A real Spanish number from the operator's stock.
SELL_PHONE = "34600333214"


@pytest.fixture()
def selling_world(data_dir: Path, tmp_path: Path):
    """One verified, sellable account and a scripted TG-Lion.

    Lives here rather than in a test module because more than one file needs it, and
    importing a fixture across test modules shadows the name in every function that takes
    it as a parameter.
    """
    from app.server.domain.states import Availability, Liveness
    from app.server.infra.db import session_scope
    from app.server.infra.models import SellerAccount
    from app.server.infra.telegram import VerifyOutcome, set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services import buyers as buyers_service
    from app.server.services import inventory, selling
    from app.server.services.importing import Importer

    fake = FakeGateway()
    set_gateway(fake)

    source = tmp_path / "delivery"
    make_pair(source, SELL_PHONE)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "tglion")
        selling.seed_markers(session, buyer)
        account = inventory.get_account(session, SELL_PHONE)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )
        # A run talks to the buyer through the operator's own connected account.
        session.add(
            SellerAccount(phone="10000000000", authorized=True, active=True, label="seller")
        )

    fake.add_chat(TGLION_PEER, handle="@TGLionAPI_bot")
    fake.set_account(SELL_PHONE, outcome=VerifyOutcome.ALIVE)
    yield fake
    set_gateway(None)


def script(fake, reply: str) -> None:
    """What the buyer says back to anything we send."""
    fake.chat(TGLION_PEER).default_reply = [reply]


def safe_mode_off(monkeypatch) -> None:
    """What an operator does deliberately before a live run.

    Still the environment, not the overlay: with no ``config.safe_mode`` row in the database
    the ``.env`` value is what ``app_settings.safe_mode()`` returns, so this keeps testing the
    default path. Tests that want the *override* write the row and are explicit about it.
    """
    from app.server import config
    from app.server.services import app_settings

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    app_settings.reset_cache()


# ------------------------------------------------ the browser's own TypeScript, under Node


def node_for_typescript() -> list[str]:
    """The command that runs a `.ts` file as it is — or a skip where Node cannot.

    For the tests that hold the browser's pure readers to what the server writes
    (`test_a_note_is_read_short`, `test_a_run_reads_like_a_chat`). Each carried a copy of its
    own until §271.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed here; the web build's own machine runs this")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major, minor = (int(part) for part in version.lstrip("v").split(".")[:2])
    if (major, minor) < (22, 6):
        pytest.skip(f"Node {version} cannot run TypeScript; 22.6 or newer can")
    # Type stripping is on by default from 23.6; before that it takes the flag.
    return [node] if (major, minor) >= (23, 6) else [node, "--experimental-strip-types"]


def run_typescript(
    module: Path, call: str, payload: Any, tmp_path: Path, *, tz: str | None = None
) -> Any:
    """``call`` — a JavaScript expression over ``mod`` (the module) and ``input`` (``payload``,
    as JSON) — evaluated under Node, and its value returned. ``tz`` pins the zone the clock
    reads, for whatever turns a moment into a day."""
    script = tmp_path / "run.mjs"
    script.write_text(
        "import { readFileSync } from 'node:fs';\n"
        "const mod = await import(process.argv[2]);\n"
        "const input = JSON.parse(readFileSync(0, 'utf-8'));\n"
        f"process.stdout.write(JSON.stringify({call}));\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [*node_for_typescript(), str(script), module.as_uri()],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "TZ": tz} if tz else None,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)
