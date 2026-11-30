"""D255: the delivery page is the key's own address, and nothing for anybody else.

The owner, 2026-12-01: *"https://center.sabamobela.com/upload ... we need add more security ...
Using direct API keys in the urls, without api key if someone hit the urls Then nothing to
shows"*. ``/upload`` drew the page -- a form, the name Saba Center, the API it talks to -- for
anybody who typed the address. Now ``/upload/<key>`` draws it for a key that is live and may
deliver, and every other address under ``/upload`` answers the same bare 404: no page, no word
of what is behind it, whether the key was wrong, off, out of date or made for something else.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from app.server.infra.db import session_scope, utcnow
from app.server.infra.logging import NoCallbackQuery, address_for_the_log
from app.server.infra.models import ApiKey
from app.server.services import api_keys
from tests.the_site import REMOTE, site  # noqa: F401 -- the fixture

NOTHING = (404, "Not Found")


def mint(scopes: list[str] | None = None) -> str:
    with session_scope() as session:
        return api_keys.mint(session, name="partner", scopes=scopes or ["imports.run"]).token


def answer(response) -> tuple[int, str]:
    return response.status_code, response.text


def test_a_live_delivery_key_opens_its_page(site) -> None:  # noqa: F811
    token = mint()

    page = site.get(f"/upload/{token}", headers=REMOTE)

    assert page.status_code == 200
    assert "Deliver accounts" in page.text
    assert token not in page.text, "the page holds no key: its script reads the address"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    assert "noindex" in page.headers["x-robots-tag"]
    assert site.head(f"/upload/{token}", headers=REMOTE).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/upload",
        "/upload?key=tgs_abc_secret",
        "/upload/",
        "/upload/not-a-key",
        "/upload/tgs_abc_secret",
        "/upload/tgs_abc_secret/more",
        "/api/v1/imports/upload",
    ],
)
def test_an_upload_address_without_a_key_that_opens_it_shows_nothing(site, path) -> None:  # noqa: F811
    response = site.get(path, headers=REMOTE)

    assert answer(response) == NOTHING, path
    assert "Saba Center" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_a_key_that_is_right_but_does_not_deliver_shows_nothing(site) -> None:  # noqa: F811
    prices = mint(["prices.read"])
    wrong_secret = mint()[:-4] + "zzzz"

    assert answer(site.get(f"/upload/{prices}", headers=REMOTE)) == NOTHING
    assert answer(site.get(f"/upload/{wrong_secret}", headers=REMOTE)) == NOTHING


def test_a_key_turned_off_or_run_out_shows_nothing(site) -> None:  # noqa: F811
    revoked, expired = mint(), mint()
    with session_scope() as session:
        rows = {row.prefix: row for row in session.query(ApiKey).all()}
        rows[api_keys.parse(revoked)[0]].revoked_at = utcnow()
        rows[api_keys.parse(expired)[0]].expires_at = utcnow() - timedelta(minutes=1)

    assert answer(site.get(f"/upload/{revoked}", headers=REMOTE)) == NOTHING
    assert answer(site.get(f"/upload/{expired}", headers=REMOTE)) == NOTHING


def test_the_access_log_never_writes_a_key() -> None:
    """uvicorn writes every address it answers; this one is a key."""
    assert address_for_the_log("/upload/tgs_abc_secret") == "/upload/[redacted]"
    assert address_for_the_log("/upload?key=tgs_abc_secret") == "/upload?[redacted]"
    assert (
        address_for_the_log("/api/v1/imports/upload?key=x") == "/api/v1/imports/upload?[redacted]"
    )
    assert address_for_the_log("/api/v1/inventory?q=1") == "/api/v1/inventory?q=1"
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", "/upload/tgs_abc_secret", "1.1", 200),
        None,
    )
    assert NoCallbackQuery().filter(record)
    assert "tgs_abc_secret" not in record.getMessage()


def test_opening_the_page_is_not_a_use_of_the_key(site) -> None:  # noqa: F811
    """The page's first request to the API is the counted, rate-limited use: drawing the page
    wrote a row on every load, for anybody holding any key (the review of D255)."""
    token = mint()
    prefix = api_keys.parse(token)[0]

    for _ in range(3):
        assert site.get(f"/upload/{token}", headers=REMOTE).status_code == 200

    with session_scope() as session:
        row = session.query(ApiKey).filter(ApiKey.prefix == prefix).one()
        assert (row.calls or 0, row.last_used_at) == (0, None)


def test_a_database_that_will_not_answer_is_a_miss_and_logs_no_key(site, monkeypatch) -> None:  # noqa: F811
    token = mint()
    seen: list[dict] = []

    def unavailable(_token: str) -> None:
        raise RuntimeError("database is locked")

    from app.server import main as main_module

    monkeypatch.setattr(api_keys, "live_scopes", unavailable)
    monkeypatch.setattr(main_module.log, "warning", lambda event, **fields: seen.append(fields))

    assert answer(site.get(f"/upload/{token}", headers=REMOTE)) == NOTHING
    assert seen and all(token not in str(fields) for fields in seen)


def test_a_key_is_kept_out_of_the_log_wherever_an_address_carries_it() -> None:
    for path in [
        "//upload/tgs_abc123_s3cr3t-x",
        "/Upload/tgs_abc123_s3cr3t-x",
        "/anything?key=tgs_abc123_s3cr3t-x",
        "/upload%2Ftgs%5Fabc123%5Fs3cr3t",
    ]:
        assert "s3cr3t" not in address_for_the_log(path), path
