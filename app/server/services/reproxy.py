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

**When its own provider has nothing in its country, the other connected provider is asked**
(**D175**, step 3 — :func:`_the_other_provider`). The same question, in the same country, and
the first exit that answers takes the account. What a person did by hand on 2026-11-18 with
*Change proxy → From a proxy account*, for two accounts one way and one the other.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ..domain.errors import ConflictError, ProxyAccountMissing, ValidationError
from ..domain.sidecar import parse_sidecar
from ..domain.states import Availability
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.telegram import get_gateway
from ..infra.telegram.gateway import ExitCheck, ProxySpec, TelegramError
from ..infra.vault import Vault
from . import audit, inventory, provider_exits, proxy_provider
from . import proxies as proxy_service
from .verification import VerificationReport, verify_account

log = get_logger("reproxy")

#: How many fresh sessions to probe before giving up. Each is one exit IP; a handful is enough
#: to get past a single dead one without turning a retry into a sweep.
DEFAULT_TRIES = 4

#: How long the exit check waits for each of its two steps — the connect, then ``res_pq``. A data
#: centre answers a plain request in well under a second through an exit that carries it.
CHECK_TIMEOUT_S = 8.0


async def _carries(session_path: Path, value) -> ExitCheck:
    """Does the exit ``value`` carry Telegram to this account's own data centre?

    The gateway's question (``TelegramGateway.exit_carries_telegram``): ``req_pq_multi`` →
    ``res_pq``, plain, to the data centre the account's session names, through the exit — the
    first step of a sign-in, without the account's key. It used to be ``proxies.probe``, a TCP
    connect to ``api.telegram.org``: the Bot API's web front answered in 370 ms through exits that
    closed every connection to a data centre, and two accounts were kept on them (``bugs.md``,
    2026-11-18). A gateway that lets a broken line through as an error rather than an answer is
    read as the adapter reads one — closed, timed out, reset (``[WinError 64] The specified
    network name is no longer available``) — the exit's miss.
    """
    spec = ProxySpec(
        kind=value.kind,
        host=value.host,
        port=value.port,
        username=value.username,
        password=value.password,
        rdns=value.rdns,
    )
    exit_ = f"its exit ({value.host}:{value.port})"
    try:
        return await get_gateway().exit_carries_telegram(
            session_path, spec, timeout_s=CHECK_TIMEOUT_S
        )
    except asyncio.IncompleteReadError as exc:
        return ExitCheck(
            False,
            "closed",
            f"the connection through {exit_} closed before Telegram answered: {exc}",
        )
    except TimeoutError:
        return ExitCheck(
            False,
            "timed_out",
            f"Telegram did not answer through {exit_} within {CHECK_TIMEOUT_S:g} s",
        )
    except (OSError, ConnectionError) as exc:
        return ExitCheck(
            False, "reset", f"the connection through {exit_} broke before Telegram answered: {exc}"
        )
    except TelegramError as exc:
        return ExitCheck(False, "unknown", exc.message)


def _none_carried(name: str, answers: list[ExitCheck]) -> str:
    """Why no fresh exit took the account — naming its own provider, and what was asked. It
    said *"the country's kookeey pool"* for every account, a NodeMaven one in Iraq included."""
    if any(answer.code == "auth_failed" for answer in answers):
        return (
            f"every fresh {name} exit was refused (auth_failed) — the {name} account connected on "
            "Connects → Proxy looks stale, so no session will work until it is connected again "
            "there; the account keeps its current exit"
        )
    dc = next((answer.dc_id for answer in answers if answer.dc_id is not None), None)
    asked = f"Telegram's data centre {dc}" if dc is not None else "Telegram"
    return (
        f"no fresh {name} exit carried Telegram — {asked} was asked through {len(answers)} fresh "
        f"{name} exits in the account's country and none answered; the country's {name} pool may "
        "be down here, and the account keeps its current exit"
    )


def _nor_the_other(own: str, own_answers: list[ExitCheck], other: str, tried: int) -> str:
    """Why the account is still where it was after both providers were asked (**D175**)."""
    dc = next((answer.dc_id for answer in own_answers if answer.dc_id is not None), None)
    asked = f"Telegram's data centre {dc}" if dc is not None else "Telegram"
    return (
        f"no fresh exit carried Telegram — {asked} was asked through {len(own_answers)} fresh "
        f"{own} exits and {tried} fresh {other} exits in the account's country and none "
        "answered; both pools may be down there, and the account keeps its current exit"
    )


async def _the_other_provider(
    phone: str,
    *,
    owner: str,
    own: str,
    own_answers: list[ExitCheck],
    session_path: Path,
    tries: int,
) -> VerificationReport | None:
    """**D175**, step 3: nothing of the account's own provider carried Telegram in its country,
    so the other connected provider is asked there — the same question, the same way.

    ``None`` when there is no other provider to ask, and the caller says what it always said:

    * **the account's own provider account is stale** (``auth_failed``). That is mended by
      connecting it again, which checks every account on it (``proxy_provider.reverify``);
      moving its stock to the other provider one account at a time would spend that provider's
      traffic on a setting, and leave the stale one unmentioned;
    * **the other is not connected**, or cannot be used right now (step 1: no proxy account, no
      dial);
    * **the account may not be moved** — sold or offered meanwhile, no country on record (an
      exit in another country is not the one Telegram registered it from), or working: the one
      door every new exit goes through (``provider_exits.refuse_move``), asked again here.

    Otherwise a report: the account on the other provider's exit and verified through it, or
    still where it was with both providers named. A miss here charges no attempt, as a miss of
    its own provider charges none (§260): it is the providers' evidence, not the account's.
    """
    if any(answer.code == "auth_failed" for answer in own_answers):
        return None
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        iso = (account.country_iso or "").strip()
        other, candidates = None, []
        for provider in provider_exits.PROVIDERS:
            if provider == own:
                continue
            try:
                provider_exits.refuse_unusable(session, provider)
                provider_exits.refuse_move(session, account, provider)
                candidates = provider_exits.compose(session, provider, iso, count=tries)
            except (ConflictError, ValidationError, ProxyAccountMissing):
                # Not connected, locked, half-connected (a placeholder nothing here fills in),
                # or an account the door refuses: there is no other provider to ask.
                continue
            if candidates:
                other = provider
                break
    if other is None:
        return None

    own_name = provider_exits.NAMES.get(own, "its own provider")
    other_name = provider_exits.NAMES[other]
    answers = await asyncio.gather(
        *(_carries(session_path, candidate.dialled) for candidate in candidates)
    )
    chosen = next(
        (
            (candidate, answer)
            for candidate, answer in zip(candidates, answers, strict=True)
            if answer.ok
        ),
        None,
    )
    if chosen is None:
        return _no_fresh_exit(
            phone,
            owner,
            _nor_the_other(own_name, own_answers, other_name, len(candidates)),
            tried=len(own_answers) + len(candidates),
        )

    candidate, answer = chosen
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            # The questions took seconds; an offer may have started in them.
            provider_exits.refuse_move(session, account, other)
        except ConflictError as refusal:
            return VerificationReport(
                phone,
                "skipped",
                account.liveness.value,
                account.availability.value,
                refusal.message,
            )
        row = proxy_service.get_or_create(session, candidate.stored)
        previous = account.proxy_id
        account.proxy_id = row.id
        account.updated_at = utcnow()
        audit.record(
            session,
            action="account.exit_moved",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            before={"proxy_id": previous},
            after={
                "from": own,
                "to": other,
                "proxy_id": row.id,
                "probe_ms": answer.ms,
                "dc": answer.dc_id,
                # Not a person's *Change proxy*: the app's own step, and the trail says so.
                "automatic": True,
                "detail": (
                    f"no fresh {own_name} exit carried Telegram in the account's country, so "
                    f"the app moved it to {other_name}: {answer.detail}"
                ),
            },
        )
    log.info("reproxy.moved_to_the_other_provider", phone=phone, was=own, now=other)
    return await verify_account(phone, owner=owner)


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
        # Queued before a buyer was known to have the number (**D140**). A *held* one is looked
        # after all the same: its sale can owe a sign-out, which needs an exit that works.
        theirs = (
            account.availability is not Availability.HELD
            and inventory.who_has_it(account) is not None
        )

    if theirs:
        # No exit is looked for. The verify answers with who has it, and opens nothing.
        return await verify_account(phone, owner=owner)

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

    # Ask the exit the account is on before composing another — **the question the account will
    # ask of it**: does it carry Telegram to the account's own data centre (`_carries`)? If it
    # does, whatever made the last dial miss was not this exit, and a new IP under a live session
    # is the one thing that can cost the account (the module's opening).
    try:
        with session_scope() as session:
            current = proxy_service.current_exit(session, inventory.get_account(session, phone))
    except ProxyAccountMissing:
        # Its password is a placeholder nothing here can fill in (`bugs.md`, 2026-11-18): it
        # was probed with the placeholder, then four fresh sessions composed from it, each with
        # the placeholder again. Nothing is probed or composed — a fresh session of the same
        # provider carries the same placeholder — and the verify answers in words, undialled.
        return await verify_account(phone, owner=owner)
    session_path = Vault().session_path(phone)
    if current is not None:
        answer = await _carries(session_path, current)
        if not answer.exits_miss:
            # It carries Telegram — or the check could not be made at all (`unreadable`,
            # `unknown`), which is no evidence against the exit: it is kept, as T1 keeps it.
            with session_scope() as session:
                audit.record(
                    session,
                    action="account.exit_kept",
                    actor=owner,
                    entity_type="account",
                    entity_id=phone,
                    after={"detail": answer.detail, "probe_ms": answer.ms, "dc": answer.dc_id},
                )
            log.info("reproxy.exit_kept", phone=phone, code=answer.code, probe_ms=answer.ms)
            return await verify_account(phone, owner=owner)

    own = proxy_service.provider_of(template.host)
    name = proxy_provider.PROVIDER_NAMES.get(own, "the provider")
    try:
        candidates = proxy_service.fresh_exit_candidates(template, count=tries)
    except ProxyAccountMissing as refusal:
        # The exit it is on did not answer, and a fresh one is composed from a template whose
        # placeholder nothing here can fill in: none can be tried, and the exit that just
        # failed is not dialled again for nothing. The words say what would let one be tried.
        return _no_fresh_exit(phone, owner, refusal.message, tried=0)
    if not candidates:
        return await verify_account(phone, owner=owner)

    # Ask every candidate the same question, together, and keep the first in the order composed
    # that answers. Asking before verifying means an account is never moved onto another exit
    # that cannot carry it, and a verify is never spent through one.
    answers = await asyncio.gather(*(_carries(session_path, value) for value in candidates))
    chosen = next(
        ((value, answer) for value, answer in zip(candidates, answers, strict=True) if answer.ok),
        None,
    )

    if chosen is None:
        # Nothing of its own provider carries Telegram in its country: the other connected
        # provider is asked there before the account is left for the ladder (**D175**, step 3).
        elsewhere = await _the_other_provider(
            phone,
            owner=owner,
            own=own,
            own_answers=list(answers),
            session_path=session_path,
            tries=tries,
        )
        if elsewhere is not None:
            return elsewhere
        return _no_fresh_exit(phone, owner, _none_carried(name, answers), tried=len(candidates))

    reachable, answer = chosen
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
            after={
                "proxy_id": row.id,
                "probe_ms": answer.ms,
                "dc": answer.dc_id,
                "detail": f"a fresh {name} exit: {answer.detail}",
            },
        )
    log.info("reproxy.assigned", phone=phone, proxy_id=row.id)

    # A proved sign-in through the fresh exit promotes the account to `sellable` on its own.
    return await verify_account(phone, owner=owner)
