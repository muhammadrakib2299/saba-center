"""What every test gets without asking: a data folder of its own.

Without this, a test that reached ``get_settings()`` with no fixture of its own opened the
repository's real ``data/app.db``. The network tests did exactly that — every run left three
live API keys, a pending import task and an extracted delivery in the operator's data, and
one of them unlocked the vault with a dummy key while it was there.
"""

from __future__ import annotations

import pytest

from app.server.config import get_settings
from app.server.infra.db import reset_engine

#: Held here, not looked up at teardown: tests monkeypatch ``config.get_settings`` with a plain
#: function, and this fixture's teardown runs before monkeypatch puts the real one back.
_cached_settings = get_settings


@pytest.fixture(autouse=True)
def _throwaway_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TGSELL_DATA_DIR", str(tmp_path / "data"))
    _cached_settings.cache_clear()
    reset_engine()
    yield
    reset_engine()
    _cached_settings.cache_clear()
