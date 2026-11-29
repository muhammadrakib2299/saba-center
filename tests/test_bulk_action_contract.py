"""Every bulk action the UI can send must be one the API will accept.

`reset_2fa` and `recover_frozen` were written end to end — a button on the *2FA waiting* tab,
a button on the *Frozen* tab, a `BulkActionKind` in the client, a branch in the route — and the
one thing nobody touched was the `pattern` on :class:`BulkAction`. So both buttons answered 422
and did nothing, and the two recovery workflows they were the entry point for were unreachable
from the application that shipped them.

Reading the union out of ``client.ts`` rather than restating it here is the point: a list typed
twice drifts, and the drift is exactly the bug. The contract is checked against the source the
frontend actually compiles.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.server.api.schemas import BulkAction

CLIENT_TS = Path(__file__).resolve().parents[1] / "app" / "web" / "src" / "api" / "client.ts"


def _union_members(source: str, name: str) -> set[str]:
    """The string literals of an exported TypeScript union type."""
    match = re.search(rf"export type {name} =(.*?);", source, re.S)
    assert match, f"{name} is not declared in client.ts any more — this test needs updating."
    return set(re.findall(r'"([a-z0-9_]+)"', match.group(1)))


def _frontend_bulk_actions() -> set[str]:
    source = CLIENT_TS.read_text(encoding="utf-8")
    # `BulkActionKind` ends with `| AccountFate`, so the six fates come in by reference.
    return _union_members(source, "BulkActionKind") | _union_members(source, "AccountFate")


@pytest.mark.skipif(not CLIENT_TS.is_file(), reason="frontend source not present")
def test_every_bulk_action_the_ui_can_send_is_accepted() -> None:
    actions = _frontend_bulk_actions()
    # A sanity floor: if the regex above ever silently matches nothing, the test must fail
    # rather than pass over an empty set.
    assert {"hold", "release", "reset_2fa", "recover_frozen"} <= actions

    # A few actions legitimately carry a required companion field — `set_exit` refuses an
    # empty box rather than reading it as "clear every selected account's exit". Supplying it
    # keeps this test about the allowlist and not about those rules, which have their own.
    extras: dict[str, dict] = {
        "set_exit": {"line": "198.51.100.10:1080"},
        "provider_exit": {"provider": "nodemaven"},
    }

    rejected = []
    for action in sorted(actions):
        try:
            BulkAction(action=action, phones=["1000000001"], **extras.get(action, {}))
        except ValidationError:
            rejected.append(action)

    assert rejected == [], (
        f"the UI can send {rejected}, and the API refuses them with 422 before the route is "
        "reached — add them to BulkAction.action's pattern"
    )


def test_an_unknown_bulk_action_is_still_refused() -> None:
    """The pattern is a allowlist, and widening it must not turn it into a free-text field."""
    with pytest.raises(ValidationError):
        BulkAction(action="delete_everything", phones=["1000000001"])
