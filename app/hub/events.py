"""The one central log (H-13; D191, D192): every installation's outbox empties into it, once.

**Kept once.** An installation numbers its events itself, from 1, in its outbox (D191). An event
is kept when its `(installation, sequence)` is new (`event_receipts`); sent again -- after a
dropped line, a reconnect, a crash -- it finds itself already there and is not kept twice. The
answer is the highest sequence held **with nothing missing before it** (`device_cursors`): what
the installation may drop from its outbox. An event that arrives early is kept, and counted in
once the ones before it come.

**Hash-chained.** Every entry carries the hash of the one before it (`prev_hash`) and its own
(`hash`): the SHA-256 of the previous hash, the entry's fields as canonical JSON, a newline, and
its `data` exactly as the database keeps it (JSONB's own text, so what is hashed is what is
read back). One chain for the whole log, whose head is one locked row (`event_chain_head`), so a
client's append extends it without seeing anybody else's entries. Change, insert or remove any
entry and `verify_chain` names the first link that no longer holds; the head copied off the
server every day (H-41) makes even a rewrite of the whole chain show.

**Append-only**, by trigger (h003): no entry is ever updated or deleted, by anyone.

Everything here runs as the caller (`as_tenant` / `as_team`), under row-level security.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.hub.auth.errors import Refused
from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_staff, as_team, as_tenant

GENESIS = "0" * 64
MAX_BATCH = 500
#: The fields every link's hash covers besides `data`, in the order nothing depends on (sorted).
CHAINED = (
    "account_id",
    "chain_seq",
    "installation_id",
    "occurred_at",
    "recorded_at",
    "sequence",
    "subject",
    "tenant_id",
    "type",
)


@dataclass(frozen=True, slots=True)
class Incoming:
    """One event from an installation's outbox."""

    sequence: int
    type: str
    occurred_at: datetime
    subject: str | None
    data: dict[str, Any]


def fields_text(entry: dict[str, Any]) -> str:
    """The canonical JSON of an entry's chained fields: sorted, no spaces, times in UTC."""

    def plain(value: Any) -> Any:
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat()
        if value is None or isinstance(value, int | str):
            return value
        return str(value)

    return json.dumps(
        {name: plain(entry[name]) for name in CHAINED},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def link_hash(prev_hash: str, fields: str, data_text: str) -> str:
    """One link: SHA-256 of the previous hash, the fields, a newline, and the data as kept."""
    return hashlib.sha256(
        bytes.fromhex(prev_hash) + fields.encode("utf-8") + b"\n" + data_text.encode("utf-8")
    ).hexdigest()


def _as_caller(db: Session, claims: ProgramClaims) -> None:
    if claims.kind == "client":
        try:
            as_tenant(db, claims.tenant or "")
        except ValueError:
            raise Refused("token's tenant is not one the hub can hold") from None
    else:
        as_team(db)


def append_batch(db: Session, claims: ProgramClaims, events: Sequence[Incoming]) -> int:
    """Keep each event of the batch once, at the end of the chain, in the caller's transaction;
    the highest sequence now held with nothing missing before it."""
    _as_caller(db, claims)
    # A UUID, not its text: hashed in its one canonical form, and typed for the uuid column.
    tenant = uuid.UUID(claims.tenant) if claims.kind == "client" and claims.tenant else None
    head = db.execute(
        text("select last_chain_seq, last_hash from event_chain_head where id = 1 for update")
    ).one()
    chain_seq, last_hash = int(head.last_chain_seq), str(head.last_hash)
    for event in sorted(events, key=lambda each: each.sequence):
        receipt = db.execute(
            text(
                "insert into event_receipts (installation_id, sequence, tenant_id, chain_seq) "
                "values (:installation, :sequence, :tenant, :chain_seq) "
                "on conflict do nothing returning sequence"
            ),
            {
                "installation": claims.installation_id,
                "sequence": event.sequence,
                "tenant": tenant,
                "chain_seq": chain_seq + 1,
            },
        ).first()
        if receipt is None:
            continue  # kept before: a resend
        chain_seq += 1
        entry = {
            "account_id": claims.account_id,
            "chain_seq": chain_seq,
            "installation_id": claims.installation_id,
            "occurred_at": event.occurred_at.astimezone(UTC),
            "recorded_at": datetime.now(UTC),
            "sequence": event.sequence,
            "subject": event.subject,
            "tenant_id": tenant,
            "type": event.type,
        }
        last_hash = db.execute(
            text(
                "insert into events (recorded_at, chain_seq, occurred_at, tenant_id, "
                "installation_id, account_id, sequence, type, subject, data, prev_hash, hash) "
                "select :recorded_at, :chain_seq, :occurred_at, :tenant_id, :installation_id, "
                ":account_id, :sequence, :type, :subject, d.data, :prev_hash, "
                "encode(sha256(decode(:prev_hash, 'hex') "
                "|| convert_to(:fields || chr(10) || d.data::text, 'UTF8')), 'hex') "
                "from (select cast(:data as jsonb) as data) as d "
                "returning hash"
            ),
            entry
            | {
                "data": json.dumps(event.data, ensure_ascii=False),
                "prev_hash": last_hash,
                "fields": fields_text(entry),
            },
        ).scalar_one()
    db.execute(
        text("update event_chain_head set last_chain_seq = :seq, last_hash = :hash where id = 1"),
        {"seq": chain_seq, "hash": last_hash},
    )
    return _advance_cursor(db, claims.installation_id, tenant)


def _advance_cursor(db: Session, installation: str, tenant: Any) -> int:
    db.execute(
        text(
            "insert into device_cursors (installation_id, tenant_id) values (:id, :tenant) "
            "on conflict do nothing"
        ),
        {"id": installation, "tenant": tenant},
    )
    acked = int(
        db.execute(
            text(
                "select acked_sequence from device_cursors where installation_id = :id for update"
            ),
            {"id": installation},
        ).scalar_one()
    )
    held = db.execute(
        text(
            "select sequence from event_receipts where installation_id = :id "
            "and sequence > :acked order by sequence"
        ),
        {"id": installation, "acked": acked},
    ).scalars()
    for sequence in held:
        if sequence != acked + 1:
            break
        acked = sequence
    db.execute(
        text("update device_cursors set acked_sequence = :acked where installation_id = :id"),
        {"id": installation, "acked": acked},
    )
    return acked


def verify_chain(rows: Iterable[Any], head: Any) -> int | None:
    """The `chain_seq` of the first entry whose link does not hold -- its hash, its place, or the
    entry before it -- or 0 when the head does not end the chain; None when all of it holds.

    ``rows`` are the log's entries in `chain_seq` order with `data_text` (`data::text`); read
    them as staff (every tenant's) or as the database's owner.
    """
    expected_seq, previous = 0, GENESIS
    for row in rows:
        expected_seq += 1
        entry = dict(row._mapping)
        if entry["chain_seq"] != expected_seq or entry["prev_hash"] != previous:
            return int(entry["chain_seq"])
        if link_hash(previous, fields_text(entry), entry["data_text"]) != entry["hash"]:
            return int(entry["chain_seq"])
        previous = entry["hash"]
    if head.last_chain_seq != expected_seq or head.last_hash != previous:
        return 0
    return None


def read_chain(db: Session) -> int | None:
    """`verify_chain` over the whole log, read in the caller's transaction."""
    rows = db.execute(
        text(
            "select chain_seq, recorded_at, occurred_at, tenant_id, installation_id, account_id, "
            "sequence, type, subject, data::text as data_text, prev_hash, hash "
            "from events order by chain_seq"
        )
    )
    head = db.execute(
        text("select last_chain_seq, last_hash from event_chain_head where id = 1")
    ).one()
    return verify_chain(rows, head)


# ------------------------------------------------------------------ the daily anchors (H-41)


def anchor_days(db: Session, *, today: date | None = None) -> int:
    """Each finished UTC day without an anchor given one: the last entry recorded before its
    midnight -- its place and its hash -- or the start of the chain if none was. Days are only
    added, oldest first, up to yesterday. How many were added."""
    as_staff(db)
    current = today or db.execute(text("select (now() at time zone 'utc')::date")).scalar_one()
    last = db.execute(text("select max(day) from chain_anchors")).scalar_one()
    if last is None:
        first = db.execute(
            text("select min((recorded_at at time zone 'utc')::date) from events")
        ).scalar_one()
        start = first or current - timedelta(days=1)
    else:
        start = last + timedelta(days=1)
    added = 0
    day = start
    while day < current and added < 400:
        midnight = datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)
        head = db.execute(
            text(
                "select chain_seq, hash from events where recorded_at < :midnight "
                "order by chain_seq desc limit 1"
            ),
            {"midnight": midnight},
        ).first()
        seq, digest = (int(head.chain_seq), head.hash) if head is not None else (0, GENESIS)
        db.execute(
            text(
                "insert into chain_anchors (day, chain_seq, chain_hash) values (:day, :seq, :hash) "
                "on conflict (day) do nothing"
            ),
            {"day": day, "seq": seq, "hash": digest},
        )
        added += 1
        day += timedelta(days=1)
    return added


def check_anchors(db: Session) -> str | None:
    """The first day whose anchor the log no longer ends at -- the entry at its place gone or
    its hash changed; None when every anchor holds. Reads every tenant's entries, as staff."""
    as_staff(db)
    rows = db.execute(
        text(
            "select a.day, a.chain_seq, a.chain_hash, e.hash from chain_anchors a "
            "left join events e on e.chain_seq = a.chain_seq order by a.day"
        )
    )
    for row in rows:
        expected = GENESIS if row.chain_seq == 0 else row.hash
        if expected != row.chain_hash:
            return row.day.isoformat()
    return None
