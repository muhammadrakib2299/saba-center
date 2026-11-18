# ruff: noqa: F811 — see the import of `db` below
"""The selling window shows each account's whole number (the operator, 2026-11-18).

*"in the modal need show the number full — currently showing like this 96393…315"*. The live
answer the window reads (`GET /sell/runs/{id}/live`) sent each account only as the list's mask,
so neither its row, nor the conversation's header, nor the buyer's own words could be shown as
they were. It sends the whole number beside the mask now; the window prints the whole one.
"""

from __future__ import annotations

from test_the_console_is_told_the_buyer_refused import (  # noqa: F401  (the `db` fixture)
    PHONE,
    _a_run_whose_sale_was_refused,
    db,
)

from app.server.api.routes.selling import live_run


def test_the_live_answer_carries_the_whole_number(db) -> None:
    with db() as session:
        run_id = _a_run_whose_sale_was_refused(session, refused=False)
        offer = live_run(run_id, session=session, _="operator").model_dump(mode="json")["offers"][0]
    assert offer["phone"] == PHONE, "the window could only show the masked number"
    assert offer["phone_masked"] != PHONE, "the mask is still sent, for an older screen"
