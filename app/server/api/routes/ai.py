"""AI on center.sabamobela.com (**D221**): the keys (the owner's), the assistant, the brief and
*Explain* (everyone holding ``ai.use``).

The site's only: on a PC every route here says AI is center's, in one sentence. The routes that
call a model take **no request transaction** (`services/ai/assistant`): a call can take a minute,
and the database has one writer.

A key goes in and never comes out: ``PUT /ai/providers/{name}`` tests it with one small call and
keeps it sealed only if it works; every answer about a provider says *set*, its last four
characters, its model and its last test.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ...config import get_settings
from ...domain.errors import ValidationError
from ...services import ai, audit
from ...services.ai import store
from ...services.auth import Principal
from ..deps import db_session, require_permission

router = APIRouter(prefix="/ai", tags=["ai"])


def _the_sites_only() -> None:
    if not get_settings().server_mode:
        raise ai.AiNotHere("AI is center.sabamobela.com's, not the desktop app's.")


SITE = [Depends(_the_sites_only)]


def _known(name: str) -> str:
    if name not in ai.PROVIDERS:
        raise ValidationError(f"There is no AI provider called {name}.")
    return name


def _providers(session: Session) -> list[dict[str, Any]]:
    out = []
    for name in ai.PROVIDERS:
        kept = store.record(session, name)
        row = (
            kept.public()
            if kept is not None
            else {"name": name, "set": False, "model": ai.DEFAULT_MODELS[name]}
        )
        row["label"] = ai.LABELS[name]
        row["key_page"] = ai.KEY_PAGES[name]
        out.append(row)
    return out


class ProviderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: A new key; left out to change only the model of the key that is kept.
    key: str | None = Field(default=None, min_length=20, max_length=300)
    model: str | None = Field(
        default=None, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$"
    )


class ConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default: str | None = Field(default=None, pattern="^(claude|gemini)$")
    per_day: int | None = Field(default=None, ge=1, le=1000)
    lookups: int | None = Field(default=None, ge=1, le=20)
    #: ``HH:MM`` in UTC, or the empty string for no brief on a schedule.
    brief_at: str | None = Field(default=None, pattern=r"^(|([01]\d|2[0-3]):[0-5]\d)$")


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    thread: str | None = Field(default=None, max_length=32)
    provider: str | None = Field(default=None, pattern="^(claude|gemini)$")
    mode: str = Field(default="fast", pattern="^(fast|deep)$")


class ProviderChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = Field(default=None, pattern="^(claude|gemini)$")


# ------------------------------------------------------------------ what is answered (its shape)


class AiProviderOut(BaseModel):
    """A provider as a screen may know it: never its key."""

    name: str
    label: str
    key_page: str
    set: bool
    model: str
    last4: str | None = None
    set_by: str | None = None
    set_at: str | None = None
    tested_at: str | None = None
    test_ok: bool | None = None
    error: str | None = None


class AiStatusProviderOut(BaseModel):
    name: str
    label: str
    set: bool
    model: str


class AiStatusOut(BaseModel):
    ready: bool
    default: str
    providers: list[AiStatusProviderOut]
    per_day: int


class AiConfigOut(BaseModel):
    default: str
    per_day: int
    lookups: int
    brief_at: str | None


class AiMonthOut(BaseModel):
    provider: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int


class AiSettingsOut(BaseModel):
    providers: list[AiProviderOut]
    config: AiConfigOut
    this_month: list[AiMonthOut]


class AiProviderSavedOut(BaseModel):
    provider: AiProviderOut


class AiTestOut(BaseModel):
    ok: bool
    error: str | None


class AiModelsOut(BaseModel):
    models: list[str]


class AiRemovedOut(BaseModel):
    removed: bool


class AiConfigSavedOut(BaseModel):
    config: AiConfigOut


class AiToolRunOut(BaseModel):
    name: str
    ok: bool
    ms: int


class AiAnswerOut(BaseModel):
    text: str
    provider: str
    provider_label: str
    model: str
    tools: list[AiToolRunOut]
    input_tokens: int
    output_tokens: int
    stopped: str | None


class AiAskOut(BaseModel):
    thread: str
    answer: AiAnswerOut


class AiExplainOut(BaseModel):
    answer: AiAnswerOut


class AiBriefKeptOut(BaseModel):
    day: str
    text: str
    provider: str
    model: str
    made_at: str
    made_by: str
    stopped: str | None = None


class AiBriefOut(BaseModel):
    brief: AiBriefKeptOut | None


class AiBriefMadeOut(BaseModel):
    brief: AiBriefKeptOut


class AiThreadOut(BaseModel):
    thread: str
    title: str
    updated_at: str
    turns: int


class AiThreadsOut(BaseModel):
    threads: list[AiThreadOut]


class AiTurnOut(BaseModel):
    id: int
    role: str
    text: str
    tools: list[AiToolRunOut]
    provider: str | None
    model: str | None
    created_at: str


class AiTurnsOut(BaseModel):
    turns: list[AiTurnOut]


class AiForgottenOut(BaseModel):
    forgotten: int


# ------------------------------------------------------------------ what everyone may read


@router.get("/status", dependencies=SITE, response_model=AiStatusOut)
def ai_status(
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("ai.use")),
) -> dict[str, Any]:
    """Whether AI is ready here, and with what: the screens ask before they offer it."""
    providers = [
        {"name": row["name"], "label": row["label"], "set": row["set"], "model": row["model"]}
        for row in _providers(session)
    ]
    config = store.config(session)
    return {
        "ready": any(row["set"] for row in providers),
        "default": config.default,
        "providers": providers,
        "per_day": config.per_day,
    }


# ------------------------------------------------------------------ the owner's keys


@router.get("/settings", dependencies=SITE, response_model=AiSettingsOut)
def ai_settings(
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    return {
        "providers": _providers(session),
        "config": store.config(session).public(),
        "this_month": store.this_month(session),
    }


@router.put("/providers/{name}", dependencies=SITE, response_model=AiProviderSavedOut)
def ai_set_provider(
    name: str,
    body: ProviderIn,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    """A key (and its model), kept only once one small call with them works."""
    name = _known(name)
    kept = store.record(session, name)
    if body.key is None and kept is None:
        raise ValidationError(f"Paste a {ai.LABELS[name]} key first.")
    key = body.key.strip() if body.key else store.unseal(name, kept.sealed)  # type: ignore[union-attr]
    model = body.model or (kept.model if kept else ai.DEFAULT_MODELS[name])
    made = ai.provider(name, key, model)
    # The key is proven by asking what it may use: an answer that depends on the key alone. A
    # question to one model also depends on that model having room, and Google's newest is
    # often overloaded (503) -- which used to turn a good key away, with no way to pick another
    # model, since the list is offered only once a key is kept. So a refused key is refused
    # here, and a model that is only busy keeps the key and says the test is still owed.
    made.models()
    busy: str | None = None
    try:
        made.test()
    except (ai.AiProviderBusy, ai.AiRateLimited) as waiting:
        busy = waiting.message
    store.count(
        session,
        user_id=principal.user_id,
        provider=name,
        model=model,
        feature="test",
        input_tokens=0,
        output_tokens=0,
        ok=busy is None,
    )
    saved = store.save(session, name, key=key, model=model, by=principal.username)
    if busy is not None:
        store.note_test(session, name, ok=False, error=busy)
        saved = store.record(session, name) or saved
    audit.record(
        session,
        action="ai.key_set" if body.key else "ai.model_changed",
        actor=principal.username,
        entity_type="ai",
        entity_id=name,
        after={"model": model, "last4": saved.last4},
    )
    return {
        "provider": {**saved.public(), "label": ai.LABELS[name], "key_page": ai.KEY_PAGES[name]}
    }


@router.post("/providers/{name}/test", dependencies=SITE, response_model=AiTestOut)
def ai_test_provider(
    name: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    """The kept key, tried again with one small call: whether it still works."""
    name = _known(name)
    kept = store.record(session, name)
    if kept is None:
        raise ValidationError(f"There is no {ai.LABELS[name]} key to test.")
    try:
        ai.provider(name, store.unseal(name, kept.sealed), kept.model).test()
    except (ai.AiKeyRefused, ai.AiProviderFailed, ai.AiRateLimited, ai.AiProviderBusy) as failed:
        store.note_test(session, name, ok=False, error=failed.message)
        return {"ok": False, "error": failed.message}
    store.note_test(session, name, ok=True, error=None)
    audit.record(
        session, action="ai.key_tested", actor=principal.username, entity_type="ai", entity_id=name
    )
    return {"ok": True, "error": None}


@router.get("/providers/{name}/models", dependencies=SITE, response_model=AiModelsOut)
def ai_models(
    name: str,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    """The models the kept key may use, as the provider lists them."""
    name = _known(name)
    kept = store.record(session, name)
    if kept is None:
        return {"models": [ai.DEFAULT_MODELS[name]]}
    return {"models": ai.provider(name, store.unseal(name, kept.sealed), kept.model).models()}


@router.delete("/providers/{name}", dependencies=SITE, response_model=AiRemovedOut)
def ai_remove_provider(
    name: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    name = _known(name)
    removed = store.remove(session, name)
    if removed:
        audit.record(
            session,
            action="ai.key_removed",
            actor=principal.username,
            entity_type="ai",
            entity_id=name,
        )
    return {"removed": removed}


@router.put("/config", dependencies=SITE, response_model=AiConfigSavedOut)
def ai_set_config(
    body: ConfigIn,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.manage")),
) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    if "brief_at" in changes and changes["brief_at"] == "":
        changes["brief_at"] = None
    before = store.config(session).public()
    after = store.save_config(session, changes, by=principal.username).public()
    audit.record(
        session,
        action="ai.config_changed",
        actor=principal.username,
        entity_type="ai",
        entity_id="config",
        before=before,
        after=after,
    )
    return {"config": after}


# ------------------------------------------------------------------ asking (no transaction held)


@router.post("/ask", dependencies=SITE, response_model=AiAskOut)
def ai_ask(
    body: AskIn, principal: Principal = Depends(require_permission("ai.use"))
) -> dict[str, Any]:
    return ai.ask(
        principal,
        question=body.question,
        thread=body.thread,
        provider_name=body.provider,
        mode=body.mode,
    )


@router.post(
    "/ask/stream",
    dependencies=SITE,
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-Sent Events stream of assistant tool lookups, text deltas, and completion.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
def ai_ask_stream(
    body: AskIn, principal: Principal = Depends(require_permission("ai.use"))
) -> StreamingResponse:
    return StreamingResponse(
        ai.ask_stream(
            principal,
            question=body.question,
            thread=body.thread,
            provider_name=body.provider,
            mode=body.mode,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/explain/{phone}", dependencies=SITE, response_model=AiExplainOut)
def ai_explain(
    phone: str, body: ProviderChoice, principal: Principal = Depends(require_permission("ai.use"))
) -> dict[str, Any]:
    return ai.explain_account(principal, phone, provider_name=body.provider)


@router.post("/brief", dependencies=SITE, response_model=AiBriefMadeOut)
def ai_make_brief(
    body: ProviderChoice, principal: Principal = Depends(require_permission("ai.use"))
) -> dict[str, Any]:
    return {"brief": ai.make_brief(principal, provider_name=body.provider)}


@router.get("/brief", dependencies=SITE, response_model=AiBriefOut)
def ai_brief(
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("ai.use")),
) -> dict[str, Any]:
    return {"brief": store.brief(session)}


# ------------------------------------------------------------------ a person's conversations


@router.get("/threads", dependencies=SITE, response_model=AiThreadsOut)
def ai_threads(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.use")),
) -> dict[str, Any]:
    if principal.user_id is None:
        return {"threads": []}
    return {"threads": ai.threads(session, principal.user_id)}


@router.get("/threads/{thread}", dependencies=SITE, response_model=AiTurnsOut)
def ai_thread(
    thread: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.use")),
) -> dict[str, Any]:
    if principal.user_id is None:
        return {"turns": []}
    return {"turns": ai.thread_turns(session, principal.user_id, thread)}


@router.delete("/threads/{thread}", dependencies=SITE, response_model=AiForgottenOut)
def ai_forget_thread(
    thread: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("ai.use")),
) -> dict[str, Any]:
    if principal.user_id is None:
        return {"forgotten": 0}
    return {"forgotten": ai.forget_thread(session, principal.user_id, thread)}
