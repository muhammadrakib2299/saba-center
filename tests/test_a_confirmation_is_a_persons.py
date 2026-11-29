# ruff: noqa: F811 — see the import of `env` below
"""What needs a person's *yes* cannot be given by a program to itself.

Review §7, item 6 (`docs/REVIEW-2026-11-11.md`) — the half that closes the door, before
anything is built for a program to knock on.

A live run offers real accounts to a buyer and signs them out when they are taken: it cannot
be undone. So it needs a confirmation — the preview shows exactly which accounts, and hands
back a token that the start must present (**B15**). For a person, that is *I have looked at
this list and I mean it*. A key holding `sell.run` could ask for the preview, receive the
token, and present it a millisecond later. The token proved a person had looked; with a
program on both ends it proved nothing.

The same was true of a hand sale's sign-out. And two routes hand back a secret — a stored
password, a login code — to whoever holds a permission a key could be given.

So: a confirmation is issued to a person and accepted from a person. A key is never given
the permission to reveal a secret, a key that was given it before no longer carries it, and
the two routes that hand one back answer a person only.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture (F811).
from people import a_person, a_program
from sqlalchemy import func, select
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.api.deps import ApprovalRequired
from app.server.api.routes.accounts import manual_sale, manual_sale_preview
from app.server.api.routes.selling import preview_run, start_run
from app.server.api.schemas import (
    ManualSalePreviewRequest,
    ManualSaleRequest,
    RunPreviewRequest,
    RunRequest,
)
from app.server.domain.errors import ValidationError
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import ApiKey, Sale, Task
from app.server.main import create_app
from app.server.services import api_keys
from app.server.services.auth import Principal

A = "526862462272"
LOCAL = {"x-requested-with": "tg-sell"}


def _runs_queued() -> int:
    with session_scope() as session:
        return int(
            session.scalar(
                select(func.count(Task.id)).where(
                    Task.kind == "sell_run", Task.state == TaskState.PENDING
                )
            )
            or 0
        )


def _preview(who: Principal, *, live: bool = True):
    with session_scope() as session:
        return preview_run(
            RunPreviewRequest(buyer="tglion", phones=[A], dry_run=not live),
            session=session,
            principal=who,
        )


def _start(who: Principal, *, live: bool = True, token: str | None = None):
    with session_scope() as session:
        return start_run(
            RunRequest(buyer="tglion", phones=[A], dry_run=not live, confirm_token=token),
            session=session,
            principal=who,
        )


# ------------------------------------------------------------------ a live run


def test_a_person_is_given_the_confirmation_and_a_program_is_not(env):
    """The same preview, the same stock, the same minute. Everything else in it is the same."""
    _seed(env, scripts={A: []})

    for_a_person = _preview(a_person())
    for_a_program = _preview(a_program())

    assert for_a_person.confirm_token, "the rig cannot start a live run at all"
    assert for_a_program.confirm_token is None
    assert for_a_program.eligible_phones == for_a_person.eligible_phones == [A]


def test_a_program_cannot_start_a_live_run_even_holding_a_real_confirmation(env):
    """A token a person was given, in a program's hands, is still not a person saying yes."""
    _seed(env, scripts={A: []})
    token = _preview(a_person()).confirm_token

    with pytest.raises(ApprovalRequired):
        _start(a_program(), token=token)

    assert _runs_queued() == 0
    # …and it was not spent by the refusal: the person it was issued to can still use it.
    assert _start(a_person(), token=token).kind == "sell_run"


def test_a_person_starts_a_live_run_as_before(env):
    _seed(env, scripts={A: []})

    task = _start(a_person(), token=_preview(a_person()).confirm_token)

    assert task.kind == "sell_run" and _runs_queued() == 1


def test_a_program_may_still_rehearse(env):
    """A dry run offers nothing and signs nothing out. It needs no confirmation from anyone."""
    _seed(env, scripts={A: []})

    task = _start(a_program(), live=False)

    assert task.kind == "sell_run" and _runs_queued() == 1


def test_the_door_says_it_over_http_too(env):
    """The route, through the app, with a real key: 409 with a code a program can switch on."""
    _seed(env, scripts={A: []})
    with session_scope() as session:
        token = api_keys.mint(session, name="seller-bot", scopes=["sell.run"]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.post(
        "/api/v1/sell/runs",
        headers={**LOCAL, "x-api-key": token},
        json={"buyer": "tglion", "phones": [A], "dry_run": False, "confirm_token": "x.y"},
    )

    assert answer.status_code == 409, answer.text
    assert answer.json()["code"] == "approval.required"
    assert _runs_queued() == 0


# ------------------------------------------------------------------ a hand sale's sign-out


def test_a_program_is_not_given_a_hand_sales_confirmation_either(env):
    _seed(env, scripts={A: []})

    def preview(who: Principal):
        with session_scope() as session:
            return manual_sale_preview(
                A,
                ManualSalePreviewRequest(buyer="tglion", sign_out=True),
                session=session,
                principal=who,
            )

    assert preview(a_person()).confirm_token
    assert preview(a_program()).confirm_token is None


def test_a_program_records_a_hand_sale_but_not_its_sign_out(env):
    """The sale is a row in the books. The sign-out destroys our session on the number."""
    _seed(env, scripts={A: []})

    def record(who: Principal, *, sign_out: bool):
        with session_scope() as session:
            return manual_sale(
                A,
                ManualSaleRequest(buyer="tglion", price_cents=90, sign_out=sign_out),
                session=session,
                principal=who,
            )

    with pytest.raises(ApprovalRequired):
        record(a_program(), sign_out=True)
    with session_scope() as session:
        assert session.scalar(select(func.count(Sale.id))) == 0

    assert record(a_program(), sign_out=False).sale_id


# ------------------------------------------------------------------ a secret


def test_a_key_cannot_be_given_the_permission_that_reveals_a_secret(env):
    with session_scope() as session, pytest.raises(ValidationError) as refused:
        api_keys.mint(session, name="curious", scopes=["vault.reveal"])

    assert "vault.reveal" in str(refused.value.message)


def test_a_key_that_was_given_it_before_no_longer_carries_it(env):
    """A row minted before this rule. What the row says and what the key can do are two
    things now."""
    with session_scope() as session:
        token = api_keys.mint(session, name="old key", scopes=["sell.run"]).token
        row = session.scalar(select(ApiKey).where(ApiKey.name == "old key"))
        row.scopes = ["sell.run", "vault.reveal"]
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.post(
        f"/api/v1/accounts/{A}/reveal/api_hash", headers={**LOCAL, "x-api-key": token}
    )

    assert answer.status_code == 403


def test_a_login_code_is_handed_to_a_person_only(env):
    """A login code *is* the account for the next minute. `sell.run` let a key ask for one."""
    _seed(env, scripts={A: []})
    with session_scope() as session:
        token = api_keys.mint(session, name="seller-bot", scopes=["sell.run"]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.post(
        f"/api/v1/accounts/{A}/login-code/reveal", headers={**LOCAL, "x-api-key": token}
    )

    assert answer.status_code == 403
    assert "API key" in answer.json()["detail"]


def test_the_document_says_which_routes_answer_a_person_only(env):
    document = create_app().openapi()

    for path in (
        "/api/v1/accounts/{phone}/reveal/{field}",
        "/api/v1/accounts/{phone}/login-code/reveal",
    ):
        assert document["paths"][path]["post"]["x-person-only"] is True, path
