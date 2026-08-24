"""Proving an account signs in.

**B3**: an account becomes `sellable` only after a proved sign-in. Assumption is not proof —
the predecessor's inventory carried `Alive` on accounts nobody had checked in weeks.

Three rules live here and each one is a mistake somebody has already made:

* **An unreachable account is never demoted.** A proxy outage would otherwise turn the whole
  stock dead in one sweep (**R5**).
* **A flood wait reschedules; it does not retry.** Every account shares the same official
  `api_id` (**V5**), so flood behaviour is a shared resource, not a per-account signal.
* **One client per account, ever.** Session files are SQLite; two clients corrupt them
  (**B23**, **I6**).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import ConflictError, NotFoundError
from ..domain.sidecar import parse_sidecar
from ..domain.states import Availability, Liveness
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Proxy
from ..infra.secrets import secret_box
from ..infra.telegram import (
    AccountCredential,
    ProxySpec,
    VerifyOutcome,
    VerifyResult,
    get_gateway,
)
from ..infra.vault import Vault
from . import audit, inventory

log = get_logger("verify")

LEASE_SECONDS = 120

#: Outcome → (liveness, availability). ``UNREACHABLE`` is absent on purpose: it changes
#: nothing but the timestamp and the recorded reason.
OUTCOME_MAP: dict[VerifyOutcome, tuple[Liveness, Availability]] = {
    VerifyOutcome.ALIVE: (Liveness.ALIVE, Availability.SELLABLE),
    VerifyOutcome.DEAD: (Liveness.DEAD, Availability.QUARANTINED),
    VerifyOutcome.BANNED: (Liveness.BANNED, Availability.QUARANTINED),
    VerifyOutcome.NEEDS_2FA: (Liveness.ALIVE, Availability.LOCKED_2FA),
}


@dataclass(frozen=True, slots=True)
class VerificationReport:
    phone: str
    outcome: str
    liveness: str
    availability: str
    detail: str = ""
    retry_after_s: int | None = None


def build_credential(session: Session, account: Account) -> AccountCredential:
    """Assemble everything needed to dial as this account.

    Secrets are decrypted here, in the service layer, so the adapter never touches the
    database or the secret box.
    """
    vault = Vault()
    api_hash = secret_box.decrypt(
        account.api_hash_enc, table="accounts", column="api_hash", row=account.phone
    )
    if not api_hash or not account.api_id:
        raise ConflictError(
            f"{account.phone} has no API credentials in its sidecar; it cannot be dialled."
        )

    proxy_spec = None
    if account.proxy_id:
        row = session.get(Proxy, account.proxy_id)
        if row is not None:
            password = secret_box.decrypt(
                row.password_enc, table="proxies", column="password", row=f"{row.host}:{row.port}"
            )
            proxy_spec = ProxySpec(
                kind=row.kind,
                host=row.host,
                port=row.port,
                username=row.username,
                password=password.decode() if password else None,
                rdns=bool(row.rdns),
            )

    fingerprint = dict(account.device_fingerprint or {})
    if not fingerprint:
        # Fall back to the untouched sidecar; the database copy is derived, that file is source.
        try:
            import json

            fingerprint = parse_sidecar(
                json.loads(vault.sidecar_path(account.phone).read_text(encoding="utf-8-sig"))
            ).device_fingerprint
        except Exception:  # pragma: no cover - the importer already validated this
            fingerprint = {}

    return AccountCredential(
        phone=account.phone,
        session_path=vault.session_path(account.phone),
        api_id=int(account.api_id),
        api_hash=api_hash.decode(),
        device_fingerprint=fingerprint,
        proxy=proxy_spec,
    )


def _acquire_lease(session: Session, account: Account, owner: str) -> bool:
    now = utcnow()
    if account.lease_until and account.lease_until > now and account.lease_owner != owner:
        return False
    account.lease_owner = owner
    account.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    return True


def _release_lease(account: Account) -> None:
    account.lease_owner = None
    account.lease_until = None


async def verify_account(phone: str, *, owner: str = "worker") -> VerificationReport:
    """Verify one account. Safe to call concurrently for different accounts."""
    with session_scope() as session:
        account = session.scalar(
            select(Account).where(Account.phone == phone, Account.deleted_at.is_(None))
        )
        if account is None:
            raise NotFoundError(f"No account with the number {phone}.")
        if account.availability is Availability.SOLD:
            raise ConflictError("A sold account is terminal and is never re-verified.")
        if not _acquire_lease(session, account, owner):
            raise ConflictError(f"{phone} is already leased by {account.lease_owner}.")
        credential = build_credential(session, account)

    gateway = get_gateway()
    result: VerifyResult
    client = None
    try:
        client = await gateway.account_session(credential)
        result = await client.whoami()
    except Exception as exc:
        result = VerifyResult(VerifyOutcome.UNREACHABLE, detail=str(exc))
    finally:
        if client is not None:
            await client.close()

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        _release_lease(account)

        if result.outcome is VerifyOutcome.UNREACHABLE:
            # Never demote. A network failure is not a fact about the account.
            account.verify_result = VerifyOutcome.UNREACHABLE.value
            account.updated_at = utcnow()
            audit.record(
                session,
                action="account.verify_unreachable",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"detail": result.detail},
            )
            log.warning("verify.unreachable", phone=phone, detail=result.detail)
            return VerificationReport(
                phone,
                result.outcome.value,
                account.liveness.value,
                account.availability.value,
                result.detail,
                result.retry_after_s,
            )

        liveness, availability = OUTCOME_MAP[result.outcome]

        # A held account that proves alive stays held: holding is a decision, not a state
        # the network gets to overrule.
        if availability is Availability.SELLABLE and account.availability is Availability.HELD:
            availability = Availability.HELD

        if result.identity is not None:
            account.telegram_user_id = result.identity.user_id or account.telegram_user_id
            if result.identity.username:
                account.username = result.identity.username

        inventory.record_verification(
            session,
            account,
            liveness=liveness,
            availability=availability,
            result=result.outcome.value,
            actor=owner,
        )
        audit.record(
            session,
            action=f"account.verified.{result.outcome.value}",
            actor=owner,
            entity_type="account",
            entity_id=phone,
            after={"liveness": liveness.value, "availability": availability.value},
        )
        log.info("verify.done", phone=phone, outcome=result.outcome.value)
        return VerificationReport(
            phone, result.outcome.value, liveness.value, availability.value, result.detail
        )


def stale_candidates(session: Session, *, limit: int = 500) -> list[str]:
    """Accounts due a re-check: never verified, or verified longer ago than the window."""
    cutoff = utcnow() - timedelta(days=get_settings().verification_stale_days)
    rows = session.scalars(
        select(Account.phone)
        .where(
            Account.deleted_at.is_(None),
            Account.availability.in_(
                [Availability.UNVERIFIED, Availability.SELLABLE, Availability.HELD]
            ),
            or_(Account.last_verified_at.is_(None), Account.last_verified_at < cutoff),
        )
        .order_by(Account.last_verified_at.is_(None).desc(), Account.last_verified_at)
        .limit(limit)
    ).all()
    return list(rows)
