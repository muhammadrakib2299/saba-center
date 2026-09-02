"""The mini-app capture reader keeps the shape and drops the secret.

`scripts/read_miniapp_capture.py` exists so **[Q13]** can be answered from an observation rather
than a guess (**D20**). Its output is meant to be committed and reviewed — which is the whole
risk: a HAR of a Telegram mini app carries the `initData` blob, a bearer credential for that
session, alongside the numbers being sold and the operator's balance.

So the tool is only worth having if this holds. Every assertion below is about a value that must
*not* survive, and about the shape that must.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: The values planted in the capture. None may appear in the document.
INIT_DATA = (
    "query_id=AAHdF6IQAAAAAN0XohDhrOrc&user=%7B%22id%22%3A123%7D"
    "&auth_date=1724236800&hash=c4ca4238a0b923820dcc509a6f75849bc4ca4238a0b923820dcc509a"
)
BEARER = "eyJhbGciOiJIUzI1NiJ9.bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
PHONE = "+26879715419"
BALANCE = 1234


def _reader():
    spec = importlib.util.spec_from_file_location(
        "read_miniapp_capture", REPO / "scripts" / "read_miniapp_capture.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(when, method, url, status, *, headers=None, req=None, res=None, mime="application/json"):
    entry = {
        "startedDateTime": when,
        "request": {"method": method, "url": url, "headers": headers or [], "queryString": []},
        "response": {"status": status, "content": {"mimeType": mime}},
    }
    if req is not None:
        entry["request"]["postData"] = {"text": json.dumps(req)}
    if res is not None:
        entry["response"]["content"]["text"] = json.dumps(res)
    return entry


def _capture() -> dict:
    """One sale, as a browser would have recorded it."""
    return {
        "log": {
            "entries": [
                # Telegram's own traffic, and an analytics beacon. Neither is the protocol.
                _entry(
                    "2026-09-02T10:00:00Z",
                    "GET",
                    "https://web.telegram.org/k/app.js",
                    200,
                    mime="application/javascript",
                ),
                _entry(
                    "2026-09-02T10:01:03Z", "GET", "https://www.google-analytics.com/collect", 200
                ),
                _entry(
                    "2026-09-02T10:00:01Z",
                    "POST",
                    "https://api.newone.example/v1/auth/session",
                    200,
                    headers=[{"name": "X-Init-Data", "value": INIT_DATA}],
                    req={"initData": INIT_DATA},
                    res={"token": BEARER, "balance": BALANCE, "level": "gold"},
                ),
                _entry(
                    "2026-09-02T10:00:05Z",
                    "POST",
                    "https://api.newone.example/v1/orders",
                    201,
                    headers=[{"name": "Authorization", "value": f"Bearer {BEARER}"}],
                    req={"phone": PHONE, "country": "sz"},
                    res={"order_id": 8814, "status": "awaiting_code", "phone": PHONE},
                ),
                # Two ids, one endpoint.
                _entry(
                    "2026-09-02T10:00:31Z",
                    "GET",
                    "https://api.newone.example/v1/orders/8814/status",
                    200,
                    res={"order_id": 8814, "status": "verifying"},
                ),
                _entry(
                    "2026-09-02T10:01:02Z",
                    "GET",
                    "https://api.newone.example/v1/orders/9902/status",
                    200,
                    res={"order_id": 9902, "status": "paid"},
                ),
            ]
        }
    }


def _document() -> str:
    reader = _reader()
    result = reader.analyse(_capture(), host_filter=None)
    return reader.render(result, Path("newone.har"))


def test_no_planted_secret_survives() -> None:
    doc = _document()
    for secret, what in (
        (PHONE, "the number being sold"),
        (PHONE.lstrip("+"), "the number, unprefixed"),
        ("c4ca4238a0b923", "the initData signature"),
        ("query_id=AAHdF6IQ", "the initData query id"),
        (BEARER, "the bearer token"),
        ("eyJhbGciOiJIUzI1NiJ9", "the JWT header, on its own"),
        (str(BALANCE), "the balance"),
    ):
        assert secret not in doc, f"{what} survived into a document meant to be committed"


def test_the_shape_that_makes_an_adapter_writable_survives() -> None:
    doc = _document()
    # Endpoints, methods and the order they happened in.
    assert "POST /v1/auth/session" in doc
    assert "POST /v1/orders" in doc
    # Two order ids collapse to one endpoint, or the document lists a row per sale.
    assert "GET /v1/orders/{id}/status" in doc
    assert "8814" not in doc and "9902" not in doc

    # Payload keys, and types where a value cannot be shown.
    assert "phone" in doc and "country" in doc and "order_id" in doc
    assert "«int»" in doc, "a redacted number still has to declare that it is a number"

    # The enum values a rulebook is made of.
    for state in ("awaiting_code", "verifying", "paid", "sz", "gold"):
        assert state in doc, f"{state!r} is the kind of value a classifier needs"

    # Where the credential rides — the one thing an adapter must reproduce.
    assert "X-Init-Data" in doc
    assert "Authorization" in doc


def test_telegram_and_analytics_are_not_mistaken_for_the_backend() -> None:
    reader = _reader()
    calls = reader.analyse(_capture(), host_filter=None)["calls"]
    assert {c["host"] for c in calls} == {"api.newone.example"}
    assert len(calls) == 4


def test_an_empty_capture_says_so_instead_of_inventing_an_api() -> None:
    reader = _reader()
    har = {
        "log": {
            "entries": [
                _entry(
                    "2026-09-02T10:00:00Z",
                    "GET",
                    "https://web.telegram.org/k/app.js",
                    200,
                    mime="application/javascript",
                ),
            ]
        }
    }
    doc = reader.render(reader.analyse(har, host_filter=None), Path("empty.har"))
    assert "held no API calls" in doc
    assert "web.telegram.org" in doc, "the hosts it did see are how you find the right filter"


def test_a_har_can_never_be_committed() -> None:
    """The runbook promises this; the promise is worth a test.

    `.gitignore` keeps a capture out by accident, and `scan_secrets.py` keeps it out on purpose
    — a `git add -f` still hits the scanner in the pre-commit hook and in CI.
    """
    import re
    import subprocess

    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "capture.har"], cwd=REPO, capture_output=True
    )
    assert ignored.returncode == 0, ".gitignore must refuse a stray capture"

    scanner = (REPO / "scripts" / "scan_secrets.py").read_text(encoding="utf-8")
    rule = next(
        (line for line in scanner.splitlines() if ".har" in line and "re.compile" in line), ""
    )
    assert rule, "scan_secrets.py has no rule for a capture"
    pattern = re.search(r'r"([^"]+)"', rule)
    assert pattern and re.search(pattern.group(1), "newone.har")
