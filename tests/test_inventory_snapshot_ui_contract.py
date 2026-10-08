"""The Inventory page must not turn an unresolved request into an empty-looking stock view.

The first contract was run red against the pre-fix page: its badges and state summary used
``?? 0`` before the stats query returned, so the filtered first render looked empty.
"""

from __future__ import annotations

import re
from pathlib import Path

INVENTORY_PAGE = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "web"
    / "src"
    / "features"
    / "inventory"
    / "InventoryPage.tsx"
)
DASHBOARD_PAGE = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "web"
    / "src"
    / "features"
    / "dashboard"
    / "DashboardPage.tsx"
)


def test_unresolved_stats_are_not_rendered_as_zero_badges_or_summary() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    unsafe_fallbacks = [
        r"count:\s*mix\.\w+\s*\?\?\s*0",
        r"count:\s*dispo\.\w+\s*\?\?\s*0",
        r"count:\s*stats\.data\?\.\w+\s*\?\?\s*0",
    ]
    found = [pattern for pattern in unsafe_fallbacks if re.search(pattern, source)]
    assert not found, (
        "Unresolved Inventory stats are presented as real zero counts; "
        f"remove these fallback patterns: {found}"
    )


def test_unresolved_aggregate_is_not_drawn_as_an_all_zero_stack() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    assert re.search(r"\{stats\.data && \(\s*<Tooltip.*?<MiniStack", source, re.DOTALL), (
        "The state stack must not render until its aggregate response exists."
    )


def test_loading_and_api_failures_are_visible_and_not_mistaken_for_empty() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    assert "Missing data is unknown—not zero" in source
    assert "This is not an empty inventory" in source
    assert "error={accounts.error && !accounts.data ? accounts.error : undefined}" in source
    assert "loading={accounts.isLoading && !accounts.data}" in source


def test_dashboard_and_inventory_use_existing_stats_and_account_apis_with_a_shared_gate() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    dashboard = DASHBOARD_PAGE.read_text(encoding="utf-8")
    assert "queryKey: inventoryAccountsQueryKey(query)" in source
    assert "queryFn: () => api.accounts(query)" in source
    assert "queryFn: api.accountStats" in source
    assert 'queryKey: ["account-stats"]' in dashboard
    assert "queryFn: api.accountStats" in dashboard
    assert "stats.data?.by_availability" in dashboard
    assert "inventorySnapshotState({" in source
    assert 'availability: params.getAll("availability")' in source


def test_existing_multi_value_and_orthogonal_url_filters_remain_server_side() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    for field in (
        "liveness",
        "disposition",
        "country",
        "availability",
    ):
        assert f'{field}: params.getAll("{field}")' in source
    assert 'twofa_waiting: params.get(TWOFA_WAITING) === "true" ? true : undefined' in source
    assert 'ready: params.get("ready") === "true" ? true : undefined' in source


def test_no_bulk_submission_can_bypass_an_unresolved_or_invalid_snapshot() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    assert source.count("runIfInventoryActionable(inventorySnapshot") >= 3
    assert "canSubmit={inventorySnapshot.canBulkAct}" in source
    # Fresh exit, and the selection bar's Sell and More: each waits for a good snapshot.
    assert source.count("disabled={!inventorySnapshot.canBulkAct}") >= 3
    assert "disabled={!verifiable.length || !inventorySnapshot.canBulkAct}" in source


def test_the_selection_stays_while_the_snapshot_is_not_actionable() -> None:
    """Hiding the selection whenever the snapshot was not actionable took the whole checkbox
    column away on every poll (bugs.md §13). The ticks stay; the actions over them wait."""
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    assert "onSelectedChange={setSelected}" in source
    assert "canBulkAct ? selected : new Set()" not in source


def test_inventory_continues_to_use_the_existing_readiness_verdict() -> None:
    source = INVENTORY_PAGE.read_text(encoding="utf-8")
    assert "const readyRows = rows.filter((row) => row.ready)" in source
    assert "const canSell = stats.data ? stats.data.sellers_ready > 0 : undefined" in source
    assert "inventorySnapshot.canBulkAct && readyRows.length > 0 && !canSell" in source
