"""The tab over sellable stock is called *Active*, and whatever names it calls it that.

Asked on 2026-12-26: *"In inventory page have Active Stock table page - rename the name keep only
Active"*. The name is not on the tab alone: the state filter in the column's heading has it, and
the chip over the table, the help, the tour, and a switch in Site Settings that is named after the
tab. One of them left behind sends a person to look for a tab that is not there.

The stamp on a row still says *sellable*. That is another word on purpose (`docs/UI-UX.md` §4.2).
"""

from __future__ import annotations

import re
from pathlib import Path

from app.server import jobs
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.schema import ensure_schema
from app.server.services import app_settings, inventory

WEB = Path(__file__).resolve().parents[1] / "app" / "web" / "src"
#: The name until that day, also where a line ends between its two words.
BEFORE = re.compile(r"active\s+stock", re.IGNORECASE)


def _on_screen(source: str) -> str:
    """A screen's source without its comments: only what is left can be shown to anybody."""
    return re.sub(r"/\*.*?\*/|^\s*//[^\n]*", "", source, flags=re.DOTALL | re.MULTILINE)


def test_the_tab_and_the_state_filter_say_active():
    page = (WEB / "features" / "inventory" / "InventoryPage.tsx").read_text(encoding="utf-8")
    said = re.findall(r'\{ value: "sellable", label: "([^"]*)"', page)
    assert said == ["Active", "Active"]


def test_no_screen_names_the_tab_as_it_was():
    screens = [*WEB.rglob("*.ts"), *WEB.rglob("*.tsx")]
    assert len(screens) > 100, "the screens are not being read"
    left = [
        path.relative_to(WEB).as_posix()
        for path in screens
        if BEFORE.search(_on_screen(path.read_text(encoding="utf-8")))
    ]
    assert left == []


def test_no_switch_and_no_job_is_described_by_the_name_it_was():
    described = {item.key: f"{item.label} {item.description}" for item in app_settings.DEFINITIONS}
    described |= {job.kind: job.description for job in jobs.JOBS}
    assert [name for name, words in described.items() if BEFORE.search(words)] == []


def test_the_server_calls_that_state_what_the_tab_does():
    ensure_schema()
    with session_scope() as session:
        number = Account(phone="380500000001", vault_path="vault/380500000001")
        number.availability = Availability.SELLABLE
        session.add(number)
        session.flush()
        states = inventory.facets(session, inventory.AccountFilter())["availabilities"]
    assert states == [{"value": "sellable", "label": "Active", "count": 1}]
