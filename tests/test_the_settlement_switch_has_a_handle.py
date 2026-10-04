"""The second of D53's two gates could not be opened from inside the product.

A live run answers to exactly two switches on the buyer row (**D53**): ``live_runs_enabled``
and ``supports_automated_settlement``. The first one was given a handle once it was found to
have none — ``set_live_runs`` existed and no route called it, so "turn live runs on" sent the
operator to a page that could not do it. **The second one still had no handle at all.**

``BuyerPatch`` accepted ``active``, ``live_runs_enabled``, ``requires_sign_out``,
``short_name`` and ``notes``. It did not accept ``supports_automated_settlement``, no route
wrote it, and the Buyers page rendered it as a *tag* — "settles manually" — with nothing to
click. The only ways to change it were SQLite by hand and a migration.

That mattered for exactly one buyer. NewOne Receiver is seeded ``False`` — correct while it
was read-and-assist (**D20**) and nothing handed anything over — and §272 made its hand-over
real over the buyer's own HTTP backend. §274 then left the flag off on purpose, naming the
next step as *"flip ``supports_automated_settlement`` and ``live_runs_enabled`` on the Buyers
page"*. Only one of those two was on the Buyers page. The operator turned live runs on,
went looking for the other, and found no option to sell to NewOne at all — three gates read
the flag and all three still said no:

* ``routes/selling.py`` adds the live blocker *"settles manually in v1"*, so the review
  issues **no confirm token** and the live run can never be armed;
* ``run_offers`` refuses outright;
* ``settlement`` refuses any offer whose ``source`` is not ``manual``;

and ``outcomes`` drops the buyer from automated routing candidates entirely.

So the switch gets a handle, the same way the first one did: an audited service setter, a
field on the patch schema, and a control on the page that claims to hold it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Transport
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, Buyer
from app.server.services import buyers as buyers_service

HEADERS = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def seeded(client):
    from tests.conftest import TEST_PASSPHRASE

    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert unlocked.status_code == 200, unlocked.text
    with session_scope() as session:
        buyers_service.seed_buyers(session)
    return client


def _buyer(key: str) -> Buyer:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == key))
        assert buyer is not None
        session.expunge(buyer)
        return buyer


# ------------------------------------------------------------------ the handle itself


def test_the_switch_can_be_turned_on_through_the_api(seeded) -> None:
    """The whole point. NewOne is seeded manual-settlement, and before this there was no
    request an operator could send that changed it."""
    assert _buyer("newone").supports_automated_settlement is False, "the seeded state"

    response = seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    assert response.status_code == 200, response.text
    assert response.json()["supports_automated_settlement"] is True
    assert _buyer("newone").supports_automated_settlement is True


def test_it_can_be_turned_off_again(seeded) -> None:
    """A gate that only opens is not a gate. Closing it is how an operator stops the
    automated path for a buyer that started refusing, without deactivating the buyer."""
    seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    response = seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": False},
        headers=HEADERS,
    )

    assert response.status_code == 200, response.text
    assert response.json()["supports_automated_settlement"] is False
    assert _buyer("newone").supports_automated_settlement is False


def test_opening_it_is_recorded_as_the_operator_s_own_act(seeded) -> None:
    """This switch is what lets a script drive the one-way door — the sign-out that destroys
    a credential — without a person watching. Who opened it, and when, is part of the record,
    exactly as ``buyer.live_runs`` is."""
    seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    with session_scope() as session:
        event = session.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "buyer.automated_settlement")
            .order_by(AuditEvent.id.desc())
        )
        assert event is not None, "the flip is audited"
        assert event.entity_type == "buyer"
        assert event.entity_id == "newone"
        assert event.after == {"supports_automated_settlement": True}


def test_the_other_fields_still_patch_alongside_it(seeded) -> None:
    """One request, several fields — the page sends what changed, and adding a field must not
    turn the rest into separate round trips."""
    response = seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True, "short_name": "NewOne"},
        headers=HEADERS,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["supports_automated_settlement"] is True
    assert body["short_name"] == "NewOne"


# ------------------------------------------------------------------ what it refuses


def test_an_inactive_buyer_cannot_claim_automated_settlement(seeded) -> None:
    """Same guard as live runs. An inactive buyer is one the operator has taken out of
    service; letting it be marked automated describes a path that cannot run and leaves a
    flag set for whenever it is switched back on."""
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "newone"))
        buyer.active = False

    response = seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    assert response.status_code == 409, response.text
    assert _buyer("newone").supports_automated_settlement is False


def test_a_buyer_with_no_way_to_sell_automatically_is_refused(seeded) -> None:
    """The flag claims *this app can complete a sale here without a person*. A chat buyer
    with no dialogue has no script to send, which the pre-flight already refuses for free —
    so the claim would be false, and the Buyers page would show an automated buyer that
    stops on its first offer.

    A mini-app buyer is the exemption, because its sell flow is HTTP and never a script.
    """
    with session_scope() as session:
        session.add(
            Buyer(
                key="scriptless",
                display_name="No Script",
                bot_handle="@scriptless_bot",
                active=True,
                supports_automated_settlement=False,
            )
        )

    response = seeded.patch(
        "/api/v1/buyers/scriptless",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    assert response.status_code == 409, response.text
    assert "script" in response.json()["detail"].lower()
    assert _buyer("scriptless").supports_automated_settlement is False


def test_the_mini_app_transport_needs_no_script(seeded) -> None:
    """NewOne has ``dialogue = null`` and always will: its sell flow is its own HTTP backend.
    The guard above must not read that as *cannot sell automatically*, or it would refuse the
    one buyer this switch exists for."""
    assert _buyer("newone").transport is Transport.MINI_APP
    assert not (_buyer("newone").dialogue or []), "no chat script, by design"

    response = seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    assert response.status_code == 200, response.text


def test_the_rule_lives_in_the_service_not_the_route(seeded) -> None:
    """The route is one caller. The CLI and any later caller must get the same answer, so
    the guard is asserted where it lives."""
    with session_scope() as session:
        buyer = buyers_service.set_automated_settlement(session, "botstar", True, actor="t")
        assert buyer.supports_automated_settlement is True, "a buyer with a script is allowed"

    with session_scope() as session:
        session.scalar(select(Buyer).where(Buyer.key == "newone")).active = False

    with session_scope() as session, pytest.raises(ConflictError):
        buyers_service.set_automated_settlement(session, "newone", True, actor="t")


# ------------------------------------------------------------------ what it does not touch


def test_a_marker_edit_does_not_close_this_gate(seeded) -> None:
    """**C1** resets ``live_runs_enabled`` when the markers change, because a dry run
    validated *those* rules and the rules moved. This flag is not about parsing a reply — it
    is about whether settlement may run unattended — so a marker edit leaves it alone.

    Getting this wrong would be quiet and expensive: an operator edits one marker on a chat
    buyer and three buyers silently stop settling automatically.
    """
    seeded.patch(
        "/api/v1/buyers/tglion",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    added = seeded.post(
        "/api/v1/buyers/tglion/markers",
        json={"kind": "sold", "pattern": "Account Received", "is_regex": False},
        headers=HEADERS,
    )
    assert added.status_code in (200, 201), added.text

    buyer = _buyer("tglion")
    assert buyer.live_runs_enabled is False, "C1 still closes the live-runs gate"
    assert buyer.supports_automated_settlement is True, "and leaves this one where it was"


def test_re_seeding_leaves_the_operator_s_answer_alone(seeded) -> None:
    """``seed_buyers`` says *existing rows are left alone — operator edits win*. Worth
    pinning here: a flip that a restart undid would be the same bug wearing a different
    hat."""
    seeded.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True},
        headers=HEADERS,
    )

    with session_scope() as session:
        buyers_service.seed_buyers(session)

    assert _buyer("newone").supports_automated_settlement is True
