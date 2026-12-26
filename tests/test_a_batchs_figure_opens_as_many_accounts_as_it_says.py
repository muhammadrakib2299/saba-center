"""Each figure of a batch opens Inventory on that many accounts (D270).

Seen on 2026-12-26, on the new card's first day: *1 set aside* opened an empty list. The account was
frozen, and the link asked for the ones set aside for no stated reason. The figure is the server's
and the link is the page's, so this asks both the same question over every state there is.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportRun, utcnow
from app.server.main import create_app
from app.server.schema import ensure_schema

WORDS = Path(__file__).resolve().parents[1] / "app/web/src/features/imports/batchWords.ts"


def _links() -> dict[str, str]:
    """The page's own questions, one for each part of the card."""
    block = WORDS.read_text(encoding="utf-8").split("export const WHERE", 1)[1].split("};", 1)[0]
    return dict(re.findall(r'^\s+(\w+):\s*"([^"]+)",$', block, re.M))


@pytest.fixture
def client():
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=["imports.run"]).token
    return {"host": "127.0.0.1:8765", "x-api-key": token}


@pytest.fixture
def batch(client) -> int:
    """One account in every state, and one set aside for every reason; and the same again in
    another batch, which none of the answers may count."""
    states = [(state, None) for state in Availability]
    states += [(Availability.QUARANTINED, fate) for fate in AccountDisposition]
    made = []
    with session_scope() as session:
        for number in (1, 2):
            run = ImportRun(
                source_path=f"D:\\deliveries\\{number}",
                started_at=utcnow(),
                finished_at=utcnow(),
                found_pairs=len(states),
                imported=len(states),
            )
            session.add(run)
            session.flush()
            made.append(run.id)
            for at, (state, fate) in enumerate(states):
                phone = f"573001{number}{at:05d}"
                session.add(
                    Account(
                        phone=phone,
                        vault_path=phone,
                        liveness=Liveness.ALIVE,
                        availability=state,
                        disposition=fate,
                        import_id=run.id,
                    )
                )
    return made[0]


def test_every_figure_and_its_link_agree(client, headers, batch) -> None:
    scan = client.get(f"/api/v1/imports/{batch}/scan", headers=headers).json()
    at = scan["availability"]
    # `whereTheyAre`, whose own sums `batchWords.test.mjs` holds.
    figures = {
        "sale": at["sellable"],
        "twofa": scan["twofa_waiting"],
        "unproved": at["unverified"],
        "held": at["held"] + at["offered"],
        "sold": at["sold"],
        "dead": scan["rejected"],
    }
    figures["aside"] = scan["total"] - sum(figures.values())
    assert all(figures.values()), f"a part with nobody in it proves nothing: {figures}"

    links = _links()
    assert set(figures) <= set(links)
    opened = {
        key: client.get(f"/api/v1/accounts?import_id={batch}&{links[key]}", headers=headers).json()[
            "total"
        ]
        for key in figures
    }
    assert opened == figures


def test_a_reset_is_promised_only_to_the_accounts_that_get_one(client, headers, batch) -> None:
    """*The 7-day reset is queued* was said of every number in 2FA Waiting. Two kinds never get
    one: a session saved at the password wall cannot ask for it, and one the registrator called
    protected waits there without having been dialled (review of 2026-12-26)."""
    here = {"availability": Availability.LOCKED_2FA, "twofa_present": True, "import_id": batch}
    kinds = {
        "found by a check": {"liveness": Liveness.ALIVE, "verify_result": "alive"},
        "at the wall": {"liveness": Liveness.UNKNOWN, "twofa_wall": True},
        "protected, never dialled": {"liveness": Liveness.UNKNOWN},
        "its password is held": {"liveness": Liveness.ALIVE, "twofa_password_enc": b"sealed"},
    }
    before = client.get(f"/api/v1/imports/{batch}/scan", headers=headers).json()["twofa_reset"]
    with session_scope() as session:
        for at, more in enumerate(kinds.values()):
            phone = f"5730019{at:05d}"
            session.add(Account(phone=phone, vault_path=phone, **here, **more))
        session.add(
            Account(
                phone="573001999999",
                vault_path="573001999999",
                import_id=batch,
                liveness=Liveness.ALIVE,
                availability=Availability.QUARANTINED,
                disposition=AccountDisposition.WAITING,
                waiting_kind="twofa_reset",  # Telegram has given its date
            )
        )
    scan = client.get(f"/api/v1/imports/{batch}/scan", headers=headers).json()
    assert scan["twofa_reset"] - before == 2


def test_two_fa_waiting_is_counted_as_the_tab_counts_it(client, headers, batch) -> None:
    """*Waiting* is a reason to be set aside too, and that number is in the tab."""
    scan = client.get(f"/api/v1/imports/{batch}/scan", headers=headers).json()
    assert scan["twofa_waiting"] == 2
