"""An exit nothing dials through is out of service, and the sweep stops paying for it.

Custody and admission are separate (**D41**): every readable pair is copied into the vault
and given its exit, and only then does Telegram decide. A number Telegram refuses leaves
inventory and leaves its exit row behind, and nothing collected them. On 2026-09-02 the
operator's machine held **97 accounts and 254 exit rows**; the hourly sweep dialled all 254,
eight at a time at eight seconds each, and took **6 min 18 s**. A request landing inside that
window was answered after 7.9 s, and the blank page read as the app being broken.

The same 157 leftovers inflated the denominator of *"an exit is not answering"*, which is why
it could never escalate: every exit in use could be dead and *14 of 254* still reads as a
warning. That is the sixteen-hour silence of §64 rebuilt out of rubbish.

Retired is not deleted. The row holds a sealed credential and is named by offers and by
history, so it stays -- dated, and out of the way.
"""

from __future__ import annotations

import itertools
from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.services import proxies as proxy_service

_n = itertools.count(1)


def _exit(session, health: str = "ok") -> Proxy:
    row = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username=f"8851089-name{next(_n)}",
        credential_fingerprint=f"fp{next(_n)}",
        health=health,
    )
    session.add(row)
    session.flush()
    return row


def _account(session, proxy: Proxy | None, *, deleted=None) -> Account:
    phone = f"5842400{next(_n):04d}"
    row = Account(
        phone=phone,
        vault_path=f"data/vault/accounts/{phone}",
        availability=Availability.SELLABLE,
        proxy_id=proxy.id if proxy else None,
        deleted_at=deleted,
    )
    session.add(row)
    session.flush()
    return row


# --- what leaves service, and what does not --------------------------------------------


def test_an_exit_with_no_account_leaves_service_and_one_with_an_account_stays(data_dir: Path):
    with session_scope() as session:
        kept = _exit(session)
        _account(session, kept)
        leftover = _exit(session)
        kept_id, leftover_id = kept.id, leftover.id

        assert proxy_service.retire_unused(session) == (1, 0)

    with session_scope() as session:
        assert session.get(Proxy, kept_id).retired_at is None, "it carries an account"
        assert session.get(Proxy, leftover_id).retired_at is not None, "it carries nothing"


def test_a_deleted_account_does_not_keep_its_exit_in_service(data_dir: Path):
    """Swapping a Telegram account out must not leave ninety exits being dialled for it."""
    from app.server.infra.db import utcnow

    with session_scope() as session:
        exit_row = _exit(session)
        _account(session, exit_row, deleted=utcnow())
        assert proxy_service.retire_unused(session) == (1, 0)


def test_retiring_is_idempotent(data_dir: Path):
    """It runs before every sweep, so a second pass must find nothing left to do."""
    with session_scope() as session:
        _exit(session)
        assert proxy_service.retire_unused(session) == (1, 0)
        assert proxy_service.retire_unused(session) == (0, 0)


def test_nothing_is_ever_deleted(data_dir: Path):
    """The row holds a sealed credential and is named by offers. It stays."""
    with session_scope() as session:
        _exit(session)
        proxy_service.retire_unused(session)

    with session_scope() as session:
        assert len(session.scalars(select(Proxy)).all()) == 1


# --- coming back ------------------------------------------------------------------------


def test_an_account_arriving_puts_its_exit_back_in_service(data_dir: Path):
    with session_scope() as session:
        exit_row = _exit(session)
        proxy_service.retire_unused(session)
        assert exit_row.retired_at is not None

        _account(session, exit_row)
        assert proxy_service.retire_unused(session) == (0, 1)
        assert exit_row.retired_at is None


def test_importing_onto_a_retired_exit_revives_it_without_waiting_for_a_sweep(data_dir: Path):
    """`get_or_create` is the path an import takes, and it is the honest revival point: the
    exit is in service the instant something means to dial through it."""
    from app.server.domain.sidecar import Proxy as ProxyValue
    from app.server.infra.secrets import secret_box

    assert secret_box.unlocked, "the fixture unlocks the vault"
    value = ProxyValue(
        kind="socks5", host="gate.kookeey.info", port=1000, username="u1", password="p1", rdns=True
    )

    with session_scope() as session:
        first = proxy_service.get_or_create(session, value)
        proxy_id = first.id
        proxy_service.retire_unused(session)
        assert session.get(Proxy, proxy_id).retired_at is not None

    with session_scope() as session:
        again = proxy_service.get_or_create(session, value)
        assert again.id == proxy_id, "the same row, not a second one"
        assert again.retired_at is None, "and it is back in service"


# --- the sweep --------------------------------------------------------------------------


def test_the_sweep_dials_only_the_exits_in_service(data_dir: Path, monkeypatch):
    """What the six minutes were being spent on."""
    dialled: list[int] = []

    def fake_probe(value, *, timeout_s=0.0):
        dialled.append(value.port)
        return proxy_service.ProxyProbe(True, "reachable", "scripted")

    monkeypatch.setattr(proxy_service, "probe", fake_probe)

    with session_scope() as session:
        for _ in range(3):
            _account(session, _exit(session))
        for _ in range(7):
            _exit(session)
        proxy_service.retire_unused(session)

    with session_scope() as session:
        results = proxy_service.check_all(session)

    assert len(results) == 3, "three exits carry accounts; seven leftovers are not dialled"


def test_the_sweep_writes_nothing_before_it_dials(data_dir: Path, monkeypatch):
    """§96's rule, and the trap this change had to avoid.

    From the first write to the last dial SQLite holds its single write lock, so a retirement
    stamp written inside ``check_all`` would have re-created the *database is locked* failure
    that made a dry run answer 500 — this time across a sweep of 254 exits rather than four.
    Retirement therefore happens in its own committed transaction, and ``check_all`` only ever
    *reads* the flag.
    """
    order: list[str] = []

    def fake_probe(value, *, timeout_s=0.0):
        order.append("dial")
        return proxy_service.ProxyProbe(True, "reachable", "scripted")

    real_apply = proxy_service._apply

    def spy_apply(session, proxy, result):
        order.append("write")
        return real_apply(session, proxy, result)

    monkeypatch.setattr(proxy_service, "probe", fake_probe)
    monkeypatch.setattr(proxy_service, "_apply", spy_apply)

    with session_scope() as session:
        for _ in range(3):
            _account(session, _exit(session))
        leftover_id = _exit(session).id

    with session_scope() as session:
        proxy_service.check_all(session)
        assert session.get(Proxy, leftover_id).retired_at is None, (
            "check_all must not retire anything — that is a write, and it would hold the "
            "lock across every dial"
        )

    assert order == ["dial"] * 4 + ["write"] * 4, order


def test_the_hourly_job_retires_and_then_sweeps(data_dir: Path, monkeypatch):
    """End to end through the worker handler, which is what the schedule actually calls."""
    from app.server import worker

    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda value, *, timeout_s=0.0: proxy_service.ProxyProbe(True, "reachable", "scripted"),
    )

    with session_scope() as session:
        for _ in range(2):
            _account(session, _exit(session))
        for _ in range(5):
            _exit(session)

    result = worker._check_proxies({})

    assert result["retired"] == 5
    assert result["revived"] == 0
    assert result["checked"] == 2, "only the exits carrying accounts were dialled"


def test_a_named_check_still_dials_exactly_what_it_was_given(data_dir: Path, monkeypatch):
    """The post-import variant carries ids and must not be second-guessed by retirement."""
    from app.server import worker

    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda value, *, timeout_s=0.0: proxy_service.ProxyProbe(True, "reachable", "scripted"),
    )

    with session_scope() as session:
        lonely = _exit(session)
        lonely_id = lonely.id

    result = worker._check_proxies({"proxy_ids": [lonely_id]})

    assert result["checked"] == 1, "asked for by id, so it is dialled"
    assert result["retired"] == 0, "and a scoped check retires nothing"


# --- everything that counts exits agrees ------------------------------------------------


def test_a_retired_exit_is_not_a_reason_to_refuse_a_run(data_dir: Path):
    """`breaker_open` asks whether every configured proxy is failing. A leftover sitting at
    `unknown` for ever must not be able to make that answer permanently no."""
    from app.server.infra.db import utcnow

    with session_scope() as session:
        healthy = _exit(session, "ok")
        # Dialled just now: staleness is a separate complaint and this test is not about it.
        healthy.last_check_at = utcnow()
        _account(session, healthy)
        for _ in range(9):
            _exit(session, "unknown")
        proxy_service.retire_unused(session)

        blocked, reason = proxy_service.breaker_open(session)

    assert blocked is False
    assert reason == "", f"one healthy exit carries the whole stock; got {reason!r}"


def test_the_settings_list_shows_the_exits_in_service(data_dir: Path):
    with session_scope() as session:
        _account(session, _exit(session))
        for _ in range(4):
            _exit(session)
        proxy_service.retire_unused(session)

        assert len(proxy_service.summary(session)) == 1
