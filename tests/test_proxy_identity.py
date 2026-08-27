"""Proxy identity, deduplication and account re-association.

The old identity (kind, host, port, username) collapsed the live stock's 22 accounts —
one username, 22 different passwords — into two rows. The new identity includes a
SHA-256 credential fingerprint, so a rotated or per-account credential is a distinct
configuration, and re-association never overwrites a row other accounts still use.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.sidecar import Proxy
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.models import Proxy as ProxyRow
from app.server.services import proxies as proxy_service
from app.server.services import proxy_refresh
from app.server.services.importing import Importer
from tests.conftest import make_pair

A = "2385912118"
B = "2385912119"


def _value(password: str = "p-one", kind: str = "socks5", username: str = "u-one") -> Proxy:
    return Proxy(
        kind=kind, host="gate.kookeey.info", port=1000, username=username, password=password
    )


def test_case_a_same_configuration_is_one_proxy(data_dir: Path) -> None:
    with session_scope() as session:
        first = proxy_service.get_or_create(session, _value())
        second = proxy_service.get_or_create(session, _value())
        assert first.id == second.id


def test_case_b_same_endpoint_different_password_is_two_proxies(data_dir: Path) -> None:
    with session_scope() as session:
        first = proxy_service.get_or_create(session, _value(password="p-one"))
        second = proxy_service.get_or_create(session, _value(password="p-two"))
        assert first.id != second.id
        assert first.credential_fingerprint != second.credential_fingerprint
        # The password never sits in a column an index or a log could show.
        assert "p-one" not in (first.credential_fingerprint, second.credential_fingerprint)


def test_case_c_rotated_credential_creates_a_new_row_and_leaves_the_old(data_dir: Path) -> None:
    with session_scope() as session:
        old = proxy_service.get_or_create(session, _value(password="p-one"))
        new = proxy_service.get_or_create(session, _value(password="p-two"))
        old_again = session.get(ProxyRow, old.id)
        assert old_again is not None
        assert old_again.credential_fingerprint != new.credential_fingerprint


def test_case_d_different_protocol_is_a_different_configuration(data_dir: Path) -> None:
    with session_scope() as session:
        socks5 = proxy_service.get_or_create(session, _value(kind="socks5"))
        http = proxy_service.get_or_create(session, _value(kind="http"))
        assert socks5.id != http.id


def test_case_e_reimport_unchanged_creates_no_duplicates(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, A)
    Importer().run(source)

    with session_scope() as session:
        accounts_before = session.scalar(select(Account.id).where(Account.phone == A)) is not None
        proxies_before = session.query(ProxyRow).count()

    Importer().run(source)  # duplicate by phone: skipped

    with session_scope() as session:
        assert session.query(Account).count() == 1
        assert session.query(ProxyRow).count() == proxies_before
        assert accounts_before


def test_case_f_reimport_with_updated_proxy_refreshes_association(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    _session_file, sidecar = make_pair(source, A)
    Importer().run(source)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        first_proxy_id = account.proxy_id
        assert first_proxy_id is not None

    # The registrator renews the credential for this account.
    import json

    payload = json.loads(sidecar.read_text(encoding="utf-8-sig"))
    payload["proxy"][5] = "rotated-password"
    sidecar.write_text(json.dumps(payload), encoding="utf-8")

    with session_scope() as session:
        items = proxy_refresh.plan(session, source)
        account_item = next(item for item in items if item.phone == A)
        assert account_item.action == proxy_refresh.REASSOCIATE
        changed = proxy_refresh.apply(session, source, items)
        assert changed == 1
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.proxy_id != first_proxy_id
        old_row = session.get(ProxyRow, first_proxy_id)
        assert old_row is not None  # nothing overwritten in place


def test_resolve_password_replaces_only_the_known_template(data_dir: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    from app.server import config

    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "MASTER")
    config.reset_settings_cache()

    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-SY-123") == "MASTER-SY-123"
    assert proxy_service.resolve_password("plain-password") == "plain-password"
    assert proxy_service.resolve_password(None) is None

    # Without a configured master password the template passes through untouched, so the
    # failure stays visible instead of dialling with a placeholder.
    monkeypatch.setattr(
        proxy_service, "get_settings", lambda: SimpleNamespace(kookeey_master_password=None)
    )
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-SY-123") == "KOOKEEY_AUTHPWD-SY-123"
