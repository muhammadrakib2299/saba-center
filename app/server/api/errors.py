"""AppError -> RFC 9457 problem+json.

The frontend switches on ``code``; message text is for humans and may change. Stack
traces never reach a response, in any environment — they go to the log, keyed by the
correlation id the response carries.
"""

from __future__ import annotations

import traceback
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ..domain.errors import AppError
from ..infra.logging import address_for_the_log, get_logger

log = get_logger("api")

PROBLEM_BASE = "https://tgsell.local/errors"


def problem(
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    instance: str,
    errors: list[dict] | None = None,
    correlation_id: str | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": f"{PROBLEM_BASE}/{code}",
            "title": title,
            "status": status,
            "code": code,
            "detail": detail,
            "instance": instance,
            "errors": errors or [],
            "correlation_id": correlation_id or uuid.uuid4().hex,
        },
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        correlation_id = uuid.uuid4().hex
        log.warning(
            "api.app_error",
            code=exc.code,
            path=address_for_the_log(request.url.path),
            correlation_id=correlation_id,
            detail=exc.message,
        )
        response = problem(
            status=exc.http_status,
            code=exc.code,
            title=exc.title,
            detail=exc.message,
            instance=address_for_the_log(request.url.path),
            errors=[exc.details] if exc.details else None,
            correlation_id=correlation_id,
        )
        if exc.http_status == 429:
            # When to ask again (RFC 9110 §10.2.3). A key's bucket refills two requests a second,
            # so a second is always enough; the delivery page waits as long as it is told (D198).
            response.headers["Retry-After"] = "1"
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", ())[1:]),
                "code": err.get("type", "invalid"),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        # The field and its sentence, in `detail` as well as in `errors`: every toast in the
        # app prints `detail` and almost none reads `errors`, so "One or more fields are
        # invalid" was all an operator saw of "username: String should have at least 3
        # characters".
        named = [
            f"{err['field']}: {err['message']}" if err["field"] else err["message"]
            for err in errors
        ]
        return problem(
            status=422,
            code="request.invalid",
            title="The request could not be accepted",
            detail="; ".join(named) if named else "One or more fields are invalid.",
            instance=address_for_the_log(request.url.path),
            errors=errors,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        correlation_id = uuid.uuid4().hex
        log.error(
            "api.unhandled",
            path=address_for_the_log(request.url.path),
            correlation_id=correlation_id,
            error=type(exc).__name__,
            # The module docstring above promises the trace "goes to the log, keyed by the
            # correlation id". It did not: only the class name was recorded, so a 500 read
            # as `{"error": "UnicodeEncodeError"}` with no file, line or message, and the
            # operator's only route to a cause was to reproduce it. `OperationalError` is
            # the case that proves the cost — SQLAlchemy and Telethon's own session file
            # raise classes of that same name, and the log could not tell them apart.
            # Formatted here rather than passed as `exc_info`, because the processor chain
            # has no `format_exc_info` and because a string goes through `scrub`, which
            # masks phone numbers and redacts secret keys inside the trace as well.
            detail=str(exc),
            traceback="".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            ).strip(),
        )
        return problem(
            status=500,
            code="internal.error",
            title="Something went wrong",
            detail="The operation failed. The details are in the log under this id.",
            instance=address_for_the_log(request.url.path),
            correlation_id=correlation_id,
        )
