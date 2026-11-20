"""The hub's database: PostgreSQL alone at stage 1 (D193), every client's rows behind row-level
security (D188).

**Two locks on every client's data.** The code's own check is the first: a route reads only what
its caller may. Row-level security is the second, in the database itself. Every table that holds
a client's rows has `tenant_id`, row-level security on -- and *forced*, so that the table's owner
is held to it as well -- and the same policies (migrations h001, h002):

- a **tenant's** transaction sees and writes only that tenant's rows: `saba.tenant_id` is set
  for the transaction by `as_tenant`, from the checked token's `ten`;
- a **team** transaction (`as_team`, h002) sees and writes the rows that belong to no tenant --
  the team's own, such as a Saba Center program's installation -- and no client's;
- a **staff** transaction sees every tenant's rows: `saba.staff` is set by `as_staff`, which only
  the staff dashboard's routes call, and each of them records what it read (D188).

A transaction that sets none of them sees no client's row and can write none. Every setting is
transaction-local (`set_config(..., true)`), so a pooled connection never carries one request's
tenant into the next one's.

**The role the hub connects as** must not be a superuser and must not hold `BYPASSRLS`: either
switches the second lock off without a word. That is the deployment's to hold to (H-15); the
tests run their checks as such a role, because the local cluster's own role is a superuser.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

TENANT_SETTING = "saba.tenant_id"
STAFF_SETTING = "saba.staff"
TEAM_SETTING = "saba.team"


class HubDatabase:
    """The hub's engine and its sessions. One per process."""

    def __init__(self, url: str) -> None:
        self.engine: Engine = create_engine(url, pool_pre_ping=True)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """A session whose transaction is rolled back unless the caller commits."""
        with self._sessions() as db:
            yield db

    def dispose(self) -> None:
        self.engine.dispose()


def as_tenant(db: Session, tenant_id: uuid.UUID | str) -> None:
    """The rest of this transaction is ``tenant_id``'s: it sees, and writes, that tenant's rows
    and no other. A tenant id is a UUID (the client's website account, D188), checked here, so
    nothing but one ever reaches the database's own cast."""
    tenant = str(uuid.UUID(str(tenant_id)))
    db.execute(
        text("select set_config(:name, :value, true)"), {"name": TENANT_SETTING, "value": tenant}
    )


def as_team(db: Session) -> None:
    """The rest of this transaction is the team's own: it sees, and writes, the rows that belong
    to no tenant -- a Saba Center program's installation, say -- and no client's (h002)."""
    db.execute(text("select set_config(:name, 'on', true)"), {"name": TEAM_SETTING})


def as_staff(db: Session) -> None:
    """The rest of this transaction may see every tenant's rows. For the staff dashboard's routes
    alone, each of which records what it read (D188)."""
    db.execute(text("select set_config(:name, 'on', true)"), {"name": STAFF_SETTING})


class PostgresReplayStore:
    """The DPoP proof ids seen lately, in the hub's database, so that every hub process shares
    them and a proof can be used once in all of them together (H-11's follow-up; D193).

    An id is kept as long as a proof bearing it could still be accepted. One that comes back
    after its time is taken as new, in the same statement that would refuse it; the rest whose
    time is up are swept out at most every ``sweep_seconds``.
    """

    def __init__(
        self,
        database: HubDatabase,
        *,
        sweep_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._database = database
        self._sweep_seconds = sweep_seconds
        self._clock = clock
        self._swept_at: float | None = None
        self._lock = threading.Lock()

    def first_use(self, jti: str, *, keep_for: float) -> bool:
        with self._database.session() as db:
            kept = db.execute(
                text(
                    "insert into proof_ids (jti, expires_at) "
                    "values (:jti, now() + make_interval(secs => :keep)) "
                    "on conflict (jti) do update set expires_at = excluded.expires_at "
                    "where proof_ids.expires_at <= now() "
                    "returning jti"
                ),
                {"jti": jti, "keep": float(keep_for)},
            ).first()
            if self._sweep_due():
                db.execute(text("delete from proof_ids where expires_at <= now()"))
            db.commit()
        return kept is not None

    def _sweep_due(self) -> bool:
        with self._lock:
            now = self._clock()
            if self._swept_at is not None and now - self._swept_at < self._sweep_seconds:
                return False
            self._swept_at = now
            return True
