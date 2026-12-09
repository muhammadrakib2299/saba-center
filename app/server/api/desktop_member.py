"""A member's own desktop, signed in, as center's server copy hears it (**D259**).

The exe signs in with the website and holds an access token **bound to its installation key**
(D210): ``Authorization: DPoP <token>`` with a ``DPoP`` proof of that key for this request. The
website issues it for ``saba-center/tg_sell`` as well as the hub, so center checks it exactly as
the hub does (D184, `app/hub/auth`): the website's signature (its published keys), issuer,
audience, expiry, ``knd`` *team*, and a fresh proof of the bound key for this method and address,
never used before.

Who it is, here, is the user whose ``website_account_id`` is the token's ``sub``: a member who
has used center. One who never has is refused in words -- center has nothing of theirs.

Only on the server copy. A PC answers this door with nothing (404).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub.auth.dpop import MemoryReplayStore, verify_proof
from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys, fetch_from
from app.hub.auth.tokens import verify_access_token

from ..config import get_settings
from ..domain.errors import AppError, NotFoundError
from ..infra.center import PROJECT
from ..infra.models import User
from .deps import db_session

ISSUER = "saba-center"
AUDIENCE = f"saba-center/{PROJECT}"
#: How old a proof may be, and how far ahead of this clock: the hub's own figures.
PROOF_MAX_AGE = 60
CLOCK_SKEW = 5

_keys: WebsiteKeys | None = None
_keys_lock = threading.Lock()
_replay = MemoryReplayStore()


class DesktopRefused(AppError):
    code = "desktop.refused"
    http_status = 401
    title = "This desktop's sign-in was not accepted"


class NotACenterMember(AppError):
    code = "desktop.not_a_member"
    http_status = 403
    title = "Nothing on center is yours yet"


def jwks_url() -> str:
    return f"{(get_settings().center_url or '').strip().rstrip('/')}/api/v1/center/jwks"


def website_keys() -> WebsiteKeys:
    global _keys
    with _keys_lock:
        if _keys is None:
            _keys = WebsiteKeys(fetch_from(jwks_url()))
        return _keys


def use_keys_for_tests(keys: WebsiteKeys | None) -> None:
    global _keys, _replay
    with _keys_lock:
        _keys = keys
        _replay = MemoryReplayStore()


@dataclass(frozen=True)
class DesktopMember:
    user_id: int
    username: str
    website_account_id: str
    installation_id: str


def _address(request: Request) -> str:
    public = (get_settings().public_url or "").rstrip("/")
    return f"{public}{request.url.path}" if public else str(request.url.replace(query=""))


def require_desktop_member(
    request: Request, session: Session = Depends(db_session)
) -> DesktopMember:
    if not get_settings().server_mode:
        raise NotFoundError("Not here: a member's desktop asks center.sabamobela.com.")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    proofs = request.headers.getlist("dpop")
    if scheme.lower() != "dpop" or not token.strip() or len(proofs) != 1:
        raise DesktopRefused("Sign in on the desktop app again: its sign-in was not sent.")
    token = token.strip()
    try:
        claims = verify_access_token(token, keys=website_keys(), issuer=ISSUER, audience=AUDIENCE)
        if claims.kind != "team":
            raise Refused("token is not a team member's")
        verify_proof(
            proofs[0],
            method=request.method,
            url=_address(request),
            access_token=token,
            expected_jkt=claims.jkt,
            replay=_replay,
            max_age=PROOF_MAX_AGE,
            clock_skew=CLOCK_SKEW,
        )
    except Refused as refused:
        raise DesktopRefused(f"This desktop's sign-in was not accepted ({refused}).") from None
    user = session.scalar(
        select(User).where(User.website_account_id == str(claims.account_id), User.active.is_(True))
    )
    if user is None:
        raise NotACenterMember(
            "Sign in on center.sabamobela.com once: center has no account of yours yet."
        )
    return DesktopMember(
        user_id=int(user.id),
        username=user.username,
        website_account_id=str(claims.account_id),
        installation_id=claims.installation_id,
    )
