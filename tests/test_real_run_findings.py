"""Two defects the first real run against live accounts turned up.

Neither was reachable from the suite as it stood, because both need something the tests do
not have: a Windows console, and a proxy an account actually dialled through.

* **The CLI crashed on its own output.** `verify` printed the verdict for one account, hit
  `→` on a cp1252 console, and died with `UnicodeEncodeError` — after committing that
  account's result and before touching the two behind it in the queue. A cosmetic character
  silently truncated an operation the operator had every reason to think ran.
* **A successful dial proved nothing.** An account that signs in has completed a SOCKS5
  handshake and carried MTProto to Telegram and back. That was discarded, so exits which had
  just carried twelve real sign-ins still read `unknown`, and the operator was told
  "no exit has ever been tested with its credentials" — critical, and false.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer
from app.server.services.verification import verify_account
from tests.conftest import make_pair

REPO = Path(__file__).resolve().parents[1]
PHONE = "2385912118"


# --- the console -------------------------------------------------------------------


def test_the_cli_survives_a_console_that_cannot_encode_its_own_output(tmp_path: Path):
    """`verify` prints `<phone> alive → sellable`. On cp1252 the arrow is a traceback.

    It has to be `verify`, and it has to reach the *verdict* line: of the non-ASCII this CLI
    prints, cp1252 happens to carry the em-dash, ellipsis and middot, and **only U+2192 has
    no code point there**. So an import alone passes and proves nothing.

    Run in a subprocess with the encoding forced — the failure is a property of the stream
    the process was handed and cannot be reproduced in-process — and through the in-memory
    Telegram, so no account is dialled.
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    # Its own data directory, not the `data_dir` fixture: that one already holds a vault
    # sealed with the suite's passphrase, and a subprocess arriving with a different one
    # would fail to unlock and exit 2 for a reason that has nothing to do with encoding.
    env = {
        **os.environ,
        "PYTHONIOENCODING": "cp1252",
        "TGSELL_TELEGRAM_FAKE": "1",
        "TGSELL_DATA_DIR": str(tmp_path / "data"),
        "TGSELL_PASSPHRASE": "test-passphrase-for-the-cli",
    }

    def run(*argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "app.server.cli", *argv],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )

    assert run("import", str(source)).returncode == 0

    result = run("verify", "--limit", "5")
    output = result.stdout + result.stderr
    assert "UnicodeEncodeError" not in output, output[-800:]
    assert "Traceback" not in result.stderr, result.stderr[-800:]
    assert result.returncode == 0, result.stderr[-800:]
    # And it actually reached the line with the arrow in it, rather than finding nothing.
    assert "alive" in result.stdout, result.stdout[-400:]


def test_every_line_the_cli_prints_can_be_written_after_the_fix():
    """The characters are kept on purpose; `_speak_utf8` is what makes keeping them safe."""
    from app.server import cli

    source = (REPO / "app" / "server" / "cli.py").read_text(encoding="utf-8")
    non_ascii = {ch for ch in source if ord(ch) > 127}
    assert non_ascii, "if the typography is gone, this test is guarding nothing"
    assert hasattr(cli, "_speak_utf8")
    # It must run before anything is printed, not somewhere after the first command.
    main_body = source[source.index("def main(") :]
    assert main_body.index("_speak_utf8()") < main_body.index("args.func(args)")


# --- the exit ----------------------------------------------------------------------


def _proxy(session, **kw) -> Proxy:
    row = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-name",
        password_enc=b"sealed",
        credential_fingerprint="fp-dial",
        **kw,
    )
    session.add(row)
    session.flush()
    return row


def test_a_dial_that_reached_telegram_marks_the_exit_good(data_dir: Path):
    with session_scope() as session:
        row = _proxy(session, health="unknown", last_code="tcp_only")
        proxy_id = row.id
        proxy_service.record_dial_success(session, proxy_id)
        assert row.health == "ok"
        assert row.last_code == "reachable"
        assert row.success_count == 1
        assert row.fail_count == 0


def test_recording_a_success_clears_an_earlier_failure_count(data_dir: Path):
    with session_scope() as session:
        row = _proxy(session, health="degraded", fail_count=2)
        proxy_service.record_dial_success(session, row.id)
        assert row.health == "ok"
        assert row.fail_count == 0


@pytest.mark.parametrize("proxy_id", [None, 9999])
def test_recording_against_no_proxy_is_harmless(data_dir: Path, proxy_id):
    """An account may carry no exit, or one that has since been removed."""
    with session_scope() as session:
        proxy_service.record_dial_success(session, proxy_id)  # must not raise


# --- the two together, through a real verify ---------------------------------------


@pytest.fixture()
def gateway(data_dir: Path):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


@pytest.fixture()
def imported(gateway, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)
    return gateway


@pytest.mark.asyncio
async def test_verifying_an_account_records_that_its_exit_works(imported) -> None:
    """The integration that matters: the verify path writes the exit's health."""
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    with session_scope() as session:
        account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
        assert account.proxy_id is not None, "the fixture pair must carry a proxy"
        session.get(Proxy, account.proxy_id).health = "unknown"

    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
        proxy = session.get(Proxy, account.proxy_id)
        assert account.liveness is Liveness.ALIVE
        assert account.availability is Availability.SELLABLE
        assert proxy.health == "ok", "a proved sign-in is proof the exit carried it"


@pytest.mark.asyncio
async def test_a_dead_verdict_still_proves_the_exit_carried_it(imported) -> None:
    """`dead` is Telegram's answer. Telegram could only answer if the dial arrived."""
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD)

    with session_scope() as session:
        account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
        proxy_id = account.proxy_id
        session.get(Proxy, proxy_id).health = "unknown"

    report = await verify_account(PHONE)

    assert report.liveness == Liveness.DEAD.value
    with session_scope() as session:
        # The exit is credited even though the account it carried is now gone (D41): the
        # verdict is what proves the dial arrived, and the exit outlives the account.
        assert session.get(Proxy, proxy_id).health == "ok"


@pytest.mark.asyncio
async def test_an_unreachable_dial_does_not_touch_the_exit(imported) -> None:
    """The asymmetry. An account can be unreachable because Telegram refused it, and
    demoting a working exit on that evidence is how a proxy outage gets invented."""
    imported.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE)

    with session_scope() as session:
        account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
        proxy = session.get(Proxy, account.proxy_id)
        proxy.health = "unknown"
        proxy.success_count = 0

    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
        proxy = session.get(Proxy, account.proxy_id)
        assert proxy.health == "unknown", "an unreachable dial proves nothing either way"
        assert proxy.success_count == 0
