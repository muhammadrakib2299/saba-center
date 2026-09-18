"""A mutation that fails is never silent, and a country shut by hand never reads as *full*.

Two frontend faults from the §239–§243 review, held here because they are source facts a
`tsc` pass cannot see and a screenshot would not catch reliably.

**Finding 6.** `BuyerPriceList`'s close/open mutation declared only `onSuccess`, and
`main.tsx` built the `QueryClient` with `defaultOptions.queries` and no `MutationCache`. So a
403 from `buyers.manage`, a 409, or a dropped request did nothing at all on screen: the button
re-enabled, the row did not move, and the operator walked away believing DE was shut for that
buyer while the next run sent numbers into it — the exact outcome §242 exists to prevent,
produced by the screen that prevents it. The same shared `isPending` also greyed out all ~240
rows for one click, with no sign of which one was moving.

**Finding 11.** One flag drove both the strike-through and the *word* under a matrix cell, so
a country the operator had closed read `0.90 FULL` — indistinguishable from a Full the buyer
published, and the answer to a Full is *wait 24h* or *Refresh prices*, neither of which lifts
an operator's close. `readiness.py` states the requirement for exactly this case: a country
shut on the Prices page reads **closed by you**, not **full**.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "app" / "web" / "src"


def _read(*parts: str) -> str:
    return (WEB.joinpath(*parts)).read_text(encoding="utf-8")


def test_the_query_client_reports_a_mutation_that_failed() -> None:
    """The floor under every write on every screen."""
    main = _read("main.tsx")
    assert "MutationCache" in main, "a failed write has to arrive somewhere"
    assert "reportMutationError" in main

    sink = _read("components", "mutationErrors.ts")
    assert "setMutationErrorReporter" in sink
    # The toast provider lives inside the QueryClientProvider, so the cache cannot reach the
    # hook; it registers itself instead. If that wiring goes, every failure goes with it.
    assert "setMutationErrorReporter" in _read("components", "toast.tsx")


def test_closing_a_country_says_when_it_did_not_work() -> None:
    source = _read("features", "prices", "BuyerPriceList.tsx")
    assert "onError" in source, "the mutation §242 depends on cannot fail silently"
    assert "toast.error" in source
    assert "Did not go through" in source, "and it stays on the row after the toast goes"
    # One row at a time, named by its own country rather than by a flag shared with 240 others.
    assert "disabled={moving === row.country_iso}" in source
    assert "disabled={toggle.isPending}" not in source


def test_the_matrix_cell_does_not_print_full_over_an_operators_close() -> None:
    source = _read("features", "prices", "PricesPage.tsx")
    assert "closed by you" in source
    # Two flags: `shut` for the strike and the quietening, `closed` for the word.
    assert "const closed = !!row.closed_by;" in source
    assert 'const shut = row.capacity === "full" || closed;' in source


def test_no_reset_button_is_drawn_for_a_session_that_cannot_ask_for_one() -> None:
    """Finding 3's first ungated consumer. The server refuses it now; the screen must not
    offer it either, because an action that always fails is worse than a sentence."""
    source = _read("features", "inventory", "AccountActions.tsx")
    assert "account.twofa_wall" in source
    assert "no reset possible" in source.lower()
