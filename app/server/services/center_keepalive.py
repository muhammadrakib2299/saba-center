"""Keeping a Saba Center sign-in true while the app is open (**D115**).

A sign-in is checked once; a session can last all day. So every few minutes, for each person
signed in here, the gateway is asked again — *may they still use Saba Center?* — with the access
token, refreshed with the sealed refresh token when it has run out. Every refresh is the
gateway's own re-check of the account and the project switch (its G8).

* **It answers yes** — the last contact moves on, and a session that was offline is not any more.
* **It answers no** — the switch is off, the account suspended, the session ended or replayed
  on the website — the person is signed out here at once, and nothing of the gateway's is kept.
* **It does not answer** — their sessions are marked offline and carry on, until seven days
  after it last answered for them; then they are signed out too.

Run by the ``center_keep_alive`` job (``jobs.JOBS``), in the worker, which shares this process
and so its sessions. It reads and asks; it never dials Telegram.

**And asked once more when a kept sign-in comes back** (**D208**, :func:`ask_now`): a person who
returns with their PIN after the app was closed is asked about before they are let in, by the
same rules — so a kept sign-in never outlives the gateway's word by more than the offline days.
A sign-out here ends what was kept for the person as well as their sessions.
"""

from __future__ import annotations

import threading

from sqlalchemy.orm import Session

from ..infra import center as gateway
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import User
from . import audit, auth, center

log = get_logger("center_keepalive")

#: A person waiting at the PIN is not kept ten seconds by a network that is not there.
ASK_NOW_TIMEOUT_SECONDS = 5.0

#: One question at a time. A refresh token is good once: the job in the worker and a kept
#: sign-in coming back in a request, both spending the same one, would be read by the gateway
#: as a copied token — and it ends the session of a token shown twice. Whoever comes second
#: finds the access token the first one was given, and asks with that.
_asking = threading.Lock()


def run(session: Session) -> dict:
    """Ask about everybody signed in here. Returns what came of it, for the task's result."""
    report = {"checked": 0, "online": 0, "offline": 0, "signed_out": 0}
    for user_id in sorted(auth.signed_in_people()):
        user = session.get(User, user_id)
        if user is None or user.center_linked_at is None:
            continue
        report["checked"] += 1
        with _asking:
            report[_check(session, user)[0]] += 1
            # Kept now, person by person (review of D254): a refresh token the check just spent
            # is good nowhere else, and one transaction across everybody held the write lock
            # through the next person's network wait -- a commit that then failed lost the new
            # pair and signed this person out for nothing they did.
            session.commit()
    auth.flush_closures(session)
    return report


def ask_now(session: Session, user: User) -> tuple[str, str]:
    """Ask about one person, now, for a kept sign-in coming back (**D208**).

    ``("online", "")``, ``("offline", "")`` — within their seven days — or ``("signed_out",
    why)``: they have been signed out here and what was kept for them ended, exactly as the job
    would have done at its next turn. The vault must be open: the refresh token is sealed in it.
    """
    with _asking:
        return _check(session, user, timeout=ASK_NOW_TIMEOUT_SECONDS)


def _check(
    session: Session, user: User, *, timeout: float = gateway.TIMEOUT_SECONDS
) -> tuple[str, str]:
    try:
        access = center.access_token(user.id) or _refreshed(user, timeout=timeout)
        if access is None:
            return _within_the_offline_days(session, user)
        try:
            member = gateway.me(access, timeout=timeout)
        except gateway.CenterRefusal as refusal:
            if refusal.status != 401:
                raise
            # The access token ended before its time — revoked at the gateway, or this
            # process's clock behind. The refresh says which.
            access = _refreshed(user, timeout=timeout)
            if access is None:
                return _within_the_offline_days(session, user)
            member = gateway.me(access, timeout=timeout)
        # Who the website says this is, kept for My account (D254) -- so a person signed in
        # before the website sent their account id sees it after the next check.
        if member.account_id and user.website_account_id != member.account_id:
            user.website_account_id = member.account_id
    except gateway.CenterUnreachable:
        auth.mark_offline(user.id, True)
        return _within_the_offline_days(session, user)
    except gateway.CenterRefusal as refusal:
        reason = f"center_{(refusal.code or 'refused').lower()}"
        _sign_out(session, user, reason=reason)
        return "signed_out", reason
    center.contacted(user)
    auth.mark_offline(user.id, False)
    return "online", ""


def token_for(user: User) -> str | None:
    """An access token for ``user`` to call with: the one held while it lasts, else a new one for
    the sealed refresh token (one refresh at a time, as every caller here takes). ``None`` with
    neither -- signed out, or the vault shut."""
    with _asking:
        return center.access_token(user.id) or _refreshed(user)


def _refreshed(user: User, *, timeout: float = gateway.TIMEOUT_SECONDS) -> str | None:
    """A new pair for the sealed refresh token, kept; ``None`` when there is none to spend."""
    token = center.refresh_token(user)
    if token is None:
        return None
    # One kept while this PC checked its own sign-ins (D261) is refused before it leaves, once
    # local mode is over (`infra/center._theirs`): it brings nobody back past the server.
    tokens = gateway.refresh(token, timeout=timeout)
    center.keep(user, tokens)
    return tokens.access_token


def _within_the_offline_days(session: Session, user: User) -> tuple[str, str]:
    until = center.offline_until(user)
    if until is None or utcnow() > until:
        _sign_out(session, user, reason="offline_too_long")
        return "signed_out", "offline_too_long"
    return "offline", ""


def _sign_out(session: Session, user: User, *, reason: str) -> None:
    # Their sessions, and every sign-in kept for them on this PC (D208): a cookie and a PIN
    # must not bring back somebody the sign-in server has just refused.
    ended = auth.end_everywhere(session, user.id, reason=reason)
    center.forget(user)
    audit.record(
        session,
        action="auth.center_signed_out",
        actor="saba_center",
        entity_type="user",
        entity_id=user.id,
        note=f"{user.username} signed out: the sign-in server no longer allows this sign-in",
        after={"reason": reason, "sessions": ended},
    )
    log.info("auth.center_signed_out", user=user.username, reason=reason, sessions=ended)
