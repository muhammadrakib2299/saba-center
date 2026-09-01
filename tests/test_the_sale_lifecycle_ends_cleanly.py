"""Two things the first completed sale exposed about the end of the lifecycle.

* **A sold account has no session file, and that is the sale.** `log_out()` deletes it and
  the auth key inside it *is* the account. `doctor` reported that as a problem, so the
  operator's first completed sale looked like it had broken something — and it would have
  said so once per sold account, forever.
* **A buyer with no verification window has no deadline at all.** Null is not "unknown" to
  the rest of the app: nothing counts down, nothing lands in "money not yet confirmed", and
  nothing can ever be late. NewOne verifies 24 hours after the sale, flat.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.cli import cmd_doctor
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer
from app.server.infra.vault import Vault
from app.server.services import buyers as buyers_service
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "2385912118"


@pytest.fixture()
def imported(data_dir: Path, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)
    with session_scope() as session:
        buyers_service.seed_buyers(session)


def _set(session, *, availability: Availability) -> Account:
    account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
    account.liveness = Liveness.ALIVE
    account.availability = availability
    return account


# --- the vault after a sale ----------------------------------------------------------


def test_a_sold_account_with_no_session_is_not_a_problem(imported, capsys):
    """The session is gone because the sale removed it. That is success, not damage."""
    with session_scope() as session:
        _set(session, availability=Availability.SOLD)
    Vault().session_path(PHONE).unlink()

    assert cmd_doctor(None) == 0
    assert "no problems found" in capsys.readouterr().out


def test_an_unsold_account_with_no_session_is_still_a_problem(imported, capsys):
    """The control. Skipping sold accounts must not blind the check to a real loss —
    an account that is supposed to be sellable and has no session is exactly the damage
    this command exists to notice."""
    with session_scope() as session:
        _set(session, availability=Availability.SELLABLE)
    Vault().session_path(PHONE).unlink()

    assert cmd_doctor(None) == 1
    out = capsys.readouterr().out
    assert "session file missing from the vault" in out
    assert PHONE in out


def test_a_healthy_vault_reports_nothing(imported, capsys):
    with session_scope() as session:
        _set(session, availability=Availability.SELLABLE)
    assert cmd_doctor(None) == 0
    assert "no problems found" in capsys.readouterr().out


# --- the verification window ---------------------------------------------------------


def test_every_active_buyer_that_credits_later_has_a_window(imported):
    """A null window means no deadline, so the sale can never be late and nothing chases it."""
    with session_scope() as session:
        windows = {
            b.key: b.verification_seconds for b in session.scalars(session.query(Buyer).statement)
        }

    assert windows["newone"] == 24 * 3600, "NewOne verifies 24h after the sale, flat"
    assert windows["tglion"] == 18 * 3600, "'Country wait time: 18 hrs' on the receipt"
    assert windows["tg_get2"] == 3600
    # botstar was dormant, and a window would have been invented. It is not invented now:
    # on 2026-09-01 seven numbers handed over at 02:31-02:32 were all confirmed between
    # 10:28 and 10:34 — about eight hours. 12h is that, with room, and it is a deadline for
    # us rather than a promise from the bot.
    assert windows["botstar"] == 12 * 3600


def test_the_windows_are_per_buyer_and_not_one_number(imported):
    """The deadline follows the buyer, not a global constant — 1h, 12h, 18h and 24h."""
    with session_scope() as session:
        windows = {
            b.key: b.verification_seconds
            for b in session.scalars(session.query(Buyer).statement)
            if b.verification_seconds
        }
    assert len(set(windows.values())) == 4, windows
