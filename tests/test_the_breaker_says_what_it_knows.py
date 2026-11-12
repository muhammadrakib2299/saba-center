# ruff: noqa: F811 — see the import of `env` below
"""The proxy breaker's warning reaches the operator (`docs/TODO.md`, the whole-project read,
finding 4).

``proxies.breaker_open`` answers two questions: *should a run refuse* — every exit in use is dead —
and, when it should not, *what is still worth saying*: no exit has ever been tested with its
credentials, or none has been checked in a day. Its only caller read the first half. The warning
was computed under a comment that says *"never let silence read as consent"* and then dropped;
and the Sell dialog's preview did not ask the breaker at all, so a pool that was down entirely
showed a run ready to start — which ``run_offers`` then refused on the first click.

Now the preview carries both: a dead pool is a **blocker**, said before the click, and the
warning is a **warning**. A run that starts with a warning standing keeps it on its record.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from people import a_person
from sqlalchemy import select
from test_run_offers_end_to_end import (
    SELLER,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.api.routes.selling import preview_run
from app.server.api.schemas import RunPreviewRequest
from app.server.domain.errors import ConflictError
from app.server.infra.db import utcnow
from app.server.infra.models import AuditEvent, Proxy, SellRun
from app.server.services import selling

A = "526862462272"


def _exits(env, **values) -> None:
    with env["sf"]() as session:
        for row in session.scalars(select(Proxy)):
            for name, value in values.items():
                setattr(row, name, value)
        session.commit()


def _preview(env, *, dry_run: bool = True):
    with env["sf"]() as session:
        return preview_run(
            RunPreviewRequest(buyer="tglion", phones=[A], dry_run=dry_run),
            session=session,
            principal=a_person(),
        )


@pytest.mark.asyncio
async def test_a_dead_pool_is_a_blocker_before_the_click(env):
    """Said by the preview, in the words the run would refuse with a moment later."""
    _seed(env, scripts={A: [tglion_receipt(A)]})
    _exits(env, health="dead", last_check_at=utcnow())

    out = _preview(env)

    assert any("every configured proxy" in line for line in out.blockers), out.blockers
    with pytest.raises(ConflictError, match="every configured proxy"):
        await selling.run_offers(
            buyer_key="tglion", phones=[A], dry_run=True, seller_phone=SELLER, actor="test"
        )


@pytest.mark.parametrize(
    "exit_state,words",
    [
        ({"health": "ok", "last_check_at": None}, "has not been checked in over a day"),
        (
            {"health": "ok", "last_check_at": utcnow() - timedelta(days=3)},
            "has not been checked in over a day",
        ),
        ({"health": "unknown", "last_check_at": utcnow()}, "no exit has been tested"),
    ],
    ids=["never_checked", "checked_days_ago", "never_proven"],
)
def test_what_the_breaker_knows_is_a_warning_in_the_preview(env, exit_state, words):
    _seed(env, scripts={A: [tglion_receipt(A)]})
    _exits(env, **exit_state)

    out = _preview(env)

    assert any(words in line for line in out.warnings), out.warnings
    assert not any("proxy" in line for line in out.blockers), "a warning does not stop a run"


def test_a_fresh_proven_pool_says_nothing(env):
    _seed(env, scripts={A: [tglion_receipt(A)]})
    _exits(env, health="ok", last_check_at=utcnow())

    out = _preview(env)

    assert not any("proxy" in line or "exit" in line for line in out.warnings), out.warnings


@pytest.mark.asyncio
async def test_a_run_started_with_a_warning_keeps_it_on_its_record(env):
    token = _seed(env, scripts={A: [tglion_receipt(A)]})
    _exits(env, health="ok", last_check_at=None)

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[A],
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    with env["sf"]() as session:
        run = session.get(SellRun, outcome.run_id)
        assert "has not been checked in over a day" in run.params.get("proxy_warning", "")
        started = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "run.started", AuditEvent.entity_id == str(run.id)
            )
        )
        assert "has not been checked in over a day" in started.after.get("proxy_warning", "")
