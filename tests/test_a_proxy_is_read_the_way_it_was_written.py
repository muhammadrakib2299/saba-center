"""The exit in a sidecar is read as the registrator wrote it, and *no exit* is not a broken file.

Found on 2026-12-26 (``todo.md`` §52, 6). ``host:port:user:password`` was cut at a colon in the
password, and ``%3A`` in a ``socks5://`` address was kept as written: both then answered
*credentials rejected* about an exit that was good. *No proxy*, written as a row of nulls or of
empty words, sent the whole pair to quarantine; ``null``, ``""``, ``[]`` and ``{}`` did not. And
``[2, "", 0, ...]`` was kept as an exit with no address.
"""

from __future__ import annotations

import pytest

from app.server.domain.sidecar import SidecarError, parse_sidecar


def _proxy(value):
    return parse_sidecar({"phone": "19998887770", "proxy": value}).proxy


def test_a_colon_in_the_password_is_kept():
    exit_ = _proxy("proxy.example.com:1080:someone:pa:ss:word")
    assert (exit_.host, exit_.port) == ("proxy.example.com", 1080)
    assert (exit_.username, exit_.password) == ("someone", "pa:ss:word")


@pytest.mark.parametrize("scheme", ["socks5", "http"])
def test_an_address_is_read_as_an_address(scheme):
    exit_ = _proxy(f"{scheme}://some%40one:pa%3Ass%25@proxy.example.com:1080/")
    assert (exit_.kind, exit_.host, exit_.port) == (scheme, "proxy.example.com", 1080)
    assert (exit_.username, exit_.password) == ("some@one", "pa:ss%")


def test_a_percent_sign_outside_an_address_is_the_passwords_own():
    assert _proxy("proxy.example.com:1080:someone:pa%3Ass").password == "pa%3Ass"


@pytest.mark.parametrize(
    "nothing",
    [
        None,
        "",
        "   ",
        [],
        {},
        {"addr": None, "port": None},
        {"addr": "", "port": 0, "username": "", "password": ""},
        [None] * 6,
        ["socks5", "", "", True, "", ""],
        [2, "", 0, True, "", ""],
        ["", "", ""],
    ],
)
def test_no_proxy_is_no_proxy_however_it_is_written(nothing):
    assert _proxy(nothing) is None


@pytest.mark.parametrize(
    "half", [{"addr": "", "port": 1080}, {"addr": "proxy.example.com", "port": None}, [2, "", 1080]]
)
def test_half_an_exit_is_refused(half):
    with pytest.raises(SidecarError):
        _proxy(half)
