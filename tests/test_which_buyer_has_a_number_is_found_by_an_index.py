"""*Which buyer has this number?* is looked up, not read out of every message (**D140**).

Every door that dials asks it, the import asks it for each number, and the check of the numbers
for sale (**D263**) asks it for all of them. No index named a message's number, so each question
read the whole table: 62 ms over 40,000 messages, under 5 with the index.
"""

from __future__ import annotations

import pytest
from sqlalchemy import event, inspect, text

from app.server import schema
from app.server.infra.db import get_engine, session_scope
from app.server.infra.models import BuyerMessage
from app.server.services import ledger

INDEX = "ix_buyer_messages_event_phone"


def _how(statement: str, parameters) -> str:
    with get_engine().connect() as connection:
        rows = connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters).all()
    return "\n".join(str(row[-1]) for row in rows)


def test_the_question_reads_no_message_but_the_numbers_own():
    schema.ensure_schema()
    asked: list[tuple] = []

    def note(_connection, _cursor, statement, parameters, _context, _many) -> None:
        if "buyer_messages" in statement:
            asked.append((statement, parameters))

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        with session_scope() as session:
            ledger.sold_before(session, ["351910000001"])
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)

    assert asked, "the premise: the question reads the messages"
    for statement, parameters in asked:
        plan = _how(statement, parameters)
        assert f"USING INDEX {INDEX} (event_phone=" in plan, plan
        assert "SCAN buyer_messages" not in plan, plan


def test_the_model_names_the_same_index_as_the_migration():
    schema.ensure_schema()
    (ours,) = [index for index in BuyerMessage.__table__.indexes if index.name == INDEX]
    (made,) = [i for i in inspect(get_engine()).get_indexes("buyer_messages") if i["name"] == INDEX]
    assert [column.name for column in ours.columns] == made["column_names"] == ["event_phone"]


@pytest.mark.every_migration
def test_an_installation_that_is_updated_gets_it_and_can_go_back():
    config = schema.alembic_config()
    schema.run_upgrade(config, "c9e4a7b2d5f1")
    with get_engine().begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value, updated_at) VALUES ('kept', '1', '2026-12-23')")
        )
    assert INDEX not in _indexes()

    schema.run_upgrade(config)
    assert INDEX in _indexes()

    from alembic import command

    with get_engine().begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "c9e4a7b2d5f1")
    assert INDEX not in _indexes()
    with get_engine().connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM settings WHERE key = 'kept'")).scalar()


def _indexes() -> set[str]:
    return {index["name"] for index in inspect(get_engine()).get_indexes("buyer_messages")}
