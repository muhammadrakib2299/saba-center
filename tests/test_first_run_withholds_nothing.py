"""Before a first-run record exists, the answer says nothing is withheld — because nothing is.

``_granted_names`` grants everything while no record exists; ``get_device_permissions``
reported an empty grant for the same state. The first-run screen adopted that as its
selection, so *Continue* saved ``[]`` and flipped the server from "nothing withheld" to
"everything withheld": Site Settings, imports and network info all 403 on a fresh install
whose operator pressed the one button.
"""

from __future__ import annotations

import pytest

from app.server.services.device_permissions import (
    ALL_CAPABILITY_NAMES,
    _granted_names,
    get_device_permissions,
    save_device_permissions,
)

pytestmark = pytest.mark.usefixtures("a_network")


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.server.services.device_permissions._get_storage_path",
        lambda: tmp_path / "device_permissions.json",
    )


def test_the_initial_answer_matches_what_is_enforced() -> None:
    record = get_device_permissions()
    assert record["completed"] is False
    assert record["all_access"] is True
    assert set(record["granted_permissions"]) == set(ALL_CAPABILITY_NAMES)
    assert record["granted_count"] == len(ALL_CAPABILITY_NAMES)
    assert _granted_names() == set(ALL_CAPABILITY_NAMES)


def test_saving_what_the_screen_shows_withholds_nothing() -> None:
    shown = get_device_permissions()
    saved = save_device_permissions(shown["granted_permissions"], shown["all_access"])
    assert saved["completed"] is True
    assert _granted_names() == set(ALL_CAPABILITY_NAMES)
