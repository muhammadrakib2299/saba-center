"""A request a program sends twice, with the same `Idempotency-Key`, is carried out once.

Review §7, item 3 (`docs/REVIEW-2026-11-11.md`), the third piece of *the base for programs*.
A program that asks for something and does not hear back — a dropped connection, a timeout,
its own restart — has one safe move with most of this API: ask again. For a read that is
free. For a change it is a second backup queued, a second adjustment booked, a second run
started: the program cannot tell *it did not happen* from *it happened and I missed the
answer*, and neither could the server.

So a caller may name its request (`Idempotency-Key: <anything it chooses>`), on any route
that changes something and needs a sign-in. For a day:

* the same name on the same request gets the **first answer again**, and nothing is done
  twice;
* the same name on a *different* request is refused — that is a bug in the caller, and
  quietly answering it with something else's result would hide it;
* a request that **failed** did nothing (its transaction was rolled back), so its name is
  free to be tried again;
* one caller's names are its own.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import IdempotencyKey, Task
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import idempotency, retention

LOCAL = {"x-requested-with": "tg-sell"}
SETTING = "/api/v1/settings/backup_keep"


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(name: str = "program", *scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name=name, scopes=list(scopes or ("settings.manage",))).token
    return {**LOCAL, "x-api-key": token}


def _named(headers: dict[str, str], name: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": name}


def _backups_queued() -> int:
    with session_scope() as session:
        return int(session.scalar(select(func.count(Task.id)).where(Task.kind == "backup")) or 0)


# ------------------------------------------------------------------ twice is once


def test_without_a_name_a_request_sent_twice_is_done_twice(client) -> None:
    """As it always was. Nothing changes for a caller that does not ask."""
    headers = _key()

    assert client.post("/api/v1/backup", headers=headers).status_code == 202
    assert client.post("/api/v1/backup", headers=headers).status_code == 202

    assert _backups_queued() == 2


def test_with_a_name_it_is_done_once_and_answered_the_same(client) -> None:
    headers = _named(_key(), "backup-2026-11-12")

    first = client.post("/api/v1/backup", headers=headers)
    again = client.post("/api/v1/backup", headers=headers)

    assert (first.status_code, again.status_code) == (202, 202)
    assert _backups_queued() == 1
    assert again.json() == first.json(), "the second answer is not the first one"
    assert again.headers["idempotency-replayed"] == "true"
    assert "idempotency-replayed" not in first.headers


def test_another_name_is_another_request(client) -> None:
    headers = _key()

    client.post("/api/v1/backup", headers=_named(headers, "one"))
    client.post("/api/v1/backup", headers=_named(headers, "two"))

    assert _backups_queued() == 2


def test_one_callers_names_are_its_own(client) -> None:
    """Two programs that both call their request `1` have not asked for the same thing —
    and neither is shown the other's answer."""
    client.post("/api/v1/backup", headers=_named(_key("first program"), "1"))
    client.post("/api/v1/backup", headers=_named(_key("second program"), "1"))

    assert _backups_queued() == 2


def test_a_read_takes_no_notice_of_a_name(client) -> None:
    headers = _named(_key(), "a-read")

    assert client.get("/api/v1/state", headers=headers).status_code == 200
    assert client.get("/api/v1/state", headers=headers).status_code == 200
    with session_scope() as session:
        assert session.scalar(select(func.count(IdempotencyKey.id))) == 0


# ------------------------------------------------------------------ the caller's mistakes


def test_the_same_name_on_a_different_request_is_refused(client) -> None:
    """A different body under one name is a bug in the caller. Answering it with the first
    request's result would hide the bug and lose the second change."""
    headers = _named(_key(), "keep-more-backups")

    first = client.put(SETTING, headers=headers, json={"value": 30})
    other_body = client.put(SETTING, headers=headers, json={"value": 31})
    other_route = client.post("/api/v1/backup", headers=headers)

    assert first.status_code == 200, first.text
    assert (other_body.status_code, other_route.status_code) == (422, 422)
    assert other_body.json()["code"] == "idempotency.key_reused"
    assert _backups_queued() == 0


def test_a_name_too_long_to_be_one_is_refused(client) -> None:
    answer = client.post("/api/v1/backup", headers=_named(_key(), "x" * 300))

    assert answer.status_code == 422
    assert answer.json()["code"] == "idempotency.bad_key"
    assert _backups_queued() == 0


# ------------------------------------------------------------------ what a failure leaves


def test_a_request_that_failed_leaves_its_name_free(client) -> None:
    """It did nothing — its transaction was rolled back — so trying again is safe, and a
    name that could never be used again would punish the caller for asking carefully."""
    headers = _named(_key(), "set-the-keep")

    refused = client.put(SETTING, headers=headers, json={"value": -5})
    assert refused.status_code in (400, 409, 422), refused.text

    # The same name, the same route — and now a value the app accepts. Not the same request:
    # the body differs. A failure leaves nothing behind to compare it with.
    accepted = client.put(SETTING, headers=headers, json={"value": 30})

    assert accepted.status_code == 200, accepted.text
    assert "idempotency-replayed" not in accepted.headers


def test_a_name_is_kept_for_a_day(client) -> None:
    headers = _named(_key(), "yesterday")
    client.post("/api/v1/backup", headers=headers)
    with session_scope() as session:
        session.execute(
            IdempotencyKey.__table__.update().values(created_at=utcnow() - timedelta(hours=25))
        )

    again = client.post("/api/v1/backup", headers=headers)

    assert again.status_code == 202 and "idempotency-replayed" not in again.headers
    assert _backups_queued() == 2


def test_the_daily_clean_up_forgets_old_names(client) -> None:
    client.post("/api/v1/backup", headers=_named(_key(), "old"))
    client.post("/api/v1/backup", headers=_named(_key("another"), "new"))
    with session_scope() as session:
        session.execute(
            IdempotencyKey.__table__.update()
            .where(IdempotencyKey.key == "old")
            .values(created_at=utcnow() - timedelta(hours=25))
        )

    retention.purge_due()

    with session_scope() as session:
        assert list(session.scalars(select(IdempotencyKey.key))) == ["new"]


# ------------------------------------------------------------------ the request in the middle


def _begin(name: str = "n", **changed):
    request = {
        "scope": "key-test",
        "key": name,
        "method": "POST",
        "path": "/api/v1/backup",
        "fingerprint": "f" * 64,
        **changed,
    }
    return idempotency.begin(**request)


@pytest.fixture
def schema():
    ensure_schema()


def test_a_second_copy_arriving_while_the_first_runs_is_told_to_wait(schema) -> None:
    """Not run beside it — that is the double the name exists to prevent — and not answered
    with a result that does not exist yet."""
    first = _begin()
    assert isinstance(first, idempotency.Reservation)

    with pytest.raises(idempotency.InProgress):
        _begin()


def test_a_request_that_died_with_the_app_did_nothing_and_can_be_sent_again(
    schema, monkeypatch
) -> None:
    """*Done* is written in the request's own transaction. A name still marked *started* by
    a process that is gone was never committed, so nothing it began took effect."""
    _begin()
    monkeypatch.setattr(idempotency, "BOOT", "the process after the restart")

    taken_over = _begin()

    assert isinstance(taken_over, idempotency.Reservation)


def test_done_is_written_with_the_change_or_not_at_all(schema) -> None:
    reservation = _begin()

    with pytest.raises(RuntimeError), session_scope() as session:
        idempotency.mark_done(session, reservation.id)
        raise RuntimeError("the change was rolled back")

    with session_scope() as session:
        assert session.get(IdempotencyKey, reservation.id).state == "started"


def test_a_change_that_was_made_is_not_made_again_even_if_its_answer_was_lost(schema) -> None:
    """The app stopped after the change was committed and before the answer was kept. The
    one thing that must not happen is the change happening twice."""
    reservation = _begin()
    with session_scope() as session:
        idempotency.mark_done(session, reservation.id)

    with pytest.raises(idempotency.AnswerNotKept):
        _begin()


def test_a_kept_answer_comes_back(schema) -> None:
    reservation = _begin()
    with session_scope() as session:
        idempotency.mark_done(session, reservation.id)
    idempotency.keep_answer(reservation.id, 202, "application/json", b'{"id": 7}')

    again = _begin()

    assert isinstance(again, idempotency.Replay)
    assert (again.status_code, again.body) == (202, b'{"id": 7}')


def test_an_answer_that_may_not_be_stored_is_not_kept_for_a_repeat(center_gateway) -> None:
    """A new recovery key is shown once and answered ``no-store``. Named, that request had its
    answer written into ``idempotency_keys``, the key in plain letters, for a day, and into every
    backup of that day (the security audit of 2026-12-26). It is done once all the same, and the
    repeat is told that its answer was not kept."""
    from app.server.services import auth

    ensure_schema()
    center_gateway.member("owner@example.test", "the-owner-passw0rd", display_name="Pat Owner")
    auth.reset_for_tests()
    window = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    who = {
        "identifier": "owner@example.test",
        "password": "the-owner-passw0rd",
        "code": center_gateway.code("owner@example.test"),
    }
    assert window.post("/api/v1/auth/login", json=who, headers=LOCAL).status_code == 200

    def ask():
        return window.post(
            "/api/v1/auth/vault/recovery-key",
            json={"password": who["password"]},
            headers=_named(LOCAL, "one-name"),
        )

    made = ask()
    assert made.status_code == 200 and made.headers["cache-control"] == "no-store"
    key = made.json()["recovery_key"].encode()
    with session_scope() as session:
        rows = session.scalars(select(IdempotencyKey)).all()
        assert [row.status_code for row in rows] == [200]
        assert not any(key in bytes(row.response or b"") for row in rows)

    again = ask()
    assert again.status_code == 409, again.text
    assert "not kept" in again.json()["detail"]
    auth.reset_for_tests()


# ------------------------------------------------------------------ and the document says so


def test_the_api_document_offers_the_header_where_it_works(client) -> None:
    document = client.app.openapi()

    def offered(method: str, path: str) -> bool:
        parameters = document["paths"][path][method].get("parameters") or []
        return any(p["name"] == "Idempotency-Key" and p["in"] == "header" for p in parameters)

    assert offered("post", "/api/v1/backup")
    assert offered("put", "/api/v1/settings/{key}")
    assert not offered("get", "/api/v1/state"), "a read has nothing to repeat"
    assert not offered("post", "/api/v1/auth/login"), "nobody is signed in yet to own a name"
