# Migration

From SABA MoBeLa V0.1's folders and JSON files into this app's vault and database — without
touching the old install, and with numbers that prove the move was faithful.

**Principle: the legacy tree is read-only, forever.** The importer copies; it never moves,
edits or deletes. If a migration is wrong, the fix is to wipe the new vault and run it again —
and that must always be true.

---

## 1. What exists to migrate

Counts are the 2026-08-23 audit baseline; the importer re-counts and reports drift.

| Source | Content | Disposition |
|--------|---------|-------------|
| `sessions/active/` | 107 pairs, clean | Import → verify → `sellable` |
| `sessions/2fa/` | 113 pairs + **15 orphan sidecars** + 15 `.dead_session` + 1 `.code_hash` + 1 `.md` | Import pairs as `locked_2fa`; orphans and markers → quarantine (**[Q7]**) |
| `sessions/keep/` | 34 pairs, all `Free` | Import → `held`, `held_reason = "legacy keep folder"` (**M7**) |
| `sessions/Sold/` | 29 archived pairs | Historical `sold` records; sessions already revoked — sidecars kept, sessions to cold storage |
| `sessions/Privious_AC/` | **451 pairs** | **Do not import.** Encrypt and move offline (**R6**) |
| `sessions/_building/` | 11 orphan `.session` | Not product — belongs to the registrator (**F2**) |
| `sessions/deleted/` | Empty | Ignore (**F8**) |
| `settings/seller/sell_ledger.json` | 90 offers, 62 sold, ~$39.72 | → `offers` + `sales`, `source=legacy_ledger` |
| `settings/seller/sell_ledger.tglionapi.json` | 13 offers, 10 sold, $5.30 | Same |
| `settings/seller/sell_ledger.sttar.json` | Does not exist | Nothing (**F6**) |
| `settings/seller/seller.json` + `.session` | The seller (`1425822773`) | Import the profile; **re-authorise** in the new app rather than copying trust |
| `settings/config.json` | Buyers, **markers**, sell commands, timeouts | **The most important file in the migration** (**M4**, **[Q3]**) |
| `D:\SB Pro\TG AC - Session & Json` | 31 fresh pairs (verified clean) | The P0 pilot import |
| `Accounts files/` | 3 pairs + 2 orphans, all 5 already held | The P0 **acceptance fixture** (**V7**) |

## 2. Order of operations

```
0. Snapshot everything to encrypted cold storage. Nothing starts before this.
1. config.json    → buyers + markers + dialogues + commands (source=legacy_config)
2. price sources  → pin TG-Lion's channel; pull /list and /cap
3. ledgers        → offers + sales + transcripts (source=legacy_ledger)
4. keep/          → held        (34)     ─┐
5. active/        → verify      (107)     │ each import independent
6. 2fa/           → locked_2fa  (113)     │ and separately reversible
7. Sold/          → historical  (29)     ─┘
8. reconcile      → the acceptance table in §7
9. pilot          → the 31 new pairs, then the Accounts files fixture, end to end
```

Ledgers come **before** accounts, so an imported account already knows it was offered — **B6**
holds from the first minute and nothing is re-offered to a buyer that already refused it.

## 3. What happens to each artefact

| Artefact | Action |
|----------|--------|
| `<phone>.session` + `<phone>.json` | Copied into `vault/accounts/<phone>/`; `accounts` row created; canonical credential extracted from the SQLite `sessions` table (**V2**) |
| Sidecar with no session (15 in `2fa/`) | `quarantine/orphan_sidecar/` with a reason — visible, not deleted (**F1**) |
| Session with no sidecar | `quarantine/orphan_session/` — nothing is sellable without its fingerprint and proxy |
| A later import completing an orphan | Pair assembled, quarantine entry closed, counted as `orphans_resolved` (**B2**) |
| `.dead_session`, `.code_hash`, stray `.md` | `quarantine/legacy_marker/` — state encoded in a file extension does not survive |
| Duplicate phone across folders | First wins by folder priority (`active` > `2fa` > `keep` > `Sold`); the rest are duplicates with a note (**B1**) |
| Unparsable JSON | `quarantine/bad_sidecar/` with the parse error |

## 4. Status mapping

Legacy `status` + folder → the two new fields. Where they disagree, **the folder wins**, because
the folder is what the selling code acted on — precisely the seven `Free`-inside-`2fa` case
(**F7**).

| Folder | Legacy `status` | `liveness` | `availability` | Note |
|--------|-----------------|-----------|----------------|------|
| `active` | `Alive` / `Free` / `adopted` | `unknown`\* | `unverified` | \*Re-verified on import; the legacy claim is not trusted (**B3**). `adopted` is a `reg_outcome`, kept as provenance |
| `2fa` | any | `unknown` | `locked_2fa` | Folder beats `Free` |
| `keep` | `Free` | `unknown` | `held` | `held_reason = "legacy keep folder"` |
| `Sold` | any | `dead` | `sold` | Already revoked; no verification attempted |
| any | `Dead` | `dead` | `quarantined` | |
| any | `Ban` | `banned` | `quarantined` | |
| any | `ErrorConnection` | `unknown` | `unverified` | A network error is not a state |

Everything imported as `unverified` is verified before it can be offered. The migration
inherits no claim it cannot check.

## 5. Ledger import and price backfill

The legacy ledgers are `{phone: {verdict, detail, at, price_usd?}}`.

```
for phone, entry in ledger:
    offer = offers(buyer, account_or_placeholder, verdict, source=legacy_ledger,
                   settled_at=entry.at, rules_version="legacy")
    transcript = entry.detail                        # verbatim — the corpus (§6)
    if verdict == "sold":
        price_cents  = round(entry.price_usd * 100)          if present
                       else parse("Price ( x.xx )", entry.detail)      # the 20 rows (F4)
        price_source = "bot_field" | "parsed"
        sales(price_cents, raw_price_line, phone+country snapshot, source=legacy_ledger)
```

- **Rounding happens once, at import, into integers, and never again** (**B12**).
- A `sold` row with no recoverable price is **not guessed**: `price_cents = 0`,
  `price_source = "none"`, flagged for review. The audit says all 62 are recoverable, so this
  should be zero — the flag proves it.
- An account named in a ledger but absent from the folders gets a **phone-only placeholder**
  with `availability = sold`. The sale is the record; the files are optional (**B17**).
- `quoted_price_cents` is left null for legacy rows — there was no price list then. That
  emptiness is itself the argument for **D18**.

## 6. Building the classifier corpus

The 103 stored `detail` strings are the most valuable non-credential asset in the old system:
**real buyer replies with their historically assigned verdicts.**

```
tests/fixtures/transcripts/<buyer>/<verdict>/<n>.txt
tests/fixtures/prices/<buyer>/<format>.txt      ← the three price formats
```

They become:

- **Regression tests** — migrated markers must reproduce the historical verdicts. Any
  disagreement is either a marker bug or a historical misclassification; both are worth finding
  before the first live run.
- **The danger-report baseline** for the marker tester.
- **Property-test input** — no reply may classify as `sold`/`duplicate` unless a marker of that
  kind matched (**I4**).

Only the 15 `unknown` entries lack a confident label; they become the review queue's first
items, which is exactly what they are.

## 7. Acceptance criteria

The migration is done when `cli reconcile --baseline audit-2026-08-23` prints:

| Check | Expected |
|-------|----------|
| `active` pairs imported | 107, 0 quarantined |
| `2fa` pairs imported | 113, plus **15** quarantined orphan sidecars |
| `keep` pairs imported | 34, all `held` |
| `Sold` records | 29 |
| Ledger offers | 90 + 13 = **103** |
| Ledger sales | 62 + 10 = **72** |
| Total revenue | **$45.02** (`4502` cents) |
| Sales with `price_source = "none"` | **0** |
| Buyers | 4 rows: `tglion`, `tg_get2`, `newone` active; `botstar` inactive (**C11**) |
| Markers imported | equal to the count in the legacy `config.json` |
| Classifier replay against the corpus | 100% agreement, or every disagreement explained in writing |
| Price sources | TG-Lion channel pinned by id; `/list`, `/cap` parsed with 0 failures on the fixtures |
| Vault integrity | 0 orphans, every `credential.enc` decrypts, every hash verifies |
| `Privious_AC` | **not** in the vault; present in cold storage |

Drift from the baseline is expected (the numbers are months old) and is **reported, not
silently accepted**: the reconciliation prints `expected → actual` per line.

## 8. Cutover

1. Migrate onto a **copy** of the legacy tree; verify §7 end to end.
2. Run the new app for a week with safe mode on: import, verify, prices, and nothing sold. There is no `--safe-mode` flag — the guard is a switch on the Site Settings page — and safe mode does not by itself prevent a live run (**D48**), so what keeps this week read-only is simply not starting one. The old
   app still does the live selling.
3. First live run in the new app: **one account**, one chat-transport buyer, watched.
4. Then a small batch. Then normal operation.
5. The old app stops running (not uninstalled) once a full run plus a clean reconciliation
   match. **Never run both against the same session files** (**B23**).

## 9. Rollback

At every stage the legacy tree is untouched and the old app still works, so rolling back is
stopping the new app. That property is worth more than any migration cleverness, and it is why
the importer copies.
