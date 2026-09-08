# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands

**§197, §198 and §199 are finished and committed.** The app is **stopped** — nothing is
listening on `127.0.0.1:8765`. Start it again with:

```
.venv\Scripts\python.exe -m app.server.cli serve
```

…then sign in with the password **and** the vault passphrase. All of §197–§199 loads on that
start; nothing further is owed to see any of it.

| | |
|---|---|
| **Owed** | `[!]` **PR #20 into `main`** — still yours. Everything since `e61efc0` (PR #19) is on `dev` |
| **Gates** | `ruff check` · `ruff format` · `tsc -b` · `vite build` · docs gate — clean. Full `pytest -q` green |
| **Last saved** | 2026-09-08 19:35 (+06) |

**What to check first when it comes back up.** The Dashboard tile and the Sales page now count
the same thing. For Md. Rakib both should read **22 sold today · $14.65 received**. Before this
they read 42 · $29.20 and 22 · $14.65 — two screens one click apart.

---

## §197 — the connected-account page

Eleven bugs, three duplicated sections merged, tab URLs, full height, flush edges. The headline
was that **every hour the app read an account's chat list and then erased what it knew about
it** — five screens showed `0 0 0 0` about an account holding 89 chats, including a delete
dialog that promised *"its 0 scanned conversations"* would go.

Confirmed in the browser:

```
Chats 89 · People 14 · Bots 9 · Groups 38 · Channels 28    (was 0 0 0 0)
badges: Conversations 89 · Buyer history 2405 · Bots & channels 75
Conversations opens on TG GET · TG-LioN · BOT - STAR       (was Bot Father, 2020)
Bots & channels: "Nothing was dialled to draw this."       no *Add buyer* on known buyers
Sync history: 50 runs, no price pulls                      (189 total)
```

---

## §198 — the Dashboard and Inventory

Read against `data/app.db`, then confirmed on screen. Seven fixes.

| | |
|---|---|
| the console asked for a review of every successful sale | it tested the verdict, not the receipt; the server has excluded an acknowledged offer since **D29**. Three offers carry a `reviewed_at` spent on a button that changed nothing |
| the importer destroyed the operator's note | `account.notes = note`. Appended now, warning first |
| *Unread 47,928* | the sum of every chat's count, 24,012 of it one university supergroup. **"41 chats"** now |
| *Needs attention* went nowhere | it counts offers and linked to an unfiltered list of accounts. Goes to the runs board |
| the country bars were inert | while the donut beside them deep-links every slice. `HBars` grew `onBar` |
| two sections called *Devices* and *Device* | **Signed in elsewhere** and **Device we present** |
| the drawer had no note | the one place an account is studied was the one place you could not write down what you found |

**And the thing that prompted the question:** `localStorage["tgsell.table.inventory"]` held
`{"hidden":["notes"]}` — **the Note column was switched off on this machine**, and nothing said
so. It is back on, and the drawer carries the note too.

### The automated selling, as it actually runs

```
5 live runs · 25 accounts handed over
   3 failed at pre-flight (dead exit, revoked session)      1 duplicate
  21 received, priced and given a deadline
```

A receipt matches no marker **by design**: `parse_event` lifts the price, the phone and the
window out of the buyer's own format, and settlement runs off `handover_ack_at`. The 26 markers
cover duplicate · blocked · needs_2fa · country_full · failed · rejected · sold, and no
`received` marker is needed. The only thing wrong with the flow was the console asking for a
review of it.

---

## §199 — the money screens disagreed with each other

The operator compared the Profile page with the Dashboard and said the second was wrong. It
was, three times over, and the three faults were independent.

### 1. The Dashboard counted a deleted account's money

The second account was deleted at 18:08. `sellers.delete_account` keeps its sales on purpose —
they are the ledger's fact — so **809 of 941 offers lost their `seller_account_id` with it**,
which is by design: `NULL` means *not traceable to an account this app still holds*.

What was not by design is that one screen then answered one question two ways:

```
LAST 30 DAYS
  the tiles   (no seller filter at all)     941 sales   $566.17
  the chart   (asked for seller=here, §175) 132 sales   $ 85.28
```

Seven times apart, same panel row, neither labelled — and *"281 sold this week"* printed over
*"75 sold in 14 days"*, which cannot both be true. While both accounts existed the two agreed
exactly; the delete created the gap twelve minutes before it was reported.

**The operator's call: the Dashboard follows the account it sells through, like the Sales
page.** `/reports/dashboard` takes a `seller` (a phone · `here` · empty for everything) and the
screen sends the account it follows, computed with the same `effectiveDefault` Sales uses.

```
Md. Rakib           sold today 22   received $14.65   week 72 · $46.60
every held account  sold today 22   received $14.65   week 72 · $46.60
everything (old)    sold today 37   received $24.70   week 268 · $182.95
```

*A first pass took the other branch* — count everything, name the untraceable part in the
breakdown — and was reverted when the operator said it should read like the Sales page. Kept in
`SESSION.md` because it is a reasonable reading someone will propose again.

### 2. "Today" meant the last twenty-four hours

At 17:50 on the operator's clock the window reached back to 17:50 the previous evening, so five
sales made between 21:30 and 23:18 **the night before** were in today's takings — 42 and $29.20
where the day held 37 and $24.70, the error widening every hour until midnight. The browser
sends its UTC offset now and the boundaries are real midnights; *this week* is seven days
rather than 7×24h.

### 3. The revenue chart was drawing one page of sales

It fetched `page_size: 200` and bucketed in the browser. Two hundred is the page size, so a
fortnight holding more silently truncated the chart, its footer **and** the week-over-week
badge. The footer admitted it and nobody read it: *"200 sold in 14 days"*, exactly the limit.
It reads `/sales/summary`'s own per-day series now — which the server has always returned — and
the badge, which had reached **↗2794%** by summing one population and printing it over another,
comes off the same fourteen buckets it draws.

### 4. *Paid under quote* is gone

At the operator's request. All 797 sales carrying both a quote and a payment were paid what was
quoted, so its honest answer was always $0.00. A sale credited under its quote still warms its
row and prints its **Paid** in amber, which is where it is worth seeing.

---

## Next, when the work resumes

| | |
|---|---|
| `[ ]` **1** | the account drawer's **twelve sections in one scroll** want tabs, the way the account page got them in §197 |
| `[ ]` **2** | its fingerprint is a raw dump — `tz_offset`, `perf_cat`, `lang_pack`, `system_lang_code` |
| `[ ]` **3** | the **Dashboard still scrolls**; the desktop-app treatment §197 gave the account page is owed here |
| `[ ]` **4** | the two wide tables (Inventory, Sales) are still wider than a laptop window — standing since §195 |
