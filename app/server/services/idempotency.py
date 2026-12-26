"""A request sent twice, under one name, is carried out once (review §7 item 3).

A program that asks for a change and does not hear back cannot tell *it did not happen* from
*it happened and I missed the answer*. Asking again is the only move it has, and for a change
that is a second backup queued or a second adjustment booked. So a caller may name its request
with an ``Idempotency-Key`` header, and for a day the name stands for that one request.

The pieces, and why each is where it is:

* :func:`begin` — before the route runs, in a transaction of its own: reserve the name, or
  say what became of the request that already had it.
* :func:`mark_done` — in the **request's own transaction** (`api.deps.request_transaction`). This is
  what makes it safe. *Done* commits with the change or not at all, so a name still
  ``started`` whose process is gone never took effect, and a name that is ``done`` did.
* :func:`keep_answer` — afterwards, when the answer is known (`api.idempotent`). Best effort:
  a crash between the commit and this leaves a change that was made and an answer that was
  not kept, and the repeat is told exactly that rather than being carried out again.
* :func:`release` — a request that failed changed nothing; its name is free again.

Nothing here knows about HTTP beyond a status and a body.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..domain.errors import AppError
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import IdempotencyKey

log = get_logger("idempotency")

#: This process. A reservation made by another one — the app before a restart — that never
#: reached *done* was never committed.
BOOT = uuid.uuid4().hex

#: How long a name stands for its request.
KEEP = timedelta(days=1)

#: The longest name. Long enough for a UUID with a prefix; short enough to be an index key.
MAX_KEY = 200

#: The largest answer kept to be repeated. Past it, a repeat is told the change was made and
#: the answer was too large to keep.
MAX_ANSWER = 256 * 1024

STARTED, DONE = "started", "done"


class BadKey(AppError):
    code = "idempotency.bad_key"
    http_status = 422
    title = "That Idempotency-Key cannot be used"


class KeyReused(AppError):
    code = "idempotency.key_reused"
    http_status = 422
    title = "That Idempotency-Key belongs to a different request"


class InProgress(AppError):
    code = "idempotency.in_progress"
    http_status = 409
    retryable = True
    title = "That request is still being carried out"


class AnswerNotKept(AppError):
    code = "idempotency.answer_not_kept"
    http_status = 409
    title = "That request was already carried out"


@dataclass(frozen=True, slots=True)
class Reservation:
    """The name is this request's: go ahead."""

    id: int


@dataclass(frozen=True, slots=True)
class Replay:
    """The request was carried out before. This is what it was answered."""

    status_code: int
    content_type: str
    body: bytes
    at: datetime | None


class Repeat(Exception):
    """Raised at the door for a request that was already carried out: here is its answer.

    Not an :class:`AppError` — nothing went wrong — so the API's error handler never sees it;
    `api.idempotent` turns it into the stored response.
    """

    def __init__(self, replay: Replay) -> None:
        super().__init__("this request was already carried out")
        self.replay = replay


def check(key: str) -> str:
    """The name as given, or a refusal that says what is wrong with it."""
    name = (key or "").strip()
    if not name or len(name) > MAX_KEY or not name.isprintable():
        raise BadKey(
            f"An Idempotency-Key is 1 to {MAX_KEY} printable characters; a UUID is the usual one."
        )
    return name


def begin(
    *, scope: str, key: str, method: str, path: str, fingerprint: str
) -> Reservation | Replay:
    """Reserve ``key`` for this request, or say what became of the request that had it.

    Raises :class:`KeyReused` when the name belongs to a different request,
    :class:`InProgress` when the same request is still running in this process, and
    :class:`AnswerNotKept` when it was carried out and its answer cannot be repeated.
    """
    now = utcnow()
    for _attempt in range(2):
        with session_scope() as session:
            row = session.scalar(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope, IdempotencyKey.key == key
                )
            )
            if row is not None and row.created_at < now - KEEP:
                session.delete(row)  # a day has passed: the name is free
                session.flush()
                row = None
            if row is None:
                row = IdempotencyKey(
                    scope=scope,
                    key=key,
                    method=method,
                    path=path[:400],
                    fingerprint=fingerprint,
                    state=STARTED,
                    boot=BOOT,
                    created_at=now,
                )
                session.add(row)
                try:
                    session.flush()
                except IntegrityError:
                    # Another copy of this request took the name between the look and the
                    # write. Look again: it is that copy's now.
                    session.rollback()
                    continue
                return Reservation(row.id)

            if (row.method, row.path, row.fingerprint) != (method, path[:400], fingerprint):
                raise KeyReused(
                    "This Idempotency-Key was used for a different request "
                    f"({row.method} {row.path}). A name stands for one request for a day; "
                    "give this one a name of its own."
                )
            if row.state == DONE:
                if row.status_code is None or row.response is None:
                    raise AnswerNotKept(
                        "This request was already carried out"
                        + (f" at {row.finished_at:%H:%M:%S}Z" if row.finished_at else "")
                        + ", and its answer was not kept. Nothing has been done again; read "
                        "the result from the app."
                    )
                return Replay(
                    status_code=row.status_code,
                    content_type=row.content_type or "application/json",
                    body=bytes(row.response),
                    at=row.finished_at,
                )
            if row.boot != BOOT:
                # Started by a process that is gone, and never marked done — and *done* is
                # written with the change. So nothing it began was committed.
                row.boot = BOOT
                row.created_at = now
                log.info("idempotency.taken_over", scope=scope, path=path)
                return Reservation(row.id)
            raise InProgress(
                "A request with this Idempotency-Key is still being carried out. Wait for "
                "it, then send this again to get its answer."
            )
    raise InProgress("A request with this Idempotency-Key is still being carried out.")


def mark_done(session: Session, reservation_id: int) -> None:
    """Say *done* in the caller's transaction, so it commits with the change or not at all."""
    session.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.id == reservation_id)
        .values(state=DONE, finished_at=utcnow())
    )


def finish(reservation_id: int) -> None:
    """*Done*, for a route that has no transaction of its own to say it in."""
    with session_scope() as session:
        mark_done(session, reservation_id)


def keep_answer(
    reservation_id: int, status_code: int, content_type: str, body: bytes | None
) -> None:
    """Keep what the request was answered, so a repeat can be answered the same.

    An answer too large to keep is not kept in part: the status is, and a repeat is told the
    change was made. ``None`` is an answer that may not be kept at all (``no-store``: a new
    recovery key, a conversation), and is told the same. A reservation that was released (the
    request failed) is no longer there, and this then writes nothing.
    """
    values: dict = {"status_code": status_code, "content_type": (content_type or "")[:120]}
    if body is not None and len(body) <= MAX_ANSWER:
        values["response"] = body
    with session_scope() as session:
        session.execute(
            update(IdempotencyKey).where(IdempotencyKey.id == reservation_id).values(**values)
        )


def release(reservation_id: int) -> None:
    """The request failed and changed nothing: give its name back."""
    with session_scope() as session:
        session.execute(
            delete(IdempotencyKey).where(
                IdempotencyKey.id == reservation_id, IdempotencyKey.state == STARTED
            )
        )


def prune() -> int:
    """Forget the names a day old. Called by the daily clean-up."""
    with session_scope() as session:
        removed = session.execute(
            delete(IdempotencyKey).where(IdempotencyKey.created_at < utcnow() - KEEP)
        ).rowcount
    return int(removed or 0)
