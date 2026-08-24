"""P0 acceptance, against the operator's real folders.

From docs/ROADMAP.md:

    Import ``D:\\SB Pro\\TG AC - Session & Json`` -> 31 imported, 0 quarantined, every
    country correct (es 7, cu 5, fj 5, gb 3, sy 3, cv 2, +6 singles). Then import
    ``Accounts files/`` -> 0 imported, 3 duplicates skipped, 2 quarantined.

The folders are read, never written. Where they are absent (CI), the tests skip rather
than pretend.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, CountrySource
from app.server.infra.db import session_scope
from app.server.infra.models import Account, QuarantineItem
from app.server.services.importing import Importer
from app.server.services.inventory import stats
from tests.conftest import REAL_DELIVERY, REAL_FIXTURE

EXPECTED_COUNTRIES = {
    "es": 7,
    "cu": 5,
    "fj": 5,
    "gb": 3,
    "sy": 3,
    "cv": 2,
    "ba": 1,
    "de": 1,
    "fr": 1,
    "mx": 1,
    "sr": 1,
    "ua": 1,
}

pytestmark = pytest.mark.skipif(
    not REAL_DELIVERY.is_dir() or not REAL_FIXTURE.is_dir(),
    reason="the operator's real folders are not on this machine",
)


@pytest.fixture()
def imported(data_dir: Path):
    return Importer().run(REAL_DELIVERY, note="P0 acceptance")


def test_the_delivery_imports_completely(imported) -> None:
    assert imported.found == 31
    assert imported.imported == 31
    assert imported.duplicates_skipped == 0
    assert imported.quarantined == 0
    assert imported.reconciles


def test_every_country_is_resolved_from_the_number(imported) -> None:
    assert imported.by_country == pytest.approx(EXPECTED_COUNTRIES) or (
        imported.by_country == EXPECTED_COUNTRIES
    )
    with session_scope() as session:
        ambiguous = session.scalars(
            select(Account).where(Account.country_source == CountrySource.AMBIGUOUS)
        ).all()
        assert ambiguous == []


def test_nothing_arrives_sellable(imported) -> None:
    """B3: only a proved sign-in promotes an account, and that is P1."""
    with session_scope() as session:
        states = {a.availability for a in session.scalars(select(Account)).all()}
        assert states == {Availability.UNVERIFIED}


def test_the_fixture_folder_is_all_duplicates_and_orphans(imported) -> None:
    """The operator's deliberately messy sample: 3 pairs + 2 orphans, all already held."""
    report = Importer().run(REAL_FIXTURE, note="P0 fixture")

    assert report.found == 5
    assert report.imported == 0
    assert report.duplicates_skipped == 3
    assert report.quarantined == 2
    assert report.reconciles

    with session_scope() as session:
        open_items = session.scalars(
            select(QuarantineItem).where(QuarantineItem.resolved_at.is_(None))
        ).all()
        assert {i.reason.value for i in open_items} == {"orphan_session", "orphan_sidecar"}
        assert len(session.scalars(select(Account)).all()) == 31


def test_the_inventory_summary_matches(imported) -> None:
    Importer().run(REAL_FIXTURE)
    with session_scope() as session:
        summary = stats(session)

    assert summary["total"] == 31
    assert summary["by_availability"] == {"unverified": 31}
    assert summary["twofa_gap"] == 0  # V1: twoFA is empty on all 31
    assert summary["country_ambiguous"] == 0
    assert summary["open_quarantine"] == 2
    assert summary["imports"] == 2
