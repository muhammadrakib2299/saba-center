"""The kookeey password template is resolved when an account is dialled, not only at import.

Found on 2026-08-27 driving a real delivery: eight accounts imported before
``TGSELL_KOOKEEY_MASTER_PASSWORD`` was set stored the raw ``KOOKEEY_AUTHPWD-…`` template, and
``build_credential`` dialled that template verbatim — so setting the master and re-verifying
still failed with ``auth_failed``. Resolving at dial time (idempotently) closes that gap.
"""

from __future__ import annotations

from app.server import config
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.infra.secrets import secret_box
from app.server.services.verification import build_credential


def _account_with_proxy_password(
    session, *, phone: str, host: str, port: int, password: str
) -> Account:
    proxy = Proxy(
        kind="socks5",
        host=host,
        port=port,
        username="8851089-45cd91858",
        password_enc=secret_box.encrypt(
            password, table="proxies", column="password", row=f"{host}:{port}"
        ),
        credential_fingerprint=f"fp-{phone}",
    )
    session.add(proxy)
    session.flush()
    account = Account(
        phone=phone,
        vault_path=f"data/vault/accounts/{phone}",
        api_id=6,
        api_hash_enc=secret_box.encrypt("0" * 32, table="accounts", column="api_hash", row=phone),
        proxy_id=proxy.id,
    )
    session.add(account)
    session.flush()
    return account


def test_a_kookeey_template_is_resolved_at_dial_time(data_dir, monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    config.reset_settings_cache()

    with session_scope() as session:
        account = _account_with_proxy_password(
            session,
            phone="963952502715",
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-SY-abcd1234",  # the literal template a sidecar carries
        )
        cred = build_credential(session, account)

    assert cred.proxy is not None
    assert cred.proxy.password == "master-secret-SY-abcd1234", (
        "the exit is dialled with the resolved password, not the raw template"
    )


def test_a_normal_proxy_password_is_dialled_untouched(data_dir, monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    config.reset_settings_cache()

    with session_scope() as session:
        account = _account_with_proxy_password(
            session,
            phone="34600333214",
            host="proxy.example",
            port=1080,
            password="a-real-password",  # not a template — resolution must leave it alone
        )
        cred = build_credential(session, account)

    assert cred.proxy is not None
    assert cred.proxy.password == "a-real-password"


def test_a_template_stays_unresolved_without_a_master_password(data_dir, monkeypatch) -> None:
    """The failure stays visible, honestly, rather than dialling a placeholder."""
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    config.reset_settings_cache()

    with session_scope() as session:
        account = _account_with_proxy_password(
            session,
            phone="49152888996",
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-DE-99887766",
        )
        cred = build_credential(session, account)

    assert cred.proxy is not None
    assert cred.proxy.password == "KOOKEEY_AUTHPWD-DE-99887766", (
        "no master set: the template is left as-is so the exit honestly reports auth_failed"
    )
