"""*Close* and *Open profile folder* act on an account, never on a string.

``POST /tglab/close`` and ``/tglab/open-profile-folder`` took any ``phone``;
``softwares.portable_profile`` only stripped a ``+``, and ``prune_portable_cache`` removes
folders under that path — so ``{"phone": ".."}`` reached the data folder itself. Now the profile
path is digits or a refusal, and both routes look the account up the way ``prepare_*`` does:
the folder is named after the row, never the request.
"""

from __future__ import annotations

import pytest
from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_tglab_opens_in_one_click import EXIT, PHONE

from app.server.domain.errors import NotFoundError, ValidationError
from app.server.services import exit_bridge, softwares, tglab_prepare


@pytest.mark.parametrize("phone", ["..", "../x", "15551230001/..", "", "+", "abc", "1555 123"])
def test_a_profile_path_is_digits_or_a_refusal(phone):
    with pytest.raises(ValidationError):
        softwares.portable_profile(phone)
    with pytest.raises(ValidationError):
        softwares.prune_portable_cache(phone)


def test_a_number_with_a_plus_or_spaces_round_it_is_still_the_accounts():
    assert softwares.portable_profile(" +15551230001 ").name == "15551230001"


def test_close_refuses_what_is_not_an_account(monkeypatch):
    monkeypatch.setattr(softwares, "close_portable", lambda phone: pytest.fail(f"closed {phone!r}"))
    for phone in ("..", "+1", "19999999999"):
        with pytest.raises(NotFoundError):
            tglab_prepare.close(phone)


def test_close_works_on_the_row_not_the_request(monkeypatch):
    _write_sidecar(PHONE, EXIT)
    closed: list[str] = []
    monkeypatch.setattr(
        softwares,
        "close_portable",
        lambda phone: closed.append(phone) or {"closed": 0, "message": ""},
    )

    tglab_prepare.close(f" +{PHONE} ")

    assert closed == [PHONE]
    assert exit_bridge.status(PHONE)["portable"]["running"] is False


def test_the_profile_folder_opens_for_an_account_only(monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(
        softwares, "open_isolated_folder", lambda phone: opened.append(phone) or {"ok": True}
    )
    with pytest.raises(NotFoundError):
        tglab_prepare.open_profile_folder("..")
    assert opened == []

    _write_sidecar(PHONE, EXIT)
    tglab_prepare.open_profile_folder(f"+{PHONE}")
    assert opened == [PHONE]


def test_the_routes_go_through_the_lookup():
    """The route modules call the looked-up service, not the raw folder opener."""
    import inspect

    from app.server.api.routes import tglab as routes

    source = inspect.getsource(routes)
    assert "tglab_prepare.open_profile_folder(payload.phone)" in source
    assert "softwares.open_isolated_folder(" not in source
    assert "tglab_prepare.close(payload.phone)" in source
