"""The exit probe must test the credential the account actually dials with.

Found on 2026-09-08, from the operator's own stock. 208 of 222 exits in service reported
``auth_failed`` — *"the exit rejected the credentials: SOCKS5 authentication failed"* — and
211 of the 226 sidecars behind them carry the literal ``KOOKEEY_AUTHPWD-<iso>-<session>``
template rather than a password. The 15 that carry a real password are, near enough, the 14
that answered ``reachable``.

The real dial path has resolved that template since 2026-08-27: ``build_credential`` calls
``resolve_username`` and ``resolve_password`` and is covered by
``tests/test_proxy_resolve_dialtime.py``. The **probe** did not. ``_as_value`` handed
``decrypt_password(proxy)`` and ``proxy.username`` straight to the dialler, so the health
sweep tested a placeholder, failed, and wrote ``auth_failed`` onto an exit the app would
have reached perfectly well.

That is worse than a cosmetic wrong number. ``_apply`` trips the breaker on ``auth_failed``
(``result.code == "auth_failed" or fail_count >= BREAKER_FAILURES``), and the standing notice
this raises is the one that has been read all week as *"the kookeey identity in .env is
stale"* — sending the operator to rotate a credential that was never wrong.

A probe that dials something the application never dials is not a test of anything.
"""

from __future__ import annotations

from app.server import config
from app.server.infra.db import session_scope
from app.server.infra.models import Proxy
from app.server.infra.secrets import secret_box
from app.server.services.proxies import _as_value

#: `<developer id>-<security name>`, the shape kookeey composes a gateway username in.
CURRENT_NAME = "45cd91858"
STALE_NAME = "0badf00d"


def _proxy(session, *, host: str, port: int, password: str, username: str) -> Proxy:
    row = Proxy(
        kind="socks5",
        host=host,
        port=port,
        username=username,
        password_enc=secret_box.encrypt(
            password, table="proxies", column="password", row=f"{host}:{port}"
        ),
        credential_fingerprint=f"fp-{host}-{port}",
    )
    session.add(row)
    session.flush()
    return row


def test_the_probe_resolves_a_kookeey_password_template(data_dir, monkeypatch) -> None:
    """The 211-sidecar case. Without this the sweep dials the literal placeholder."""
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", CURRENT_NAME)
    config.reset_settings_cache()

    with session_scope() as session:
        row = _proxy(
            session,
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-SY-abcd1234",
            username=f"8851089-{CURRENT_NAME}",
        )
        value = _as_value(row)

    assert value.password == "master-secret-SY-abcd1234"


def test_the_probe_resolves_a_stale_security_name(data_dir, monkeypatch) -> None:
    """The username half of the same identity, which is what the 2026-08-27 outage was."""
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", CURRENT_NAME)
    config.reset_settings_cache()

    with session_scope() as session:
        row = _proxy(
            session,
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-SY-abcd1234",
            username=f"8851089-{STALE_NAME}",
        )
        value = _as_value(row)

    assert value.username == f"8851089-{CURRENT_NAME}", "the developer id is kept, the name moves"


def test_the_probe_agrees_with_the_dial(data_dir, monkeypatch) -> None:
    """The property that matters, stated directly: whatever the account would dial with, the
    probe dials with. A divergence here is a false verdict either way round."""
    from app.server.services.proxies import resolve_password, resolve_username

    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", CURRENT_NAME)
    config.reset_settings_cache()

    with session_scope() as session:
        row = _proxy(
            session,
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-TH-55667788",
            username=f"8851089-{STALE_NAME}",
        )
        probed = _as_value(row)
        # Exactly what build_credential composes, from the same row.
        stored = secret_box.decrypt(
            row.password_enc, table="proxies", column="password", row=f"{row.host}:{row.port}"
        )
        dialled_user = resolve_username(row.username, host=row.host)
        dialled_pass = resolve_password(stored.decode())

    assert (probed.username, probed.password) == (dialled_user, dialled_pass)


def test_a_non_kookeey_exit_is_probed_untouched(data_dir, monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "master-secret")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", CURRENT_NAME)
    config.reset_settings_cache()

    with session_scope() as session:
        row = _proxy(
            session,
            host="proxy.example",
            port=1080,
            password="a-real-password",
            username="someone",
        )
        value = _as_value(row)

    assert (value.username, value.password) == ("someone", "a-real-password")


def test_without_a_master_the_template_is_probed_as_is(data_dir, monkeypatch) -> None:
    """Honest failure: the exit reports auth_failed rather than the app dialling a
    placeholder it has quietly invented."""
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", CURRENT_NAME)
    config.reset_settings_cache()

    with session_scope() as session:
        row = _proxy(
            session,
            host="gate.kookeey.info",
            port=1000,
            password="KOOKEEY_AUTHPWD-DE-99887766",
            username=f"8851089-{CURRENT_NAME}",
        )
        value = _as_value(row)

    assert value.password == "KOOKEEY_AUTHPWD-DE-99887766"
