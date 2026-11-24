"""What AI on center keeps (**D221**): the providers' keys sealed, the settings, the day's brief, and
what was spent.

**The keys.** Each provider's key is sealed with AES-256-GCM under a key derived (HKDF-SHA256)
from the server's pepper with a label of its own, and kept in its own ``settings`` row
(``ai.provider.claude``, ``ai.provider.gemini``) beside the last four characters, the model and
the last test. The data folder alone opens nothing; neither does the pepper alone. It is not
the vault's key that seals them, so that the scheduled brief works while the vault is shut --
the same trade the hosted copy made for the vault itself (D129). A key is never returned to a
screen, never logged and never in a backup's key file.

**Only on a server.** A PC has no AI: every function here refuses there, in one sentence.
"""

from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...domain.errors import AppError, ValidationError
from ...infra.db import utcnow
from ...infra.models import AiUsage, SettingRow
from .providers import DEFAULT_MODELS, PROVIDERS

_LABEL = b"saba-center: the AI providers' keys"
_SALT = hashlib.sha256(_LABEL).digest()[:16]
_INFO = b"ai-provider-keys/1"
_NONCE = 12

CONFIG_KEY = "ai.config"
BRIEF_KEY = "ai.brief"

#: Questions one person may ask in a day, unless the owner says otherwise.
DEFAULT_PER_DAY = 60
#: Lookups one question may make.
DEFAULT_LOOKUPS = 8


class AiNotHere(AppError):
    """AI asked of the desktop app, or of a server with no key for the provider asked."""

    code = "ai.unavailable"
    http_status = 409
    title = "AI is not set up"


def provider_key(name: str) -> str:
    return f"ai.provider.{name}"


def _on_the_server_only() -> bytes:
    settings = get_settings()
    if not settings.server_mode or not settings.pepper:
        raise AiNotHere("AI is center.sabamobela.com's, not the desktop app's.")
    return settings.pepper.encode("utf-8")


def _kek() -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=_SALT, info=_INFO).derive(
        _on_the_server_only()
    )


def seal(name: str, key: str) -> str:
    nonce = os.urandom(_NONCE)
    sealed = AESGCM(_kek()).encrypt(nonce, key.encode("utf-8"), f"ai-provider:{name}".encode())
    return base64.b64encode(nonce + sealed).decode("ascii")


def unseal(name: str, blob: str) -> str:
    raw = base64.b64decode(blob)
    try:
        opened = AESGCM(_kek()).decrypt(raw[:_NONCE], raw[_NONCE:], f"ai-provider:{name}".encode())
    except Exception:
        raise AiNotHere(
            "The saved key cannot be opened on this server any more. Paste it again."
        ) from None
    return opened.decode("utf-8")


@dataclass(frozen=True, slots=True)
class ProviderRecord:
    name: str
    sealed: str
    last4: str
    model: str
    set_by: str | None
    set_at: str | None
    tested_at: str | None
    test_ok: bool
    error: str | None

    def public(self) -> dict[str, Any]:
        """What a screen may know: never the key."""
        return {
            "name": self.name,
            "set": True,
            "last4": self.last4,
            "model": self.model,
            "set_by": self.set_by,
            "set_at": self.set_at,
            "tested_at": self.tested_at,
            "test_ok": self.test_ok,
            "error": self.error,
        }


def _row(session: Session, key: str) -> SettingRow | None:
    return session.get(SettingRow, key)


def record(session: Session, name: str) -> ProviderRecord | None:
    row = _row(session, provider_key(name))
    if row is None or not isinstance(row.value, dict) or not row.value.get("key"):
        return None
    value = row.value
    return ProviderRecord(
        name=name,
        sealed=str(value["key"]),
        last4=str(value.get("last4", "")),
        model=str(value.get("model") or DEFAULT_MODELS[name]),
        set_by=value.get("set_by"),
        set_at=value.get("set_at"),
        tested_at=value.get("tested_at"),
        test_ok=bool(value.get("test_ok")),
        error=value.get("error"),
    )


def save(session: Session, name: str, *, key: str, model: str, by: str) -> ProviderRecord:
    """A key that has just passed its test, sealed and kept, with its model."""
    if name not in PROVIDERS:
        raise ValidationError(f"There is no AI provider called {name}.")
    now = utcnow().isoformat()
    value = {
        "key": seal(name, key),
        "last4": key[-4:],
        "model": model,
        "set_by": by,
        "set_at": now,
        "tested_at": now,
        "test_ok": True,
        "error": None,
    }
    row = _row(session, provider_key(name))
    if row is None:
        session.add(SettingRow(key=provider_key(name), value=value, updated_by=by))
    else:
        row.value = value
        row.updated_by = by
    session.flush()
    saved = record(session, name)
    assert saved is not None
    return saved


def note_test(
    session: Session, name: str, *, ok: bool, error: str | None, model: str | None = None
) -> None:
    row = _row(session, provider_key(name))
    if row is None or not isinstance(row.value, dict):
        return
    value = dict(row.value)
    value["tested_at"] = utcnow().isoformat()
    value["test_ok"] = ok
    value["error"] = None if ok else (error or "")[:300]
    if model:
        value["model"] = model
    row.value = value
    session.flush()


def remove(session: Session, name: str) -> bool:
    row = _row(session, provider_key(name))
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def key_of(session: Session, name: str) -> tuple[str, str]:
    """The key and the model to call ``name`` with, or one sentence why there are none."""
    found = record(session, name)
    if found is None:
        raise AiNotHere(
            f"There is no {name.title()} key on this site yet. The owner adds one in App settings → AI."
        )
    return unseal(name, found.sealed), found.model


@dataclass(frozen=True, slots=True)
class AiConfig:
    default: str
    per_day: int
    lookups: int
    brief_at: str | None
    """``HH:MM`` in UTC, or ``None``: no brief on a schedule."""

    def public(self) -> dict[str, Any]:
        return {
            "default": self.default,
            "per_day": self.per_day,
            "lookups": self.lookups,
            "brief_at": self.brief_at,
        }


def config(session: Session) -> AiConfig:
    row = _row(session, CONFIG_KEY)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    default = value.get("default")
    return AiConfig(
        default=default if default in PROVIDERS else PROVIDERS[0],
        per_day=int(value.get("per_day") or DEFAULT_PER_DAY),
        lookups=int(value.get("lookups") or DEFAULT_LOOKUPS),
        brief_at=value.get("brief_at") or None,
    )


def save_config(session: Session, changes: dict[str, Any], *, by: str) -> AiConfig:
    current = config(session).public()
    current.update({name: value for name, value in changes.items() if name in current})
    row = _row(session, CONFIG_KEY)
    if row is None:
        session.add(SettingRow(key=CONFIG_KEY, value=current, updated_by=by))
    else:
        row.value = current
        row.updated_by = by
    session.flush()
    return config(session)


def chosen(session: Session, asked: str | None) -> str:
    """The provider a call goes to: the one asked for, else the default, else whichever has a
    key -- so a site with only a Gemini key answers without anybody choosing Gemini first."""
    if asked:
        if asked not in PROVIDERS:
            raise ValidationError(f"There is no AI provider called {asked}.")
        return asked
    default = config(session).default
    if record(session, default) is not None:
        return default
    for name in PROVIDERS:
        if record(session, name) is not None:
            return name
    raise AiNotHere("AI is not set up on this site yet. The owner adds a key in App settings → AI.")


# ------------------------------------------------------------------ what was spent


def count(
    session: Session,
    *,
    user_id: int | None,
    provider: str,
    model: str,
    feature: str,
    input_tokens: int,
    output_tokens: int,
    ok: bool,
) -> None:
    session.add(
        AiUsage(
            user_id=user_id,
            provider=provider,
            model=model[:64],
            feature=feature,
            input_tokens=max(0, int(input_tokens)),
            output_tokens=max(0, int(output_tokens)),
            ok=ok,
        )
    )
    session.flush()


def questions_today(session: Session, user_id: int, now: datetime | None = None) -> int:
    since = (now or utcnow()) - timedelta(days=1)
    return int(
        session.scalar(
            select(func.count(AiUsage.id)).where(
                AiUsage.user_id == user_id,
                AiUsage.feature.in_(("ask", "explain")),
                AiUsage.created_at >= since,
            )
        )
        or 0
    )


def this_month(session: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """Tokens per provider and model since the first of this month (UTC)."""
    current = now or utcnow()
    start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = session.execute(
        select(
            AiUsage.provider,
            AiUsage.model,
            func.count(AiUsage.id),
            func.coalesce(func.sum(AiUsage.input_tokens), 0),
            func.coalesce(func.sum(AiUsage.output_tokens), 0),
        )
        .where(AiUsage.created_at >= start)
        .group_by(AiUsage.provider, AiUsage.model)
        .order_by(AiUsage.provider, AiUsage.model)
    ).all()
    return [
        {
            "provider": provider,
            "model": model,
            "calls": int(calls),
            "input_tokens": int(sent),
            "output_tokens": int(received),
        }
        for provider, model, calls, sent, received in rows
    ]


# ------------------------------------------------------------------ the day's brief


def brief(session: Session) -> dict[str, Any] | None:
    row = _row(session, BRIEF_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else None


def save_brief(session: Session, value: dict[str, Any], *, by: str) -> None:
    row = _row(session, BRIEF_KEY)
    if row is None:
        session.add(SettingRow(key=BRIEF_KEY, value=value, updated_by=by))
    else:
        row.value = value
        row.updated_by = by
    session.flush()
