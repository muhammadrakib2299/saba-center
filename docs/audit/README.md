# Audit archive

Point-in-time audits of the **predecessor** system. These are evidence, not design
documents. They are frozen: nothing in here is maintained or corrected.

| Folder | Subject | Taken |
|--------|---------|-------|
| `2026-08-23/` | SABA MoBeLa V0.1 (`D:\Saba Mobela working`) — account lifecycle, live data inventory, the automatic selling engine, findings & risks. | 2026-08-23 |

## How to read them

- They describe **how the old app works**, which is the best available specification
  of the domain (buyers, verdicts, the one-way sign-out door, the ledgers).
- They contain **numbers that have already rotted** (folder counts, ledger totals).
  Never quote them as current state. The new app generates those figures itself.
- Where they contradict each other, or contradict the real files on disk, the
  contradiction is catalogued in [`../ANALYSIS.md`](../ANALYSIS.md) — with the
  resolution the new design adopts.

## What supersedes them

| Audit content | Superseded by |
|---------------|---------------|
| Product/domain understanding | [`../PRODUCT.md`](../PRODUCT.md) |
| Doc conflicts, gaps, open questions | [`../ANALYSIS.md`](../ANALYSIS.md) |
| Selling flow as it will be rebuilt | [`../WORKFLOWS.md`](../WORKFLOWS.md) |
| Inventory counts / ledger totals | the app's Inventory + Sales screens (generated) |
| Findings & risks | [`../ANALYSIS.md`](../ANALYSIS.md) + [`../SECURITY.md`](../SECURITY.md) + [`../OPERATIONS.md`](../OPERATIONS.md) |
