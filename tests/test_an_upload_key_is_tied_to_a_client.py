"""H-26, D234: a key for /upload is tied to one client (the owner, 25 Nov 2026).

Files a client sends to center.sabamobela.com/upload go on into the hub, where every file is
some client's. A key is a string in somebody's configuration file: nothing about it says whose.
So staff say whose when they make it -- the client's id, from their page in the website's Admin
Portal -- and from then on the key's files are that client's.

Held here:

- **the tie is the key's own row**: made with it, carried to its successor on a rotate, and
  read by the key's prefix;
- **it is set once**: a key with no client may be given one, and a key with one is never given
  another -- its secret is in a client's hands, and their next files must not arrive in
  somebody else's name;
- **an id that is not one is refused**, not stored as nearly one;
- **at the three doors a key sends files through**, a key with no client is refused where this
  site hands deliveries to the hub, before anything is read; with one it is let in; and where
  no hub is connected nothing changes for anybody.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ValidationError
from app.server.infra import hub_staff
from app.server.infra.models import ApiKey, AuditEvent, Base
from app.server.services import api_keys
from tests.the_site import REMOTE

CLIENT = "5f0c1d2e-0000-4000-8000-00000000000a"
ANOTHER = "5f0c1d2e-0000-4000-8000-00000000000b"


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


# ------------------------------------------------------------------ the tie is the key's own


def test_a_key_is_made_for_a_client(session) -> None:
    minted = api_keys.mint(
        session,
        name="Asha's uploader",
        scopes=["imports.run"],
        client=CLIENT.upper(),
        client_label="  Asha   Rahman ",
    )

    row = session.get(ApiKey, minted.row.id)
    assert (row.hub_tenant_id, row.hub_tenant_label) == (CLIENT, "Asha Rahman")
    assert api_keys.client_of(session, row.prefix) == CLIENT
    created = session.query(AuditEvent).filter_by(action="apikey.created").one()
    assert created.after["client"] == CLIENT


def test_a_key_made_without_a_client_has_none(session) -> None:
    minted = api_keys.mint(session, name="Prices", scopes=["prices.read"], client_label="ignored")

    assert (minted.row.hub_tenant_id, minted.row.hub_tenant_label) == (None, "")
    assert api_keys.client_of(session, minted.row.prefix) is None
    assert api_keys.client_of(session, "no-such-prefix") is None


@pytest.mark.parametrize(
    "not_an_id",
    ["asha@example.test", "5f0c1d2e-0000-4000-8000", "client 7", "g" * 32],
    ids=["an address", "part of an id", "a name", "not hex"],
)
def test_an_id_that_is_not_a_clients_is_refused(session, not_an_id: str) -> None:
    with pytest.raises(ValidationError, match="Admin Portal"):
        api_keys.mint(session, name="Uploader", scopes=["imports.run"], client=not_an_id)

    assert session.query(ApiKey).count() == 0


def test_a_label_longer_than_a_label_is_refused(session) -> None:
    with pytest.raises(ValidationError, match="60 characters"):
        api_keys.mint(session, name="Uploader", client=CLIENT, client_label="x" * 61)


# ------------------------------------------------------------------ set once


def test_a_key_with_no_client_is_given_one_once(session) -> None:
    minted = api_keys.mint(session, name="Old uploader", scopes=["imports.run"])

    row = api_keys.update(session, minted.row.id, client=CLIENT, client_label="Asha")

    assert (row.hub_tenant_id, row.hub_tenant_label) == (CLIENT, "Asha")
    assert api_keys.resolve(session, minted.token) is not None, "the same secret still works"
    updated = session.query(AuditEvent).filter_by(action="apikey.updated").one()
    assert (updated.before["client"], updated.after["client"]) == (None, CLIENT)


def test_a_keys_client_is_never_changed(session) -> None:
    """Its secret is in that client's hands: their next files would arrive as another's."""
    minted = api_keys.mint(session, name="Asha's", scopes=["imports.run"], client=CLIENT)

    with pytest.raises(ValidationError, match="already says whose accounts it delivers"):
        api_keys.update(session, minted.row.id, client=ANOTHER)
    # Nor into the team's own stock (D254): a client's next files would become the team's.
    with pytest.raises(ValidationError, match="already says whose accounts it delivers"):
        api_keys.update(session, minted.row.id, team=True)
    # Said again as it is, it is not a change; and what staff call the client may be.
    row = api_keys.update(session, minted.row.id, client=CLIENT, client_label="Asha R.")

    assert (row.hub_tenant_id, row.hub_tenant_label) == (CLIENT, "Asha R.")


def test_a_rotated_key_is_the_same_clients(session) -> None:
    minted = api_keys.mint(
        session, name="Asha's", scopes=["imports.run"], client=CLIENT, client_label="Asha"
    )

    successor = api_keys.rotate(session, minted.row.id)

    assert successor.row.id != minted.row.id
    assert (successor.row.hub_tenant_id, successor.row.hub_tenant_label) == (CLIENT, "Asha")


# ------------------------------------------------------------------ D254: the team's own key


def test_a_key_made_for_the_team_names_the_house_and_no_client(session) -> None:
    """D254: a key made on purpose for the team's own stock is tied to the hub's word for its
    house, carries no client's name, delivers where a hub is connected, and is never offered
    as a client."""
    minted = api_keys.mint(
        session, name="Ours", scopes=["imports.run"], team=True, client_label="not kept"
    )

    assert (minted.row.hub_tenant_id, minted.row.hub_tenant_label) == (api_keys.HOUSE, "")
    assert api_keys.client_of(session, minted.row.prefix) == api_keys.HOUSE
    assert api_keys.delivery_problem(minted.row, hub_connected=True) is None
    assert api_keys.clients_in_use(session) == {}


def test_a_rotated_team_key_is_still_the_teams(session) -> None:
    """Rotating a team key gave it to nobody -- `mint` read the word ``house`` as a client's id and
    refused it -- so a leaked team key could never be given a new secret (review of D254)."""
    minted = api_keys.mint(session, name="Ours", scopes=["imports.run"], team=True)

    successor = api_keys.rotate(session, minted.row.id)

    assert (successor.row.hub_tenant_id, successor.row.hub_tenant_label) == (api_keys.HOUSE, "")


def test_a_key_is_for_the_team_or_one_client_never_both(session) -> None:
    with pytest.raises(ValidationError, match="not both"):
        api_keys.mint(session, name="Both", scopes=["imports.run"], team=True, client=CLIENT)


def test_a_key_for_nobody_may_be_given_to_the_team_once(session) -> None:
    minted = api_keys.mint(session, name="Old uploader", scopes=["imports.run"])

    row = api_keys.update(session, minted.row.id, team=True)

    assert row.hub_tenant_id == api_keys.HOUSE
    with pytest.raises(ValidationError, match="already says whose accounts it delivers"):
        api_keys.update(session, minted.row.id, client=CLIENT)


# ------------------------------------------------------------------ at the doors

DOORS = (
    ("/api/v1/imports/uploads", {"kind": "files"}),
    ("/api/v1/imports/push", {"accounts": []}),
)


def _key(client: str | None = None) -> str:
    from app.server.infra.db import session_scope

    with session_scope() as db:
        return api_keys.mint(db, name="uploader", scopes=["imports.run"], client=client).token


def _as(token: str) -> dict[str, str]:
    return {**REMOTE, "x-api-key": token}


def test_a_key_with_no_client_sends_nothing_where_the_hub_takes_deliveries(
    site: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(hub_staff, "connected", lambda: True)
    token = _key()

    answers = [site.post(path, json=body, headers=_as(token)) for path, body in DOORS]
    form = site.post(
        "/api/v1/imports/upload",
        files=[("files", ("BD/8801700000001.session", b"bytes", "application/octet-stream"))],
        headers=_as(token),
    )

    for answer in (*answers, form):
        assert answer.status_code == 403, answer.text
        assert answer.json()["code"] == "key.no_client"
        assert "does not say whose accounts it delivers" in answer.json()["detail"]


def test_a_key_with_a_client_is_let_in(site: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(hub_staff, "connected", lambda: True)

    opened = site.post("/api/v1/imports/uploads", json={"kind": "files"}, headers=_as(_key(CLIENT)))

    assert opened.status_code == 201, opened.text


def test_where_no_hub_is_connected_a_key_sends_as_it_did(site: TestClient) -> None:
    """A copy with no hub to hand to keeps what arrives, as before: nobody is asked whose."""
    assert hub_staff.connected() is False

    opened = site.post("/api/v1/imports/uploads", json={"kind": "files"}, headers=_as(_key()))

    assert opened.status_code == 201, opened.text


# ------------------------------------------------------------------ D252: the key is checked first

KEY_CHECK = "/api/v1/imports/key"


def test_the_upload_page_may_ask_whether_a_key_can_deliver() -> None:
    from app.server.api.deps import is_remote_route

    assert is_remote_route("GET", KEY_CHECK) is True
    assert is_remote_route("POST", KEY_CHECK) is False


def test_a_key_with_no_client_is_told_before_any_file_is_chosen(
    site: TestClient, monkeypatch
) -> None:
    """618 accounts chosen, then *Deliver*, then the refusal: the check says it first."""
    monkeypatch.setattr(hub_staff, "connected", lambda: True)

    answer = site.get(KEY_CHECK, headers=_as(_key()))

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["ready"], body["code"], body["to_the_hub"]) == (False, "key.no_client", False)
    assert "does not say whose accounts it delivers" in body["detail"]
    assert body["name"] == "uploader"


def test_a_key_with_a_client_is_ready_and_goes_to_the_hub(site: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(hub_staff, "connected", lambda: True)

    body = site.get(KEY_CHECK, headers=_as(_key(CLIENT))).json()

    assert (body["ready"], body["code"], body["to_the_hub"]) == (True, None, True)


def test_where_no_hub_is_connected_a_delivery_key_is_ready_for_imports(site: TestClient) -> None:
    body = site.get(KEY_CHECK, headers=_as(_key())).json()

    assert (body["ready"], body["to_the_hub"]) == (True, False)
    assert "accept" in body["detail"]


def test_a_key_made_for_prices_is_told_it_cannot_deliver(site: TestClient) -> None:
    from app.server.infra.db import session_scope

    with session_scope() as db:
        token = api_keys.mint(db, name="Prices", scopes=["prices.read"]).token

    body = site.get(KEY_CHECK, headers=_as(token)).json()

    assert (body["ready"], body["code"]) == (False, "key.no_scope")


def test_a_revoked_key_is_not_accepted_by_the_check(site: TestClient) -> None:
    from app.server.infra.db import session_scope

    with session_scope() as db:
        minted = api_keys.mint(db, name="Old", scopes=["imports.run"])
        api_keys.revoke(db, minted.row.id)

    assert site.get(KEY_CHECK, headers=_as(minted.token)).status_code == 401
    assert site.get(KEY_CHECK, headers=REMOTE).status_code == 401


def test_the_upload_page_checks_the_key_and_says_where_a_delivery_goes(site: TestClient) -> None:
    from app.server.infra.db import session_scope

    with session_scope() as db:
        token = api_keys.mint(db, name="Partner", scopes=["imports.run"]).token
    page = site.get(f"/upload/{token}", headers=REMOTE).text

    assert KEY_CHECK in page
    assert 'id="keyState"' in page
    assert "result.to_the_hub" in page
    assert "every delivery waits for the team to accept it" not in page


def test_a_delivery_for_the_hub_says_so_when_it_is_finished(site: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(hub_staff, "connected", lambda: True)
    token = _key(CLIENT)
    opened = site.post("/api/v1/imports/uploads", json={"kind": "files"}, headers=_as(token))
    upload = opened.json()["upload_id"]
    site.post(
        f"/api/v1/imports/uploads/{upload}/files",
        files=[
            ("files", ("BD/8801700000001.session", b"session-bytes", "application/octet-stream")),
            ("files", ("BD/8801700000001.json", b'{"phone": "8801700000001"}', "text/plain")),
        ],
        headers=_as(token),
    )

    finished = site.post(f"/api/v1/imports/uploads/{upload}/finish", headers=_as(token))

    assert finished.status_code == 202, finished.text
    assert finished.json()["to_the_hub"] is True
    assert "hub" in finished.json()["message"]
