"""Give an unreachable account a fresh exit, then re-verify it.

An account comes back ``unreachable`` when its exit did not answer, or when Telegram never
finished the handshake through it (**verification.py**). A dead individual kookeey IP is the
first of those, and the fix is a fresh sticky session — a different exit IP in the **same**
country (**kookeey/DYNAMIC_PROXY.md**). This composes a handful, keeps the first that probes
reachable, points the account at it, and re-verifies: a proved sign-in makes the account
``sellable`` on its own (**verification.OUTCOME_MAP**), which is the whole point.

It never rotates a *working* exit and never touches a non-kookeey one — there it is just a
re-verify. And it refuses to spend a verify through an exit it already knows is dead: if no
fresh session is reachable, it says why (a stale security identity reads as ``auth_failed``; a
down country pool reads as ``unreachable``) instead of blaming the account.

**The exit the account is on is asked first** (review **T1**, 2026-11-11). *Never rotates a
working exit* was this module's own sentence and nothing kept it: the fresh candidates were
probed, the current exit never was. But *unreachable* is three different misses — the exit did
not answer, Telegram named a flood wait, Telegram went quiet after the exit had connected — and
only the first is the exit's. The hourly ladder sent all three here, so a signed-in account
that had met a flood wait was dialled an hour later from a new IP: the move that made Telegram
revoke sessions on 2026-10-20 (`lessons.md` §28). An exit that answers is kept, the account is
verified again through it, and the trail says so (``account.exit_kept``).

**And a miss that was Telegram's wait asks no exit at all** (review **T3**). The wait is written
on the account now (``accounts.flood_until``), so that miss no longer has to be told from a
bad exit by probing: the exit is kept, the trail says why, and the account is asked again
through it once the wait is over — never from a new IP.
"""

from __future__ import annotations

import asyncio
import json

from ..domain.errors import ProxyAccountMissing
from ..domain.sidecar import parse_sidecar
from ..domain.states import Availability
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.vault import Vault
from . import audit, inventory
from . import proxies as proxy_service
from .verification import VerificationReport, verify_account

log = get_logger("reproxy")

#: How many fresh sessions to probe before giving up. Each is one exit IP; a handful is enough
#: to get past a single dead one without turning a retry into a sweep.
DEFAULT_TRIES = 4


def _sidecar_proxy(phone: str):
    """The account's own exit template, from the sidecar kept in the vault. Never raises."""
    try:
        raw = json.loads(Vault().sidecar_path(phone).read_text(encoding="utf-8-sig"))
        return parse_sidecar(raw, fallback_phone=phone).proxy
    except Exception:  # a missing or unreadable sidecar just means "no template to rotate"
        return None


#: The providers a fresh exit is composed for — a sticky session in the credential.
_ROTATING = frozenset({"kookeey", "nodemaven"})


def _rotation_template(phone: str):
    """What a fresh exit is composed from: **the exit the account is on now**.

    The row is the exit (``proxies.stored_exit``). The sidecar's template is the same exit's
    recipe for as long as the account is on the provider it was imported with, and the better
    copy of it: a kookeey template resolves with today's security password, where a row an
    earlier rotation stored keeps the password of its day. Once the account is on another
    provider — moved by *Change proxy → From a proxy account*, or put on a saved exit by hand —
    the sidecar names the exit it left. Composing from it moved a NodeMaven account straight back
    onto kookeey, and took a hand-picked exit away, every hour the unreachable ladder ran
    (``docs/TODO.md``, T1). An account with no exit row keeps the sidecar's, as before.
    """
    sidecar = _sidecar_proxy(phone)
    with session_scope() as session:
        current = proxy_service.stored_exit(session, inventory.get_account(session, phone))
    if current is None:
        return sidecar
    provider = proxy_service.provider_of(current.host)
    if (
        sidecar is not None
        and provider in _ROTATING
        and proxy_service.provider_of(sidecar.host) == provider
    ):
        return sidecar
    return current


def _no_fresh_exit(phone: str, owner: str, detail: str, *, tried: int) -> VerificationReport:
    """No fresh exit could take the account: it keeps the one it has, and the row says why.

    The network's miss, or the setup's, never the account's: the ladder backs off from it, and
    the attempt count — the evidence the dead proposal rests on — does not move (§260).
    """
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if account.unreachable_since is not None:
            account.unreachable_last_at = utcnow()
        audit.record(
            session,
            action="account.exit_refresh_failed",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={"detail": detail, "tried": tried},
        )
        report = VerificationReport(
            phone,
            "unreachable",
            account.liveness.value,
            account.availability.value,
            detail,
        )
    log.warning("reproxy.no_exit", phone=phone, detail=detail)
    return report


async def reproxy_and_verify(
    phone: str, *, owner: str = "worker", tries: int = DEFAULT_TRIES
) -> VerificationReport:
    """Rotate an unreachable account onto a fresh reachable exit, then verify it."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        sold = account.availability is Availability.SOLD
        dialable = account.dialable
        met_a_wait = account.flood_until is not None

    if met_a_wait and not sold and dialable:
        # The cause is written on the account, so nothing has to be guessed (review T3): the
        # last miss was a wait Telegram named. The exit carried that answer — it is not asked
        # and it is not changed. Inside the wait the verify answers without dialling; after
        # it, the account is asked again through the exit it is on. If *that* dial misses for
        # a reason that is not a wait, the column is cleared and the next call comes through
        # here as any other miss does.
        with session_scope() as session:
            audit.record(
                session,
                action="account.exit_kept",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={
                    "detail": "the last miss was a wait Telegram asked for, not the exit's, "
                    "so the exit was not changed"
                },
            )
        log.info("reproxy.exit_kept_after_a_wait", phone=phone)
        return await verify_account(phone, owner=owner)

    if sold or not dialable:
        # A sold account is terminal, and no exit makes up for credentials the sidecar never
        # carried, so no fresh one is composed or probed: verification gives the row its answer
        # and nothing more (§258, §260). A sold one used to raise here, and the worker retried
        # it twice more into a dead task.
        return await verify_account(phone, owner=owner)

    template = _rotation_template(phone)
    if template is None or not (
        proxy_service.is_kookeey(template.host) or proxy_service.is_nodemaven(template.host)
    ):
        # No dynamic residential exit to rotate: a fresh session is meaningless. Re-verify as-is — the
        # exit may simply have recovered, and verify retries a transient hang once on its own.
        log.info("reproxy.not_dynamic_provider", phone=phone)
        return await verify_account(phone, owner=owner)

    # Ask the exit the account is on before composing another. If it carries a connection
    # to Telegram, whatever made the last dial miss was not this exit, and a new IP under a
    # live session is the one thing that can cost the account (the module's opening).
    try:
        with session_scope() as session:
            current = proxy_service.current_exit(session, inventory.get_account(session, phone))
    except ProxyAccountMissing:
        # Its password is a placeholder nothing here can fill in (`bugs.md`, 2026-11-18): it
        # was probed with the placeholder, then four fresh sessions composed from it, each with
        # the placeholder again. Nothing is probed or composed — a fresh session of the same
        # provider carries the same placeholder — and the verify answers in words, undialled.
        return await verify_account(phone, owner=owner)
    if current is not None:
        asked = await asyncio.to_thread(proxy_service.probe_many, [current])
        answer = asked.get(current.identity)
        if answer is not None and answer.ok:
            with session_scope() as session:
                audit.record(
                    session,
                    action="account.exit_kept",
                    actor=owner,
                    entity_type="account",
                    entity_id=phone,
                    after={
                        "probe_ms": answer.ms,
                        "detail": "the exit it is on answered, so it was not changed",
                    },
                )
            log.info("reproxy.exit_kept", phone=phone, probe_ms=answer.ms)
            return await verify_account(phone, owner=owner)

    try:
        candidates = proxy_service.fresh_exit_candidates(template, count=tries)
    except ProxyAccountMissing as refusal:
        # The exit it is on did not answer, and a fresh one is composed from a template whose
        # placeholder nothing here can fill in: none can be tried, and the exit that just
        # failed is not dialled again for nothing. The words say what would let one be tried.
        return _no_fresh_exit(phone, owner, refusal.message, tried=0)
    if not candidates:
        return await verify_account(phone, owner=owner)

    # Probe every candidate off the event loop (probe opens a blocking socket), and keep the
    # first that reaches Telegram. Probing before verifying means an account is never moved onto
    # another dead exit, and a verify is never spent through one.
    probes = await asyncio.to_thread(proxy_service.probe_many, candidates)
    reachable = next(
        (c for c in candidates if (p := probes.get(c.identity)) is not None and p.ok), None
    )

    if reachable is None:
        codes = {p.code for p in probes.values()}
        if "auth_failed" in codes:
            detail = (
                "every fresh exit was rejected (auth_failed) — the kookeey security identity "
                "connected on Connects → Proxy looks stale, so no session will work until it "
                "is corrected there"
            )
        else:
            detail = (
                "no fresh exit was reachable — the country's kookeey pool may be down; "
                "the account keeps its current exit"
            )
        return _no_fresh_exit(phone, owner, detail, tried=len(candidates))

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        row = proxy_service.get_or_create(session, reachable)
        previous = account.proxy_id
        account.proxy_id = row.id
        account.updated_at = utcnow()
        audit.record(
            session,
            action="account.exit_refreshed",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            before={"proxy_id": previous},
            after={"proxy_id": row.id, "probe_ms": probes[reachable.identity].ms},
        )
    log.info("reproxy.assigned", phone=phone, proxy_id=row.id)

    # A proved sign-in through the fresh exit promotes the account to `sellable` on its own.
    return await verify_account(phone, owner=owner)
