"""What center's server copy answers a member's own desktop (**D259**).

``POST /desktop/connections`` -- the member's Telegram accounts and proxy accounts, the proxy
credentials sealed to the desktop's delivery key; ``POST /desktop/sellers/{phone}/approve-login``
-- center's session of one of the member's own Telegram accounts approves the desktop's QR
sign-in. Both only for the member who connected the account (`services/shared_connections.py`).
"""

from __future__ import annotations

import base64
import binascii
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...domain.errors import ValidationError
from ...infra.db import session_scope
from ...services import audit, shared_connections
from ..deps import db_session
from ..desktop_member import DesktopMember, require_desktop_member
from ..schemas import CenterConnectionsOut

router = APIRouter(prefix="/desktop", tags=["desktop"])

_KEY = re.compile(r"^[A-Za-z0-9_-]{43}=?$")
_KID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


class ConnectionsIn(BaseModel):
    public_key: str = Field(max_length=64)
    kid: str = Field(max_length=64)


class ApproveIn(BaseModel):
    token: str = Field(min_length=8, max_length=512)


@router.post("/connections", response_model=CenterConnectionsOut)
def my_connections(
    body: ConnectionsIn,
    member: DesktopMember = Depends(require_desktop_member),
    session: Session = Depends(db_session),
) -> dict:
    if not _KEY.match(body.public_key) or not _KID.match(body.kid):
        raise ValidationError("The desktop's key is not a key.")
    answer = shared_connections.connections_for(
        session, member.website_account_id, public_key=body.public_key, kid=body.kid
    )
    audit.record(
        session,
        action="desktop.connections_read",
        actor=member.username,
        entity_type="installation",
        entity_id=member.installation_id[:64],
        after={
            "sellers": len(answer["sellers"]),
            "proxies": [p["provider"] for p in answer["proxies"]],
        },
    )
    return answer


@router.post("/sellers/{phone}/approve-login", status_code=204)
async def approve_login(
    phone: str,
    body: ApproveIn,
    member: DesktopMember = Depends(require_desktop_member),
) -> None:
    if not phone.isdigit() or not 5 <= len(phone) <= 20:
        raise ValidationError("Not a phone number.")
    try:
        raw = base64.urlsafe_b64decode(body.token + "=" * (-len(body.token) % 4))
    except (binascii.Error, ValueError):
        raise ValidationError("Not a Telegram sign-in token.") from None
    await shared_connections.approve(session_scope, member.website_account_id, phone, raw)
    with session_scope() as session:
        audit.record(
            session,
            action="desktop.seller_login_approved",
            actor=member.username,
            entity_type="seller",
            entity_id=phone,
            after={"installation": member.installation_id[:64]},
        )
