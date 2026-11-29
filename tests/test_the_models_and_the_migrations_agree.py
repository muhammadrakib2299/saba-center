"""A migrated database and the models describe the same schema.

Every real database is built by the migrations; the suite's are built by ``create_all`` from
the models. Nothing compared the two, and they had drifted in nine places — a foreign key the
model declared that no migration created, a constraint a migration created that the model did
not name, two ``NOT NULL``s, five column types. Each was harmless on its own; the gap they
proved was that the next one would be harmless by luck. This is Alembic's own autogenerate
comparison, asserting it has nothing to propose.
"""

from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.server import schema
from app.server.infra.db import get_engine
from app.server.infra.models import Base

# About the migrations themselves: they run, every one, rather than the copy of what they make
# that the other tests are given (tests/conftest.py).
pytestmark = pytest.mark.every_migration


def test_autogenerate_has_nothing_to_add() -> None:
    schema.run_upgrade(schema.alembic_config())

    with get_engine().connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": schema.compare_column_type, "render_as_batch": True},
        )
        diff = compare_metadata(context, Base.metadata)

    assert diff == [], "\n".join(str(op) for op in diff)


def test_the_app_migrates_to_head_from_nothing() -> None:
    assert schema.ensure_schema() == schema.head_revision()
    assert schema.current_revision() == schema.head_revision()
