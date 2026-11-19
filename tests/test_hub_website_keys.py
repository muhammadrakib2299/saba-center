"""H-11: the website's public keys -- fetched, kept, refreshed, and never guessed (D184).

A fake clock and a fetch that counts: what is fetched when is the whole point.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys, parse_key_set
from tests.hub_fakes import Website


class Published:
    """The website's key set document, and how many times it was fetched."""

    def __init__(self, *websites: Website) -> None:
        self.document: Any = {"keys": [website.jwk() for website in websites]}
        self.fetches = 0
        self.down = False

    def __call__(self) -> Any:
        self.fetches += 1
        if self.down:
            raise ConnectionError("the website does not answer")
        return self.document


@pytest.fixture
def clock() -> list[float]:
    return [1000.0]


def keys_for(published: Published, clock: list[float], **settings: float) -> WebsiteKeys:
    values = {"cache_seconds": 300, "refetch_seconds": 30, "stale_grace_seconds": 3600} | settings
    return WebsiteKeys(published, clock=lambda: clock[0], **values)


def test_the_set_is_fetched_once_and_kept(clock: list[float]) -> None:
    website = Website()
    published = Published(website)
    keys = keys_for(published, clock)

    for _ in range(5):
        keys.key_for(website.kid)
        clock[0] += 10

    assert published.fetches == 1


def test_the_set_is_fetched_again_when_its_time_is_up(clock: list[float]) -> None:
    website = Website()
    published = Published(website)
    keys = keys_for(published, clock)
    keys.key_for(website.kid)

    clock[0] += 300
    keys.key_for(website.kid)

    assert published.fetches == 2


def test_made_up_key_ids_cannot_make_the_hub_hammer_the_website(clock: list[float]) -> None:
    website = Website()
    published = Published(website)
    keys = keys_for(published, clock)
    keys.key_for(website.kid)

    for attempt in range(50):
        with pytest.raises(Refused, match="does not publish"):
            keys.key_for(f"made-up-{attempt}")
        clock[0] += 1

    # One early fetch every 30 seconds at most, over 50 seconds: the first one, and one more.
    assert published.fetches <= 3


def test_a_short_outage_of_the_website_does_not_stop_the_desktops(clock: list[float]) -> None:
    website = Website()
    published = Published(website)
    keys = keys_for(published, clock)
    keys.key_for(website.kid)
    published.down = True

    clock[0] += 300 + 1800  # past its time, within the grace

    assert keys.key_for(website.kid) is not None


def test_a_key_set_nobody_has_confirmed_for_too_long_is_not_trusted(clock: list[float]) -> None:
    website = Website()
    published = Published(website)
    keys = keys_for(published, clock)
    keys.key_for(website.kid)
    published.down = True

    clock[0] += 300 + 3600 + 1

    with pytest.raises(Refused, match="too old"):
        keys.key_for(website.kid)


def test_with_no_key_set_at_all_nothing_is_accepted(clock: list[float]) -> None:
    published = Published(Website())
    published.down = True

    with pytest.raises(Refused, match="could not be fetched"):
        keys_for(published, clock).key_for("any")


def test_a_withdrawn_key_stops_working_at_the_next_fetch(clock: list[float]) -> None:
    old, new = Website(), Website()
    published = Published(new, old)
    keys = keys_for(published, clock)
    keys.key_for(old.kid)

    published.document = {"keys": [new.jwk()]}
    clock[0] += 300

    with pytest.raises(Refused, match="does not publish"):
        keys.key_for(old.kid)


@pytest.mark.parametrize("kid", [None, "", 7])
def test_a_token_that_names_no_key_is_refused_before_anything_is_fetched(
    clock: list[float], kid: Any
) -> None:
    published = Published(Website())

    with pytest.raises(Refused, match="names no key"):
        keys_for(published, clock).key_for(kid)
    assert published.fetches == 0


def test_only_ed25519_signing_keys_are_taken_from_the_set() -> None:
    good = Website()
    private_by_mistake = Website().jwk() | {"d": "c2VjcmV0"}
    document = {
        "keys": [
            good.jwk(),
            private_by_mistake,
            Website().jwk() | {"use": "enc"},
            Website().jwk() | {"alg": "HS256"},
            {"kty": "EC", "crv": "P-256", "x": "AA", "y": "AA", "kid": "ec"},
            {"kty": "OKP", "crv": "Ed25519", "x": "AA"},  # no kid
            "not a key",
        ]
    }

    assert list(parse_key_set(document)) == [good.kid]


@pytest.mark.parametrize("document", [None, [], {}, {"keys": "x"}, {"keys": []}])
def test_what_is_not_a_key_set_is_not_one(document: Any) -> None:
    with pytest.raises(ValueError):
        parse_key_set(document)
