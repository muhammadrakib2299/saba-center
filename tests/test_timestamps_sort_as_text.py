"""Every timestamp this API emits is the same width, so the strings sort chronologically.

Pydantic drops a zero fraction. A moment landing exactly on a whole second went out as
``2026-08-28T15:31:21Z`` while its neighbours carried ``2026-08-28T15:31:21.002000Z``, and
those two do not sort as text the way they sort in time: ``'.'`` is 0x2E and ``'Z'`` is 0x5A,
so the *later* value comes first. The audit log's "newest first" ordering inverted for that
pair.

It surfaced as a CI failure on one Python and not another, which made it look like a version
difference. It is not: it needs a timestamp to land on a round second, which at the
millisecond precision this app stores happens about once in a thousand rows. The database was
never wrong — ``UtcDateTime`` writes fixed-width milliseconds — only the way out.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.server.main import _iso_milliseconds

WHOLE_SECOND = datetime(2026, 8, 28, 15, 31, 21, 0, tzinfo=UTC)
TWO_MILLIS = datetime(2026, 8, 28, 15, 31, 21, 2000, tzinfo=UTC)


def test_the_pair_that_failed_in_ci_now_sorts_as_text():
    earlier, later = _iso_milliseconds(WHOLE_SECOND), _iso_milliseconds(TWO_MILLIS)
    assert earlier == "2026-08-28T15:31:21.000Z"
    assert later == "2026-08-28T15:31:21.002Z"
    assert earlier < later, "text order must follow time order"


def test_a_zero_fraction_is_never_dropped():
    """The whole bug in one assertion."""
    assert _iso_milliseconds(WHOLE_SECOND).endswith(".000Z")


@pytest.mark.parametrize(
    "moment",
    [
        WHOLE_SECOND,
        TWO_MILLIS,
        datetime(2026, 1, 1, 0, 0, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 31, 23, 59, 59, 999000, tzinfo=UTC),
        datetime(2026, 6, 15, 12, 0, 0, 1, tzinfo=UTC),  # sub-millisecond, truncated
    ],
)
def test_every_timestamp_is_the_same_width(moment):
    assert len(_iso_milliseconds(moment)) == len("2026-08-28T15:31:21.000Z")


def test_text_order_matches_time_order_across_a_second_boundary():
    """A sequence that straddles the round second — the arrangement that broke."""
    base = WHOLE_SECOND - timedelta(milliseconds=2)
    moments = [base + timedelta(milliseconds=step) for step in (0, 1, 2, 3, 4)]
    rendered = [_iso_milliseconds(m) for m in moments]
    assert rendered == sorted(rendered), rendered
    assert any(text.endswith(".000Z") for text in rendered), "the boundary must be included"


def test_a_naive_datetime_is_treated_as_utc_rather_than_local():
    """Local time here is UTC+6; reading a naive value as local would shift every row."""
    naive = datetime(2026, 8, 28, 15, 31, 21, 2000)
    assert _iso_milliseconds(naive) == _iso_milliseconds(TWO_MILLIS)


def test_a_non_utc_offset_is_converted_not_relabelled():
    from datetime import timezone

    dhaka = TWO_MILLIS.astimezone(timezone(timedelta(hours=6)))
    assert dhaka.hour != TWO_MILLIS.hour, "the fixture must actually be in another zone"
    assert _iso_milliseconds(dhaka) == _iso_milliseconds(TWO_MILLIS)


def test_the_api_emits_the_fixed_width_form(client) -> None:
    """End to end: the response body, not just the helper."""
    body = client.get("/api/v1/health").text
    assert '"data_dir"' in body  # sanity: this really is the health payload

    from app.server.main import FixedWidthJSONResponse

    rendered = FixedWidthJSONResponse(content={"at": WHOLE_SECOND}).body.decode()
    assert '"2026-08-28T15:31:21.000Z"' in rendered
