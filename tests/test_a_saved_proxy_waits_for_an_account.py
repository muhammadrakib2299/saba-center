"""A proxy the operator saves is kept for the accounts that need one (*Connects → Proxy*).

Asked for on 2026-10-07: the sidebar's *Telegram accounts* became **Connects**, with a second
tab, **Proxy**, where the operator types in an exit a provider handed over — type, host, port,
username, password — tests it, and saves it. The decisions behind it are the operator's:

* **a saved proxy is a pool entry for imported accounts.** It is tested before it is kept,
  checked by the hourly sweep like every other exit, offered by name in *Change proxy*, and
  **never retired for carrying nothing** — waiting for an account is what it is for;
* the operator's own connected accounts are untouched by any of it: they connect from this
  machine's own address, as before;
* the exits list moved from Activity → Exits into the Proxy tab, and so do the bell's links.

A spare that carries no account can neither raise an outage nor hide one. The breaker and the
bell judge the exits accounts dial through, so a healthy spare beside a dead exit in use is
still every account down — and a dead spare is a red row on the Proxy tab, not an alarm.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.states import Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Proxy, Task
from app.server.services import inventory, notifications
from app.server.services import proxies as proxy_service
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

HEADERS = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"

#: What the operator types into the *Add a proxy* form, box by box.
TYPED = {
    "kind": "socks5",
    "host": "gate.example.net",
    "port": 1080,
    "username": "user7",
    "password": "s3cret-pass",
}


def _unlock(client: TestClient) -> TestClient:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture()
def dialled(monkeypatch) -> list[ProxyValue]:
    """Telegram answers through every exit, and every dial is written down."""
    seen: list[ProxyValue] = []

    def reachable(value, *, timeout_s=0.0):
        seen.append(value)
        return proxy_service.ProxyProbe(
            True, "reachable", "reached Telegram through the exit in 42 ms", 42
        )

    monkeypatch.setattr(proxy_service, "probe", reachable)
    return seen


def _refused(monkeypatch) -> list[ProxyValue]:
    """The exit answers, and turns the credentials away."""
    seen: list[ProxyValue] = []

    def rejected(value, *, timeout_s=0.0):
        seen.append(value)
        return proxy_service.ProxyProbe(
            False, "auth_failed", "the exit rejected the credentials: bad password"
        )

    monkeypatch.setattr(proxy_service, "probe", rejected)
    return seen


def _save(client: TestClient, **overrides):
    return client.post("/api/v1/proxies", json={**TYPED, **overrides}, headers=HEADERS)


def _listed(client: TestClient) -> list[dict]:
    response = client.get("/api/v1/proxies")
    assert response.status_code == 200, response.text
    return response.json()


# --- tested, before anything is kept ----------------------------------------------------


def test_a_typed_proxy_is_tested_without_being_kept(client, dialled):
    _unlock(client)
    response = client.post("/api/v1/proxies/test", json=TYPED, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "ok": True,
        "code": "reachable",
        "detail": "reached Telegram through the exit in 42 ms",
        "ms": 42,
    }
    [value] = dialled
    assert (value.kind, value.host, value.port, value.username, value.password) == (
        "socks5",
        "gate.example.net",
        1080,
        "user7",
        "s3cret-pass",
    )
    with session_scope() as session:
        assert session.scalars(select(Proxy)).all() == [], "a test keeps nothing"


def test_a_failed_test_says_what_the_exit_answered(client, monkeypatch):
    _refused(monkeypatch)
    _unlock(client)
    response = client.post("/api/v1/proxies/test", json=TYPED, headers=HEADERS)

    assert response.status_code == 200, "a test that failed is still an answer"
    body = response.json()
    assert (body["ok"], body["code"]) == (False, "auth_failed")
    assert "rejected the credentials" in body["detail"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"host": ""},
        {"host": "socks5://gate.example.net"},
        {"host": "gate.example.net:1080"},
        {"host": "gate example.net"},
        {"port": 0},
        {"port": 70000},
        {"kind": "wireguard"},
        {"password": ""},
        {"username": "", "password": "s3cret-pass"},
    ],
    ids=[
        "no-host",
        "a-scheme",
        "a-port-in-the-host",
        "a-space",
        "port-0",
        "port-70000",
        "unknown-transport",
        "username-alone",
        "password-alone",
    ],
)
def test_a_proxy_that_is_not_an_exit_is_refused_before_anything_dials(client, dialled, overrides):
    """An exit assembled out of a typo is an account that stops signing in for a reason nobody
    can see — the rule `parse_line` already keeps for a pasted line, kept for the boxes too."""
    _unlock(client)
    for path in ("/api/v1/proxies/test", "/api/v1/proxies"):
        response = client.post(path, json={**TYPED, **overrides}, headers=HEADERS)
        assert response.status_code == 422, (path, response.text)
    assert dialled == []
    with session_scope() as session:
        assert session.scalars(select(Proxy)).all() == []


# --- saved -------------------------------------------------------------------------------


def test_saving_tests_it_first_and_keeps_it_ready(client, dialled):
    _unlock(client)
    response = _save(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["saved"] is True
    assert (body["kind"], body["host"], body["port"]) == ("socks5", "gate.example.net", 1080)
    assert body["has_credentials"] is True
    assert (body["health"], body["last_code"]) == ("ok", "reachable"), (
        "it arrives checked, not `unknown`"
    )
    assert body["accounts"] == 0
    assert "s3cret-pass" not in response.text, "the password never comes back"
    assert len(dialled) == 1, "tested once, before it was kept"

    [listed] = _listed(client)
    assert (listed["id"], listed["saved"]) == (body["id"], True)

    with session_scope() as session:
        row = session.get(Proxy, body["id"])
        assert row.saved_at is not None and row.retired_at is None
        # Sealed the way every other exit's password is.
        assert row.password_enc is not None and b"s3cret-pass" not in row.password_enc
        event = session.scalars(select(AuditEvent).where(AuditEvent.action == "proxy.saved")).one()
        assert (event.entity_type, event.entity_id) == ("proxy", str(row.id))
        assert "s3cret-pass" not in str(event.after)


def test_a_proxy_telegram_cannot_be_reached_through_is_not_saved(client, monkeypatch):
    """A saved proxy is one the operator will hand to accounts without looking again."""
    _refused(monkeypatch)
    _unlock(client)
    response = _save(client)

    assert response.status_code == 422, response.text
    assert "rejected the credentials" in response.json()["detail"]
    with session_scope() as session:
        assert session.scalars(select(Proxy)).all() == []


def test_a_proxy_without_credentials_is_saved_as_one(client, dialled):
    _unlock(client)
    body = _save(client, username=None, password=None).json()

    assert body["saved"] is True and body["has_credentials"] is False
    [value] = dialled
    assert (value.username, value.password) == (None, None)


def test_saving_the_same_proxy_twice_keeps_one(client, dialled):
    _unlock(client)
    first = _save(client).json()
    second = _save(client).json()

    assert second["id"] == first["id"]
    assert len(_listed(client)) == 1
    with session_scope() as session:
        saved = session.scalars(select(AuditEvent).where(AuditEvent.action == "proxy.saved"))
        assert len(saved.all()) == 1, "saved once; the second press only re-tested it"


def test_saving_an_exit_that_was_retired_brings_the_same_row_back(client, dialled):
    """The identity is the exit's, so a retired row with the same credential is this proxy."""
    _unlock(client)
    with session_scope() as session:
        old = proxy_service.get_or_create(
            session,
            ProxyValue(
                kind="socks5",
                host="gate.example.net",
                port=1080,
                username="user7",
                password="s3cret-pass",
            ),
        )
        old_id = old.id
        proxy_service.retire_unused(session)
        assert old.retired_at is not None

    body = _save(client).json()

    assert body["id"] == old_id, "the same row, not a second one"
    with session_scope() as session:
        row = session.get(Proxy, old_id)
        assert row.retired_at is None and row.saved_at is not None


# --- kept, whatever it carries ---------------------------------------------------------


def test_a_saved_proxy_is_never_retired_for_carrying_nothing(client, dialled):
    _unlock(client)
    saved_id = _save(client).json()["id"]
    with session_scope() as session:
        leftover = Proxy(
            kind="socks5", host="old.example.net", port=1000, credential_fingerprint="fp-old"
        )
        session.add(leftover)
        session.flush()
        leftover_id = leftover.id

    with session_scope() as session:
        assert proxy_service.retire_unused(session) == (1, 0)

    with session_scope() as session:
        assert session.get(Proxy, saved_id).retired_at is None, (
            "waiting for an account is what it is for"
        )
        assert session.get(Proxy, leftover_id).retired_at is not None, "a leftover still leaves"
    assert [row["id"] for row in _listed(client)] == [saved_id]


def test_the_hourly_job_checks_a_saved_proxy(client, dialled):
    from app.server import worker

    _unlock(client)
    saved_id = _save(client).json()["id"]
    dialled.clear()

    result = worker._check_proxies({})

    assert (result["retired"], result["checked"]) == (0, 1)
    assert [value.host for value in dialled] == ["gate.example.net"]
    with session_scope() as session:
        assert session.get(Proxy, saved_id).retired_at is None


# --- picked in *Change proxy* -----------------------------------------------------------


def test_change_proxy_can_pick_a_saved_one(client, selling_world, dialled):
    _unlock(client)
    saved_id = _save(client).json()["id"]

    response = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/exit", json={"proxy_id": saved_id}, headers=HEADERS
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["proxy"]["id"] == saved_id
    assert body["verify_task_id"] is not None, "a sign-in through it is what proves it"
    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).proxy_id == saved_id
        assert session.get(Proxy, saved_id).saved_at is not None, "still saved, now carrying one"
        event = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "account.exit_set")
        ).one()
        assert event.after["proxy_id"] == saved_id
    [listed] = [row for row in _listed(client) if row["id"] == saved_id]
    assert listed["accounts"] == 1


def _verifications() -> list[str]:
    with session_scope() as session:
        rows = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
        return [row.payload["phone"] for row in rows]


def test_a_saved_proxy_reaches_a_whole_selection(client, selling_world, dialled):
    _unlock(client)
    saved_id = _save(client).json()["id"]
    before = _verifications()

    response = client.post(
        "/api/v1/accounts/bulk",
        json={"action": "set_exit", "phones": [SELL_PHONE], "proxy_id": saved_id},
        headers=HEADERS,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "set_exit", "changed": 1, "skipped": []}
    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).proxy_id == saved_id
    assert _verifications() == [*before, SELL_PHONE], "each is proved through it"


def _exit_of(phone: str) -> int | None:
    with session_scope() as session:
        return inventory.get_account(session, phone).proxy_id


def test_an_id_that_is_not_a_saved_proxy_changes_nothing(client, selling_world, dialled):
    """The sidecar's own exit has an id too, and it is not on the list the dialog offers."""
    _unlock(client)
    sidecar_exit = _exit_of(SELL_PHONE)
    assert sidecar_exit is not None, "the import gave the account its sidecar's exit"

    for proxy_id in (sidecar_exit, 424242):
        response = client.post(
            f"/api/v1/accounts/{SELL_PHONE}/exit", json={"proxy_id": proxy_id}, headers=HEADERS
        )
        assert response.status_code == 422, response.text
        assert "saved" in response.json()["detail"]
    assert _exit_of(SELL_PHONE) == sidecar_exit


@pytest.mark.parametrize(
    "payload",
    [{}, {"line": "gate.example.net:1080", "proxy_id": 1}],
    ids=["neither", "both"],
)
def test_change_proxy_takes_a_line_or_a_saved_proxy_and_never_both(
    client, selling_world, dialled, payload
):
    _unlock(client)
    before = _exit_of(SELL_PHONE)
    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/exit", json=payload, headers=HEADERS)

    assert response.status_code == 422, response.text
    assert _exit_of(SELL_PHONE) == before


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "set_exit", "line": "gate.example.net:1080", "proxy_id": 1},
        {"action": "hold", "proxy_id": 1},
    ],
    ids=["both", "not-set_exit"],
)
def test_the_bulk_form_keeps_the_same_rule(client, selling_world, dialled, payload):
    _unlock(client)
    response = client.post(
        "/api/v1/accounts/bulk", json={**payload, "phones": [SELL_PHONE]}, headers=HEADERS
    )
    assert response.status_code == 422, response.text


# --- removed ------------------------------------------------------------------------------


def test_removing_a_saved_proxy_takes_it_off_the_list_and_keeps_the_row(client, dialled):
    _unlock(client)
    saved_id = _save(client).json()["id"]

    response = client.delete(f"/api/v1/proxies/{saved_id}", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert _listed(client) == []
    with session_scope() as session:
        row = session.get(Proxy, saved_id)
        assert row is not None, "retired, not deleted: it holds a sealed credential"
        assert row.retired_at is not None and row.saved_at is None
        event = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "proxy.removed")
        ).one()
        assert event.entity_id == str(saved_id)


def test_a_proxy_an_account_still_dials_through_is_not_removed(client, selling_world, dialled):
    """Removing it would not stop those dials — it would only hide them."""
    _unlock(client)
    saved_id = _save(client).json()["id"]
    client.post(f"/api/v1/accounts/{SELL_PHONE}/exit", json={"proxy_id": saved_id}, headers=HEADERS)

    response = client.delete(f"/api/v1/proxies/{saved_id}", headers=HEADERS)

    assert response.status_code == 409, response.text
    assert "1 account" in response.json()["detail"]
    with session_scope() as session:
        row = session.get(Proxy, saved_id)
        assert row.saved_at is not None and row.retired_at is None


def test_removing_a_proxy_that_is_not_there_is_a_404(client, dialled):
    _unlock(client)
    assert client.delete("/api/v1/proxies/424242", headers=HEADERS).status_code == 404


# --- who may --------------------------------------------------------------------------------


def test_only_a_role_that_manages_settings_keeps_proxies(client, dialled):
    """Testing, saving and removing sit with *Check now* on the same key: they are the
    installation's configuration, not one account's."""
    _unlock(client)
    claimed = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": "Keeper-Pass-2026-x1",
        },
        headers=HEADERS,
    )
    assert claimed.status_code == 200, claimed.text
    created = client.post(
        "/api/v1/users",
        json={
            "username": "stock",
            "email": "stock@example.com",
            "password": "Keeper-Warehouse-2026-x9",
            "role": "member",
            "must_change_password": False,
            "extra_permissions": ["inventory.write"],
        },
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    member = TestClient(client.app, base_url=BASE)
    signed_in = member.post(
        "/api/v1/auth/login",
        json={"identifier": "stock", "password": "Keeper-Warehouse-2026-x9"},
        headers=HEADERS,
    )
    assert signed_in.status_code == 200, signed_in.text

    for method, path in (
        ("post", "/api/v1/proxies/test"),
        ("post", "/api/v1/proxies"),
        ("delete", "/api/v1/proxies/1"),
    ):
        kwargs = {"json": TYPED} if method == "post" else {}
        response = getattr(member, method)(path, headers=HEADERS, **kwargs)
        assert response.status_code == 403, (path, response.text)
    assert dialled == [], "nothing dialled on a refused request"


# --- a spare neither raises an outage nor hides one -----------------------------------------

_n = itertools.count(1)


def _exit(session, health: str, *, saved: bool = False, carrying: bool = False) -> Proxy:
    row = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=2000 + next(_n),
        credential_fingerprint=f"fp{next(_n)}",
        health=health,
        # Checked just now: staleness is a separate complaint, and not this file's.
        last_check_at=utcnow(),
        saved_at=utcnow() if saved else None,
    )
    session.add(row)
    session.flush()
    if carrying:
        phone = f"5842411{next(_n):04d}"
        session.add(
            Account(
                phone=phone,
                vault_path=f"data/vault/accounts/{phone}",
                availability=Availability.SELLABLE,
                proxy_id=row.id,
            )
        )
        session.flush()
    return row


def _notices(session) -> dict[str, dict]:
    return {notice["key"]: notice for notice in notifications.collect(session)}


def test_a_healthy_spare_does_not_hide_an_outage(data_dir):
    """Every account's exit is down. The spare on the shelf carries none of them."""
    with session_scope() as session:
        _exit(session, "dead", carrying=True)
        _exit(session, "ok", saved=True)

        blocked, why = proxy_service.breaker_open(session)
        notices = _notices(session)

    assert blocked is True, why
    assert "(1)" in why, why
    assert notices["dead_exits"]["severity"] == "critical"
    assert "1 of 1" in notices["dead_exits"]["detail"]


def test_a_dead_spare_does_not_raise_one(data_dir):
    with session_scope() as session:
        _exit(session, "ok", carrying=True)
        _exit(session, "dead", saved=True)

        blocked, why = proxy_service.breaker_open(session)
        notices = _notices(session)

    assert (blocked, why) == (False, "")
    assert "dead_exits" not in notices


def test_an_untested_spare_does_not_raise_one(data_dir):
    with session_scope() as session:
        _exit(session, "ok", carrying=True)
        _exit(session, "unknown", saved=True)

        assert proxy_service.breaker_open(session) == (False, "")
        assert "unproven_exits" not in _notices(session)


def test_a_saved_proxy_an_account_dials_through_counts_like_any_other(data_dir):
    with session_scope() as session:
        _exit(session, "dead", saved=True, carrying=True)

        blocked, _ = proxy_service.breaker_open(session)
        notices = _notices(session)

    assert blocked is True
    assert notices["dead_exits"]["severity"] == "critical"


def test_the_exit_notices_lead_to_the_proxy_tab(data_dir):
    """The list moved from Activity → Exits to *Connects → Proxy*; the bell follows it."""
    with session_scope() as session:
        _exit(session, "dead", carrying=True)
        _exit(session, "unknown", carrying=True)
        notices = _notices(session)

    assert notices["dead_exits"]["to"] == "/profile?tab=proxy"
    assert notices["unproven_exits"]["to"] == "/profile?tab=proxy"


# --- a provider's line, pasted -----------------------------------------------------------------

PROXY_LINE_TS = Path(__file__).resolve().parents[1] / "app/web/src/features/profile/proxyLine.ts"

#: What the *Add a proxy* form makes of a line pasted into *Host*: every box, or nothing.
PASTED = {
    "gate.example.net:1080": (None, "gate.example.net", 1080, None, None),
    " gate.example.net:1080:user7:s3cret ": ("gate.example.net", 1080, "user7", "s3cret"),
    "user7:s3cret@gate.example.net:1080": ("gate.example.net", 1080, "user7", "s3cret"),
    "socks5://user7:s3cret@gate.example.net:1080": ("socks5", "gate.example.net", 1080),
    "socks5h://user7:p%40ss@gate.example.net:1080": ("socks5", "p@ss"),
    "http://gate.example.net:8080/": ("http", "gate.example.net", 8080, None, None),
    "socks4://gate.example.net:1080": ("socks4", "gate.example.net", 1080),
    # Nothing is guessed: each of these lands in the box as typed.
    "gate.example.net": None,
    "gate.example.net:port": None,
    "gate.example.net:1080:user7": None,
    "gate.example.net:1080:user7:s3cret:extra": None,
    "gate.example.net:70000": None,
    "ftp://gate.example.net:21": None,
    "gate.example.net:1080:user7:": None,
    "two words:1080": None,
    "": None,
}


def test_a_pasted_line_fills_every_box_or_none(tmp_path):
    """The browser's reader, under Node, and the server's own rules over what it read.

    The colon-separated shapes are exactly the two `parse_line` accepts, so a paste the form
    fills in is one the server will take — and one it would refuse is left as typed for the
    refusal to explain.
    """
    from tests.conftest import run_typescript

    lines = list(PASTED)
    read = run_typescript(
        PROXY_LINE_TS, "input.map((line) => mod.readProxyLine(line))", lines, tmp_path
    )
    for line, got in zip(lines, read, strict=True):
        expected = PASTED[line]
        if expected is None:
            assert got is None, (line, got)
            continue
        assert got is not None, line
        fields = (got["kind"], got["host"], got["port"], got["username"], got["password"])
        for part in expected:
            assert part in fields, (line, part, got)
        # Whatever the form fills in, the server accepts as it stands.
        proxy_service.typed_exit(
            kind=got["kind"] or "socks5",
            host=got["host"],
            port=got["port"],
            username=got["username"],
            password=got["password"],
        )
    # And the plain shapes read exactly as `parse_line` reads them.
    for line in ("gate.example.net:1080", " gate.example.net:1080:user7:s3cret "):
        got = read[lines.index(line)]
        value = proxy_service.parse_line(line, kind="socks5")
        assert (got["host"], got["port"], got["username"], got["password"]) == (
            value.host,
            value.port,
            value.username,
            value.password,
        )
