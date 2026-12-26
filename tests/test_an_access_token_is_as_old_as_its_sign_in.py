"""An access token's ten minutes run from when it was given, not from when it was put away.

The vault step waits up to thirty minutes (**D245**), and the sign-in server's tokens wait with
it. They were dated as they were stored, so a token already dead was sent for nine minutes more,
and each of those questions was refused (``todo.md`` §27).
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.server.infra.center import Tokens
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import User
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import center


@pytest.fixture
def person():
    ensure_schema()
    secret_box.unlock(bytes(range(32)))
    with session_scope() as session:
        user = User(
            username="pat",
            username_key="pat",
            email="pat@example.test",
            email_key="pat@example.test",
            password_hash="x",
            role="owner",
        )
        session.add(user)
        session.flush()
        yield user
    center.reset_for_tests()
    secret_box.lock()


def test_tokens_kept_as_they_come_are_good_for_their_time(person) -> None:
    center.keep(person, Tokens("access", "refresh", 600))
    assert center.access_token(person.id) == "access"


def test_tokens_that_waited_past_their_time_are_not_used(person) -> None:
    center.keep(person, Tokens("access", "refresh", 600), given_at=utcnow() - timedelta(minutes=12))
    assert center.access_token(person.id) is None
    assert center.refresh_token(person) == "refresh", "the one that is good for days is kept"
