"""The pre-scan says which pairs carry a cloud password, before anything is copied.

The sidecar has always known — ``twoFA`` carries the password, ``twofa_protected`` (§233) says
one stands without handing it over — and the preview read the file for every other fact and
said nothing about this one. Since **D84** a protected number spends about a week in 2FA
Waiting after verification; a week is worth knowing about at the Review step, where the
count of what enters stock is decided, rather than reading it off a tab afterwards.
"""

from __future__ import annotations

from pathlib import Path

from app.server.services.importing import preview
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
HELD = "2385912118"  # +238 Cape Verde
PROTECTED = "34643850914"  # +34 Spain
PLAIN = "963992400915"  # +963 Syria


def _delivery(tmp_path: Path) -> Path:
    source = tmp_path / "delivery"
    make_pair(source, HELD, twoFA="hunter2")
    make_pair(source, PROTECTED, twoFA="", twofa_protected=True)
    make_pair(source, PLAIN)
    return source


def test_each_pair_says_what_the_sidecar_knows(data_dir: Path, tmp_path: Path) -> None:
    report = preview(_delivery(tmp_path), check_proxies=False)

    by_phone = {item.phone: item.twofa_state for item in report.items}
    assert by_phone == {HELD: "held", PROTECTED: "protected", PLAIN: None}
    assert (report.twofa_held, report.twofa_protected) == (1, 1)
    assert all(item.status == "new" for item in report.items)


def test_the_password_itself_never_leaves_the_server(client, tmp_path: Path) -> None:
    """The word, never the secret (**I7**): the route carries the three-valued state and the
    counts, and the string ``hunter2`` appears nowhere in the answer."""
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(_delivery(tmp_path)), "check_proxies": False},
        headers=CSRF,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["twofa_held"] == 1 and body["twofa_protected"] == 1
    assert sorted(item["twofa_state"] or "none" for item in body["items"]) == [
        "held",
        "none",
        "protected",
    ]
    assert '"twofa"' not in response.text, "I7 forbids a response field named twofa"
    assert "hunter2" not in response.text
