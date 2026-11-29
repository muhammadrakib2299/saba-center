"""A preview that names a blocker carries no confirmation token.

The token was minted above the seller check, so a preview that then said *"No connected
Telegram account can sell"* still handed the dialog a confirmation for exactly those accounts
(`docs/TODO.md`, 2160). A blocked preview is not a confirmation of anything.
"""

from __future__ import annotations

from people import a_person
from sqlalchemy import select
from test_run_offers_end_to_end import _seed, tglion_receipt
from test_run_offers_end_to_end import env as _run_rig

from app.server.api.routes.selling import preview_run
from app.server.api.schemas import RunPreviewRequest
from app.server.infra.models import SellerAccount

#: The end-to-end rig, registered here under the name the tests take it by: pytest collects
#: fixtures from a module's attributes, and the import alone is not an attribute named `env`.
env = _run_rig

PHONE = "526862462272"


def test_no_seller_means_no_token(env):
    _seed(env, scripts={PHONE: [tglion_receipt(PHONE)]})
    with env["sf"]() as session:
        for seller in session.scalars(select(SellerAccount)):
            seller.authorized = False
            seller.active = False
        session.commit()

    with env["sf"]() as session:
        preview = preview_run(
            RunPreviewRequest(buyer="tglion", phones=[PHONE], dry_run=False),
            session=session,
            principal=a_person(),
        )

    assert any("No connected Telegram account can sell" in blocker for blocker in preview.blockers)
    assert preview.confirm_token is None


def test_a_sellable_preview_still_carries_one(env):
    _seed(env, scripts={PHONE: [tglion_receipt(PHONE)]})
    with env["sf"]() as session:
        preview = preview_run(
            RunPreviewRequest(buyer="tglion", phones=[PHONE], dry_run=False),
            session=session,
            principal=a_person(),
        )
    assert preview.blockers == []
    assert preview.confirm_token
