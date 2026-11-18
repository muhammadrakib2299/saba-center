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

**Nothing working on its own provider → the other connected one, in the same country** (**D175**,
step 3; built 2026-11-18). *The account keeps its current exit* was where this module stopped,
and on the operator's PC that day it stopped there 49 times in one import: every fresh Kookeey
session was refused, NodeMaven was connected and would have carried each of them, and the
accounts sat unreachable until a person moved them one selection at a time (*Change proxy → From
a proxy account*). :func:`_fail_over` is that move, made here: exits composed from the other
connected proxy account for the account's own country, each asked the same question — does it
carry Telegram to this account's data centre — and the first that answers takes the account.
The same guards as the hand move (``provider_exits.refuse_move``): never an account that is
working on the exit it has, never one being offered, never one inside a wait Telegram named.
An account with **no** exit at all is given one the same way, since nothing else can dial it.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..domain.errors import ConflictError, ProxyAccountMissing, ValidationError
from ..domain.sidecar import parse_sidecar
from ..domain.states import Availability
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.telegram import get_gateway
from ..infra.telegram.gateway import ExitCheck, ProxySpec, TelegramError
from ..infra.vault import Vault
from . import audit, inventory, proxy_provider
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


#: A provider's own sentence that its account has run out — ``402 subscription expired`` is
#: NodeMaven's, word for word, from its HTTP door (the operator's PC, 2026-11-18 14:13Z).
_RAN_OUT = re.compile(r"\b402\b[^.;,)]*", re.IGNORECASE)


def _ran_out(answers: list[ExitCheck]) -> str:
    """The provider's own words when what every exit said was *the account has run out*, else
    ``""``.

    It is read as ``refused`` like any other closed door, and was then said as *"the country's
    pool may be down"* — sending the reader to wait for a pool, about an account that will
    carry nothing until it is paid for. NodeMaven began answering it in the middle of a
    re-scan, fourteen accounts in one minute, and nothing on any row named the cause.
    """
    said = [match.group(0).strip() for a in answers if (match := _RAN_OUT.search(a.detail))]
    # Every exit, not one: a single 402 among answers is one exit's, not the account's.
    return said[0] if said and len(said) == len(answers) else ""


def _none_carried(name: str, answers: list[ExitCheck]) -> str:
    """Why no fresh exit took the account — naming its own provider, and what was asked. It
    said *"the country's kookeey pool"* for every account, a NodeMaven one in Iraq included."""
    if expired := _ran_out(answers):
        return (
            f"every fresh {name} exit answered “{expired}” — the {name} account has run out "
            "and carries nothing until it is renewed with the provider; the account keeps its "
            "current exit"
        )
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


# --------------------------------------------------------------------------- D175, step 3


@dataclass(frozen=True, slots=True)
class _Elsewhere:
    """What asking the other connected proxy accounts came to."""

    report: VerificationReport | None = None
    """The verify through the new exit — set only when the account was moved onto one."""
    said: str = ""
    """Why none took it, in words for the row. Empty when there was nobody else to ask."""
    asked: int = 0
    """How many exits were asked, across every proxy account tried."""


def _is_placeholder(password: str | None) -> bool:
    """Is this a provider's placeholder — filled in at every dial from the account connected
    here — rather than a password the registrator wrote out?"""
    raw = password or ""
    return raw.startswith(
        (proxy_service._KOOKEEY_PASSWORD_TEMPLATE + "-", proxy_service._NODEMAVEN_PASSWORD_TEMPLATE)
    )


def _missed_elsewhere(name: str, answers: list[ExitCheck]) -> str:
    """One proxy account's part of the sentence: it was asked, and what came back."""
    if expired := _ran_out(answers):
        return (
            f"{name} was tried too and answered “{expired}” — it has run out and carries "
            "nothing until it is renewed with the provider"
        )
    if any(answer.code == "auth_failed" for answer in answers):
        return (
            f"{name} was tried too and refused every exit (auth_failed) — its connection on "
            "Connects → Proxy looks stale"
        )
    return (
        f"{name} was tried too: none of its {len(answers)} fresh exits in the account's country "
        "carried Telegram"
    )


def _moved_onto(
    phone: str, owner: str, provider: str, candidate, answer: ExitCheck
) -> tuple[str, str] | str:
    """Point the account at the exit that answered. ``(from, to)`` in the providers' own names,
    or the sentence that says why not: the exits took seconds to ask, and an offer may have
    started — or Telegram answered — in them (``provider_exits.move_and_verify`` asks again at
    the same moment, for the same reason)."""
    from . import provider_exits

    name = provider_exits.NAMES[provider]
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            inventory.refuse_dial(account, new_exit=True)
        except ConflictError as exc:
            return exc.message
        was = provider_exits._provider_now(session, account)
        was_name = proxy_provider.PROVIDER_NAMES.get(was, "")
        iso = (account.country_iso or "").upper()
        if account.proxy_id is None:
            why = f"it had no exit, so it was given a fresh {name} exit in {iso}"
        elif was == provider:
            why = (
                f"the {name} credential on its file was refused, so it was given a fresh {name} "
                f"exit in {iso} from the account connected here"
            )
        else:
            why = (
                f"nothing on {was_name or 'its own exit'} in {iso} carried Telegram, so it was "
                f"moved to a fresh {name} exit in the same country"
            )
        row = proxy_service.get_or_create(session, candidate.stored)
        proxy_service.assign_to_account(session, account, row, actor=owner)
        audit.record(
            session,
            action="account.exit_moved",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={
                "from": was,
                "to": provider,
                "proxy_id": row.id,
                "probe_ms": answer.ms,
                "dc": answer.dc_id,
                "detail": f"{why}: {answer.detail}",
                "by_itself": True,
            },
        )
    log.info("reproxy.failed_over", phone=phone, was=was, to=provider, proxy_id=row.id)
    return was_name or was, name


async def _fail_over(
    phone: str, owner: str, session_path: Path, *, tries: int, own_too: bool = False
) -> _Elsewhere:
    """**D175, step 3** — an exit from another connected proxy account, in the account's country.

    Called when nothing on the account's own provider carried Telegram, and for an account with
    no exit at all. Every connected proxy account that can be used is asked in turn — the
    operator's default first (**D97**: an ordering, never a rule) — with exits composed for the
    account's own country, each asked what the account will ask of it (:func:`_carries`). The
    first that answers takes the account, and the account is verified through it.

    ``own_too`` puts the account's **own** provider at the front of that list, composed from the
    account connected here: for a file whose registrator wrote the password out rather than the
    placeholder, a refusal (``auth_failed``) is that one password gone stale, and the connected
    account's is the same provider and the same country with today's credential. For a file
    carrying the placeholder it would be asking the same question twice, so the caller says no.

    The guards are the hand move's (``inventory.refuse_dial(new_exit=True)``, ``lessons.md`` §28):
    not an account that is working on the exit it has, not one being offered, not one inside a
    wait Telegram named. A proxy account whose last balance read says it is empty is not asked —
    every exit composed from it would be refused, and read as a stale password.
    """
    from . import provider_accounts, provider_exits

    plans: list[tuple[str, list]] = []
    notes: list[str] = []
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        try:
            inventory.refuse_dial(account, new_exit=True)
        except ConflictError as exc:
            return _Elsewhere(said=f"Another proxy account was not tried: {exc.message}")
        iso = (account.country_iso or "").strip()
        if not iso:
            return _Elsewhere(
                said="Another proxy account was not tried: this account's country is unknown, "
                "so an exit cannot be targeted to it"
            )
        own = provider_exits._provider_now(session, account)
        # The same provider first when it is asked at all, then the operator's default.
        order = sorted(
            provider_exits.choices(session),
            key=lambda choice: (choice.key != own, not choice.is_default),
        )
        for choice in order:
            if choice.key == own and not own_too:
                continue
            name = provider_exits.NAMES[choice.key]
            if not choice.usable:
                # Not connected at all is not news on every stuck row; connected and unusable
                # — a locked vault, a developer id nobody typed — is the next thing to fix.
                if choice.connected:
                    notes.append(f"{name} could not be tried: {choice.reason}")
                continue
            balance = provider_accounts.balance_state(provider_accounts.last_read(choice.key))
            if balance is not None and balance[0] == "empty":
                notes.append(f"{name} could not be tried: it has no balance left ({balance[1]})")
                continue
            try:
                candidates = provider_exits.compose(session, choice.key, iso, count=tries)
            except (ProxyAccountMissing, ValidationError) as exc:
                notes.append(f"{name} could not be tried: {exc.message}")
                continue
            if candidates:
                plans.append((choice.key, candidates))

    asked = 0
    for provider, candidates in plans:
        name = provider_exits.NAMES[provider]
        answers = list(
            await asyncio.gather(*(_carries(session_path, c.dialled) for c in candidates))
        )
        asked += len(candidates)
        chosen = next(
            ((c, a) for c, a in zip(candidates, answers, strict=True) if a.ok),
            None,
        )
        if (
            chosen is None
            and provider == provider_exits.NODEMAVEN
            and not any(answer.code == "auth_failed" for answer in answers)
        ):
            # NodeMaven's two doors lead to one pool, and the door in use may be shut on this
            # machine while the other answers — the hand move's second round, made here too.
            again = await provider_exits._through_the_other_door(iso, tries)
            if again is not None:
                candidates = again[0]
                more = list(
                    await asyncio.gather(*(_carries(session_path, c.dialled) for c in candidates))
                )
                asked += len(candidates)
                chosen = next(
                    ((c, a) for c, a in zip(candidates, more, strict=True) if a.ok),
                    None,
                )
                answers = [*answers, *more]
        if chosen is None:
            notes.append(_missed_elsewhere(name, answers))
            continue
        candidate, answer = chosen
        moved = _moved_onto(phone, owner, provider, candidate, answer)
        if isinstance(moved, str):
            return _Elsewhere(said=f"Another proxy account was not used: {moved}", asked=asked)
        # Proved through the new exit. A live account becomes sellable on its own; one Telegram
        # refuses is filed under its fate, as any verify files it (**D69**).
        return _Elsewhere(report=await verify_account(phone, owner=owner), asked=asked)
    return _Elsewhere(said=". ".join(notes), asked=asked)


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
    if template is None:
        # No exit at all, on the row or on its file. Every other door refuses to dial it
        # (review T2) and there is nothing to rotate, so the one fix is to give it an exit:
        # composed from a connected proxy account for its own country, and asked first
        # (**D175**). With none to give, the verify answers *no exit* in words, undialled.
        elsewhere = await _fail_over(phone, owner, Vault().session_path(phone), tries=tries)
        if elsewhere.report is not None:
            return elsewhere.report
        log.info("reproxy.no_exit_to_give", phone=phone, said=elsewhere.said)
        return await verify_account(phone, owner=owner)
    if not (proxy_service.is_kookeey(template.host) or proxy_service.is_nodemaven(template.host)):
        # No dynamic residential exit to rotate: a fresh session is meaningless. Re-verify as-is — the
        # exit may simply have recovered, and verify retries a transient hang once on its own.
        # An exit somebody typed or saved by hand is theirs, and is not moved from here.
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

    name = proxy_provider.PROVIDER_NAMES.get(
        proxy_service.provider_of(template.host), "the provider"
    )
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
        # Nothing working on its own provider in its country: the other connected one, in the
        # same country (**D175**, step 3). Its own provider is asked once more only when the
        # refusal was of a password the registrator wrote out — the account connected here has
        # today's; behind the placeholder it would be the same question again.
        refused = any(answer.code == "auth_failed" for answer in answers)
        elsewhere = await _fail_over(
            phone,
            owner,
            session_path,
            tries=tries,
            own_too=refused and not _is_placeholder(template.password),
        )
        if elsewhere.report is not None:
            return elsewhere.report
        detail = _none_carried(name, answers)
        if elsewhere.said:
            detail = f"{detail}. {elsewhere.said}"
        return _no_fresh_exit(phone, owner, detail, tried=len(candidates) + elsewhere.asked)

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
