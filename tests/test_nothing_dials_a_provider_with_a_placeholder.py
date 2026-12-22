# ruff: noqa: F811 — see the imports of `env` and `client` below
"""A provider's password placeholder is never sent to the provider.

Found by a real import on the operator's PC, 2026-11-18 (counts only). 81 accounts came from a
registration tool's folder. Each file's ``proxy`` carries a *placeholder* where the password goes
— ``KOOKEEY_AUTHPWD-…`` on 32 Kookeey exits, ``NODEMAVEN_PROXYPWD`` on 49 NodeMaven ones — for the
app to fill in from the proxy account connected on *Connects → Proxy*. Kookeey was connected
there and NodeMaven was not, and the import's preview said so. Then every verification of the 49
dialled NodeMaven with the placeholder as the password: ``proxies.resolve_password`` handed it
back unchanged when nothing could fill it in. NodeMaven answered ``407 Proxy Authentication
Required`` each time, the account was filed *unreachable* with that raw text, and the retries
repeated it — dozens of failed logins on the provider's books from the operator's own address.

Now the one place every dial resolves its credential refuses instead, with a typed error, and
nothing is sent:

* a verification files the account *unreachable* — never dead — in words that say what is
  missing, and spends no attempt on it: no dial, no retry, nothing the unreachable ladder counts
  or queues by. Connecting the account is what checks it again;
* the proxy check reports the same words, where it wrote ``auth_failed`` and called the exit dead;
* every other dial — the run, the login-code reader, the sign-outs, TG Lab's bridge, a fresh exit,
  the import preview, the *Test* button — refuses in the same words before connecting;
* the probe and both gateways refuse a placeholder as well, a second lock.

With the account connected the placeholder is filled in and dialled, as before (pinned).

No network: Telegram is the in-memory one, and the probe's socket is a double that records.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from an_exit import res_pq
from sqlalchemy import select
from test_provider_exits import NM_PASS, _connect_kookeey, _connect_nodemaven
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    _rows,
    _rows_without_an_offer,
    _run,
    _seed,
    env,  # noqa: F401
)
from test_the_registrator_reset_timer_is_read_at_import import (
    _pair,
    _run_import,
    client,  # noqa: F401
)

from app.server import worker
from app.server.config import get_settings
from app.server.domain.errors import ConflictError, LockedError
from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.states import Availability, Liveness, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Proxy, SettingRow, Task
from app.server.infra.secrets import secret_box
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import AccountCredential, ProxySpec, TelegramError
from app.server.infra.telegram.telethon_gateway import TelethonGateway
from app.server.services import (
    exit_bridge,
    importing,
    manual_sales,
    notifications,
    possession,
    proxy_provider,
    readiness,
    reproxy,
    settlement,
    unreachable,
    verification,
)
from app.server.services import proxies as proxy_service
from app.server.services.settlement import issue_confirm_token

MISSING = "proxy.account_not_connected"

NM_USERNAME = "operator_user-country-mx-sid-0123456789abc-filter-medium"
NM_PLACEHOLDER = "NODEMAVEN_PROXYPWD"
KOOKEEY_USERNAME = "8851089-oldName"
KOOKEEY_PLACEHOLDER = "KOOKEEY_AUTHPWD-MX-40343079"

#: Each provider's exit, as the registrator wrote it: the login, and the placeholder for the app
#: to fill in.
EXITS = {
    "nodemaven": {
        "kind": "http",
        "host": "gate.nodemaven.com",
        "port": 8080,
        "username": NM_USERNAME,
        "password": NM_PLACEHOLDER,
    },
    "kookeey": {
        "kind": "socks5",
        "host": "gate.kookeey.info",
        "port": 1000,
        "username": KOOKEEY_USERNAME,
        "password": KOOKEEY_PLACEHOLDER,
    },
}

#: What a real dial sends once the account is connected (`test_provider_exits`'s identities).
FILLED_IN = {
    "nodemaven": (NM_USERNAME, NM_PASS),
    "kookeey": ("8851089-secName01", "secPass0123-MX-40343079"),
}

PROVIDERS = pytest.mark.parametrize(
    ("provider", "name"), [("nodemaven", "NodeMaven"), ("kookeey", "Kookeey")]
)


def _words(name: str) -> str:
    return (
        f"This account's proxy is {name}, and no {name} account is connected here. "
        "Connect it on Connects → Proxy and it is checked again."
    )


@pytest.fixture(autouse=True)
def _nothing_connected(monkeypatch):
    """No proxy account connected here — and none in the process environment either, whatever
    the machine running the suite has set."""
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    proxy_provider.reset()
    yield
    proxy_provider.reset()
    exit_bridge.stop_all()


@pytest.fixture
def sockets(monkeypatch) -> list[dict]:
    """PySocks' socket, as a double: every exit it is asked to dial is recorded, and the dial
    reaches Telegram, which answers. Empty afterwards means nothing was sent to any provider."""
    import socks

    dialled: list[dict] = []

    class _Socket:
        def settimeout(self, _seconds) -> None:
            pass

        def set_proxy(self, _kind, host, port, rdns=True, username=None, password=None) -> None:
            dialled.append({"host": host, "port": port, "username": username, "password": password})

        def connect(self, _target) -> None:
            return None

        def sendall(self, asked: bytes) -> None:
            self.answer = res_pq(asked)

        def recv(self, count: int) -> bytes:
            some, self.answer = self.answer[:count], self.answer[count:]
            return some

        def close(self) -> None:
            pass

    monkeypatch.setattr(socks, "socksocket", _Socket)
    return dialled


def _on(env, provider: str, *, health: str = "unknown") -> int:
    """Put the seeded account on its own exit of ``provider``, the placeholder stored as the
    import stores it when nothing here can fill it in. Returns the exit's id."""
    row = dict(EXITS[provider])
    password = row.pop("password")
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        proxy = Proxy(health=health, **row)
        proxy.password_enc = secret_box.encrypt(
            password, table="proxies", column="password", row=f"{row['host']}:{row['port']}"
        )
        session.add(proxy)
        session.flush()
        account.proxy_id = proxy.id
        session.commit()
        return proxy.id


def _connect(env, provider: str) -> None:
    (_connect_nodemaven if provider == "nodemaven" else _connect_kookeey)(env)


def _to_providers(dialled: list[dict]) -> list[dict]:
    """The dials that went to a provider's gateway — the rig's own exit is a plain local one."""
    return [d for d in dialled if "nodemaven" in d["host"] or "kookeey" in d["host"]]


def _not_leased(env) -> None:
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.lease_owner is None, "the refusal left the account held"


# ------------------------------------------------------------------ the one place


def test_the_resolver_refuses_a_placeholder_nothing_here_can_fill_in():
    """Typed, with the provider on it, and the sentence the operator reads."""
    for placeholder, provider, name in (
        (NM_PLACEHOLDER, "nodemaven", "NodeMaven"),
        (KOOKEEY_PLACEHOLDER, "kookeey", "Kookeey"),
    ):
        try:
            handed_back = proxy_service.resolve_password(placeholder)
        except ConflictError as refused:
            assert refused.code == MISSING
            assert getattr(refused, "provider", None) == provider
            assert refused.message == _words(name)
        else:
            raise AssertionError(f"the placeholder was handed back to be dialled: {handed_back!r}")

    # Nothing else is touched: a password of the exit's own, and none at all.
    assert proxy_service.resolve_password("its-own-password") == "its-own-password"
    assert proxy_service.resolve_password(None) is None


def test_a_kookeey_identity_in_the_environment_still_fills_it_in(monkeypatch):
    """A guard: the environment's security pass is an identity too (`resolve_password`)."""
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "envPass0123")
    get_settings.cache_clear()

    assert proxy_service.resolve_password(KOOKEEY_PLACEHOLDER) == "envPass0123-MX-40343079"


def test_an_account_connected_without_its_password_is_said_as_such(env):
    """NodeMaven connected, but `/users/me` gave no proxy password and none was typed: the card
    says *connected*, so the words must not say *no account is connected*."""
    _seed(env, after_the_code=[])
    seal, column = proxy_provider._seal, proxy_provider.KEY_NODEMAVEN
    with env["sf"]() as session:
        value = {
            "provider": "nodemaven",
            "api_key": seal("an-api-key-of-sixteen", "api_key", column=column),
            "gateway_host": "gate.nodemaven.com",
            "gateway_port": 8080,
            "gateway_scheme": "http",
        }
        session.add(SettingRow(key=column, value=value, updated_by="test"))
        session.commit()
        proxy_provider.load(session)

    with pytest.raises(ConflictError) as refused:
        proxy_service.resolve_password(NM_PLACEHOLDER)
    assert refused.value.code == MISSING
    assert refused.value.message == (
        "This account's proxy is NodeMaven, and the NodeMaven account connected here has no "
        "proxy password this app can use. Connect it again on Connects → Proxy and it is "
        "checked again."
    )

    # Connected, but the vault is shut: that is the vault's to say, as everywhere else.
    secret_box.lock()
    try:
        with pytest.raises(LockedError):
            proxy_service.resolve_password(NM_PLACEHOLDER)
    finally:
        secret_box.unlock(b"12345678901234567890123456789012")


# ------------------------------------------------------------------ a verification


@PROVIDERS
async def test_a_verification_dials_nothing_and_files_unreachable_in_words(env, provider, name):
    _seed(env, after_the_code=[])
    _on(env, provider)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert env["gw"].opens == [], "the provider was dialled with its placeholder"
    assert (report.outcome, report.detail) == ("unreachable", _words(name))
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.verify_result == "unreachable"
        # Never dead, and nothing Telegram would have answered is changed: nobody asked it.
        assert account.liveness is Liveness.ALIVE
        assert account.availability is Availability.SELLABLE
        # A fact about the setup, not a miss: no attempt is spent on it.
        assert account.unreachable_attempts == 0
        assert account.unreachable_since is None
        said = session.scalar(
            select(AuditEvent).where(
                AuditEvent.entity_id == PHONE,
                AuditEvent.action == "account.proxy_account_missing",
            )
        )
        assert said is not None, "the account's history does not say why it was not dialled"
        assert said.after["detail"] == _words(name)
    _not_leased(env)


async def test_a_streak_the_placeholder_left_is_not_counted_on(env):
    """The 49 accounts were dialled with the placeholder before this was fixed: a streak of
    misses that were the provider turning a placeholder away, not evidence about the accounts.
    The refusal ends it, so the ladder does not queue them by its clock, and a week on they are
    not proposed dead. Connecting the account is what asks again (``proxy_provider.reverify``)."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")
    started = utcnow() - timedelta(days=8)
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.verify_result = "unreachable"
        account.unreachable_since = started
        account.unreachable_attempts = 6
        account.unreachable_last_at = started
        session.commit()

    await verification.verify_account(PHONE, owner="worker-test")

    with env["sf"]() as session:
        due = [account.phone for account in unreachable.due(session)]
        proposed = [account.phone for account in unreachable.proposal(session)]
    assert PHONE not in due, "the ladder would dial it again on its own clock"
    assert PHONE not in proposed, "proposed dead for want of a proxy account"
    assert env["gw"].opens == []


@PROVIDERS
async def test_with_the_account_connected_the_placeholder_is_filled_in_and_dialled(
    env, provider, name
):
    """Pinned: the identity connected here fills the placeholder in at the dial."""
    _seed(env, after_the_code=[])
    _on(env, provider)
    _connect(env, provider)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "alive", report.detail
    ((phone, through),) = env["gw"].opened_through
    assert phone == PHONE
    assert (through.username, through.password) == FILLED_IN[provider]


def test_a_verification_task_is_an_answer_and_is_not_retried(env):
    """Not ``async``: the worker runs a handler in an event loop of its own."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        task_id = worker.enqueue(
            session, "verify_account", {"phone": PHONE}, account_id=account.id
        ).id
        session.commit()

    assert worker.run_once("worker-test") is True

    assert env["gw"].opens == [], "the provider was dialled with its placeholder"
    with env["sf"]() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DONE, task.last_error
        assert task.attempts <= 1
        assert task.result["detail"] == _words("NodeMaven")


# ------------------------------------------------------------------ the proxy check


@PROVIDERS
@pytest.mark.parametrize("how", ["one", "ids", "all"])
def test_the_proxy_check_says_what_is_missing_and_dials_nothing(env, sockets, provider, name, how):
    _seed(env, after_the_code=[])
    row_id = _on(env, provider, health="ok")

    with env["sf"]() as session:
        row = session.get(Proxy, row_id)
        if how == "one":
            results = [proxy_service.check_one(session, row)]
        elif how == "ids":
            results = proxy_service.check_ids(session, [row_id])
        else:
            results = proxy_service.check_all(session)
        session.commit()
        (health,) = [result for result in results if result.proxy_id == row_id]
        row = session.get(Proxy, row_id)
        code, detail, state = row.last_code, row.last_detail, row.health

    assert _to_providers(sockets) == [], "the provider was dialled with its placeholder"
    assert (code, detail) == ("not_connected", _words(name))
    assert (health.ok, health.detail) == (False, _words(name))
    # Nothing was dialled, so nothing is known against the exit: not dead, not proved either.
    assert state == "unknown"


@PROVIDERS
def test_with_the_account_connected_the_check_dials_the_filled_in_password(
    env, sockets, provider, name
):
    """Pinned: the check dials what a real dial sends (`proxies._as_value`)."""
    _seed(env, after_the_code=[])
    row_id = _on(env, provider)
    _connect(env, provider)

    with env["sf"]() as session:
        proxy_service.check_ids(session, [row_id])
        session.commit()

    (dialled,) = _to_providers(sockets)
    assert (dialled["username"], dialled["password"]) == FILLED_IN[provider]


def test_readiness_and_the_bell_say_what_the_exit_waits_for(env, sockets):
    """Readiness read an `unknown` exit as *not tested — unlock the app*, and the bell called it
    *never tested with its credentials, the vault was locked*. Neither is the fix."""
    _seed(env, after_the_code=[])
    row_id = _on(env, "nodemaven")
    with env["sf"]() as session:
        proxy_service.check_ids(session, [row_id])
        session.commit()

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        checks = {check.key: check for check in readiness.for_account(session, account).checks}
        notices = {notice["key"]: notice for notice in notifications.collect(session)}

    assert checks["exit"].ok is False, "an exit nothing can dial read as ready"
    assert _words("NodeMaven") in checks["exit"].detail, checks["exit"].detail
    assert "unproven_exits" not in notices, "it read as untested for want of an unlock"
    waiting = notices.get("exits_wait_for_nodemaven")
    assert waiting is not None, sorted(notices)
    assert "NodeMaven" in waiting["title"] and "Connects → Proxy" in waiting["detail"]
    assert waiting["to"] == "/profile?tab=proxy"


# ------------------------------------------------------------------ every other dial


async def test_the_login_code_reader_refuses_in_the_same_words(env):
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")

    with pytest.raises(ConflictError) as refused:
        await verification.read_login_code(PHONE, owner="worker-test")

    assert (refused.value.code, refused.value.message) == (MISSING, _words("NodeMaven"))
    assert env["gw"].opens == []
    _not_leased(env)


async def test_the_sign_out_of_other_devices_refuses_in_the_same_words(env):
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")

    with pytest.raises(ConflictError) as refused:
        await possession.end_other_sessions_task(
            PHONE, owner="worker-test", reason="the hourly sweep found another device"
        )

    assert (refused.value.code, refused.value.message) == (MISSING, _words("NodeMaven"))
    assert env["gw"].opens == []
    _not_leased(env)


async def test_a_hand_sales_sign_out_refuses_in_the_same_words(env):
    """The one call that cannot be taken back: refused before anything is written."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")
    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        preview = manual_sales.preview(session, PHONE, BUYER["key"], sign_out=True)
        sold = manual_sales.record(
            session,
            PHONE,
            buyer_key=BUYER["key"],
            price_cents=45,
            sign_out=True,
            confirm_token=preview["confirm_token"],
            offer_id=opened["offer_id"],
        )
        session.commit()

    with pytest.raises(settlement.SettlementRefused) as refused:
        await settlement.settle(sold["offer_id"])

    assert refused.value.message.startswith(_words("NodeMaven")), refused.value.message
    assert PHONE not in env["gw"].logged_out
    assert env["gw"].opens == []
    with env["sf"]() as session:
        offer, _ = _rows(session)
        assert offer.signed_out is False
    _not_leased(env)


def test_a_task_that_meets_the_refusal_is_an_answer_not_three_failures(env):
    """A login-code read queued before NodeMaven was disconnected, reached after. No retry can
    connect an account."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        task_id = worker.enqueue(
            session, "read_login_code", {"phone": PHONE}, account_id=account.id
        ).id
        session.commit()

    assert worker.run_once("worker-test") is True

    assert env["gw"].opens == [], "the provider was dialled with its placeholder"
    with env["sf"]() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DONE, task.last_error
        assert task.attempts <= 1
        assert task.result.get("reason") == _words("NodeMaven"), task.result


async def test_a_run_does_not_open_the_account_through_its_placeholder(env):
    """Verified while NodeMaven was connected, offered after it was disconnected: the run's
    pre-flight finds nothing wrong, and the dial itself refuses."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven", health="ok")
    with env["sf"]() as session:
        token, _ = issue_confirm_token(session, buyer_key=BUYER["key"], phones=[PHONE])
        session.commit()

    outcome = await _run(token)

    assert PHONE not in env["gw"].opens, "the run dialled the provider with its placeholder"
    assert any(_words("NodeMaven") in offer.detail for offer in outcome.offers), outcome


def test_tg_labs_bridge_does_not_open_on_a_placeholder(env):
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")

    with pytest.raises(ConflictError) as refused:
        exit_bridge.start_bridge(PHONE)

    assert (refused.value.code, refused.value.message) == (MISSING, _words("NodeMaven"))
    assert not exit_bridge._bridges, "a bridge was opened onto the placeholder"


async def test_a_fresh_exit_probes_nothing_through_a_placeholder(env, sockets):
    """*Fresh exit*, and the unreachable ladder that queues it: the exit the account is on was
    probed with the placeholder, then four fresh sessions composed from it, each with the
    placeholder again."""
    _seed(env, after_the_code=[])
    _on(env, "nodemaven")

    report = await reproxy.reproxy_and_verify(PHONE, owner="worker-test")

    assert _to_providers(sockets) == [], "a fresh exit probed the provider with its placeholder"
    assert env["gw"].exits_checked == [], "an exit was checked with its placeholder"
    assert env["gw"].opens == []
    assert (report.outcome, report.detail) == ("unreachable", _words("NodeMaven"))


def test_the_test_button_sends_no_placeholder(sockets):
    """*Connects → Proxy → Add a proxy → Test*, with a line pasted from a sidecar."""
    answer = proxy_service.try_exit(proxy_service.typed_exit(**EXITS["nodemaven"]))

    assert sockets == [], "the provider was dialled with its placeholder"
    assert (answer.ok, answer.code, answer.detail) == (False, "not_connected", _words("NodeMaven"))


NM_SIDECAR = [2, "gate.nodemaven.com", 8080, True, NM_USERNAME, NM_PLACEHOLDER]


def test_the_import_preview_probes_nothing_through_a_placeholder(client, sockets, tmp_path):
    folder = tmp_path / "nodemaven"
    folder.mkdir()
    _pair(folder, "14730000401", proxy=NM_SIDECAR)

    report = importing.preview(folder, check_proxies=True)

    assert sockets == [], "the preview dialled the provider with its placeholder"
    (item,) = [item for item in report.items if item.stem == "14730000401"]
    assert (item.proxy_code, item.proxy_detail) == ("not_connected", _words("NodeMaven"))


def test_an_import_still_takes_the_pair_in_and_keeps_the_placeholder(client, tmp_path):
    """A guard: keeping is not dialling. The pair is taken in on its own exit, the placeholder
    kept, and filled in at every dial once the account is connected."""
    folder = tmp_path / "nodemaven"
    folder.mkdir()
    _pair(folder, "14730000402", proxy=NM_SIDECAR)

    _run_import(folder)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000402"))
        assert account is not None, "the pair was not taken in"
        row = session.get(Proxy, account.proxy_id)
        assert (row.host, row.port, row.username) == ("gate.nodemaven.com", 8080, NM_USERNAME)
        assert proxy_service.decrypt_password(row) == NM_PLACEHOLDER


# ------------------------------------------------------------------ the second lock


def test_the_probe_itself_never_sends_a_placeholder(sockets):
    """For any path that hands the probe an exit it did not resolve."""
    answer = proxy_service.probe(ProxyValue(**EXITS["nodemaven"]))

    assert sockets == [], "the provider was dialled with its placeholder"
    assert (answer.ok, answer.code) == (False, "not_connected")


def _credential_with(password: str, tmp_path: Path) -> AccountCredential:
    return AccountCredential(
        phone=PHONE,
        session_path=tmp_path / "account.session",
        api_id=12345,
        api_hash="test_api_hash_abc",
        proxy=ProxySpec(
            kind="http",
            host="gate.nodemaven.com",
            port=8080,
            username=NM_USERNAME,
            password=password,
        ),
    )


async def test_the_real_gateway_refuses_a_placeholder_before_it_builds_a_client(
    tmp_path: Path, monkeypatch
):
    """Asked of the client itself: a refusal after a client was built is a dial attempted."""
    import telethon

    built: list[dict] = []

    class _NoClient:
        def __init__(self, *args, **kwargs) -> None:
            built.append(kwargs)
            raise AssertionError("a Telegram client was built to dial a placeholder")

    monkeypatch.setattr(telethon, "TelegramClient", _NoClient)

    with pytest.raises(TelegramError) as refused:
        await TelethonGateway().account_session(_credential_with(NM_PLACEHOLDER, tmp_path))

    assert built == []
    assert "placeholder" in str(refused.value)


async def test_the_fake_gateway_refuses_a_placeholder_as_the_real_one_does(tmp_path: Path):
    gateway = FakeGateway()

    with pytest.raises(TelegramError) as refused:
        await gateway.account_session(_credential_with(NM_PLACEHOLDER, tmp_path))

    assert "placeholder" in str(refused.value)
    assert gateway.opens == []


async def test_the_fake_gateway_still_dials_a_filled_in_password(tmp_path: Path):
    """A guard on the guard: the refusal is about the placeholder and nothing else."""
    client = await FakeGateway().account_session(_credential_with(NM_PASS, tmp_path))

    assert (await client.whoami()).outcome is not None
