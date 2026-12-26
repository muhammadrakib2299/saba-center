"""The HTTP half of `Idempotency-Key`: what the body was, and what the answer was.

`services.idempotency` decides; `api.deps` asks it at the door (`require_operator`) and says
*done* in the request's transaction (`request_transaction`, which `db_session` hands to a
route). Two things only this layer can see are done here, by a wrapper around the whole app:

* **The body's hash**, taken as the body is read, so the door can tell *the same request*
  from *the same name on a different one* without reading anything twice.
* **The answer**, kept once the app has finished with the request — which is after its
  transaction has committed, so nothing here waits on a lock the request still holds. Since
  **D126** that commit comes before the answer is even sent; until then it came after, and
  either way it is over by the time this runs. An answer sent ``Cache-Control: no-store``
  is not kept: it says itself that nothing may hold a copy, and this kept one for a day,
  in plain letters, in the database and in every backup made that day (the security audit
  of 2026-12-26: a new recovery key). Its repeat is told that it was done.

And a request still only *started* when the app has finished with it did not happen: its
name is given back. That one line is the safety net for every way a request can end early.
"""

from __future__ import annotations

import asyncio
import hashlib

from fastapi import FastAPI, Request
from fastapi.responses import Response

from ..infra.logging import get_logger
from ..services import idempotency

log = get_logger("idempotency")

HEADER = "Idempotency-Key"
REPLAYED = "Idempotency-Replayed"
_READS = frozenset({"GET", "HEAD", "OPTIONS"})


def _settle(
    reservation: int,
    in_transaction: bool,
    status: int | None,
    content_type: str,
    body: bytes | None,
) -> None:
    """After the app has finished with a named request: keep its answer, or free its name."""
    try:
        if not in_transaction and status is not None and status < 400:
            # No transaction of the request's own said *done* for it (`request_transaction`
            # does that where there is one), so it is said here.
            idempotency.finish(reservation)
        if status is not None:
            idempotency.keep_answer(reservation, status, content_type, body)
        # Still only *started*: it failed, or never ran. It did nothing; the name is free.
        idempotency.release(reservation)
    except Exception as exc:  # pragma: no cover - keeping an answer must never fail a request
        log.warning("idempotency.not_settled", reservation=reservation, error=str(exc)[:160])


class NamedRequests:
    """Hash the body going in and watch the answer going out, for a request with a name."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("method", "GET").upper() in _READS:
            await self.app(scope, receive, send)
            return
        if not any(name == b"idempotency-key" for name, _value in scope.get("headers") or ()):
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        digest = hashlib.sha256()

        async def hashed():
            message = await receive()
            if message["type"] == "http.request":
                digest.update(message.get("body") or b"")
                if not message.get("more_body"):
                    state["body_sha256"] = digest.hexdigest()
            return message

        status: list[int | None] = [None]
        content_type = [""]
        body = bytearray()
        may_be_kept = [True]

        async def watched(message) -> None:
            if message["type"] == "http.response.start":
                status[0] = message["status"]
                for name, value in message.get("headers") or ():
                    if name == b"content-type":
                        content_type[0] = value.decode("latin-1")
                    elif name == b"cache-control" and b"no-store" in value.lower():
                        may_be_kept[0] = False
            elif (
                message["type"] == "http.response.body"
                and "idempotency" in state
                and may_be_kept[0]
            ):
                chunk = message.get("body") or b""
                # One byte past the limit is enough to know it is too large to keep.
                if len(body) <= idempotency.MAX_ANSWER:
                    body.extend(chunk)
            await send(message)

        try:
            await self.app(scope, hashed, watched)
        finally:
            reservation = state.get("idempotency")
            if reservation is not None:
                await asyncio.to_thread(
                    _settle,
                    reservation,
                    bool(state.get("in_transaction")),
                    status[0],
                    content_type[0],
                    bytes(body) if may_be_kept[0] else None,
                )


def install(app: FastAPI) -> None:
    """Add the wrapper, and the answer for a request that was already carried out."""
    app.add_middleware(NamedRequests)

    @app.exception_handler(idempotency.Repeat)
    async def _repeat(request: Request, exc: idempotency.Repeat) -> Response:
        replay = exc.replay
        return Response(
            content=replay.body,
            status_code=replay.status_code,
            headers={"content-type": replay.content_type, REPLAYED: "true"},
        )
