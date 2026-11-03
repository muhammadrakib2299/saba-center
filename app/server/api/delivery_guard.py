"""The delivery routes' doorman: a remote body is refused before it is read.

FastAPI reads a request's body — ``request.form()`` for the upload, ``request.body()`` for the
push — **before** it resolves the route's dependencies, so ``require_operator`` ran only once a
multi-gigabyte body had already been spooled to memory or ``%TEMP%``. The route's own
``Content-Length`` check came later still, and never saw a chunked body at all. These two
routes are exactly the ones ``LoopbackOnly`` lets through for a device on the WiFi or a partner
on the tunnel — the one caller that cannot be trusted with the disk.

Pure ASGI, like ``LoopbackOnly``, and for the same reason: the headers are all that exists
before the body, and a middleware is the only thing that sees them first. Of a request that is
not from this machine it asks three things, in order:

* a key *shaped like ours* — ``Authorization: Bearer`` or ``X-API-Key``, the two places
  ``deps._presented_key`` reads — parsed, not checked: whether it is live is
  ``require_operator``'s question, unchanged. Parsing alone turns away a body sent with no
  credential at all, which is the whole attack;
* a numeric ``Content-Length`` at or under the delivery ceiling. A chunked body declares no
  length and gets 411, which no honest sender meets — a browser's ``FormData``, ``curl -F``
  and ``requests`` all send one;
* and, because a header is only a claim, ``receive`` is wrapped to count the bytes that really
  arrive and to answer 413 the moment they pass the ceiling — whatever the route would have
  said after that is dropped, since the connection already has its answer.

A local request is untouched. The operator's own browser and the programs on this machine are
behind the loopback guard and their own sign-in, and the route's checks still run for everyone.
"""

from __future__ import annotations

from ..services import api_keys, incoming_deliveries
from . import errors
from .deps import is_local_request

#: The two routes another device may POST to (``deps.REMOTE_ROUTES``), with the API prefix.
GUARDED_PATHS = frozenset({"/api/v1/imports/upload", "/api/v1/imports/push"})

#: Headroom over the delivery ceiling for the multipart framing around the archive. The route
#: applies the same slack to the declared length; the ceiling itself is on the archive.
MULTIPART_SLACK = 2**20


def delivery_ceiling() -> int:
    """The most bytes one delivery request may carry, read at call time so a test that
    narrows ``MAX_DELIVERY_BYTES`` narrows this with it."""
    return incoming_deliveries.MAX_DELIVERY_BYTES + MULTIPART_SLACK


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> str:
    """The first header of that name, as Starlette would read it."""
    return next((value for key, value in headers if key.lower() == name), b"").decode("latin-1")


def presented_key(headers: list[tuple[bytes, bytes]]) -> str:
    """The key on this request, from the two headers ``deps._presented_key`` reads — without
    a ``Request``, because there is no request yet, only a scope. Never the query string: a
    key in a URL ends up in every log between the sender and this machine."""
    authorization = _header(headers, b"authorization")
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return _header(headers, b"x-api-key").strip()


class DeliveryGuard:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] != "http"
            or str(scope.get("method", "")).upper() != "POST"
            or scope.get("path") not in GUARDED_PATHS
        ):
            await self.app(scope, receive, send)
            return

        headers = list(scope.get("headers", ()))
        client = scope.get("client")
        if is_local_request(client[0] if client else None, _header(headers, b"host")):
            await self.app(scope, receive, send)
            return

        path = str(scope["path"])
        refusal = self._refusal(headers, path)
        if refusal is not None:
            await refusal(scope, receive, send)
            return

        ceiling = delivery_ceiling()
        spent = 0
        refused = False

        async def guarded_receive():
            nonlocal spent, refused
            message = await receive()
            if message["type"] == "http.request" and not refused:
                spent += len(message.get("body", b""))
                if spent > ceiling:
                    refused = True
                    await self._too_large(path)(scope, receive, send)
                    # Starlette raises ``ClientDisconnect`` on this, and the route's body read
                    # stops there — the 413 above is the response; nothing after it is sent.
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            if refused:
                return
            await send(message)

        await self.app(scope, guarded_receive, guarded_send)

    # -- the three questions -------------------------------------------------
    def _refusal(self, headers: list[tuple[bytes, bytes]], path: str):
        key = presented_key(headers)
        if not key or api_keys.parse(key) is None:
            return errors.problem(
                status=401,
                code="auth.api_key",
                title="That API key was not accepted",
                detail="A delivery from another device needs the API key the operator gave you.",
                instance=path,
            )
        declared = _header(headers, b"content-length").strip()
        if not declared.isdigit():
            return errors.problem(
                status=411,
                code="delivery.length_required",
                title="The delivery must say how big it is",
                detail=(
                    "Send the delivery with a numeric Content-Length header. A chunked body "
                    "is not accepted from another device."
                ),
                instance=path,
            )
        if int(declared) > delivery_ceiling():
            return self._too_large(path)
        return None

    @staticmethod
    def _too_large(path: str):
        limit = incoming_deliveries.MAX_DELIVERY_BYTES // 2**20
        return errors.problem(
            status=413,
            code="delivery.too_large",
            title="That delivery is too large",
            detail=f"A delivery may be at most {limit} MB. Split it into smaller ones.",
            instance=path,
        )
