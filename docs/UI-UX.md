# UI and UX

Three jobs: make a 500-row table feel instant, make a live price matrix feel current, and make
one irreversible button feel deliberate. Everything else is subtraction.

---

## 1. Principles

1. **Density over decoration.** Hundreds of numbers get scanned. 36px rows, tabular figures,
   monospace for phones and money. No card grids where a table belongs.
2. **One accent colour.** Ledger-green paper, blue ink for interactive (§10); colour otherwise
   reserved for meaning — green `sold`, amber `unknown`/pending/stale, red `failed`/
   destructive, grey `held`. If everything is coloured, the red button stops meaning anything.
3. **Destructive actions look different and cost more.** Red, separated from safe actions, and
   above a threshold they require one deliberate act that names what it destroys — a tick
   reading *Sell 9 accounts to TG-LioN | API* (**D90**; a typed name until 2026-09-18).
4. **Every screen states what it is showing — in the working area, not the title bar.**
   "107 sellable · filtered to TH · 21 shown · prices 4 min old" beats an unlabelled table. The
   predecessor hid history behind a config date (**C8**) — never again.

   Where it says so changed on 2026-09-02. Every page header carried a summary line under its
   title, and eight of them read as a second title the eye had to skip: *9 sellable across 4
   countries*, *34 accounts · 9 sellable · 8 ready to sell*, *v0.1.0 · D:\…*. They also pushed
   the global search — which is how you *leave* a page — into the middle of the bar. The
   headers are one line now: icon, title, search. The facts did not go anywhere; they live
   where they are used, in quick-filter tab counts, a totals row, a table's own state column,
   the rail's badges. A count nobody can click is decoration; the same count on the tab that
   filters by it is a control.

   The one surviving header subtitle is the connected-account page's **breadcrumb**, which is
   navigation rather than a summary and is the only way back to the list.

   The header lost three more things the same day, all for one reason: the rail names the page
   and marks it selected, two hundred pixels to the left, so anything in the header repeating
   that is a second copy of an answer already given.

   * **The page icon** — the same glyph the rail was showing, in the one spot the title needs.
   * **The title itself.** It is `sr-only` now, not deleted: a screen reader has no rail to
     look at, and a page with no `h1` has nothing to announce. Drawn, it was the third thing
     on screen saying *Prices*. — *Reversed on 2026-09-05 (§150): the space beside the title
     now carries page state, and a chip floating alone at the left edge of an unlabelled bar
     has nothing to be beside. It is drawn again, and still the `h1`.*
   * **The search box, everywhere but the Dashboard.** It is how you *leave* a page, which is
     a thing you do from the screen you arrive at rather than the one you are working in.
     Drawn on nine headers it was nine copies of one affordance; it is wider on the one that
     keeps it. `Ctrl+K` is unchanged and opens the palette from any page.

   What is left in the bar is the page's own actions on the left of the machine's state —
   safe mode, help, the bell — and on most pages that is all of it. A header with nothing on
   its left is the correct amount of chrome for a screen whose identity the rail already
   carries.
5. **Money is always two numbers when it can be:** what was promised and what was paid.
6. **No modal unless the choice is irreversible or blocking** — except the import report,
   which the operator asked for and which deserves to be read rather than noticed.
7. **Empty, loading and error states are designed**, not defaulted. They are what a new
   operator sees first.

## 2. Navigation

Fixed left sidebar, grouped by what you are *doing*.

*2026-11-29 (`c8992f8c`, `734ade45`, D236): the rail uses single hairline dividers (`border-t
border-rail-line`) with **no group text headings** (`Trade`, `Money`, `Hub`, `System`). Server-only
screens (**Hub**, **API keys**, **Assistant** right after API keys, and **Account Lab**) appear on
`center.sabamobela.com` and are hidden on desktop PCs (`onAServer.ts`). From 1024 to 1279px the rail
is icons only, and below 1024 it is an off-canvas drawer.*

```
┌────────────────────┬────────────────────────────────────────────────────┐
│ ▚ Saba Center   ⇤  │  Inventory                                          │
│ ──────────────     │  ─────────────────────────────────────────────────  │
│  ▸ Dashboard       │   table (header-row multi-select & range filters)   │
│  ▸ Inventory  24   │                                                     │
│  ▸ Live runs       │                                                     │
│  ▸ Prices          │                                                     │
│ ──────────────     │                                                     │
│  ▸ Sales           │                                                     │
│  ▸ Buyers          │                                                     │
│ ──────────────     │                                                     │
│  ▸ Imports         │                                                     │
│  ▸ Hub*            │   ← server-only                                     │
│ ──────────────     │                                                     │
│  ▸ API keys*       │   ← server-only                                     │
│  ▸ Assistant*      │   ← server-only (placed immediately after API keys) │
│  ▸ Account Lab*    │   ← server-only                                     │
│  ▸ Connects        │   ← Telegram accounts & Proxy                       │
│  ▸ App settings    │                                                     │
│  ▸ Audits & Logs   │                                                     │
│ ──────────────     │                                                     │
│  ◉ Your profile    │   ← read-only on desktop (links to center.*)        │
└────────────────────┴────────────────────────────────────────────────────┘
```
Topbar trail (`App.tsx`): `ThemeButton` · `SafeModeIndicator` · Search (`Ctrl+K`) · `HelpMenu` · `NotificationBell` · `DesktopWindowControls` (`×` only in frameless `start.bat` Chromium, absent on installed app & server).

**Users is no longer on the rail** (`c8992f8c` / 2026-11-12): who may sign in moves to `sabamobela.com`
and **Team / Users & permissions**; `/users` remains routed on server setups. The rail head holds
collapse (`Ctrl+B`), and the rail foot holds only your signed-in profile card (opening **My account**,
read-only on desktop **D236**).

**Users and Teams are drawn only for a person who may read them.** They sit in System,
between the Telegram accounts and Settings — the operator's order — and appear for owners
and admins (`users.read`); a member's rail simply has no such rows, rather than a page that
refuses. They had a group of their own for a day (§156); one heading over two rows was
furniture. The first icon in the rail foot is the signed-in person —
their picture or initials, name and role in its tooltip — and opens their account, their
login activity, or signs them out; it replaced a two-line name-and-role chip the operator
asked to have removed, and then the *My account* rail item too, because a page reachable
from two places on the same strip is one place too many. The palette still lists it. The lock button beside it drops the key for *everyone* and is live
only for owners and admins (`vault.lock`).

**There is no Sell item.** Selling a selection starts from Inventory (tick rows → *Sell
selected*), and a single manual sale from an account's own drawer — one door, not two. The
buyer × country matrix that the old Sell page carried lives on Prices, fed by the same
`POST /sell/overview` the page used. The dedicated screen was removed 2026-08-28 (SESSION §57).

The rail foot carries only machine-level controls — the vault lock and the theme toggle. What
used to be a wall of status dots (worker · listener · seller · proxy · run) is gone. A stopped
worker raises a banner across the top of the page, which is where an *event* belongs. **Safe
mode does not**: it is a standing state, and a strip that never changes is a strip people stop
reading. It is a shield glyph in the page header — green when the guard is on, amber and
struck through when it is off, saying which in its own title — and one click lands on the
switch that moves it.

**The rail badges Inventory with live stock**: `health.sellable`, the number of accounts ready
to sell, in the same neutral ink as the quarantine badge. It used to carry offers wanting
attention, in warning amber, and was read as a count of numbers twice — which is what it now
is. What wants attention is in the bell, which is built to hold it. Detail opens in a **drawer** over the list, so filters
and scroll position survive.

**The bell carries news; the pages carry states** (2026-09-06, **D65**, §170). The bell used
to list every standing state — *59 numbers could not become accounts*, *13 tasks gave up*, *6
replies nobody has read*, *37 sales inside the buyer's window* — rebuilt every minute and
marked new whenever a count moved. The operator opened it to five permanent worries and *3
new* every hour, and asked why. Two kinds of item now, told apart by `kind` on the feed:

- **News** — what happened in the last two days, newest first, each with a time and read
  once: a run finished (*offered · booked · failed*, one click to its console), a buyer
  refused accounts after the hand-over (the numbers named), a buyer credited money (the sum;
  a buyer that names no amount *confirmed*), an import finished (taken in · already held ·
  could not become accounts), numbers Telegram refused (with the reason), a buyer cut a price
  (louder where we hold stock). This is what the badge counts.
- **Standing states** — what is in the way: listed under the news, one quiet line each (title
  · count · chevron, the sentence on hover), and never counted as new, because a count that
  climbs from 59 to 60 on every import is the same worry with a new number. A *critical* one
  is the exception: counted, ringed, drawn in full at the top. An *info* state — money inside
  its window — is the Dashboard's *What is in the way* panel's and not the bell's at all.
  *Money past the buyer's window* is a new warning state: the one pending sale a person has
  something to do about, and until now the Sales tile's *overdue* count and nothing more.

The Dashboard panel shows states only. The footer says what the list is: *News from the last
two days. A standing item leaves when it is fixed, on its page.*

## 3. Shared components

| Component | Behaviour |
|-----------|-----------|
| `DataTable` | Server-paged, virtualised past ~200 rows, sticky header, column visibility, multi-select with a sticky action bar, row click opens a drawer. Selection is dropped when the page or a filter changes, and "select all matching this view" is not built (§6). |
| `StatusPill` | Colour **and** text, never colour alone. Drawn as a **stamp** — the mono, upper case, squared corners, a flat tint — so a state reads as a mark put on the row rather than a button (§10). |
| `PhoneCell` | Masked by default (`90537…445`), monospace, click to reveal for 10s, copy button. Screens get shared. |
| `MoneyCell` | Integer cents, right-aligned, tabular numerals, `$0.00` never blank. |
| `PriceCell` | Price + source icon (channel / API / command / manual) + age. Amber past the staleness window; strikethrough when a newer parse failed. |
| `VerdictBadge` | With a tooltip naming the marker that matched. |
| `EmptyState` / `ErrorState` | One sentence, one action; the error variant carries the `code` and "copy diagnostics". |
| `ConfirmDestructive` | Red header, plain-language consequence, the count, a scrollable list of exactly what is affected, type-to-confirm above the threshold. |
| `StaleBadge` | Verification older than N days (**B5**). |
| `Tooltip` | The one tooltip (§251). Opens 400ms after the pointer arrives and at once on keyboard focus; stays while the pointer crosses into it; Escape closes it before any dialog behind it; a tap toggles it on a touch screen. Describes its trigger (`aria-describedby`); where the tip is the trigger's *name*, the name is an `aria-label` and the tip does not repeat it. A disabled button with a tip is `aria-disabled`, so its reason stays reachable. No native `title` anywhere. |
| `Modal` / `Drawer` / `Dropdown` | **Portalled to the body** (2026-09-05, §157). Rendered in place, a `position: fixed` overlay is positioned and clipped by whatever ancestor carries a transform or `overflow: hidden` — and every panel animates in with one. The account page's claim dialog opened inside its own card and was never seen. |

## 4. Screens

### 4.1 Dashboard

*Answer "is anything wrong, and what is worth doing now" in five seconds.*

- Scoped to the accounts the app holds since §175, like the Sales page: a deleted account's
  sales are the ledger's, not this screen's.
- Tiles: **Sellable** (with country spread) · **Sold today** (count + $, promised vs paid) ·
  **Best opportunity** (*"21 TH accounts · TG-Lion pays $0.55 · ≈ $11.55"*) · **Needs
  attention** (unknown transcripts, quarantine, stuck offers).
- **Alerts**, only when they fire: price drop, stale prices, proxy degraded, OTP failure rate
  per country (**R3**), stale verifications, backup age, seller signed out, run paused,
  pending money past its window (**Q14**).
- Three charts, and only these: **sales per day**, **price history for your top countries**,
  **OTP success rate per country**. Each answers a decision.
- First-run empty state: a **six-step** checklist, each step read from the tables rather than
  ticked off by hand — connect a Telegram account → connect the proxy account → import →
  verify → pull prices → turn live
  runs on for a buyer. There is no rehearsal step: a dry run was never a gate, and the selling
  dialog no longer offers one.

### 4.2 Inventory

*The working surface.*

*2026-11-04 (UI redesign): Active, Sold and All are always there; Unverified, 2FA
Waiting, Held, Offered, Frozen & banned, Dead, Deleted, Duplicate and Set aside appear when they
hold rows. Frozen and Banned are one tab now, each row still stamped with its own
fate. A frozen deep link (`?disposition=frozen`) opens that tab rather than Active.*

Filters (in the URL): availability · **ready** · **which check is in the way** · liveness ·
country · offerable-to-buyer · has 2FA · stale · import · search.

*2026-12-26 (**D267**, **D268**):* the counts, the orders and the two sums at the bottom are of the whole
list. A link with any filter in it opens on *All*. *Ready* asks the age of the last check as well. A button
that the server would refuse is off, with the server's reason on it. A moment is written one way on every
page: *26 Dec 2026, 13:59*, in the PC's time (`momentLabel`).

`ready` is a different axis from `availability` and clears it (and is cleared by it): a
`sellable` account with a dead exit is still `sellable`, so folding the two into one
parameter would show a subset of a subset that no control on screen describes.

Columns: select · # · **Registered** (the date, and how the number became an account) ·
**Number** (in full, with copy, the flag as its mark and the country under it) · Status · Ready ·
Health · **Worth** · **Imported** · **Note** · actions.

**Number and Country are one cell** (2026-09-07, §185, at the operator's request). They were
two columns and 420px between them for one answer — *which number is this* — and a number is
only ever read together with its country, which decides what it is worth and which buyer takes
it. The flag says the second half in eighteen pixels where a column said it in two hundred.

    🇺🇿  +998 901234502
        Uzbekistan · #1

**The number is printed with its dial code spaced off** — `+998 901234502` — which turns a
fifteen-digit string into two things a person can check at a glance rather than one they have
to count. *Printed*, not stored: the copy control puts `+998901234502` on the clipboard,
because the next place it goes is a buyer's chat and a space there is a wrong number.

Under it, the country and **the import it arrived in**. The dial code stood there and is in the
number now, where it is not said twice; its place went to the batch, which is the one fact
about a row this table could not otherwise answer — *which delivery was this* — asked whenever
a whole batch turns out to be bad. The `#N` came off the *Registered & imported* cell with the
move: that column can be hidden and the operator's own screen has it hidden, while **Number** is
required and always drawn. One fact, in the place it is always visible.

**The country copies like the number does**, with the same control, hidden until the row is
hovered. It is the other value that gets typed into a buyer's chat by hand.

The **holder's name** went with the merge. It is the name on a Telegram profile, chosen by
nobody here, and it is not how a number is identified, matched against a buyer's chat, or sold
— it simply took the line under every number in the table. It is still in the row's drawer and
still searchable: `?q=` looks at it server-side.

**That last sentence was untrue for six days.** The `q` filter matched `phone` and `username`
and nothing else, so from §185 until §214 the holder's name was on no column and findable by no
search — and those are the wrong two fields for this stock: **158 accounts here carry a first or
last name and 13 carry a username**. Both names are in the clause now, matched case-insensitively
because a name is typed the way it is remembered, and the box says **Number, name or username**.
A promise in a document is not a feature; this one is now both.

The country **filter** survived the merge because a column can now name the key its filter is
stored under (`filterKey`). Without it the filter would be written under `phone` while the page
reads it back under `country`, and choosing a country would have done nothing at all.

**Nothing is ticked on arrival** (2026-09-07, §185). The page used to tick every *ready* row as
it loaded, so opening `?availability=sellable` put a selection bar over the table reading
*19 selected · ready to sell* before anyone had touched anything. The reasoning was that the
rows the server calls ready are the answer to the question the page is opened with — but a
selection is the operator's statement about what they are about to act on, and a page that makes
it for them means every visit begins by undoing it. Ticking nineteen rows is one click on the
header checkbox; unticking nineteen you did not ask for is a decision you have to notice you
need to make.

**Each stamp is the day and the age, not the clock** (2026-09-05, §153; one line each since
§182). It had only the clock, which is the wrong half to keep alone: *2h ago* cannot be matched
against a delivery folder, a line in a buyer's chat or another screen, and an absolute stamp
alone makes the reader do the arithmetic this table exists to save them. The exact minute is on
the hover, where asking for it is the only reason to hover.

**Registered and Imported are two columns** (2026-09-11, §214, at the operator's request). They
were one, `dates`, headed *Registered & imported* — two stamps stacked in a 150px cell, merged
on the reasoning that neither is read alone and only the gap between them matters. That was
wrong in the one way that counts: they answer different questions asked at different moments.
*Registered* is the number's age, which is what a buyer pays for; *Imported* is our own
logistics — which delivery this came in on, how long it has sat here unsold. Stacked, neither
could be sorted on (the column ordered by the import while its heading led with the
registration) and neither could be put away without losing the other.

    Registered            Imported
    10 Sep 2026  1d ago   10 Sep 2026  22h ago
    adopted

**The `REG`/`IMP` prefixes went with the split.** They existed to tell two stamps apart inside
one cell; with a heading over each column they were the same word printed twice on every row.
They and the `#N` are still on the hover. `#N` stays out of the cell for the reason it left in
§185: it is under the country in **Number**, which is `required` and therefore never off screen.

**The row says how the number became an account.** `reg_outcome` — **adopted** (the number
already had a Telegram account and the registrator took it over) · **registered** (signed up
fresh) · **2fa** / **2fa_workable** (delivered with a cloud password already set) — has been on
the account drawer since P1 and on no list, which is the wrong way round for a fact about
stock: stock is chosen from a table. It draws as a small stamp under the registration date, and
nothing at all where the delivery never said, which on this installation is most rows.

It is a distinction worth a line rather than a label. An adopted number carries its first
owner's history and often their device still signed in — ten of the adopted here last verified
as *shared* against two of the registered — and the books say buyers pay for the difference:
**58 adopted sales averaged $0.73 against 17 registered at $0.47**.

**Where Imported sits, and why it is not beside Registered.** After *Worth*, before *Note*, at
the operator's choice. The left of this table is what a number *is* — how old, which country,
what state, can it go — and that is the run of columns read while deciding what to sell. When
it arrived is asked afterwards, and usually about a batch rather than a row ("that whole
delivery is dead"). On the **Sold** tab it rides in the slot *Worth* vacates, so the reading
order is the same on both: the number, then the sale.

**What the split costs.** The table's scroll threshold goes from 1,290px to 1,400px. Column
widths here are floors and not caps — `border-collapse` with no `table-fixed` — so nothing
clips; the table starts scrolling sideways sooner, which is the trade §208 settled in favour of
scrolling over dropping columns.

**The clock to the minute went to the hover** (§182). It had a line of its own under each date,
so two stamps became **four lines**, and four lines set the height of every row in the table.
The date and the age are the two an operator scans a list for; `12:30` is the one you ask about
a single account, which is what a tooltip is. The column is still the **150px** it always was.

**Worth is what it is worth now, and what it is worth next** — two lines (2026-09-10, §203b, at
the operator's request), in a **168px** column:

```
     $1.20  New one
then $0.90  TG_Lion
```

* **The price**, at the best live offer for that country.
* **Who pays it — all of them.** Buyers tie: three pay $1.00 for Germany, and naming whichever
  the price list yielded first read as a decision that had been made when the choice was free.
  Worse, filtering by *best buyer* hid the row from the two who would pay exactly the same. Ties
  are drawn together with a `=`, and the filter matches **any** of them (`filterValue`, a column
  may match on several values now).
* **The next best is on the cell, not only the hover.** It had a third line of its own — `then
  $0.90 TG_Lion` — from §152 to §182, and §182 took it off: three lines in one cell set every
  row in the table to **83px**, so fourteen accounts showed seven. That was the right fix for
  *three* lines and the wrong resting place for the fact. *What is this country still worth if
  that buyer fills up* is a question asked while **scanning a column**, and a hover is a thing
  you open about one account. So the money and its buyers now share the first line — which is
  what §182 actually bought — and the next price sits under them in smaller, fainter type. Two
  lines, not three, and **only when there is a next price**: a country with one buyer stays one
  line high. On this installation that is 205 countries of 242 that draw the second line.
* **A tie is named on both lines** (§203b). `runnerUp` was a single offer, so a second place
  shared by two buyers showed one of them and hid the other — the same lie the first line had
  been fixed for, one price down, on **30 of the 242** priced countries here. It is `runnersUp`
  now: every buyer at the second price, `·`-joined, with its own `=`.
* **The hover still carries the sentences** — *"3 buyers pay $1.00 here — the choice is free"*,
  *"Next best, if that buyer fills up: …"*, and *"No other buyer publishes a price for this
  country"* where the second line is absent, so its absence is an answer rather than a gap.

**Health is one line** (§182): the liveness stamp, the exit as a coloured dot, and when it was
last proved. The exit had a line to itself reading `● exit ok` — five characters and a colour
given a whole row of height, when the dot alone already carries the answer (green, amber, red,
grey) and the word is on its hover.

**A clear in flight is said on the row** (§237). *Clear all data* is minutes of work per
number, two at a time, and over fifty ticked rows it was invisible from the list: the toast had
gone, the username it empties is not a column, and *did it actually clear?* meant opening fifty
drawers. The Status cell now reads **clear queued** and then **clearing…** under the state pill
while the pass is open (`clearing` on the row — one query per page, like the hand-sale
reservation), the finished pass writes a dated line on the **Note** — *Cleared: 950 chat(s)
cleared, 0 left; 2 photo(s) deleted; re-reading the chats* — and queues a re-verify with the
chat scan, so the drawer's counts and its Chats tab describe the account as Telegram now has
it rather than the profile the clear removed. The toast says exactly that, and the drawer's
own button reads *already queued* while one is open.

**Status stopped repeating the Ready column** (§182). A sellable account with another device on
it drew a second line under its stamp reading `shared · from 12:24 AM Se…` — the same fact as the
*shared* pill one cell to the right, in a 130px box that truncated it mid-month. One column owns
the blocker, and the clock it turns on is on that pill's own hover.

Together: **83px a row → 51px**, and fifteen rows visible where seven were.

**Refused — the numbers Telegram threw out** (2026-09-07, §184). **D41** removes the account
row when Telegram refuses a session and keeps the pair in `data/quarantine/` with the verdict
on it. That is right for every total this page reports — a revoked session is not stock — and
it left a population with **no screen**: on the operator's own machine thirty-eight numbers had
been taken in, dialled and refused, and the only place they appeared was the Imports page's
*Dead & broken* list, which showed **files** — a `.session` row and a `.json` row per number,
under a filename, with no country.

They are a tab here now, one row per number: **Number** (in full, with the country and the
import under it) **· Telegram said · Note · Refused · Files kept**. The country is joined back
from the import's own line for that number, the only place it survives the deleted row. The
**Note** is the one `reject_account` writes at the moment of refusal — *"Telegram answered
dead: the key is not registered in the system"* — which has been in the database since D41 and
on no screen until now; it **wraps** rather than clipping, because the words that say *why* are
at the end of it.

A row opens a **drawer** with the whole of it: the note unclipped, the delivery folder it
arrived in, and both quarantined files with the path to each and a control to copy it. That
last part is the point — a rejection destroys nothing, and the drawer is where that stops being
a claim in a footer and becomes two paths you can paste into a shell.

Deliberately **not** merged into the *Dead* tab beside it. Both are dead numbers, but a fate is
the operator's judgement and can be undone; a refusal is Telegram's and cannot, and the row
has no session left to verify or sell. The tab bar is shared, so leaving is where entering was.

The names are **short names** (`buyers.short_name`), because `TG-LioN | API` truncates to
`TG-LioN | A…` in this cell — the one place a buyer is read most often was the one place it
could not be read. Not derived: *BOT - STAR* → *Bot star* is a rule, but *TG GET* → *Tg_gete*
is a preference, so it is a column an operator edits on the Buyers page. `NULL` falls back to
the display name, so a buyer added later reads correctly without anyone remembering it exists.

On **Sold**, the three columns about stock — *Ready*, *Health*, *Worth* — give way to eight
about the sale, in the Sales page's own words and order (**D66**, 2026-09-06, §171): **Account ·
Buyer · Quoted · Paid · Verified · Window · Source · Sold**. *Account* is whichever of the
operator's own connected accounts sold the number — the accounts on Connects — added
2026-09-08 (§195) because this screen has no account picker and the row was the only place the
fact could go; the masked number is on its tooltip, since two accounts can carry the same label
and *..* is what an unread Telegram profile gives you. A dash there reads *not traceable to an
account*, the same third population the Sales picker names, and is never guessed at.

**Sold opens on the newest sale** (2026-09-08, §196). Inventory carries two dates and they do
not agree: `imported_at` is when a number was loaded onto the machine, `sales.sold_at` is when
it left. Every tab defaulted to `-imported_at`, which is right for stock waiting to sell and
wrong for the one tab that is a ledger — it is opened to see what has just gone, and a sale made
a minute ago drew wherever its *import* date put it, third and fourth down the page beneath
numbers sold two days earlier. The default now depends on the tab, and only the default: a
`?sort=` in the URL still wins, so a chosen order survives a reload and a shared link. Switching
tabs clears the sort, so each opens on its own default rather than carrying the previous tab's —
which also ends *Worth*, sorted on Sellable, following the operator to Sold where there is no
such column. It is a **server** key (`?sort=sold_at`), not a browser sort: the sale is joined
after the accounts are chosen and paged, so ordering in the browser would only reshuffle the
fifty rows the server had already picked by import date — the wrong fifty as soon as more than
fifty numbers have sold.

*Verified* is the four-state stamp
(*verified · pending · blocked · refused*), *Window* the buyer's own clock counted down,
*Buyer said* carries the bot's own sentence (below), *Sold* is the day, the clock and how long ago,
and the number's mark answers *is the money confirmed* rather than repeating the tab. The
stock columns said nothing about a number that has already gone, and the row carried no sale
facts at all until §147; until §171 it read *Buyer · Price · Paid · How · Sold*, with *Paid* a
state (*paid · waiting*) where the Sales page's *Paid* is money and its state *Verified*
(*verified · pending*), no quote — so a sale paid under quote looked like any other — and no
window, so a sale past the buyer's clock read *waiting* for ever. **The drawer of a sold
account has a *Sale* section** with the same seven facts and whether the session is gone; the
detail never carried the sale before, so opening a sold row showed a buyer-less, price-less
account. A frozen account's drawer says its sale was refused, which is what *frozen* means.
*Paid* — here, in the drawer and on the Sales page — is the same figure since 2026-11-18: the
booked price plus every correction (**B19**, `ledger.net_sql`). The account row sent the booked
figure alone, so a sale corrected from $0.40 to $0.60 read $0.40 here and $0.60 there (the
audit's F11). **A refused sale's figure is struck through, and it is not in any *Paid* total**
(2026-11-18, `saleMoney.paidCents`): the Sold view's footer read *Paid $15.20* with two refused
$0.80 sales in it, on the day the Sales summary had stopped counting them. The row stays — it was
sold and the buyer said no — and the tooltip says the money will not come. *Quoted* keeps it: it
is what was advertised.

**A sellable row another device is signed in to says when it can be sold** (2026-09-06, §173):
*shared · from 23:27* beside the stamp, in local time — Telegram lets a session sign the other
devices out a day after it began (**D57**), the hourly sweep does it then, and until then a run
to a buyer that requires sole possession skips the row and says so in the Sell modal. The
tooltip had said this and the row had not; the operator ticked five sellable rows, a run took
none, and asked why.

**Note** is two or three words, typed in the table and saved on blur. `PATCH /accounts/{phone}`
has taken `notes` since P0; what it never had was a place on a *list*, which is exactly when a
note is worth writing.

**Escape and *Cancel* throw away what was typed, and nothing else does** (2026-12-26, `todo.md`
§53, 2). The cell and the panel's *Note* tab are two editors of one text, over one set of rules
(`useNoteDraft.ts`). The cell saves on Enter and on a click anywhere else. The panel saves on *Save*
and Ctrl+Enter, and when it is left: another tab, the panel closed. Each is one save. A line the app
wrote while the box was open is kept, under what was typed. A save that is refused keeps the words for
that number until the page is reloaded, and the message says so. Those words are in one editor at a
time: the one that opens them takes them out of the other. A note opens with the cursor after its
last word; a double click in the panel keeps the word it chose.

**The cell reads the note short** (2026-09-18, §267, asked: *"the note text are too much long,
too much big text like paragraph … make all note shortly with meaningful"*). The app writes most
of what is in a note — Telegram's verdict, a buyer's answer, a clear, the 2FA path — and 2,214 of
the laptop's 2,258 notes were the same 55-character sentence. Each line the app wrote is drawn as
a **tag**: a dot in its tone, a few words, the day it happened —

    ● Dead · not signed in                      ● 2FA reset → 17 Sep           15 Sep
    ● Password wall · never signed in   15 Sep  ● Cleared · 4 chats, 67 contacts 18 Sep
    ● TG-LioN: duplicate · 2 left       15 Sep  ● TG GET: spam · sale void     15 Sep

— read by `components/notes.ts`; a line the operator typed is theirs and is shown as typed. Two
lines at most, *+N more* for the rest, and **the whole note on the hover**. The words stay in the
cell's own ink and only the dot carries the tone, so a Dead tab of two thousand rows reads calm.
**The note itself is untouched**: a click still opens every word of it for editing, the drawer
shows it whole, and the CSV carries it whole. `test_a_note_is_read_short` runs the server's own
note writers through the browser's reader under Node, so a writer that changes its words cannot
quietly turn its lines back into paragraphs. Since §271: the day on a tag is the operator's own,
not UTC's (a line from 20:30Z read a day early here); Telegram's verdict, which carries no date,
is dated by its place, so the reason a row is *Dead* is not the line that falls under *+N more*;
and an import's *refused it as frozen* reads *Frozen before*, not *Sold before*.

Sorting is a click on the heading; the chevron beside it opens the filter and *Hide column*.
The toolbar's **Filters** button is off here — every column carries its own. Country and *Worth*
build their choices from **the rows in view**, each with a count, because a filter offering a
country that is not on the page is offering to empty the table.

**The Worth filter did nothing at all** until 2026-09-05 (§152), and the cause was structural
rather than local. `onFiltersChange` was all-or-nothing: providing it told the table the
*server* had filtered, so the table applied none of them itself — and Inventory's handler read
`country` and `liveness` and dropped every other key on the floor. *Worth* is derived in the
browser from the live price list, which the API knows nothing about, so picking a best buyer
set a chip, changed nothing, and read as broken.

Filtering is now **per column, not per table**. A column marked `serverFilter` is the parent's
to turn into a request; every other one is applied where its value actually lives. Client-side
keys ride in the URL under `col.<key>`, so they survive a reload and a shared link like every
other filter on this page, and a view emptied by one gets *"No row matches — clear a filter"*
rather than the parent's *"no accounts yet"*, which was a different and wrong sentence.

**Sorting had the same hole, and §153 closed it.** `onSortChange` made the table sort nothing
itself, and Inventory answered a key it had no server column for by clearing the sort — so
*Worth* carried a `sortValue` that nothing could ever call, and the five Sold columns declared
`sortable` and did nothing when clicked. `serverSort` marks the five the API orders
(`SERVER_SORT`); everything else is ordered in the browser and rides in the URL as `col.sort`.

**One icon per heading, and it is the state** (§154). There were up to three — a funnel, a sort
indicator and a menu chevron — and all three answer the same question: *is anything set on this
column, and where do I change it*. So one glyph, always in the same place, always the way in:

    ↑ ↓        sorted, and which way        (accent)
    funnel     filtered                     (accent)
    ⌄          neither — there is a menu    (faint)

It is drawn on every heading whose menu holds something. Before §153 it needed the column to
sort as well, so *Health* and *Worth* — filterable, not sortable — had a menu with nothing
pointing at it, and the only way in was to click a label that looks exactly like the labels that
sort.

**Heading text is `--c-ink` and stays there** (§153, finished in §154). The operator noticed
*Registered & imported* reading stronger than its neighbours and asked for that everywhere. Two
causes, and the first fix only got one: the others were `--c-muted` grey, *and* the sorted
column's label turned accent. Every heading is ink in every state now, and the icon carries
sorted-or-filtered — which is what makes it a signal rather than a second thing to read.

**No prose at the top of a filter menu** (§154). `column.title` opened every menu as a
paragraph explaining a heading that already says the same thing in two or three words, and prose
above a control is prose people learn to skip. It is the heading cell's own `title` now — where
you go looking when a column name is not enough — and on a sortable column that is a gain, not a
move: the label's tooltip said *"Sort by …"*, so the sentence was not reachable at all.

The number is shown whole rather than masked (2026-09-05, §140). It is the value this table
exists to be read for — matched against a line in a buyer's chat, where it appears in full —
and `+3469…8320` matches nothing. No secret moved with it: **I7** governs passwords,
`api_hash` and auth keys, and a phone number is none of those. Country carries the same
hover-to-copy control as the number, for the same reason: both get typed into a buyer's chat
by hand.

**Paging sits beside View**, top right, as an icon stepper; the footer keeps the count and the
rows-per-page.

**The total is said once** (2026-09-10, at the operator's request). It was said twice — the
table's own totals row, `Σ` under the **Worth** column and pinned to the bottom of the scroll
area (`tfoot sticky bottom-0`), and a second copy at the right-hand end of the footer bar a
centimetre below it. Only one of them sat under the column it totals, and that is the one that
stays.

**A stale price is not worth** (2026-11-18, **D132**). *Worth* and both totals count only the
prices a run would still route on: one older than six hours — the age readiness refuses — is
left out. A country whose every price is that old reads *stale price* in the column, with when
it was read on the tip; the selection's total says how many ticked accounts are on a stale
price, and the column's filter has a tier for them. Before, the Ready column could say *no live
price* and the Worth column a dollar figure on the same row.

**The page is flush** (2026-09-05, §153) — `PageFill flush`, and the panel gives up its radius,
its outer border and its shadow with it. This screen is one table filling the window, not a set
of cards floating on the background, so the 12px gutter was a stripe of empty app colour between
the table's own border and the rail, the topbar and the status strip; a rounded corner against a
straight edge reads as a misalignment rather than as breathing room. It is a prop rather than a
class because `cx` is a plain join: `p-3 p-0` leaves both in the list and the winner is whichever
Tailwind emitted last. Pages that *are* a set of cards — the Dashboard, Buyers — keep the gutter.

**2FA is not a column here.** It was one until §140 and earned its place when a 2FA gap was
the common blocker; the Ready column now names that blocker in the row itself, so the glyph
was a second answer to a question already answered. The server still honours `has_2fa`, and a
URL carrying it shows a removable chip.

**Row actions are grouped** (2026-09-05, §152). It was a flat list of eleven items with one
divider — *Open details* next to *Move to Deleted*, six near-identical fates at the bottom, and
nothing saying it held four different kinds of decision. The headings are those four questions:

    Open details
    Sell it            Sell by hand · Get the login code
    Check it           Verify now · Try a fresh exit
    Move it            Hold back / Put back to sellable · the five fates
    Finish the sale    Sign out          ← only on a sale that never signed out

*2026-11-04 (UI redesign): the four headings are gone and each act has one home. A sellable
row's menu is nine items — two exit items, Clear all data, Hold back and the five fates — with
Sign out added on a sale that never signed out; the login code is read inside the
sell-by-hand drawer (*Read the code*).*

The fates are the **sell-by-hand drawer's five**, imported rather than re-listed, so one account
offers the same choices wherever the operator reaches it. (Six became five when Frozen/Banned
and Dead/Deleted were merged at the operator's request; this menu had never caught up. The
*stored* dispositions are still all six — what merged is the choice, not the data.)

**Sign out** is the only item here that destroys anything, so it is last, on its own, behind a
confirmation, and drawn only on a row that needs it: a sale whose credential is still signed in
— or, since 2026-11-18 (F1), a **held** account the buyer received that an emergency stop left
signed in, which has no sale yet because the sign-out is what writes it. Its confirmation says
so: the buyer received it, and the run stopped before signing it out.
TG GET will not credit while our own session is live, which is what the Sold tab has been
calling *blocked* with nothing on the row to act on. It is **not a new door** — it re-runs
`POST /offers/{id}/settle`, the resume that already existed, through the same confirm token, the
same hash-verified archive and the same account-scoped safety window (**D48**). There is no way
here to sign out an account that was never sold, and there should not be.

**Bulk actions.** Verify · **Sell selected →** · and a **More** menu carrying the same moves
over the whole selection, in the same order and the same words as the row menu: fresh exit, hold,
release, and the five fates. Ticking twelve accounts and then opening twelve separate menus to
move them was the selection being thrown away at the moment it became useful. *Sign out* is
deliberately **not** in it: it is per-sale, needs that sale's own token, and a bulk version would
be one click that destroys twelve credentials.

**The page ticks what can be sold** (2026-09-05, §138). Arriving asks *"what can I sell?"*, the
view already opens on **Sellable**, and `readiness.evaluate` has answered that question per row
since P7 — so the rows the server calls `ready` are ticked on arrival and the operator starts
from the answer rather than from an empty column. Seeded **once per view**, and only from rows
that belong to that view: a poll must never tick back a row the operator has just unticked, and
`placeholderData` keeps the previous page on screen while the next one loads, so seeding from it
would tick numbers nobody is looking at. Ticking is not a decision — nothing on the selection
bar acts without a further click, and *Sell* still passes the buyer's live-runs switch, a
server-issued token over the exact set, and a tick naming the buyer and the count (**D48**,
**D90**).

Beside the count, the bar says what the ticks have in common — *ready to sell*, or *N cannot be
sold yet* the moment a blocked row is ticked by hand — because a count the page produced with no
reason beside it is the screen asserting something it has not said.

**And it says what cannot, and why.** The table footer, beside the paging, carries the split:
*N ready to sell · N blocked — 3 no buyer now · 1 someone else is still signed in*. Each
blocked account is counted once, against the **first** thing standing in its way, so the leading
entry is the single fix that frees the most stock — the same rule the imports report counts by,
in the same words (`components/readiness.ts`, one home for all of them since §138). Not under the
heading: §121 took eight summary lines out of eight page headers, which is where the eye learns
to skip a block.

**Ready for nobody.** Readiness asks about the *account* and never about the app,
so with no connected Telegram account every sellable row still reads *ready*, the rail badges the
count, and the run refuses at the confirmation modal. A warning banner says so where the stock
is, links to *Connects*, and the page ticks nothing while it stands.

**Fresh exit** is the recovery for an `unreachable` account: it gives the account a new exit IP
in its own country and re-verifies it, and a proved sign-in turns it sellable on its own
(**D43**, `services/reproxy.py`). The header carries a **Fresh exit · N** button whenever the
inventory holds any, and it acts on **all** of them — `POST /accounts/reproxy:unreachable`, which
takes no phone list because the query is the set. It used to hand over the *rows in view*, so a
delivery whose unreachable accounts spanned three pages needed a click a page and the count on
the button described one of them (§138). A number already waiting for a re-proxy is not queued
twice.

State quick-tabs sit above the table with live counts, and they read **left to right as the
life of a number** (2026-09-10, §203c, at the operator's request):
**Active · [Unverified] · [2FA Waiting] · [Held] · [Offered] · Sold · [Banned] ·
[Frozen] · [Dead] · [Deleted] · [Duplicate] · [Set aside] · All**.

In the ordinary case that is four tabs. The bracketed ones appear only when they hold
something.

**2FA Waiting is one tab over two halves of one mechanism** (2026-09-15, §220, **D81**, at the
operator's request). *2FA* (`availability=locked_2fa`) is the problem — Telegram wants a cloud
password nobody here holds, so the number cannot be sold. *Waiting* (`disposition=waiting`) is
the way out — `account.resetPassword` running its seven days (**D59**). They were two tabs, and
the one click in the drawer that moves a number from the first to the second made it **vanish
from the tab being read and reappear under another one further along the bar**: the worklist
splitting itself in half at the moment the operator acted on it.

The count is a sum of the two, which is safe because they cannot overlap — `waiting` implies
`quarantined`, `locked_2fa` is a different availability. The filter behind it
(`?twofa_waiting=true`) is a server-side **or**, because the availability and disposition
filters are ANDed and a `locked_2fa` row has no disposition at all: asking for both returns
nothing. It gathers *every* Waiting row, including a sessions reset (**D57**) and a date typed
by hand — narrowing it to `waiting_kind=twofa_reset` would be more literally accurate and would
leave those rows with no tab anywhere.

**Two changes came with that order.** *All* moved from the head of the bar to the end: every
other tab answers *where is this number in its life* and that one answers nothing, so it had the
position the eye lands on first and was giving it to a total. It is the way back, and the way
back belongs at the end.

And *Sellable* became **Active Stock** on the tab, and on 2026-12-26 just **Active**, both at the
operator's request — **while the row keeps `sellable`**. They are
the same set said at two scales, and the two scales want two words: a tab is a heading over a
list and reads as a *place* (Active, beside Sold and Dead — a ledger: what we have, what
went, what died), while a stamp in the **Status** column is an answer about one number, and
there the answer is *sellable*. That is also the word the stored state, the URL
(`?availability=sellable`) and the API use, so what the stamp says is what a link carries.

Neither is *Live*, which the operator offered as a candidate for both. The **Health** column two
cells to the right prints `ALIVE` and `DEAD` for a different axis entirely — whether the
credential still signs in — and **Dead** is a tab three along in the same bar. A *Live* tab
beside a *Dead* tab reads as that pair and is not: a number whose session is `alive` can be
active, held, offered, sold or set aside, and the Dead tab is a *fate*. A `LIVE` stamp
beside an `ALIVE` stamp would be worse still — two words for two different questions, one row
apart.

The quick tabs are the **one** control for the availability axis (2026-09-01). The Status
column used to carry a `multi` filter dropdown of the same states — the same axis under two
controls, and named twice over (the tab said *Awaiting proof* / *Set aside* where the dropdown
said `unverified` / `quarantined`). The dropdown is gone; the Status column still sorts. The
table's summary line — *"N accounts · $X on this page · N ready"* — went with it: the tab
already selected and the Ready column beside it said the same things.

The four fate tabs — **Banned · Frozen · Dead · Deleted** — are the operator's own verdict on
stock that did not sell (and, since **D62**, the buyer's: a number refused as spam after the
hand-over lands under **Frozen** by itself, with a dated note in the drawer), and are a different
axis from *availability*: each is a `quarantined`
account carrying a `disposition`, so the tab filters on that (**D42**). They land after *Sold*
and, like every bracketed tab, show only when a bucket holds something. *Set aside* is the
generic remainder — `quarantined` minus the fated — so an account is never counted under two
tabs, and a set-aside row reads its fate in the Status column (**Frozen**, **Dead**) rather than
the bare "set aside". Every fate is reversible: **Release** in the row menu clears the
disposition and returns the account to *Sellable*.

**Release asks first when a buyer may have the number** (2026-11-18, `bugs.md`). A held
number is also one a buyer signed in to — a sign-out still owed, an answer nobody could read
(**D98**) — and for it *Release* is not a filing change: it puts the buyer's number back on
sale. The server leaves such a number where it is (`account.with_a_buyer`), and the page asks:
*Release a number TG-LioN | API may have?*, the number and its open offer, what releasing
means, and a button that says what the person is answering — *The buyer does not have it —
release* — against *Leave it as it is* (*Keep it held* until 2026-12-26, which was untrue of a
number set aside). It also says what to do when the buyer has it: record that sale with *Sell by
hand*, after *Hold back* for a number that is set aside. The answer goes back with the release
and stays on the trail. A number the operator merely held back is released with one click, as
before. A move the server refuses for a number a run is selling right now is said in the toast,
with the buyer's name. The held reason is cut to the column and whole under the pointer.

***Waiting* asks the same** (2026-12-26, **D98**), because it ends on sale by itself: *Move to
Waiting? TG-LioN | API may have it*, what the end of the wait means, and *The buyer does not have
it — set to Waiting* against *Leave it as it is*. The move comes first in the title, because the
dialog cuts a long one at its end. A wait that ends with nobody having answered puts the number in
*Held*, with the buyer and the offer in its reason, and the tip on every waiting row says so: *A
number a buyer may still have goes to Held instead*. The sale window files a fate with the same
request and asks nothing itself: when the server leaves the number where it is, the window says why
and stays open. Until then it said *Moved to …* whatever came back.

**A tick goes with its row.** The selection is per view, and also per answer: when a poll
takes a row off the tab — a run took it, a verification set it aside — its tick goes too, and
the bar acts only on ticked rows it can see. A tick that outlived its row was a click on a
number nobody was looking at.

*Ready* leads because it is the question the operator opens the page to ask, and it is not
the same as *Sellable* — on a day when the exits are down, every sellable account is blocked.
The bracketed tabs appear only when they hold something, which keeps the bar short without
ever hiding a non-zero state.

*Unverified* is not a standing tab either (2026-08-31). Imports are meant to produce accounts
that sign in, so normally nothing is in it. It cannot be dropped outright, because under
**D41** it is also where an account waits when Telegram could not be *reached* — a refusal
removes the row, a network failure never does. With every exit rejecting on 2026-08-31 all
seven accounts sat there, and with no tab an operator would import seven and read
*Sellable 0 · Ready 0* with nothing on screen holding them. So it appears only when something
is waiting, labelled **Unverified** (the import report's tile still calls the same state
*Awaiting proof*).

*Held* is a conditional tab again (2026-09-01), present only when an account is held. §71
removed the standing Held tab and leaned on the Status column's filter to reach a held account;
now that the filter is gone (it duplicated the tabs), the tab is the only way to that state, so
it comes back on the same bracketed-when-non-empty terms as the others. The *Stale* and
*No country* toolbar checkboxes were removed 2026-08-31; both filters still work from the URL and
render as removable chips, so a saved link is unaffected.

Three things were wrong here before 2026-08-31 and are pinned by tests now: *Held* counted
`held + locked_2fa` but filtered on `held` alone, so the badge and the tab disagreed;
*Dead* added `mix.banned`, and `banned` is a **liveness** that can never appear in the
availability map, so that term was always zero; and `offered` had no tab at all, so an
account mid-sale was invisible everywhere except *All* and the badges did not sum to the
total. Since **D41** an account Telegram refused has no row — its pair is in
`data/quarantine/` — so *Quarantined* now means what an operator set aside by hand.

**The tabs are one bucket per answer, and *Refused* is gone** (2026-09-10, **D69**). It sat
beside **Dead** answering the same question from the quarantine table — because a refusal deleted
the account row, so those numbers had nothing to be a column of. A refusal now sets the row aside
as `dead` (or `banned`) with Telegram's own sentence in its note, so the Dead tab holds both what
Telegram refused and what the operator set aside by hand, with one vocabulary and every filter,
sort, search and page it already had. The 193 numbers refused before the change were given their
rows back by the migration that came with it.

A `sellable` row that is not ready is drawn **neutral, not green**, and the Ready column
names the blocker (*exit not working*) instead of repeating the word "blocked" down the
page. Green next to amber, in adjacent columns, was the screen contradicting itself.

**Ready is a filter as well as a sentence** (2026-09-10, **D72**), at the operator's request. The
column named the blocker and could not be narrowed to one, so *show me only the shared ones* meant
reading 290 rows. Its heading now carries a **multi-select of the answers actually present**,
counted from the rows in view — `ready · 3`, `shared · 4`, `no cloud password · 1` — for the same
reason the country and best-buyer lists are built that way: a choice that matches nothing on this
page is a filter that empties the table, and the operator has to pick it to find that out. It
rides in the URL as `col.ready`, so a link to *the shared ones* survives a reload.

**And *shared* is blue, not amber.** It was called *another device* — accurate, and the same
sentence as the hover at pill length, so the column read as a description rather than as a state
with a name. It is the operator's own word for it now, and it is drawn `info` rather than `warn`
because it is **not the same kind of news** as the other six: a missing cloud password, a dead
exit or an unreadable country is a fault somebody has to go and fix, while *shared* is a clock —
the hourly sweep signs the other device out the moment Telegram's one-day rule allows and the row
goes ready on its own (**D57**). Six ambers asked the operator to act on the one thing there that
needs no action. The pill's hover says when, and now says so in both branches: the date when
Telegram is still holding it, and *"the sweep does it on its next pass"* once it is not.

***Telegram wait* is the second blue one** (2026-11-12, **D103**), for the same reason: it is a
clock. Telegram asked the number to wait, the date is on the row, and the app asks again on its
own once it has passed. The hover carries the date and says there is nothing to click. In the
Health column the same row reads *Telegram wait*, and *wait over* once the date has passed and
nothing has asked Telegram since — where it read *unreachable*, in amber, the word that sends
a person to *Fresh exit*. That button is refused for such a row, in words that say why.

**A stuck row says when the app tries it again** (2026-11-18, **D175**). The fixing of an
account whose dial never reached Telegram is the app's own work, so *unreachable* alone was
the wrong word on a row already being mended: it reads *unreachable · retry in 2h 5m*, then
*unreachable · retry due* once its wait is up, and the hover says what is tried, in order, and
that there is nothing to do. A row nothing retries — the switch off, its fourteen days over —
still reads *unreachable*, and its hover says why and names *Try a fresh exit* and *Change
proxy*. The two hovers on a Telegram wait promise *the app asks again* only when it will
(`retry_at`; `features/inventory/stuckWords.ts`).

The table, the tab counts and the header are refreshed together, and poll every 3s for 90s
after any action that queues work — verifying only *queues* a dial, and at the resting 20s
cadence a row the operator just acted on sat unchanged for most of a minute.

**The drawer says the account once, and opens on what you came for** (2026-09-15, **§238**, at
the operator's request after reading it in the running app). The **header** carries who it is and
what it is — the avatar, the number, one line *Bela Braun · no username · id 8830428508*, the
state pills and the country — and nothing under the tabs repeats it. It used to draw an identity
card *under* the tab strip on all six tabs, which read as every tab opening with the same three
lines; the photo's own status is on the avatar's hover now, not a third line.

| Tab | What it answers |
|-----|-----------------|
| **Overview** | *Can this be sold today, and what do I do?* — **Ready to sell?**, then the **action row** (*Read the login code · Change exit · Sign others out · Reset the cloud password · Clear all data*, each only when it applies, each with its sentence on hover), the code panel once a read starts, the sale if it sold, **Facts** (the exit with *clear it*, the other devices with the sweep's date, 2FA with *cancel the reset* and the stored password's reveal, last proved), *Still owed* from the sidecar, and the **Note** |
| **Session** | The credential — the device we present to Telegram, and the `.session` database itself |
| **Sidecar** | *What does the file say?* — the provenance, and every one of the sidecar's 37–46 keys |
| **Chats** | The classification scan: what this account's conversations are made of |
| **Activity** | The event timeline |

*Session* and *Sidecar* are the registrator console's own tabs, by its names. Its **Actions** tab
is not a tab here any more: the four acts sit on Overview, where the drawer opens, because two
clicks to reach *Clear all data* was the friction the operator named. *Verify now* and *Sell by
hand* stay in the footer every tab shares; nothing has two homes. What was drawn twice went once:
*Country* (a header cell and an Overview row), *Health* (two rows saying what the header's pill
and the readiness list already say), the cloud-password reset (a persistent callout, a readiness
line and an Account row — the readiness line and the Facts row remain), and the exit and devices
(a read-only line on one tab, the same line with buttons on another). *Sign out* here is still
the **hand-sale**, not a `log_out`: a credential is destroyed by settlement alone, after the
sale row is written (**B7**, **I3**).

**A zero is not owed.** *Still owed on this account* was raised for `sessions_reset_due: 0` on
every account carrying that key — 481 sidecars here. Empty, zero and false are the registrator's
way of writing *done*; only a value with something in it is unfinished business.

**The row's `…` menu carries the same four**, because that is where an operator works from the
table: *Change proxy…* and *Clear all data* open the same two dialogs the tab does, *Sign out
other devices* is the row action it always was, and *Sign out (record the sale)* opens the
hand-sale. There is deliberately **no *Open* button** in the actions cell — the row has been
clickable since it was written, and the hand-sale has its own icon in that cell already.

**Four items came back off that menu** (2026-09-10, **D71**, on the operator's instruction), and
each has a nearer door than a menu two clicks deep: *Open details* (the row itself opens the
drawer, on any cell), *Sell by hand* (the button immediately left of the `…`), *Verify now* (the
selection bar's **Verify**, over the ticked rows) and *Try a fresh exit* (the header's *Fresh
exit · N*, which does every unreachable account at once, and the bar's `⋯` for the ticked ones).
What is left is what the menu is *for*: the acts that are only about that one number and cannot be
reached from anywhere else on the page.

**The bar carries the four over a whole selection** (**D71**). *Sign other devices out* and
*Change proxy…* join *Try a fresh exit* under the count; *Clear all data* has a **Clear them**
heading of its own; and *Sign out* appears under **Finish the sale** in the only two honest forms
it has — *record the sale*, which opens the batch hand-sale, and *Sign out N sold accounts*, which
re-runs the settlement those sales never completed and asks for **SIGN OUT** typed. Each item
greys out with the reason when nothing ticked can take it: every row sold, none with another
device, or Telegram still holding the day it makes a new session wait.

***Change proxy…* has three sources** (2026-10-20), as a segmented control at the top of the
dialog — the same dialog from the drawer, the row's `…` and the bar:

- **From a proxy account** — the default whenever a connected provider can be used. Each
  connected proxy account is a card: its name, its gateway, how many accounts are on it now, and
  what moving *this* selection would do (*30 of 37 would move · 5 already on it · 2 sold*), or —
  greyed — the reason it cannot be used (a locked vault, credentials not stored). One usable
  account is preselected; with two, nothing is, and *Move* asks the operator to pick (asked for
  in so many words). Above the cards, how the selection dials now (*30 on Kookeey · 5 on
  NodeMaven*). The confirm reads **Move 30 to NodeMaven**; the work is queued — each account its
  own exit in its own country, tested first, verified through — and the Health column's provider
  badge changes as each one lands. Over 500 rows it goes in batches of 500.
- **A saved proxy** · **Type a line** — one exit for every ticked account, as before, with the
  warning that they would all dial through one address.

It does **not** show offer history or transcripts, which this line claimed for three
revisions. `GET /accounts/{phone}` has never returned them and the drawer has never
drawn them; see TODO. Transcripts are still read through `GET /sell/runs/{id}/...` and the
offer records. The **Needs reading** review surface that moved off-screen with the Sell page
found its home in the run console: **Mark as read** sits on any unread reply the classifier
could not place, beside the timeline it came from. What is still not on the *account* is that
reply — it belongs to an offer, and the drawer does not draw offers.

**The Note column is where a run leaves its record** (2026-09-10, **D73**). After every offer
the number is filed where the buyer's reply says it belongs, and a dated line is appended to the
account's note in the buyer's own words — *"2026-09-10 14:03Z — TG_Lion: the account is deleted
— 🔴 Deleted +584248712668 No Add"*. So what happened to a number is on the row rather than two
clicks inside a drawer.

A note of several lines is edited in the table as it is in the panel: the cell is a `<textarea>`,
Enter saves and Shift+Enter starts a line. It was an `<input>` at first, which has no newlines, so a
click into a two-line note and out of it would have saved the flattened version over the real one;
until the cell was changed, such a note was read-only there. What saves a note and what does not is
in §4.2.

It does show **your notes**: a note, a held reason and **[Q1]**'s cost to produce.
`PATCH /accounts/{phone}` has taken all three since P0 and no screen called it, so none of
them could be entered and the note was not displayed anywhere either.

Three deliberate choices in that list:

* **The photo is a photo, or an honest absence.** Telegram publishes no gender, so a
  “male or female” default avatar would be a coin flip printed as a fact about a real
  person. Initials on a colour derived from the number are stable and tell two accounts
  apart; a neutral glyph covers a nameless one. And *no photo* is drawn differently from
  *nobody has looked* — the second is a prompt to verify, the first is just how that
  account is.
* **Conversations are a count, not a list.** Private chats, bots, groups, channels, plus
  unread and archived. A blank number and one with a year of chats behind it are worth
  different money and carry different risk. Verification fills them because that is the
  only moment the account is legitimately open, and the scan is nearly free once the client
  is connected.
* **A password we do not hold has a way out** (2026-09-05, **D59**). The drawer's 2FA row
  reads *set · no password stored* with **Reset the cloud password** beside it: Telegram's own
  seven-day reset from the account's signed-in session. The row then reads *reset requested ·
  completes <date>* with **Cancel the reset**, the account sits under Waiting with that date,
  and it comes back sellable on its own when Telegram says so, or *held* when a buyer may have
  it (**D98**). The *Devices* section above it
  (D57) lists the other devices and offers **Sign the other devices out**.
* **A secret is shown when it is asked for, and not before.** `api_hash` and the 2FA
  password each render as *stored · show*; pressing it is a POST the server audits. The
  account detail carries only whether a secret exists. These are the operator’s own
  credentials on the operator’s own machine, so hiding them outright would be theatre —
  but a secret nobody asked for should never cross the wire or sit in a cached response.

States: first-run → *"No accounts yet. Import a folder of `.session` + `.json` pairs."* ·
no-results → *"No accounts match these filters"* + clear · loading → skeleton rows · error →
`ErrorState`.

**Sell by hand** opens with the readiness verdict when the account is not ready: the same
checks in the same words as the account drawer and the import report, failures first, with the
first one marked *fix this first*. Since 2026-09-01 there are **seven**, and the new one is
**Other sessions** — how many authorizations besides ours were live at the last verification.
It sits under *Signs in* because it is learned on the same dial, and it is the check that
answers *"why did the buyer refuse to pay?"*: TG GET will not credit an account it cannot take
sole possession of (**D46**, **B7b**). *Not checked* is drawn as a pass, because nobody having
looked is not the same as a problem. It is a warning and not a blocker — recording a sale never
dials, and a sale agreed out of band is still worth booking — but it is above step 1, because
step 1 is "copy the number and paste it to the buyer" and nothing reaches Telegram until step 2.
Without it an operator could hand over a number and only then be told the exit was down.

**Opening the drawer reserves the account.** The sale used to live entirely in the browser — the
server knew nothing until *Record sale* — so a reload lost it, two tabs raced for one number, and
an automated run's pre-flight could offer an account the operator was mid-sale on. §69 caught the
last of those and fixed it in this drawer (`canSellByHand` excludes `offered`) while the service
went on accepting it, which put the guard in the one layer that cannot enforce it. Now opening the
drawer POSTs `manual-sale/start`: the account becomes **offered** — which is what *offered* has
always meant — the subtitle reads *held for this sale* instead of a state pill, and closing gives
it back to whatever it was (a *held* account returns *held*, not promoted, and keeps the reason
it carried). **After a login code was read, closing holds the number instead** and a toast says
why — *is held, not released* — because the buyer may be signed in (**D98**). Closed after
*Waiting*, *Duplicate* or *Set aside* was recorded, the number stays there, and the toast reads *is
set aside, not released* with the buyer's name (2026-12-26). Starting is
idempotent, so a reload or a second tab resumes the same sale; and the reservation *becomes* the
sale on record, so one hand-sale is one row rather than two. A drawer abandoned with the tab
rather than the button is released by `release_abandoned_sales` within the hour — and until then
the row is still clickable, because `hand_sale_offer_id` tells *your* unfinished sale from a run
mid-conversation: the button reads **“Back to the hand-sale you have open on this number”** for
the first and stays disabled with **“A run is offering this to a buyer”** for the second.

**Step 2 says whose turn it is.** The button used to read *Get the login code* from the moment
the drawer opened — an invitation to click before the buyer had done anything. Telegram sends a
code only once the buyer *starts the sign-in* (**D44**, and §77 is what learning that cost on the
automated path), so an early click dials the account, listens to silence and spends a
rate-limited action. It now reads **“The buyer asked — get the code”** above a line saying so.
Deliberately not a lock: an operator who knows better can still press it, because the lesson of
the typed-phrase gate below is that friction without matching risk buys nothing. Pressing it is
also the one thing the manual path can honestly record about the buyer's turn, so the reservation
moves to `otp_requested` — and a reopened drawer that finds it there starts at step 2 rather than
sending the operator back to *copy the number*. It does not resume a **code**: codes are never
persisted, and pretending one is still in hand would be worse than asking for another.

**While it reads, it says what the read is doing** (2026-11-18, the audit's F12). Step 2 and the
account drawer's *Session* tab said *Listening for the code… Ns* from the click, counting all the
while — over a read task that had not started (another task holding the account, so the worker
had not claimed it) or had been put back with a reason (*Telegram asked us to wait 517s…*). They
now read the task: **Waiting for its turn — the reader has not started yet**, the worker's own
reason in amber while it is put back, and **Listening for the code…** with its clock only once
the task is running, the clock counted from then (`readerWords.ts`).

**And a code on screen shows its age.** It used to look as valid on minute six as on second one.
The panel counts up beside it and, past two minutes, turns amber with *“this code may have
expired — ask the buyer to request another”*. Telegram does not publish the lifetime, so that is
a prompt to check, never a claim the code is dead.

**The sign-out's confirmation is minted once, when it is confirmed.** Asking the preview for the
`sign_out` flavour issues a live confirmation token, and the preview runs on mount, on every
buyer change and on every refetch — so the drawer was minting tokens for the destruction of a
credential continuously, for sales that mostly never happened. The informational preview now asks
for `sign_out: false`; the token is minted at the moment the operator presses through the
confirmation, for the one attempt they just confirmed.

**Not every hand-sale is a sale.** Below the three steps sits *"Didn't sell? Set what happened
to it"* — the alternative outcome, added the day TG GET answered a number with *"❄️ - The account
… is frozen by the company."* Five buttons in two groups — **Frozen or banned · Dead or deleted**
under *it will not be sold*, and **Waiting · Duplicate · Set aside** under *not yet, or not its
fault* — move the account out of *Sellable* into the matching bucket (**D42**): a reversible
re-label that makes no Telegram call and no sign-out, so *Release* puts it back. If the operator
pastes the buyer's line into the note, the matching fate is pre-highlighted *suggested* (a hint,
never auto-applied). The two explanatory paragraphs the drawer used to carry — the step-2 blurb
about how the code is read, and the sign-out's "one-way door / archived first / safe mode
released" — were cut: step 2 is now just its button, and the sign-out is a single line
(*"ends our session on it at Telegram for good; the session file is kept"* since 2026-11-18 —
it said *deletes the session*, and since 2026-10-19 the file is kept, F14). **Since §213 the whole block is folded shut** behind that
one line: it is the outcome that mostly does not happen, and the same five fates are on the
row's `…` menu and over a ticked selection, so nothing is only reachable here.

**The drawer says each thing once (§213).** Reported by the operator as *"lots of duplicate,
like button same button multiple button"*, and it was four separate habits at once
(`app/web/src/features/inventory/ManualSell.tsx`):

* **One fact, one place.** An account that had never been verified said so twice — an amber
  callout from the preview's `warnings`, and a failed *Signs in* row in the readiness panel
  directly above it. One with a cloud password we do not hold said so **three** times, counting
  step 2's own panel, in three wordings. A preview warning is now dropped wherever another part
  of the drawer already carries the same fact nearer the control that fixes it — the readiness
  row, which comes with *what now*, or step 2's panel, which is the only one of the three that
  can hand the password over.
* **One button, one name.** Reading the login code was four buttons in four branches — *Read
  the code now*, *It asked already — read it*, *Try again*, *The buyer asked again — read a new
  code* — for one call. It is one button whose label and weight follow the state, and the verb
  is always **read**. *Sign the other devices out* was three identical *Try again* buttons in
  three branches of the possession note; the branches now decide what is true and the note is
  drawn once.
* **One way out.** The footer's *Close* was the header's ✕ a second time, with Esc and the scrim
  behind it. The footer keeps the one button that writes something — and spends the space it
  gets back on **why that button is grey**, which four disabling conditions had never explained.
* **What the operator came for, first.** They are in the buyer's bot in another window and glance
  back here for the number and the code. Opening the drawer you met a form field, up to three
  callouts and a seven-row readiness panel before either. The buyer is now a one-line strip — it
  locks to the reservation within a second of opening, so a full form field with a two-line hint
  was prime space spent on a control that cannot be used — carrying the buyer's verification
  window with it, which step 3 had been drawing as a `Field` with no input in it. Exactly one
  step is lit at a time, derived once rather than by each card for itself: the moment the
  watcher sees the buyer ask, the highlight moves to step 2, which it never used to do.

**And the drawer stopped claiming a hand-over it had not seen (§213).** *"Sent 2m ago — watching
TG-Lion for the code request"* was read off the reservation's `stage_at`, which is stamped when
the reservation opens **and** again when the number is copied, with the stage `submitting_number`
for both. So it appeared over a number nobody had touched, and over a watch nothing had started:
`manual_sales.start` queues the possession task, and the watch is `handed_over`'s own job. The
copy is what proves the hand-over, so the copy is what the line waits for.

On screen, `availability = quarantined` reads **set aside**. Since **D41** the *quarantine
table* holds pairs Telegram refused (which have no account row at all) while this availability
means an account a person deliberately withdrew; two tabs called "Quarantined" meaning different
sets was one word doing two jobs. The wire value is unchanged.

Durations are written the way a person says them (`humanWindow`): TG-Lion's 64,800-second
window reads *18 hours*, not *1080 min*.

### 4.3 Selling — folded into Inventory

*2026-11-04 (UI redesign): the Sell dialog is one column on the shared Modal, and the run console a plain conversation on the app's tokens; a reason the server gives is cut to its fact, with the full sentence on hover — *Live runs are off*, and *Turn on* beside it.*

There is no longer a dedicated Sell screen. Selling now begins where the stock already is:

- **A selection.** Tick accounts on Inventory → *Sell* → **one dialog**. It names the buyer,
  what is going and what it is worth, which ticked accounts will not go and why, and the
  consequence in one sentence; the buyer's own name is typed into a red panel directly above
  the button it arms, with Enter to start. There is no limit control and no seller picker —
  the selection is the limit — and no second confirmation stacked on top, because a warning
  shown twice is a warning read once. Runs through the unchanged `POST /sell/runs/preview`
  (which issues the confirm token) and `POST /sell/runs`.
  **The re-offer lives in that list** (2026-09-05, §138). **B6** blocks a second offer of one
  number to one buyer and reserves the deliberate re-offer to the operator, who had no way to
  make it: `retry_tried` existed on both requests and nothing in the browser sent either. A
  checkbox appears under the skipped numbers when any of them is `already_offered` — read off
  the skip's `kind`, never its sentence, which names the buyer — and it re-runs the preview,
  because the preview is what mints the token and a token over the un-retried set refuses the
  retried run. Off by default, and reset with the buyer: *"already offered"* is a fact about a
  pair, so an answer given for one buyer cannot outlive it.
- **A single account.** Its own drawer carries a manual-sale flow for one number.

The **buyer × country price matrix** — the old page's best idea — was not lost: it is the
Prices screen, fed by the same `POST /sell/overview`. Best-payout, country-full, already-offered
and stale-price cues live there.

**Watching a run — the console** (2026-09-01). The console opens on the run once the run
*exists* — the worker creates it when it claims the task, not when the button is pressed — so
while the task waits Inventory shows a strip carrying the queue depth and a *Stop waiting*
button. **A run still queued says what it is waiting for** (2026-11-18, the audit's F6): the
dialog reads it from the task — *Starting…*, then past 25 seconds *Waiting for a free connected
account — the run starts as soon as one is free*, or at once the worker's own reason when it
put the run back (*The connected account was in use; waiting for it*) — with **Cancel the run**
while it is still waiting, because nothing has been sent (`POST /tasks/{id}/cancel`, refused
once the worker has taken it: that run is stopped from its console). *Wait on Inventory*, or
closing the dialog, hands the task to the strip, which says the same, offers the same cancel,
and opens the console when the run names itself on the task. Until then the dialog closed
itself at 25 seconds saying the run *continues in the background* on the Live runs board —
where no run existed yet — and the strip, keyed on a time nothing set any more, never showed.
It polls
`GET /sell/runs/{id}/live` every 1.5s while the run is going and stops the moment it is not, and
it shows three things:

- **The accounts**, one row each — `# · Number · Stage · Status`. *Stage* is the live position in
  the buyer's own sequence (*Sending number*, **Waiting for the buyer to ask**, *OTP requested*,
  *Code sent*, *Waiting for receipt*, *Account received*, *Buyer processing*); *Status* is the one
  word derived from the row's separate states.
- **The account it is on** — country, number, stage, and the elapsed time on that stage, so a
  five-minute wait for a receipt reads as *waiting on the buyer* rather than a hang. Beneath it
  the four dimensions side by side — **Account · Buyer · Verification · Revenue** — because they
  answer different questions and one status field can only answer one (**D44**). *Buyer* reads
  **Not contacted** for an offer that failed before a message reached the buyer — a dead exit,
  a session another device had already terminated (§168) — where it used to read *Answered*
  about a buyer that never heard of the number.
- **The timeline**, from the transcript the run wrote, offset from the first message. The login
  code is never in it: the hand-over reads *"«login code»"*, and a green line says *code received
  and submitted through the authorized flow* without ever showing the value.

**A conversation on a phone** (2026-09-18, §270 — the operator: *"the selling modal also looking
so boring and showing too much text … make it like a mobile device, and our system nicely sent
numbers and otp code like nice way chatting or conversation, add cartoon type vibes with
animations"*). The three parts above are drawn again, and nothing they carried is gone:

- **The road** under the title: a stop per account, coloured by how it went, and a paper plane ✈️
  that flies to the account in flight — or lands on 🏁 when the run is over (💥 if it failed).
  The fill is what has *come back*, and it stripes while the run is going. A stop is a button:
  it puts that account on the phone.
- **Stickers** for the run so far — *🎉 2 sold · $0.80 confirmed · 🙅 3 already had · 🚫 1
  refused* — and for each account in the list: *💰 Sold*, *🎉 Paid*, *🙅 Duplicate*, *🚫 Refused*,
  *💥 Failed*, *🚧 Full*, *⏳ Buyer's turn*, *💬 Talking*… The buyer's word outranks our sign-out
  (D62) and a duplicate is not a sale. The account in flight breathes; a sticker that changes
  lands with a bounce. The four facts — *Account · Buyer · Verification · Money* — sit under the
  list, with *Mark as read* when a reply is waiting on a person. Since §271: each account is in
  exactly one chip (a blocked sale is *sold*, not also *failed*; a rehearsal is *🧪 rehearsed*),
  the money beside *sold* is the server's `booked_cents`, which leaves a refused sale out as the
  count does, and a run that has ended says *⏹️ Stopped here* or *⏹️ Not reached* for an account
  it left part-way — never a live *Buyer's turn*, and nothing pulses. Since 2026-11-18: an
  account the buyer has received while our session is still on it — the run holding its
  sign-outs to the end of the batch, or a sign-out that did not go through — reads **Received —
  sign-out owed** in amber, has a chip of its own and is counted in the header (*0 sold · $0.00 ·
  1 received — sign-out owed*), where it read *No marker matched · No sale* in grey; and the
  *Money* fact of a sale the buyer refused reads **Refused — nothing will be paid**, where it read
  *Pending $0.40* (the live answer carries `rejected_at` now). The faces live in
  `features/inventory/runFaces.ts`, pinned by its tests.
- **The phone.** A frame with its island, a clock and a battery; the buyer's name, *bot*, and
  the stage with its ticking clock — or *typing…* while it is the buyer's turn, with three dots
  bouncing in a grey bubble. Ours on the right in the accent colour with ✓✓, the buyer's on the
  left, the app's own notes as small centred pills. Every line is read short by
  `features/inventory/chat.ts` — *📲 Send a number*, *📱 66951…725*, *🔑 Send the code*, *🔑 ● ● ●
  ● ●*, *⏳ Please wait…*, a green **✅ Account received** card with *💵 $0.20* and *⏳ confirms in
  18h*, *🙅 Already has this number*, *🚧 Thailand is full*, *🚫 Refused — spam*, *📨 Code found in
  the account's chat* — and **the words themselves are in the bubble, under that reading**
  (2026-11-09: they sat on the hover, and the operator watching a run refuse seventeen numbers
  asked for *"all real actual conversations and text"* — so a bubble is the buyer's or the app's
  whole line, as written, with the short reading and its emoji as the caption; a line whose
  reading *is* its text says it once). The same day the account list started saying *why* an
  account finished without a sale — the buyer's reason, cut to its fact, in place of *Done* —
  where eighteen rows had read *Done · Refused* and said nothing more; and the exchange reaches
  the row **line by line** rather than at each stage change, for the chat buyers and the mini-app
  one alike, so *Sending number* no longer sits over *Nothing said yet*. Numbers are masked exactly
  as the list masks them (no `+`, since §271), everywhere including a rehearsal's note, and a date
  is not a number; **the login code is a masked bubble with a glint across it and never the code**
  (D44 — the transcript never held it, and a line that looks like one is drawn masked anyway).
  A buyer's line that names **another** number — a verdict on the account before, which lands in
  this one's wait — says whose it is: *↪️ About 58414…567 — Paid $0.60* (§271).
- **It moves when something happens.** A conversation opening arrives as a quick cascade; a line
  landing in an open one pops in from its own side; the chat keeps the newest line in view until
  the operator scrolls up — a conversation that gets shorter (the next account, the typing dots
  going) is not the operator scrolling (§271). A sale that lands while the console is open throws
  confetti and a *🎉 Sold!* — each one that lands, and only one that lands: a run opened after the
  fact shows its stickers, not a party. Reduced motion stops all of it.

**The console can be put away** (2026-09-05, §155). A minimise control sits beside the close
one, and a minimised run waits as a pill at the bottom right — buyer, `done/total`, money — one
click from being open again. Closing a console was always safe (the run carries on either way)
but it never *read* as safe, so an operator with something live on screen left it open and could
not use the table underneath. Minimising says out loud what closing only implied. On `/runs`
minimise simply closes: the board behind the dialog is already the list of everything running,
drawn larger, and a dock of pills over a board of cards would be the same runs twice.

**Start another run**, on the left of the same footer. Runs overlap one per connected account,
and the moment an operator learns that is the moment they are watching one — so the offer
belongs here rather than only on a table they would have to close this to reach. It minimises
the current console, clears the ticks (the accounts that started *this* run are exactly the ones
the next must not take) and hands the page back. It is drawn only while this run is live, and
disabled with the reason when every connected account is already selling — the same arithmetic
`run_offers` does, said early enough to be useful instead of as a refusal.

**A progress bar under the title**, which does not scroll. The accounts table grows with the run,
and on a batch of twenty the header figures were the first thing off the top — so *how far
through is this* had become a scroll. It fills on offers that have **finished**, not on
`offered`, for the reason the board's does.

**The header line said two contradictory things** until §155: *"0 of 3 offered · 1 sold"*. Every
counter on the run row was written once, after the loop, so during a live run they all read zero
— above a sale the same row had already booked. `_publish_progress` now writes the tally after
each account. The subtitle drops the offered count entirely and leads with what was **booked**,
because that is the figure a person watching a run is actually asking about.

**`settlement:archived` no longer reaches the screen.** `settlement._journal` stamps each step of
the one-way door into `error_detail` so a worker that dies part-way through resumes where it
stopped — load-bearing, and it keeps being written. What it must not do is appear raw under the
heading where an *error* would go: an operator reading `settlement:archived` beside a live sale
has no way to know it is progress rather than a fault. The five steps have sentences now.

**Stop after this account** is in the footer while a run is going — `POST /sell/runs/{id}/stop`.
It sends no new number, and the account in front of the buyer finishes if its number has gone —
the code, the receipt, the sign-out — before the run stops (**D130**, 2026-11-18). Its tip and
its toast say exactly that, on the console and on the board (`stopWords.ts`). Until that
decision they said *finishes the account it is on* while the server held back a login code not
yet sent (F4); the words were corrected first, then the server was made to do what they had
always meant. Only the emergency stop reaches inside an offer.

The run id is not known when the run is requested (the worker creates the row when it claims
the task), so the dialog follows the task: the run writes its id onto it the moment the row
exists, and the console opens on that, whatever state the task is in (2026-11-18). Until then
the page watched the run list and opened the newest run that began after the click — the
server's clock against the browser's, two machines on a hosted copy, and a hand sale to the same
buyer matched as well.

**Emergency stop** asks first, and the console and the board ask in the same words
(`stopWords.ts`, 2026-11-18): nothing more is offered and the numbers still waiting go back in
stock; the account in front of the buyer is kept back unless its login code has gone; and on a
run started with *Sign out at the end of the batch*, every account the buyer has received
**stays held and signed in**, to be signed out from Inventory's Held tab. The toast says the
same. The console's *the rest go back in stock* and the board's *Halt Immediately* were each
true of some numbers and said of all of them (F1, F13).

**The board — every workflow at once** (2026-09-05, §150). Runs overlap since §148 — one per
connected Telegram account — so *"how is the run going"* became *"how are the three going"*, and
a modal cannot answer that: it is singular by construction, and opening the second closes the
first. `/runs` is the answer. One card per workflow, laid out in a grid, each carrying the four
things an operator leans in to check — **who it is selling to** (the buyer, and through which of
our accounts, which is the only thing telling two same-buyer runs apart), **how far it has got**,
**what it is doing this second**, and **what it has earned**. The two controls that matter are on
the card: *Open* (the console, unchanged) and *Stop*.

The board asks again every two and a half seconds while any run is **still moving** — a live
one, and a stopped one that has not ended: an emergency stop marks the row *stopped* at once,
and the account in the door, its sign-out and the run's own end land minutes later. It used to
drop to twenty seconds the moment no card was live, and so did the pill Inventory keeps for a
minimised run, which also drew one green tick for every run that had ended — a failed one too.
The pill now draws a tick for a run that finished, a cross for one that failed and a dash for
one that was stopped (`runLife.ts`, 2026-11-18, F13).

The *Now* box is the point of the page, and it obeys **D44** like everything else: it prints the
account in flight, the buyer's own step, and **the clock since it reached that step** — because
a run held nine minutes at *Waiting for the buyer to ask* and one that arrived a second ago are
the same card without it, and the first is the one worth looking at. It is empty, in words, when
the run has not reached an account yet; a finished run has no *Now* at all.

The progress bar fills on **`done`, not `offered`**. `offered` counts what went out, and the last
account is still mid-conversation when that counter moves — a bar built on it reads complete
while the buyer is still typing. Both figures are shown; only one fills the bar.

One request draws the whole board (`GET /sell/runs/live`, 2.5s while anything is live, 20s
otherwise). The obvious build — `GET /sell/runs/{id}/live` per card — re-sends every offer's
full transcript for every run, twice a second, to draw one line of text.

The way in is a **Live runs** button in the Inventory header, beside the page title, which
appears only while something is selling and carries the count. It replaced the row of run chips
that sat above the table: that was the same list in less room, and two lists of the same runs on
one screen is one too many. Finished runs stay on the board under *Earlier*, and the command
palette reaches it when nothing is live — without both, the page would be unreachable on exactly
the day you want to read what a run did.

**The page titles came back** (2026-09-05). They were `sr-only` from §1.4 — the rail names the
page two hundred pixels to the left, so a heading repeating the word earned nothing. What changed
is that the space beside the title now carries page state, and a chip floating alone at the left
edge of an unlabelled bar has nothing to be *beside*. The title is what makes that row read as
this page's own.

**Every run has a way back** (2026-09-01, §96). The run the console watches lives in the URL
(`/inventory?run=<id>`), so a reload mid-run comes straight back to it and a closed console is
one click away; the Dashboard's *last run* line opens the same console. A link to a run this
installation does not have — from another copy of the app, or a run since cleared — reads
**No run #N here** and stops asking (2026-11-18, the audit's F9); it used to be asked every 1.5
seconds for ever under *Reading the run…*. And when the server stops answering, the console
keeps asking, keeps the last figures, adds **last read at HH:MM:SS** to the header and shows
nobody typing — where the same figures used to look current (`liveRunRead.ts`). (The **Runs** menu in
the Inventory header was removed in §106 along with **Export**; the URL and that line are what
survive of "a way back".) The console is where a reply gets read: the timeline of any account,
and **Mark as read** on a reply the classifier could not place (`POST /offers/{id}/review`), so
*Replies unread* on the Dashboard can go down as well as up. The timeline is **boxed and
scrolls inside itself** — a TG-Lion receipt is six lines and a TG GET one is four, so two
accounts of that used to push the table and the stop control off the top of the window. When
an account is settled its panel reads **Signed out · session deleted**, because that deletion
is the sale; the table column stays one word wide, because it is a column. A number the buyer
hands back after that — TG GET's *rejected due to spam*, edited over its own receipt — reads
**Refused** in the column and *Refused — refused as spam; 🔓 …* in the panel, with *Signed out ·
session deleted* still beside it when that is what happened (**D62**); a connection that never
completed reads **Failed**, not *Rejected*, because the buyer said nothing. The
console also says which ticked accounts were never offered and why (held, already offered to this
buyer, a full country, a dead exit), and why a *failed* run failed.

**The dialog, since §115.** One surface, one decision. What stands in the way reads *"Before
this can run:"*, or *"Nothing can run yet"* when even a preview is impossible — the modal used
to paint both as "this run cannot start" and send the operator away from the button that was
the next step. Ticked accounts that will not go are named with their reasons, not counted.
**Start selling** is armed by **one tick** that says what it arms — *Sell 9 accounts to
TG-LioN | API · each is signed out on the buyer's receipt* — and is taken back whenever the
buyer, the account speaking or the set of numbers changes (**D90**, 2026-09-18, §268: the
operator found typing the buyer's name *"so disturbing"*). Space ticks it and Enter then
starts — Enter never ticks, a held key's repeat does nothing, and the tick is also taken back
whenever the run stops being ready, so a blocker that flickers cannot bring it back ticked
(§271); the button reads *Start selling 9*. Until then the phrase was typed here. Safe mode is not mentioned, because it is not a
precondition — a confirmed run opens the door for its own accounts only (**D48**).

The *Dry run* button is gone. It was never a gate: what blocks a live run is the buyer's *Live
runs* switch (one since **D266**), and a rehearsal does not lift it, so it was a
third choice on a screen whose whole job is one decision. Dry runs still exist in the API, and
the console still reads a historical one back.

**Mini-app buyers (NewOne).** The work-list idea — *"Sell these 6 accounts in the NewOne app
at $0.45"* with a **Record result** per row (**D20**) — was never built, and §272 made it
unnecessary: a mini-app sale is a **run** like any other, driven over the buyer's own HTTP
backend, and the console shows it as a conversation on a phone (§270). Both of **D53**'s
switches are on as of 2026-10-04 (§275), so the sign-out is automated here too.

### 4.4 Prices

*New screen, and the reason revenue moves.*

**The order of the page is the order of the questions** (§182). How fresh are these prices (the
strip in the header), **what is each country worth and to whom** (the matrix, which fills the
window and scrolls in place), and then why — what moved, and what one country has done (the pair
below, at a fixed height). The window does not scroll, which is what every other screen in this
app already does.

**The buyer columns are in the order this installation knows them** (2026-09-10, at the
operator's request): **TG-LioN · TG GET · NewOne · BOT - STAR**, then *Best · Trend · Spread*.
They were alphabetical by `Buyer.key` — a machine order over a string no screen shows, which put
*BOT - STAR* first and *TG-LioN* last on this table and on every buyer picker in the app. The
new order is not a list written out for this page: it is `Buyer.id`, which is insertion order,
which is `services/buyers.SEEDS` — so a buyer added later lands at the end, where a new thing
belongs, rather than in the middle of a list that had settled. A buyer switched off still sinks
below the ones in use.

It ran the other way until §182: the feed and the chart came first at 2/5 and 3/5 of the width,
the matrix sat under them at a fixed 520px, and the page scrolled to reach it. On the operator's
own 1270px window that put a repeating feed and a chart of one flat line in **1,340 pixels above
a three-row answer table** — the page's reason was the part you had to scroll for. Nothing was
removed: both live sections are still here, at the same eye level as the table. Below `xl` the
pair stacks full-width rather than splitting, because a 330px feed has no room for a country
name.

- **Price moves** (2026-09-06, **D64** → **D67**, §169 → §172). Below the matrix, on the left:
  a feed of every move a buyer made in the window, newest first, one line each — the buyer,
  the country, the new price stamped ▲ green or ▼ red, the old one struck through, the
  difference, how long ago — under a count per buyer and a bar per day, in a panel of fixed
  height that scrolls (the page grew with the list, the operator said; 300 px since §176, down
  from 440, because the pair took most of the screen and the matrix sat under the fold). **The
  country leads the row and the buyer is its coloured dot** (§182): the buyer held the widest
  fixed slot on the left, truncated to `NewOne Rece…`, and on a real week's feed it is the
  *least* varying thing in the list — thirty-eight consecutive rows opened with the same clipped
  string while the country read `U.S. Virgi…`, `The Dem…`, `Madagas…`. When the panel narrows
  the buyer's name goes first and the struck-out old price second; the country never gives up a
  pixel. A click traces that
  country. Fed by `GET /prices/moves`, refetched the moment the stream says `price.updated`,
  so a move lands here within seconds; the window (24h · 7d · 30d · 90d) is shared with the
  chart beside it. It was drawn first as a monitor strip — a spike per move on a flat line
  per buyer — and the operator's verdict on three hundred moves a week drawn that way was
  *"messy, boring, unreadable"*; a feed is the standard shape for a stream of events.
- **What a country is worth** moved here from the Sales page on 2026-09-06 and is drawn by
  **lightweight-charts** (TradingView's, **D67**): one stepped line per buyer, the last price
  labelled on the right-hand scale, an arrow at every move with the new price beside it, a
  crosshair that names every buyer's price at the hovered moment, wheel-zoom and drag-pan,
  dates and clock times on the time scale. The theme is read from the CSS variables at mount
  and again on every theme change, because a canvas cannot inherit them. The country is the
  one moving most in the window; the **two** most active are chips, the rest a list behind
  *More…*, and **clicking a matrix row, or a move in the feed, traces that country**. Four chips
  and a full-width select were sized for a panel holding three fifths of the page; this one
  holds half, and on a 1270px window they left the panel's title **no width at all** (§182). Its
  hint went with them: the header had 38 pixels of the 543 it needed, so it rendered as the word
  *each* and an ellipsis — and the footer below already names every buyer, its price and its
  move. The sales made there
  are counted in the footer and left to the Sales page; dotting them on the line was part of
  what made the old chart unreadable.
- **No alerts strip.** A *Needs a look* list of unreadable price lines stood here for an
  afternoon (§170) and went at the operator's request (§172): the two lines on it — NewOne's
  `+963 | Syrian  0.85$ | 🇸🇾` and BOT - STAR's `[ $0.7 | Quantity: +300000 ]` under its
  `Saudi Arabia [ 🇸🇦 - +966 ]` header — are read by the parser now, and an alert about a line
  the parser has since learned retires itself on the next pass that reads it. The bell's
  quiet *Price lines that could not be read* item is what remains for a shape still unknown.
- Full buyer × country grid: price, capacity, source, age, **direction** (a ▲ / ▼ beside a
  price that moved in the last day, with from → to and when in the tooltip — built
  2026-09-05, **D58**).
- Per-country history sparkline — the *Trend* column, thirty daily closes of the best
  buyer's price — and **click the row to trace it above** (§169). It **scales to its own range**
  (§182): against a floor of zero, thirty flat closes at $1.70 drew the line hard against the
  ceiling and filled everything under it, so eleven of seventeen countries showed an identical
  solid slab in a column headed *Trend*. A block is not a trend; a price that did not move is
  now one flat line with no fill. (The Dashboard's revenue sparkline keeps the zero floor, where
  a day that earned nothing should read as nothing.)
- **One buyer's whole list, as they published it** (2026-09-07, §185). The matrix answers
  *what is this country worth, and to whom* — a country per row, a buyer per column. It is a
  poor way to answer the other question: *what does this one buyer pay, across everything*, and
  *what did it actually say*. Reading a buyer off a column means scrolling 235 rows past four
  others to collect twenty numbers that sit together in the source.

  **Click a buyer's name in the freshness strip** and their list opens in a drawer: sorted by
  price, country or when it was read, searchable across the country *or the buyer's own line*,
  with **the raw line beside every price** — `[FK]+500–FK: 8$`, `62 | 🇮🇩 | Indonesia | 0.20$`,
  `-Croatia: 🇭🇷 - $0.80 - +385`. Five formats, four rulebooks, and the parser's reading of each
  sitting next to the text it read: the pair worth seeing when a price looks wrong. The ▲▼ move
  rides on the price, and a full country is struck through with a count at the top.

  **No endpoint was added.** `GET /prices` already carries `raw_line`, `capacity`, `qty_wanted`,
  `source` and `observed_at` for every buyer × country row — the data was on the wire and the
  view was missing.
- **Best names the buyer** (§182), not the row in the database. It printed `row.bestBuyer`
  straight, so the cell read `tg_get2` two columns along from a heading that reads *TG GET*.
- **No totals row.** *Country* was the only column that defined one and what it defined was the
  word "Total", so the table ruled a double line under eleven empty cells (§182). Prices do not
  add; the one true aggregate — how much of this matrix is reachable today — is in the footer,
  where it always was.
- **Opens on the countries we hold stock in**, with *All* one click away; a country nobody
  has priced readably shows *unreadable*, never `$0.00`.
- **Live.** The page refetches every thirty seconds and the moment the server reads a new
  price (`GET /events`); a dot in the header says *live*, *reconnecting* or *polling*. Since
  **D63** the same stream carries the record, the sales that settle, the connected accounts,
  the inventory rows, the buyers' books and finished syncs, so the profile, Sales, Buyers and
  Inventory screens refetch the moment the fact lands rather than on their own clocks.
- Parse failures at the top: raw text, which buyer, which format, and "fix the parser or enter
  it manually".
- **Quote vs paid** panel: where confirmed sale prices differ from advertised ones beyond
  tolerance — the underpayment detector.
- Refresh per buyer, and a visible timestamp for each source. Channel-fed buyers show *live*.

The grid is the price matrix and nothing else. The **Held** and **Wanted** demand columns and
the *Held only* toggle were removed 2026-08-28: inventory demand is Inventory's job, and folding
it into a live-price screen made a current-price surface read as half a stock report. A single
*"N accounts wanted"* still rides in the header, where a summary belongs.

### 4.5 Sales

- **By buyer, and by country** is tall enough for what it draws (§182). It was pinned to the
  164px of the revenue chart beside it while holding up to four buyers, a rule and six
  countries — about 243 — so on the operator's own books it clipped: a scrollbar down the side
  and the country half cut through the middle of a row, which reads as a rendering fault rather
  than as a list that continues. Both panels are one 244px band now, and the chart took the
  extra height rather than leaving it empty. Its two halves also share **one label gutter**, so
  a bar in the top half and a bar in the bottom start at the same x — they had 78 and 62, and
  no comparison across the hairline between them was honest.
- **The account picker carries the number and the count** (§182): `Rakib · main · 88017…678 ·
  126`. It printed the label alone, and a label is the account's own Telegram profile name,
  which its owner is free to set to anything — on the operator's books one of them rendered as
  two dots, so the control saying whose ledger you are reading said nothing at all. The masked
  number is the one name an account cannot fail to have.
- **And the table says it per row** (2026-09-08, §195, at the operator's request). The picker
  answers *whose ledger is this* for the whole page, which is no answer at all once *All
  accounts* is chosen — and with two accounts connected here, two sales for the same buyer at
  the same price drew identically however different the accounts behind them were. **Account**
  sits between *Country* and *Buyer*, so the row reads left to right as what was sold, who sold
  it, who bought it; it sorts and filters like *Buyer*; and the masked number is on the tooltip
  for the same reason the picker prints it. A dash is *not traceable to an account* — the
  picker's own third choice, and never guessed at. The CSV carries it as `sold_by`, because
  §175's rule is that the download is the rows on the screen.
- A date range that is **always visible and always applied** (**C8**), **defaulting to three
  days** — again, since 2026-09-06 (§169), at the operator's request. §141 had moved it to
  *All* so the page read as the record rather than an empty ledger (three days was 79 of 734
  sales here); the operator checks this page the morning after a run, and three days is that
  question. *All* is one click away, at the right of the toolbar, and every window still says
  what it costs. The API still means everything when `from` is omitted (§141's fix stands).
- **Money is split by what happened to it, never summed into one figure** (§141). *Verified* is
  what the buyer confirmed; *Pending* is agreed, still inside its window, and still refusable.
  A single *Net* tile answered *what was agreed* and was read as *what came in* — on the
  operator's own books that is $430.14 against $414.94 received, and on the dashboard $17.00
  against $1.80. Tiles: **Sales · Verified · Waiting · Refused** — *Refused* since **D63**: a
  sale the buyer handed back is void, not pending, and until **D62** nothing wrote the state it
  counts. (*Paid under quote* went in §199 and *Not stated* in §218, both by request.)
- **Each tile answers the question its figure raises, and opens its own rows** (2026-09-18,
  §266, asked: *"make it more informative and more useful and user friendly"*). Four tiles
  across the width of the page. **Sales** — the count, *$17.25 agreed* (verified + waiting +
  blocked — four buckets that never overlap: a blocked sale marked verified by hand is verified
  and only verified, §271), and a bar split *verified · waiting · refused* (and *blocked*, when
  there is any) with the counts under it. **Verified** — the money in, *20 of 22 confirmed ·
  91%* as a bar, and the average over the one population that makes it honest: confirmed sales
  whose buyer named an amount. **Waiting** — the money still coming and **when**: the next two
  sales due, each with its buyer, its flag and its own live clock (`components/clock.tsx`),
  *+N more* counted by the server over the whole window, overdue ones said apart (*worth a
  reconcile*). **Refused** — *None*, in green, when nothing was, which is the news; *—* when the
  figures could not be read, which is not; otherwise the money, the count, the share of the
  window, and the buyers' own words counted (*spam 2 · frozen 1*), saying how many older ones
  one page did not reach. Sales and Verified carry the change against the same length of time
  just before, as a **difference** (*▲ 19*, *▲ $16.15*) — a percentage over a quiet period read
  *+633%* on the first try; the window's start moves on with the minute, so on a page left open
  the two stay the same length (§271). The ▲/▼ and what pressing the tile does are one tip, on
  the tile. Pressing a tile opens its slice of the table below (the segments do the same and both
  show it); pressing the open one again goes back to *All*.
- **"Not stated" is a state, not a zero.** BOT - STAR confirms a sale on an inline button,
  which is not message text, so 144 real confirmed sales here carry no amount. They count as
  sales and move no money total. *Average sale* stood where *Not stated* now does and was
  removed by request: it was one number over two populations, and the honest version needed a
  footnote longer than the tile.
- **Show: All · Verified · Pending · Refused · Not stated** on the left, beside the account,
  with the window alone on the right (2026-09-06, §169, the operator's layout) — one control,
  not the Filters panel that came off this page by request. It **opens on *All***: §169 opened
  it on *Not stated* at the operator's request and the table came up blank, because the sales
  that name no amount are BOT - STAR's, read out of its chat with no account behind them, and
  the picker's default — the connected account — hides exactly those; the operator asked for
  it fixed the same morning. Each tile names a population; the control filters rows already
  loaded, so it cannot disagree with the tiles.
- **What a country is worth, over time** stood below the revenue chart from **D58** to §169
  and is on the Prices page now (2026-09-06, **D64**), redrawn as a monitor beside the pulse
  strip that shows every move.
- **One scope: the account** (2026-09-05, §159). The toolbar opens on the *connected* account
  — the default if it is connected, else the only one — and offers every account the app holds
  by name — *Md. Rakib*, *All Accounts* — **names only since 2026-09-06 (§169)**, at the
  operator's request: the counts, the *connected / signed out* word and the *default* mark came
  off the options, the picker narrowed to fit a name, and the *Not traceable to an account*
  choice went with them. ***All Accounts* is every account the app holds** (2026-09-06, §175):
  it had been the API's omitted shape, every sale on the books, and on the operator's machine
  that put 779 sales sold through Telegram accounts since deleted from the app — their offers
  name nobody — under a page that shows one connected account; the operator opened it, saw
  them, and asked why. Those sales stay on the books and the API still serves them with
  `seller` omitted or `none`; the page, the Dashboard and the CSV export show the accounts the
  app holds. The "Every sale / Sold by
  this app" segments are gone since §159: on the operator's machine the signed-out account's
  744 sales still counted as "sold by this app" (its row is still held), the picker was hidden
  (one account connected), and the footer said "64 sold by this app" about `source = app` —
  three true numbers, two of them under the same words. The *N sold by this app · N read from
  a buyer's chat · N recorded by hand* line that then stood beside the picker was removed in
  §169 by request; `by_source` is still on the summary for anyone who asks.
- Per-buyer cards with the buyer's **own** balance/pending beside our figure (**B31**).
- Table: **Sold** (the day, the clock, how long ago) · number · country · buyer · **quoted** ·
  **paid** (*not stated* where the buyer named none) · **Verified** (*verified · pending ·
  blocked · refused* — four states since §171; a blocked sale read *pending* here and
  *blocked · another device* two cells to the right) · **Window** · **Buyer said** · receipt.
  The same words, cells and tones as Inventory's Sold view (**D66**), because they are the same
  rows read from two directions.

**Source became *Buyer said*** (2026-09-10, at the operator's request). The column printed how
a sale reached the books — *run · by hand · buyer's chat*, the operator's words since §171 —
and on a reconciled page that is the same answer on every row: a column of one repeated word.
Meanwhile the sentence behind every figure beside it was in the database the whole time.
`Sale.raw_price_line` has held the bot's own line since P2 — **972 of 972** sales on this
installation carry one — and it reached the CSV export and a per-sale evidence endpoint nothing
links to.

The cell is two lines: the buyer's own word on top, the provenance small and faint under it, and
the sentence they were shortened from on the hover.

    congrats                🎉 Congrats +14734059404 Add 0.60$
    buyer's chat            Reconciliation read it back out of the buyer's own chat…

The word comes from `saidWord` in `components/sale.tsx` — an ordered table of pattern → one
short word, because a 128px column cannot print *"Congratulations, the number +… has been
verified and 0.65$ has been added to your account"*. **Refusals are tested first**, for a
concrete reason: TG GET refuses by *editing its own receipt*, so the refused bubble still
carries the words that acknowledged the number, and testing the confirmations first would read
a refusal as a sale. The same rule the classifier states for its own kinds (**B10**) — the
order is in the code, not in a priority column. A sentence nothing matches is not forced into a
word: its own opening is shown with the number and the money stripped, both of which have
columns two cells away.

**Uncoloured, deliberately.** *Verified* two cells to the left already stamps the state in
colour, and a second colour system for the same fact one row apart is two things to read where
there was one. The words are the point here.

The provenance is kept rather than replaced: *run · by hand · buyer's chat* is the only thing
that tells a sale this app made from one it read back out of a chat, and losing it to make room
would have traded one fact for another.
- **Window** is what the buyer said it would take, counted down — **as a clock, every second**
  since 2026-09-18 (§265, at the operator's request): `15 : 51 : 07`, each pair of digits in a
  cell of its own like a watch face, a digit that changes rolling over (the old one drops out of
  the bottom, the new one in from the top), `1d 02:11:09` once a day is left in it. Amber under
  an hour, then *overdue 2h* in red the second it runs out. One shared one-second clock
  (`components/clock.tsx`) moves every countdown on a screen and re-renders nothing else — no
  page ticker redraws the table — and the clock face is hidden from a screen reader, which is
  told *15h 51m left* once instead of a new number every second. Reduced motion keeps the
  ticking and drops the roll. **A window that ended says when** (2026-09-06, §174): a
  verified sale reads the clock it was confirmed at in green with *verified · 17h ago* under
  it, a refused one the same in red, a blocked one *since 5 Sep 08:15* under its red line —
  the cell read "—" for both, and the operator asked for the time. The Sold view and the
  drawer share the cell, so they say it too. Until it closes a paid figure is a promise, not a balance,
  and a sale still pending after it is the one that needs a person. The column had been
  described here as "Pending with countdown" for several revisions while the table drew a
  static pill; it exists as of 2026-08-31.
- **The window is the one the buyer's own message named, and a blocked sale says so** (2026-09-01).
  Reconciliation writes the buyer's stated wait to the sale — TG GET's *"verified after 3600
  seconds"*, its active-session *"Please wait 24 hours"* — so the countdown reflects the buyer,
  not a per-buyer default set once at sale time. And a sale the buyer will not verify because
  a session is live on the number (`blocked_at`) reads **blocked · another device** in red
  rather than a countdown, with the buyer's retry time in the tooltip. It read *blocked · sign
  out* until 2026-09-05, and that named the wrong actor: every blocked sale on record was one
  the app had signed out of seconds after the receipt, and the session the buyer meant was the
  registrator's (**D57**). The Sales tile counts *blocked* as its own bucket, apart from
  *pending* and *overdue*.
- The **Δ** column was removed the same day — a third money column for one subtraction. What
  it signalled stayed: a shortfall paints the **Paid** figure amber, warms the row, and is
  counted by the *Paid under quote* tile, so the fact is on screen three ways.
- **Actions are two icons and one question** (2026-09-01): *is this money confirmed?* A pending
  row gets a green ✓ (**mark verified**); a verified row gets a dashed ○ (**back to pending**),
  which is the mirror the page never had — marking money confirmed is a claim about the buyer's
  balance and the only way to withdraw one was the database. It is **not** a rejection: the buyer
  refusing is `rejected_at`, a different fact with a different cause, and an undo must not be able
  to write it. Reconciliation may set `verified_at` again from the buyer's own message, which is
  right — this clears what a *person* asserted, not what a buyer said. They replace the two text
  buttons, whose words duplicated the Verified column two cells to the left.
- **Adjust was removed from the column** the same day, by request. `POST /sales/{id}/adjust` and
  its signed-row model (**B19**) are untouched on the server; what is gone is the only UI door to
  them, so a wrong figure now has no in-app correction. Recorded here rather than left to be
  rediscovered.
- Receipt drawer: the verbatim confirmation, the matched marker, the offer timeline.
- CSV export for the current range and filters.
- The table carries no panel header and no footer note (removed 2026-08-31): it names itself
  in its own toolbar, and the two lines cost about seventy pixels the rows wanted — the empty
  state was being clipped. The charts above it were trimmed for the same reason. That integer
  cents are stored at the moment of sale, with the buyer's line kept as evidence and nothing
  re-derived from text, remains true and is documented where it belongs
  (**B12**, **F4**, `PRODUCT.md`); it was not something the screen needed to repeat.
- **The page scrolls, and the table stands ~15 rows tall.** It had been locked to the window
  — a `grid h-full … minmax(0,1fr)` that forced the tiles, the charts and the table to fit one
  viewport, so the table got only the leftover (five or six rows on a laptop) and nothing ever
  overflowed for `PageFill` to scroll. The content is a natural `flex` column now, so it stacks
  at full height and the page scrolls like the dashboard; the table's panel is a fixed 620px
  (`DataTable` fills a bounded parent and scrolls its own body), which shows about fifteen dense
  rows and scrolls internally past that.

### 4.6 Buyers

*2026-11-04 (UI redesign): the cards lose their count row, the live and auto-settle switches are toggles, and each act has one door.*

**The card since 2026-12-26** (`BuyerCard.tsx`, **D266**; the paragraphs below it are older).

- **One word for what stands between the buyer and a sale**, top right: *ready*, *by hand* (live runs are off),
  *no route*, *not pinned*, *paused*. Green is for *ready* alone. There were two green stamps, *connected* and
  *active*, on a buyer no run could sell to, and pressing the second one paused the buyer.
- **Four figures, each with its meaning written under it**: sales, the balance and when it was read, the
  countries priced and up to how much, the numbers offered. The meanings were in tooltips, and the balance was at
  the end of a line of small print.
- **The buyer's rules as tags**, then the accounts it is reached through and its last message.
- **One switch, *Live runs*.** *Details* and *Configure* are words. *Markers*, *Health check*, *Pause* and
  *Delete* are behind ⋯, so that nothing that stops a buyer is one stray click away.
- **No buyer is hidden.** The ones the chosen account does not reach stand under the others, with what to do
  about it. They were left out, with *3 hidden* in small print, so a new buyer was nowhere to be seen.
- **Add buyer offers the known bots that are not in the list**, all seven of them, since one that was deleted stays
  deleted. For a known bot it asks for the names only: the policies are the app's, and the review says so.

One card per buyer — three active, one dormant — showing transport, pinned status,
live-runs status, offerable count, average payout, and price freshness.

**Lately** (2026-09-06, **D63**): what the buyer's bot said in the last twenty-four hours, from
the record — messages, received, credited, refused — and when it last spoke; beside *Sales*, how
many of them the buyer refused after the hand-over (**D62**). BOT - STAR's `/coin` balance is read
now, so its *Their balance* is a figure rather than *not read*. The cards refetch on the live
stream's `record.updated`, `sale.updated` and `books.updated`.

**Their side of the books** (2026-08-28). Each card also shows the buyer's *own* view of us:
**Their account** (`#id · rank`) and **Their balance** (`$ · N accounts · unverified · age`),
read through our connected accounts rather than from our ledger. Because a buyer keeps a
**separate** account per connected Telegram (**D35**), the page's existing **by account**
selector now switches the card to that account's books; *every account* shows the newest reading
across them. **Our side follows the same choice** (2026-09-05, §159): with an account picked the
card's *Sales* and *Offers* are that account's own trading with the buyer — *104 · $70.20, of 403
all-time* — from the API's `sales_by_account`, and the page opens on the connected account rather
than on whichever row carries the default flag. The selector lists every account the app holds,
signed-out ones said so, and is drawn whenever there is more than one row. Our figure beside theirs is the reconciliation signal (**B31**) — read only along a
route the account has actually observed (**D36**), never a cold message.

Per buyer: identity (handle **and pinned peer id**, with a warning banner if the handle now
resolves elsewhere — **N1**), the command set (they differ: `/sell` vs `/accounts`, `/list` vs
`/cap`), policy flags, timeouts, active toggle, and the *Live runs* switch; price channels, and
the legacy ledger it was migrated from.

> *One switch for both since 2026-12-26 (**D266**).* The settlement switch was a read-only tag until 2026-10-04. It is the pair's other half and
> four separate places refused a run without it, so a buyer could sit *live* and still be
> unsellable with nothing on the page to press — **D93**. Both now behave the same way: turning
> **on** asks and names what it allows, turning off is immediate. Unlike live runs, a marker
> edit does not reset the settlement switch (**C1** is about the rules a dry run read).

- **Dialogue** — the buying process as an ordered, readable list of steps, editable and
  replayable against a recorded transcript before saving (**B25**).
- **Markers** — grouped by kind in the fixed evaluation order, retired ones behind a toggle.
- **Marker tester** — the centrepiece: paste or pick a transcript, type a pattern, see which
  kind matches first, the resulting verdict, and the **danger report**: *"3 past transcripts
  would change from unknown to sold; those accounts would have been signed out."* Saving
  requires acknowledging it.
- **Review queue** — unknown transcripts, newest first, "add marker" prefilled from the
  selection.

### 4.7 Imports

```
/imports
├── Header      (empty on the left; safe mode · help · bell on the right)
├── Import accounts — a rail of four steps, one panel, the step swapped underneath it
│      Folder → Pre-scan → Import → Health scan
├── Queue       (D264 — drawn only while a folder waits or is being copied)
└── History     (one list; Batch ID · Imported · Folder · Accounts · Result)
```

**The page as it is since 2026-12-26 (D270).** Where a paragraph further down says otherwise, this one is right; those
keep the reasons.

- **Batch ID.** Every import goes by five digits, `10001` and up: in the history, the queue, the report's title (*Batch
  10002*), Inventory's rows, filter and side panel, the activity log and the files.
- **History has five columns.** *Result* is a bar and its parts in words: *41 kept · 7 already held · 9 dead · 1 held aside ·
  2 no longer here*. *Held aside* waits for a person since the import; *no longer here* was marked as seen, or deleted.
  A run that did not complete says that instead. The hub is in it only when it refused the batch, with *Send
  again*. *Already held*, *Kept*, *Dead*, *Password wall*, *Hub* and *Took* are in the column menu. The dot on that menu's
  button means that a person hid something, not that a column starts hidden.
- **Folder.** The path, the note and *Pre-scan* on the left, the drop box on the right, *Recent folders* under both. A
  press on a recent folder pre-scans it; one taken in already carries its Batch ID; a folder that only holds folders is
  not offered.
- **Pre-scan.** One card: *5 new accounts ready to import*, a bar of *new · already held · need a look*, and the button
  *Import 5 new*. Under it a line for each thing to know, the worst first, and the accounts in three columns. A
  filter with nothing in it is not drawn. For several folders the table is *Folder · Status · Accounts · New · To know*,
  and a folder with no account file in it is said and left out.
- **What a batch came to** is one card (`BatchCard`), the same over the folder box, at the end of an import and at
  the head of the report: *for sale · in 2FA Waiting · not proved yet · held · sold · set aside · dead*, which add up to the
  batch. A press on a figure opens those accounts in Inventory.
- **Health scan** draws the progress bar while it runs and the answer afterwards, never both, and no count that is 0.
- **While the hub is closed** (local mode) what is meant for it *waits for the hub*, in grey; it is not a fault.
- The rail stays while a step scrolls. The strongest neutral is *sold*: the accent is red in the light theme, and read as
  *dead*.

**There is no *Dead & broken* tab** (2026-09-07, §184). It stood beside History and held two
unrelated populations under one word. Most of it was **numbers** Telegram refused, shown as
*files* — two rows per number, under a filename, with no country — and those are stock, or
were: they are on **Inventory → Refused** now, one row each, with the verdict Telegram gave.
What was left is genuinely about files: an orphan, an unreadable sidecar, a collision. A file
belongs to the import that could not read it, so it is in that import's own report under
**Broken**, where the folder it came from is named at the top of the dialog.

**No stat tiles, and no header summary.** §1.1 is *density over decoration*: a tile row costs
ninety pixels of the table to repeat one sentence, and a subtitle under the title reads as a
second title. The counts live where they are used — the tab badges, the table's totals row, the
outcome bar on each delivery. Tiles are kept where the figures *are* the content: the Review
step and the report modal.

**The rail is derived, never stored.** A preview exists or it does not; an `import_path` task
is live or terminal; `GET /imports/{id}/scan` says `done` or it does not. Storing a `stage`
beside those facts is two sources of truth for one thing, which is how a screen ends up
showing *Importing* over a finished run.

**Step 1 — Folder.** One field and two buttons, and nothing else: a local path, typed or pasted,
*Pre-scan folder* as the primary action, and *Import without pre-scan* beside it, because
skipping the gate is allowed and the same checks run either way. **The field takes several
folders, a line each** (**D264**, fifty at most; quotes around a pasted path are dropped, a line
given twice counts once): the label counts them (*Folders · 12*) and the buttons name what they
will do, *Pre-scan 12 folders* and *Import 12 folders*. Past fifty neither button works and the
panel says why before anything is read: *50 folders at most at a time — 53 are typed. Take 3
out, and give them once these are queued.* **And a list to pick from**
(§237): *Recent deliveries…* — the immediate subfolders of every parent a recorded import came
from, newest first, each with its day, its pair count and *imported #N* where it was already
taken in. Choosing one pre-scans it, because choosing a folder *is* asking what it holds. Every
import on the operator's laptop came from one parent folder, typed by hand each time, and a
typed path was the one mistake this step still had. The same panel also offers a drag-and-drop
zone and file/folder pickers for a ZIP or `.session` + `.json` delivery; those are staged for
operator review rather than imported immediately.

**The panel hands itself back when the run is over** (§237). The finished run used to occupy
the wizard — verdict, tiles, health scan, footer — with the old path still in a box no longer
on screen, until *Import another folder* was clicked; the operator asked for the fields
cleared. The moment the scan settles the wizard returns to Step 1 with the box emptied, and the
answer moves to a **strip over the box** — *Import #13 · 12 of 14 admitted*, the verdict's own
sentence, the four counts, and the three places to go (*Full report · Open these accounts · 2FA
Waiting*) — until the next pre-scan or import, or its ✕. The History row it names stays
highlighted, and is the same report one click away for ever. The source step includes an optional
operator note, limited to 500 characters, and the same note is carried on local-path imports and
staged uploads. Nothing in the source tree is modified (**B20**), which the Review says in the
step where it matters rather than as standing text over an empty form.

**Staged delivery state.** A dropped ZIP, selected folder, or partner API upload shows the file
count and note in **Incoming deliveries**. The card has **Accept & Import** and **Dismiss** actions;
neither extraction nor verification starts before acceptance. A pending delivery survives a page
refresh because it is persisted by the server, not held only in React state.

**Step 2/3 — Pre-scan, and the Review it produces.** Read-only, no disk: four tiles
(*Pairs found · New · Already held · Needs attention*), one sentence saying how many are
eligible and that nothing has been copied, a callout for each thing that will cost the
operator something later — a failing exit, a sidecar too thin to dial — and the per-pair table
grouped by outcome with the exit each would dial through. It ends with what the button will
do, named: *Copy files → Create records → Dial each account → Quarantine refusals → Report*.

**A pre-scan says how far it is, and a Review has a size** (**D264**). The pre-scan is asked for
and then asked about, so the step shows *Listing the folder*, then *Read 386 of 1,300 pairs* over
a bar, then *Trying the exits*, with **Stop** beside it; *Start over* gives it up too, and so
does *Watch* on the queue, which hands the panel to an import. A question that does not arrive
is asked again, four times and further apart each time, before the row reads as failed: the
folder is still being read meanwhile. It was a second for a small folder and no answer at all
for a large one. The Review of a large folder
draws 1,000 rows, those that need attention first, under *Showing 1,000 of 1,300 rows, those
that need attention first — the counts are of the whole folder*, and the exits callout says how
many were tried: *1036 would dial through an exit that is not answering — of the 48 exits tried,
out of 60*. A group whose rows are all among those left out does not read *Nothing in this
group* under a count of thousands: *None of these 38,000 is among the rows shown here — the
rows that need attention come first*.

**Several folders are one table** (**D264**, `BatchReview.tsx`). Four tiles (*Folders 5 / 6 ·
Pairs found · New · Needs attention*), then a row for each folder: its own name with where it is
under it and the whole path on hover (a path cut at its end made twelve folders read alike), the
state of its pre-scan (*Waiting for another folder to be read · Listing the folder · Trying the
exits · READ · COULD NOT BE READ*), pairs, new, already held, attention, exits failing, and what
the pre-scan says. They are read one after another. A folder that could not be read says why in
its row and is left out: *1 folder could not be read and would be left out — the line says why*.
*Import 5 folders* queues them in the order shown and hands the panel back.

**The queue** (**D264**, `ImportQueue.tsx`). Under the panel while anything waits or is being
copied: *Queue 12 · Cancel the 12 waiting*, and a row for each folder — *Next*, *Waiting · 3
ahead*, *Reading the folder*, *Importing 49 of 120* over a bar — with *Watch* (the panel follows
that import), *Stop* for the one being copied and *Cancel* for one that waits. Folders can be
added while it runs. It empties by itself, and History takes each import as it ends. A page
opened again while a folder is being imported follows the import; it does not draw the review of
that folder a second time.

**An account with no exit is not dialled** (**D99**): the health scan counts it as *no exit — not
dialled*, in the warning colour, and *Verify now*, *Read login code*, *Sign out other devices* and
*Clear all data* answer with the server's sentence. *Fresh exit* and *Change proxy* stay open for it.

**Each pair says what its sidecar knows about a cloud password** (§236): a *password held*
pill where the file carries it, a *cloud password* pill where the registrator says one stands
and did not hand it over, a *password wall* pill where the registrator saved the session at the
password wall, a *reset running* pill where it started Telegram's seven-day reset from that wall
(2026-11-09: `timer_running` — parked in 2FA Waiting undialled like the wall, the row carrying
the registrator's own completion date, on which the registrator wipes the old account and
registers the number again), a *re-register* pill where that reset is already complete
(`needs_recreate`: the session is dead and the number is the registrator's to register again),
and a callout counting each kind — because a week in 2FA Waiting is worth knowing about here,
where the count of what enters stock is decided, rather than off a tab afterwards, and because
three of the kinds are *not sellable from here* and the callout says so. On the operator's own
2FA batch that split 1326 pairs into 830 at the wall, 412 mid-reset and 84 already reset, which
the pre-scan now shows before a byte is copied instead of after. The protected callout's last
words are the ones that matter: *nothing to click*.

**There is no separate Confirm step.** An import copies and never moves, and duplicates are a
normal outcome, so a second screen repeating the same numbers would be a click that buys
nothing. What a confirm step is *for* — what will enter stock, what will be skipped, and why —
is the Review.

**Step 4 — Import.** A live counter, because one-at-a-time importing should be visible:
*"Importing 24 of 31 — 22 taken in, 1 already held, 1 broken"*, a bar, and a trail of the pairs
the worker reported finishing. The worker publishes the last pair it handled at most once every
0.8 s, so the trail says **sampled, not every pair** rather than pretending to be a log.
**Stop importing** sits in the header of the step, and the same button sits over the Health scan
step (2026-11-09): one button through the whole run. On the Import step it is the task cancel —
the copy stops at the next pair, what was copied stays, the folder is untouched — and since
2026-11-09 the worker schedules **no scan** behind it; the stopped callout offers *Scan what was
copied* instead, by the run's own id, so nothing is dialled behind the operator's back. Until
then a *Cancel* on a 1,326-pair folder stopped the copy and started hundreds of dials the page had
no button for. On the Health scan step it is `POST /imports/{id}/stop`: every dial not yet started
is withdrawn, one already in flight finishes and records its verdict, and the panel counts the
withdrawn rows under **not dialled** — neither checked nor waiting — with *Scan again* as the way
to ask. A failed task offers *Retry* and *Start over*, and
a task queued with the worker down says so instead of spinning. **A task the worker put back
because the vault is locked says so too** — *Waiting for the vault to be unlocked*, with what
happens next — rather than *Importing* (§236). It used to run: the importer's per-pair catch-all
swallowed the lock and import #28 reported fifteen good pairs as *broken*.

**Step 5 — Health scan.** Copying files is not taking delivery. Every new account is dialled to
prove it still signs in and its exit is checked, and this is where the operator learns what they
can actually sell: a bar and a count per verdict — *alive · sellable · dead · banned · cloud
password · unreachable · getting a fresh exit · waiting* — the exits grouped by endpoint rather
than one chip per credential, and the admission verdict: *"1 of 5 can be sold now, worth $0.35 at
today's best prices"* with each account counted against the **first** thing standing in its way,
so the top line is the single fix that unblocks the most stock.

**A number the scan found a cloud password on is counted under *cloud password*** and named in
a callout that leads to 2FA Waiting — with the reset already queued, which is the fact the
callout exists to say. Until §236 it read *alive · sellable* on this panel, because the panel
bucketed by the dial's own verdict and a signed-in session with a password dials *alive*
(**D84**); the *cloud password* bucket had never once been non-zero on a real delivery.

`unreachable` is a network answer and never a verdict, so the import does not stop there: each
one is given a new exit IP in its own country and dialled again (**D43**). While that runs the
account is counted under **getting a fresh exit** — neither a settled result nor "waiting" — and
what is still unreachable afterwards is called what it is: an unresolved **network** case,
retryable from Inventory's *Fresh exit*, and explicitly **not** a dead account. Since §260 the
app retries it too, on its own ladder — a re-verify at 1, 3, 6 and 12 hours, then daily for
fourteen days, through its own exit while that answers and a fresh one when it does not
(review T1; since **D175** a fresh one of the other connected provider when its own has none
there) — and after a week puts the ones still unanswered to the operator
once, as a banner on Inventory with the evidence (**D88**).

**The verdict, in words.** The step closes with the truth rather than a green tick: *"5 of 62
admitted — Telegram refused 57. Custody and admission are separate: the pairs were copied
safely, and the refused ones are on Inventory under Dead, with Telegram's words on each row."*
An import that kept nothing says so; a cancellation says *Cancelled*, not *failed*. Both counts
are read off the rows by the History table's own rule (§262): until then *refused* came from the
quarantine table **D69** stopped writing, and a delivery with 36 dead read *All 43 admitted*.

**The report modal** — the one dialog that is not a confirmation (§1.6), because the operator
asked for it and it deserves to be read rather than noticed. Same verdict headline, the four
counts (*Taken in · Admitted · Refused by Telegram · Already held*), the countries taken in, the
same health-scan panel, and the per-file list. Counts always reconcile
(`found = imported + duplicates + quarantined`).

**The per-file list carries the later verdict** (2026-09-07, §184). It records what the *copy*
did, and a session Telegram refuses is quarantined minutes later by the health scan — so a
number Telegram threw out still read **taken in · imported** there, and a sentence above the
table patched over it: *"2 of these were refused afterwards — see Dead & broken."* A row that
was refused says so itself now: a **refused** stamp, Telegram's own words in the **Note**
column, and a **Refused** group beside *Taken in*, whose count it leaves. The four groups sum
to *All*, which they did not before. The prose that pointed at a tab now points at
**Inventory → Refused**, where the number lives.

Two buttons came off the footer with it. *Download report (.csv)* exported the rows the table
below already draws, and a spreadsheet is not how anyone reads twelve lines; *Dead & broken*
opened a tab that no longer exists, a few centimetres above the **Broken** group that holds
what it was for.

**The report of a large import draws the rows that fit** (**D264**): 1,000, those that need a person
first, under *Showing 1,000 of 1,300 rows* with **Every row (.csv)** beside it, which is where the
spreadsheet came back: it is how forty thousand lines are read. The counts over the list are of
the whole import, *Refused* and *Taken in* included: they are the server's counts, not the size
of the page of refused accounts the dialog fetched (200). The dialog asked for a row for each
file the moment an import ended: 3.6 MB at 40,000.

**History.** One row per delivery, and its job is a single question: *did I gain stock?* The
answer is a bar with every part named under it — *13 admitted · 34 dead · 1 cleared · of 48* —
not the bare "Imported 48" that was the number an operator counts as stock gained and was wrong
by 34 (**D41**). *Cleared* is the gap between custody and everything still countable: a number
marked as seen in quarantine, or an account since deleted. It is deliberately **not** labelled
"in progress" — a refused account leaves inventory and enters quarantine in the same breath, so
the parts always sum to `found_pairs` while a scan runs.

Beside it: **Date & time** on two lines (the day, then the clock and the relative age — the day
answers *which delivery*, the clock separates two runs of one folder, and the age is what the
eye scans for), the folder, the counts as sortable columns with a totals row, and how long it
took. There is no Status column: a run that did not complete has no outcome to draw, so its
state stands in the Outcome cell instead of leaving a column of dashes beside every ordinary
row. A cancelled run reads *cancelled*, from its `error`, not *failed*.

**No toolbar, and no actions column.** A search box, state tabs and a Filters panel are what a
long table needs; History holds a handful of deliveries, newest first, and every one of those
controls was a way to hide two of the three rows on screen. The row *is* the button — it opens
the report, has a pointer, a hover wash and a leading hairline, and answers `Enter` — so a
pinned column offering the same thing again was a second control for one action. The **View**
menu (columns, density, stripes, numbers) moves up into the tab bar it shares with *Dead &
broken*, rather than keeping a 44px strip of its own for a single button; `DataTable` takes a
`controlsPortal` for exactly that. Dead & broken keeps its own bar: ninety-odd rows need the
search, the reason tabs and the bulk *Mark all as seen*.

**The table fills its panel and scrolls inside it.** A floor of **eight rows** — a `flex-1`
child of a panel body that was not itself a flex column sized to its *content*, so the table was
as tall as its three rows while the panel's spare height sat empty beneath it, and a long list
scrolled on the panel rather than in the table. The bar is the run console's: 8px, fully
rounded, drawn in the page's own line colour, with a reserved gutter so the last column does not
shift sideways the moment a filter takes the list past the box (`.table-scroll`).

**Dead & broken.** Every artefact an import could not turn into stock, **one row per number**
rather than one per file: a refused pair puts two rows in quarantine — the session and its
sidecar — so 58 dead numbers arrive as 116 rows and read as twice the problem there is. The
grouping key is the filename stem, not the masked phone: a mask is lossy, three pairs in the
live data collide on it, and the badge said *55* while the rail and `/health` said *58* about
the same rows.

Rows carry the reason, the verdict Telegram gave, the files held and the import they came from;
they can be selected and **marked as seen**, one number or every number of one reason. Resolving
deletes nothing — the files stay in `data/quarantine/` with their verdict, which is what
separates quarantine from a silent skip (**F1**, **F2**) — it records that a person has looked,
so a heap of correctly-refused sessions stops being reported as work owed. Without that exit a
notice counts for ever, and *a notification you cannot act on is a worry with no exit*. And
a notice about accounts **names them** — *+447581858715* rather than *1 account(s)* — so it can
be checked against a row instead of believed: the first four, then *and N more* (**D62**).

Accounts Telegram *refused* (**D41**) have no inventory row at all — their pairs are here, under
`dead_session` / `banned_account`, with the verdict on them.

**A number the record already knows arrives with that on its note** (§168). The import asks the
buyer record and the sales about every number it takes in. One that was handed over before — a
folder of old files re-imported on 2026-09-06 held a number TG GET had refused as spam nine days
earlier, with the buyer's own device still signed in to it — is still imported, but its row
carries *Handed over before: TG GET refused it on 2026-08-28 19:28Z (🔓 : …); a sale of $0.40 is
on the books from 2026-08-28. Imported again 2026-09-06.* in the table's *Notes* column, and an
`account.sold_before` audit event. Whether such a number is sellable again is the operator's
call; the note is what lets them make it before ticking the row.

**Not built, and why.** The concept sketch for this screen offered a *drag a .zip or a folder
here* upload. There is no endpoint for it: `POST /imports` takes a server-side `source_path` and
`validate_source` confines it to the configured import roots. Building it means a real multipart
endpoint with archive extraction, a path-traversal guard, a size limit and temp cleanup — a
backend change with a security review attached, not a front-end flourish, so the screen does not
pretend to offer it.

### 4.8 Profile — the Account Management Center

**Connects since 2026-10-07** (`todo.md` §5, at the operator's request): the rail entry once
called *Profile*, then *Telegram accounts*, is **Connects**, still at `/profile`, with two tabs —
**Telegram Accounts**, which is this section, and **Proxy** (§4.8b). `?tab=proxy` opens the
second; with no `tab` the first opens, so every older link to `/profile` lands where it did.

**The Telegram accounts the app sells *from*** — connect several, label them, give each a role,
watch their health, classify their conversations, and manage them from one screen (**B28**).

A page rather than a tab, because it is the app's one precondition: prices are read through a
connected account every hour and every offer is sent from one, so nothing else on any screen
works until this page has a green card. It was the first tab of Settings, which filed identity
under machinery and put it one click behind exits, cron and backups.

**A card grid, not a table** (Principle 1's own exception). A table belongs where rows are
homogeneous and numerous; seller accounts are neither — there are realistically fewer than a
dozen, and each carries heterogeneous state (role, auth, sync health, four counts, an error
sentence) a row cannot hold without becoming unreadable. `Buyers` made the same call. If the
count ever passes ~12 the same data goes into a `DataTable`; the grid is not load-bearing.

```
/profile
├── Header      [Sync all] [+ Connect]                   (no title — see §1.4)
├── Banner      only when something is wrong, naming the account and the consequence
├── Stat row    Connected · Reading prices · Conversations · Last checked
└── Card grid   2-up ≥1280px · 1-up below — avatar · label · @username · id · role chip ·
                state pill · Chats/Bots/Groups/Channels · buyers reached (a chip per buyer,
                a megaphone when a price feed is read through it) · buyer history on record
                (messages · posts · synced) · "Checked 2m ago · next in 13m" ·
                [View] [Sync now→Reconnect when auth is gone] [Buyers] [Delete] [⋯]

/profile/:phone                      Overview
/profile/:phone/conversations
/profile/:phone/buyer-history
/profile/:phone/bots-and-channels
├── Breadcrumb  Profile › Rakib · main
├── Identity    avatar · name · @username · id · state · [Sync now] [⋯]
└── Tabs        Overview (identity · chat breakdown · health · buyers and price feeds ·
                sync history) · Conversations (paged · search · type filter · rescan ·
                Export ▾ xlsx / csv / json) ·
                Buyer history (messages | channel posts · by buyer · by meaning · search) ·
                Bots & channels (the picker, promoted out of its modal, reading the record)
```

**State is one word, computed from four facts** — `authorized × active × last_error ×
cooldown_until` → `connected` · `paused` · `needs_reconnect` · `cooldown` · `error`. Never a
stored status column: two sources of truth for one fact is how the *3 connected / 2 connected*
split happened. The overflow menu carries rename · set role · pause/resume · scan · bots &
channels · copy id · disconnect · delete; `Sync now` is disabled with a stated reason while
cooling down, never silently absent. Only **Disconnect** and **Delete** confirm.

**Disconnect ≠ sign out**, and the page says so. Disconnecting forgets the account here and
leaves the Telegram session alone. Signing out destroys a credential and belongs to Inventory,
where it completes a sale — the same word for both operations is exactly the confusion this
separation exists to prevent. A dead session that fails a `whoami` flips to *reconnect* with a
plain reason; it is never signed out to fix it.

**Delete ≠ disconnect either** (2026-08-31). Disconnect keeps the row, so a reconnect picks up
where it left off — which also meant a card could never be removed. **Delete**, on the card and
in the menu, removes the account and everything recorded through it: scans, conversations, the
buyer record, buyer books, sync history, queued tasks. Sales stay. Telegram is still never signed
out: the session file is moved to `data/quarantine/seller_session/`, not destroyed, so a mistake
costs a reconnect. The confirm names what goes, with the counts.

**Exporting the conversations** (2026-08-31). The Conversations tab's **Export ▾** offers the
latest scan as an **Excel workbook** (Summary · All · People · Bots · Groups · Channels — names in
any script, dates as dates, links clickable, header frozen and filterable), **CSV** (UTF-8 with a
byte-order mark, so Excel on Windows reads a Bengali name as a name) or **JSON** (typed, with the
account and the scan alongside). Every row of the account, not the page or the filter on screen:
the old CSV button stopped at 200 of what the tab called 388 — which was itself four scans' rows
stacked; the table now holds the latest scan only, and the tab says 97. Every column is a name,
an id, a flag, a count or a date; the no-stored-content rule holds for the file as for the table.

**Reading a conversation** (2026-08-28). Opening a chat from the Conversations tab slides out a
wider drawer (`max-w-3xl`) that lays the messages oldest-to-newest — the order a person reads a
chat in — with a floating **Jump to newest** button that tracks how far the reader has scrolled
and re-pins to the foot the moment a new page lands. A per-chat meta strip states what the chat
*is*: type, members, unread, last active, pinned/archived; the bubbles are softened. A
**download** used to save the loaded chat as a readable `.txt`, built from what is on screen.
Since 2026-08-31 the icon opens a small menu: **Last 90 days — text**, **Last 90 days — JSON**,
**Last year — text**, and *Only what is on screen* for a search result or when Telegram is not
answering. The three live entries are built on the server (`…/{id}/export.txt|json?days=`): it
pages the chat a hundred messages at a time back to the window, writes the file in the drawer's
own layout — a header, a line per day, `[HH:MM] Who: text`, times in UTC — and streams it with
`no-store`. Nothing lands in a table, and the audit log records a read and a count; the
no-stored-content rule (P7) is about persistence, and a file on the operator's own disk is theirs.
The Conversations tab's export still carries only metadata.

**Connecting** (2026-08-28). The Bots & channels picker now recognises the operator's own buyers
among the reachable chats and **pre-selects** them: an **exact** match for a bot (peer id or
`@handle`), a stricter **likely** match for a channel (the buyer's display-name or handle sitting
inside the chat title, with its buyer pre-filled in the dropdown). Recognised chats sort to the
top with a *recognised*/*suggested* badge, and an **Add all recognised** banner attaches them in
one click — all inactive, live runs off. It is a pre-select, not a silent auto-attach: the
operator still confirms, because a wrong channel-to-buyer link would feed the wrong prices
(**D37**, and cf. **D22**).

**Linking and the record** (2026-08-29). The scan now attaches on its own the price channels the
account already follows — by the channel id the seeds know, never by title (**D38**); the picker
shows such a channel as *prices for NewOne* rather than offering to attach it again — and the
first sync goes on to read ninety days of the buyers' bot conversations and channel posts into
the buyer record (**D39**). The card says which buyers the account reaches and how much is on
record, with an *Import 90 days* / *Update* action; the detail page gains a **Buyer history**
tab — messages and channel posts, by buyer, searchable, and filterable by what a message *meant*
(sold · received · refused · frozen · code asked · balance) — and Overview a *Buyer history on
record* panel summarising it per buyer and per channel. No gradients anywhere; the card grew two
rows and no new colour.

**One account, read end to end** (2026-09-08, **§197**). Four tabs were walked through and
what they said was checked against what was in the database. The counts were wrong, two panels
said the same thing, and a tab click dialled Telegram.

*The counters were zero and had been for weeks.* **Chats · Bots · Groups · Channels** read
`0 0 0 0` on the account page, on every card of the accounts page, in that page's header
(*0 conversations*), as a missing badge on the Conversations tab, and in the delete dialog —
which promised *its 0 scanned conversations* would go — about an account holding 89 of them. The
hourly rescan asked for no per-conversation rows; the counter refresh counted rows *of that
scan*, found none, and wrote seven zeros over what an earlier scan had got right. The scan's own
tally columns were right the whole time. Now the hourly pass keeps its rows — it is the only
thing that refreshes the Conversations tab, the export and the picker, and asking for none it
refreshed nothing — and the refresh falls back to the scan's tallies, keeping the previous
unread and archived rather than replacing them with a zero that reads as *nothing is unread*.

*The chat list opened on 2020.* Rows are stored in Telegram's own newest-first order and the
table ordered by `id DESC`, so page 1 of 89 chats was five conversations last touched six years
ago. Newest activity first, chats with none trailing, and the export reads the same way.

*Four tiles became a strip.* `Chats · Bots · Groups · Channels` as four full-height `Stat`
tiles cost a row of the screen for four small numbers, restated the card on the page before it,
and led nowhere. They are now one panel of five compact facts — **People** was missing — each a
button that opens the Conversations tab already filtered to itself. *Supergroups* went with
them: the filter now answers *Groups* with both kinds, which is what every count beside it
always meant, so clicking *Groups 38* no longer shows 13.

*Two panels became one.* **Buyers it reaches** listed four buyers with their country counts;
**Buyer history on record**, a screen below, listed the same four with their message counts and
the price channels underneath. Either alone answers half of *is this account earning through
this buyer*, so the operator read both and joined them by eye. **Buyers and price feeds** is one
row per buyer — name, handle, what is on record and since when, sold/received/refused, countries
quoted, price-feed and active pills — with the channels below it and the *Update* action and the
top-up cadence where they were.

*A tab click stopped dialling Telegram.* **Bots & channels** read `/dialogs`, which opens the
account and enumerates up to 500 conversations — the most flood-wait-prone call in the app —
to redraw a list the hourly scan had already written down and the Conversations tab beside it
was already drawing from the record. It reads `/reachable` now, says so, and keeps **Read from
Telegram** for the channel joined since the last scan. The picker also stopped offering
*Add buyer* on the four buyers this account talks to every day: they carried a **known** pill
and a live button beside it whose only possible answer was *already a buyer*.

*Sync history stopped being a price-cron log.* The price cron runs every minute and books its
run against whichever account it read through: 122 of one account's 160 runs, ten to a page, put
the two health checks and four scans that are *about the account* thirteen pages down. **This
account** is the default reading, **Everything** is one click away.

*Two meanings could not be asked for.* `full` and `secret_required` had a label and a colour but
no filter chip, so *country full* (13 messages) and *password asked* (4) could be found only by
scrolling past 2,370 others. Both are chips now. And a long buyer message folds at six lines
with *Show the whole message* — a two-line clamp had cut a balance reply at "Account ID", which
is the half that says nothing, so the clamp came off entirely and one reply then filled the
screen; both are the same mistake from opposite ends.

*"2273d ago."* `RelativeTime` stopped at days, so a chat last touched in 2020 counted in
thousands of them. Weeks, months and years above it — one change that reads across Inventory,
Sales, Prices, Buyers and the dashboard as well as here.

**The revenue chart was drawing one page of sales** (2026-09-08, **§199**). It fetched 200 rows
and bucketed them in the browser — 200 being the page size — so the chart, its footer and the
week-over-week badge came from a truncated page as soon as a fortnight held more than that. The
footer admitted it and nobody read it: *"200 sold in 14 days"*, exactly the limit. It reads
`/sales/summary`'s own per-day series now, and the badge — which had reached **↗2794%** by
summing one population and printing it over another — is computed off the fourteen buckets it
draws.

**The Dashboard follows one account, like the Sales page** (2026-09-08, **§199**). Its tiles
had no seller filter at all while the revenue chart under them asked for `here` (§175), so the
two agreed only while every connected account still existed. The operator deleted one, 809 of
941 offers lost their account with it — deliberately: a deleted account's sales stay on the
books and `NULL` means *not traceable to an account this app still holds* — and the same screen
then read **$566.17** in its tiles and **$85.28** in the chart's own hint for the same thirty
days. The screen now sends the account it follows (the same `effectiveDefault` the Sales page
uses) and the tiles, the chart and its hint are one population. The report still answers about
every sale when no seller is named; it is the screen that stopped asking that way.

**"Today" meant the last twenty-four hours** (2026-09-08, **§199**). *Received today ·
Sold today* measured a rolling day and called it today, so at 17:50 on the operator's clock it
carried five sales made between 21:30 and 23:18 the night before — 42 and $29.20 where the day
itself held 37 and $24.70, the error widening through the evening. The browser sends its own
UTC offset now and the boundaries are real midnights; *this week* is seven days rather than
seven times twenty-four hours. And **Paid under quote** went from the Sales tiles at the
operator's request: all 797 sales that carried both a quote and a payment were paid what was
quoted, so the tile's honest answer was always $0.00 — a sale credited under its quote still
warms its row and prints its **Paid** in amber, which is where it is worth seeing.

**Two screens read against the database** (2026-09-08, **§198**). The Dashboard and
Inventory walked end to end. *Needs attention* counted offers and linked to a list of accounts;
the country ranking's ten bars were inert while the donut beside them deep-linked every slice
(`HBars` grew `onBar` to match, as a real button so the keyboard reaches it). The run console
offered **Mark as read** on every successful hand-over, because it tested the verdict and not
the receipt — the server's own count has excluded an acknowledged offer since **D29**, and three
offers in the operator's database carry a `reviewed_at` spent on a button that changed nothing.
*Unread* on a connected account read **47,928**, the sum of every chat's own count, 24,012 of it
one university supergroup; it reads **"41 chats"** now, with the total on the tooltip. The
account drawer had two sections called **Devices** and **Device** under one glyph — *who else
holds this account* and *the machine we present* — now named apart, and it gained the **Note**
it never had, which mattered because the Note *column* was switched off in this machine's
`localStorage` and nothing said so.

**Every tab is an address, and the page fills the window** (2026-09-08, **§197**). Three more
things the operator asked for, in the same pass.

*The tab was component state*, so all four tabs shared one URL: a reload dropped you back on
Overview, Back left the page entirely, and there was no way to send anyone *look at this
account's buyer history*. Each tab is a route now — `/profile/:phone` is Overview and
`/conversations`, `/buyer-history`, `/bots-and-channels` hang off it. An unknown segment falls
back to Overview rather than drawing nothing.

*The three table tabs fill the window.* Conversations, Buyer history and Bots & channels are
one panel at the window's height whose **toolbar and pager stay put while only the rows move** —
the difference between an application and a document. The panel body is a flex column that does
not scroll itself; the table area inside it carries the scroll, and the sticky column headers
were already there waiting for it.

*Nothing floats any more.* The page is `PageFill flush`: no 12px gutter against the rail, the
topbar or the right edge, and the tab strip lost its own inset so it is not the one row that
lines up with nothing. Overview's cards became **edge-to-edge sections** divided by hairlines —
identity, the chat breakdown, Health beside Buyers with a vertical rule between them, and the
run history — because a set of cards floating on a coloured background is a web page, and the
stripe of app colour around each one was the only thing separating this screen from the window
it lives in. It is the rule Inventory's table already kept, applied to a page of panels: the
radius, the outer border and the shadow go together, since there is nothing left for them to
separate the panel from. Panels stacked in a scrolling column keep the hairline underneath
(`border-x-0 border-t-0 border-b`, never `border-0 border-b` — those are the same property and
which one wins is then down to the order Tailwind emitted them in).

**The record follows the account** (2026-09-06, **D63**). The top-up is a Site Setting — five
minutes, was six hours — and the tab says when it last read and how often; the live stream's
`record.updated` refetches the tab the moment the server stores or re-reads a message, with a
minute timer underneath for a browser whose stream is down. *Read as* speaks the operator's
language — *credited · received · refused · frozen · blocked · code asked · password asked* —
the filter offers every meaning, and the number a message is about opens that row in Inventory.
The chat list is re-read hourly (the tab says *Scanned 12 min ago · hourly*), and a completed
scan refreshes the card's Chats · Bots · Groups · Channels · Unread, which had been the day the
account was connected. Sync history polls every twenty seconds instead of five and hears
`sync.finished`.

### 4.8b Connects → Proxy — the proxy account, and every exit

*2026-11-04 (UI redesign): one card per provider (state, gateway, four figures, Connect or Edit, Disconnect), and the exits table under the cards with the one Check exits. The diagnostics, the workflow guide and the default-route flag are gone, and so is the Activity page's copy of the exits; `/activity?tab=exits` and `/settings?tab=exits` land here.*

*`features/profile/Proxies.tsx` and `ProxyModals.tsx`, 2026-10-07 (`todo.md` §5, §7). Asked:
"Proxy — connect proxies using user-provided proxy details", and then "connect proxy account
profile dynamically like telegram account connection".*

Laid out like the Telegram Accounts tab beside it: **a card for what the operator connects, with
a connect flow of its own**, built the way *Connect a Telegram account* is — one screen at a
time, a step strip that never changes length, the error said above the form, and a last step
that reports what really happened. The header carries the tab's one line (*in service · not
answering*) and **Connect proxy account** — *Replace proxy account* once one is connected here;
`?provider=1` opens the flow, for the palette and the getting-started checklist.

**The proxy account cards** (redrawn 2026-11-09) — one for Kookeey, one for NodeMaven, each on
the same `ConnectionCard` as the Telegram accounts on the other tab (the operator: *"make the
proxy account connections workflows like telegram account workflows, use reusable components"*),
so the two kinds of card cannot drift apart. Top to bottom: the provider's mark, name and state
(*connected*, *from the environment*, *not connected*, *vault locked*); one line of where it
dials and as whom — gateway · the doors that answer (NodeMaven: *SOCKS5 + HTTP*, the one in
use first, or the one alone) · IP type · a prefix…suffix hint of the login, or the developer id — and on the right **what the account has left**, read from the provider itself
every two minutes (`GET /proxy-provider/accounts`, `services/provider_accounts.py`): traffic in
GB or MB as the providers sell it (decimal — `1.58 GB` *of 2.00 GB* with a bar of what is left;
`−19 MB · overdrawn` in red; amber under 200 MB), or the money (`¥1.76`) when there is no traffic
figure. Then the four exit counts — in pool, answering, failing, untested; a row of chips (the
plan and how long it has, *Starter · 21 days left*; *Traffic allowed*, or *Traffic blocked* with
the provider's reason on hover; *Funds*); the last gateway dial as the status line (*Gateway
verified · 102 ms · 2m ago*, or what failed); the provider's error in one line when the read
failed (*Add the developer token to read the balance*); and the actions along the foot — **Check
gateway** (one dial through the gateway with the connected login — through both of
NodeMaven's doors, moving to the one that answers when the door in use does not —
`POST /proxy-provider/{provider}/check`), **Refresh balance**, **Edit**, **Disconnect** (only for
an identity connected here). With both accounts connected, one can be the **default** (**D97**,
2026-11-09): a *default* stamp on its card and **Make default** on the other's. *Change proxy →
From a proxy account* opens on it and marks it. It moves no account, and an imported account
still dials through the provider its own file names. The balances are read every thirty minutes
too, not only while this tab is open (2026-11-09). A proxy account with no balance left is a
*critical* notice in the bell (*NodeMaven has no balance left*, with the provider's reason and
*add balance*), and one under 200 MB is a *warning*. An import's Review names the account and
how many of the folder's accounts dial through it, and names one the folder needs that is not
connected. Kookeey's balance needs the developer ID and token, taken in the
connect dialog and sealed. *Connect* and *Edit* open the same four-step `FlowModal` as the
Telegram connect dialog — **Account → Test → Exits → Done** beside its *Number → Code → Sync →
Done*: the login (Kookeey: security name and pass, developer ID and token; NodeMaven: API key
and gateway login — **no protocol to pick** since 2026-11-09, *"our system must be capable both
ports"*: both doors, SOCKS5 1080 and HTTP 8080, are dialled and the first that answers is used);
a real test (NodeMaven's answers `api_only`, a
warning, when the key is good but the gateway did not answer — until 2026-11-09 that passed as
*reachable*); then the exits re-dialled and the unreachable accounts offered for verification.
Connected here the identity is sealed in the vault and used from the next dial — no file, no
restart — and it outranks the process environment's; *Disconnect* falls back to that, if a
development machine set one. There is no `.env` (**D101**).

**Saved proxies** were a third panel from 2026-10-07 until 2026-10-08, when the operator took
them off the tab — *"this page remove this sections don't need"* (`todo.md` §8) — with *Add a
proxy*, its palette entry and the paste reader only it used. The server's half stays
(`POST /proxies`, `DELETE /proxies/{id}`, `proxies.saved_at`, `IN_USE`): a proxy saved before
then is still marked in the table below, still kept while it carries nothing, and still offered
by name in *Change proxy*, whose picker appears only when one exists.

**Every exit in service** — the table that was *Activity → Exits*, a saved row marked, with
**Check now**; the tab's badge counts its dead rows. The operator's own connected accounts never
use any of this; they connect from this machine's own address, as before.

**The table at any size** (**D264**). The tabs (*All · Answering · Failing · Not tested*) carry the
counts of every exit (`GET /proxies/counts`). The table draws 500 rows at most, the failing first,
under *Showing 500 of 760 exits, the failing first — the counts are of every exit*. The provider,
protocol and in-use choices and the search (*Search host, port or error*) are asked of the server:
a list that is cut cannot be filtered in the browser. So the columns have no filter of their
own, and *Accounts* and *Checked* can be sorted only when every matching exit is on the screen:
the largest of 500 is not the largest. An order chosen while they all were is dropped when the
list is cut again. A tick leaves with its row when the list no longer shows it. **Check exits** on more than 100 exits is
queued, and says so: *Checking 760 exits · Queued in 2 parts, the failing first — each row says
when it was last checked*; pressed again, *Already checking*. The figures on the proxy account
cards are counted by the database. At 40,000 exits the list took 62 seconds and the cards 17.

### 4.9 Settings

**Site Settings** · **Lanes** · **API keys** · **Scheduled work**. Four tabs;
`?tab=safety`, `?tab=security` and `?tab=backup` all redirect to the first, because those are
now *sections* of one page rather than tabs of their own — and **`?tab=exits` redirects off
this page entirely**, to `/profile?tab=proxy`: §219 moved Exits to the log it is read beside
(**§4.12b**), and on 2026-10-07 it moved on to *Connects → Proxy* (**§4.8b**).

**Site Settings** is where twenty-three values live that used to need a file edit and a restart: safe
mode, the login-code hold, the staleness window, the two *Selling* switches (sign other devices
out before a hand-over; hand over a still-shared account anyway — **D57**), the three *Prices*
numbers (how often the channels are read, how often the bots are asked, how far a price may
fall before an alert — the scheduler follows within a tick, **D61**), the session timeout,
the sign-in lockout (attempts and minutes), the sign-in history retention, the
session-retention window, and both backup settings. Two rows joined them on 2026-11-12, when
the `.env` file went (**D101**): **Backup folder** — the folder in use in a text box, *Save*
when it is edited, *Use the default* once it has been moved; the server makes the folder
and writes to it once before accepting it, and refuses in words (*takes a whole path, from
the drive down* · *cannot be written*), and anyone but the owner is refused — and **Start
with Administrator rights**, a switch under *Session and start-up* that `start.bat` reads at
the next start. A setting's tooltip says what it does and whether it is *set here* or *the
default*; it no longer names an environment variable, which sent people to a file nothing
reads. *Last backup* on the Backup card is the newest file in the folder, not the last time
the job ran. Below them a *Diagnostics* card, read and
never set: the worker's heartbeat, the queue, the database size and schema revision, the free
disk, and *Copies on disk* — the newest files of the backup sets, each set being two encrypted
files and the key file that opens them (**D100**), with the folder they are written to under
the list, since it can be another disk. The restore itself is a command (OPERATIONS §5), not
a button. *Back up now* names the same folder in its confirmation. Two-factor authentication **left this page** on 2026-09-05: it is per person
now, on My account → Security. Turning a `danger_off` switch off is refused for anyone but an
owner, and the page says so. Each is written through `PUT /settings/{key}` into the `settings`
table, and the resolution order is **database override → code default** — there is no `.env`
(**D101**); *Use the default* on the folder row hands it back. Saving is optimistic with a real rollback and a Saving→Saved
flash; anything flagged `danger_off` confirms before it goes off.

The page is an **allow-list**, and that is a security property rather than a convenience: a
key with no definition has no route at all, so the kookeey secrets are a 404 rather than a
redaction.

**Lanes** (**D74**) is the queue made legible, and it is built around one question the
**Scheduled work** tab beside it cannot answer: *is this lane idle because there is nothing to
do, or because something is in its way?* Those look identical from a task count and need
opposite reactions, so every column exists to tell them apart.

* The bar and `n / w` — how full the lane is, against the width it may use **now**. When the
  balancer has narrowed it, the configured width is struck through beside it rather than
  hidden: a lane quietly running at half is the thing this panel exists to stop.
* **Queued** is due now; **Later** is deliberately not due yet — a deferred retry, a flood wait
  being sat out. Two columns, because a lane with fifty of the second is idle *correctly*.
* **Done/h** is the only figure that is not instantaneous, and it separates *busy* from
  *moving*: four slots stuck on a dead exit look exactly like four slots working until this
  reads zero.
* The **note** is the balancer in words — *all 2 connected accounts are mid-run*, *narrowed to
  1 of 4 — Telegram asked for 517s; takes a slot back in 41s*. The width links to its own Site
  Settings key.

A dead worker is a banner rather than a column: every lane reads idle and every queue reads
deep, which is indistinguishable from a quiet afternoon and needs the opposite reaction. Under
the table, what the sell lane is **really** bounded by — a width of four with one connected
account is four slots and one run, and saying so is the difference between a number and an
explanation. The tab badges the number of lanes running narrower than configured, because that
is the queue silently doing less than the operator asked.

**Asked by a program** (**D109**) sits above the keys, and is not drawn at all until a
program has asked for something. A key cannot start a live run; it asks, and the request
lands here and on the bell (*A program is waiting for your answer*). A waiting request reads
as one sentence — who asked, how many numbers, which buyer, and the program's own *why* —
with the masked numbers under it, when it was asked and when it lapses, and two buttons.
**Approve…** opens the same weight of dialog a live run has at the Sell screen: what it
does, that it cannot be undone, and the buyer's name to type before the button enables.
**Refuse** takes an optional reason the program can read. A request that was approved and
could not start (the stock changed) reads *approved — could not start* in red, with why;
that is not the same word as *approved*, on purpose.

**API keys** (**D75**) is the credential a *program* on this machine carries. Two things on it
are the design rather than decoration: the token is shown **once** — a key you can read back
off a screen is one that leaks through a screenshot, and *"can this be recovered?"* and *"has
this leaked?"* are the same question — and the scope checkboxes default to **none**, which
means read-only, because every route that changes something names a permission. The **Calls**
column is what makes revoking possible at all: nobody turns off a credential they cannot tell
is unused. Import-capable keys are explicitly marked with the `imports.run` scope. A delivery
key's page is its own link, `/upload/<key>`, given once in *Key created* and in *Rotate* (D255:
`/upload` alone shows nothing); the tab also names the `POST /api/v1/imports/upload` endpoint,
the optional 500-character note field, and the fact that every upload remains `pending_acceptance` until the
operator accepts it in Imports. Below the table, the three curl lines another project actually
needs.

*On center.sabamobela.com, a delivery key's client (D234, D252).* Where the site hands
deliveries to the hub, a key with `imports.run` is made **with its client or not at all**: ticking
account delivery shows *Whose files will it send?* — a list of the hub's clients, named as the
team named them on earlier keys, with their accounts (a suspended one shown and not choosable,
the house never), and *Another client: paste their ID…* for one the hub has not met. *Create*
stays off with the reason beside it until a client is chosen. A live delivery key tied to nobody
(made before D252) puts a warning above the list naming it, with **Set client**, and its row
reads *No client: uploads refused · Set client*: one dialog, the same secret works at once. The
minted dialog says whom the key delivers for. The key's page (`/upload/<key>`) reads its key
from its own address, checks it on opening and says under it *Key ready* or what is wrong;
*Deliver* stays off while the key cannot deliver.

**Scheduled work** shows each job, its age and whether it is due; the daily backup is the only
one an operator can switch off. (**Exits** stood here until §219 and is on Activity now: it
lists the exits **in service** — a row no held account dials through is retired and kept, not
shown.)

### 4.10 My account

*Reshaped 2026-09-05 (§157) after the operator's review of the first cut: "looking so basic
and poor".*

**One card, the way a ledger keeps an account** (`features/account/AccountPage.tsx`). The
heading of the card is the person: the picture or initials at 76px with *Change picture* under
it, the name at 18px, the role and standing stamped beside it, and underneath — in the mono,
because it is an identifier and not a name — the row number with the app's own mark (`№ 1`) and
the handle they sign in with (`@rakib`). A third line carries the email and the phone with
their glyphs; a fourth, in faint ink, says since when, when they last signed in and from what,
and how many times. The tabs are cut into the same card, and the tab body sits on the page's
paper inside it, so the three views read as pages of one account rather than three screens.

**Profile.** *Details* — full name, username, email, phone in a two-column form with one
*Save details* that stays disabled until something changed. Beside it *Standing*, a ledger of
rows the person cannot edit (role, status, teams, member since, last sign-in, password
changed), and *What you can do*: the permissions they hold as stamps, in words rather
than keys, split into what the role carries and what was granted on top — or, for an owner,
the one sentence that says everything, including the three keys nobody else can be given.

**Security.** Since **D115** the password and the authenticator are the Saba MoBeLa account's: a
card says so, names the account's address and says they are changed in the Admin Portal, and
that after a change this PC asks once for the recovery key or the previous password. Beside it
the screen PIN. *Where you are signed in*: every live session with a device glyph, the
address in the mono, when it began and when it expires, this browser marked, and *Sign out
everywhere else*.

**Device permissions.** A single compact desktop panel replaces the hardware dashboard and
capability catalog. One sentence describes the app's local allow-list and makes clear that it does
not grant Windows Administrator rights or bypass UAC; one **Allow all device access** checkbox
enables or disables the app's built-in capabilities. Disabling all access asks for confirmation
because device-dependent features will stop working. The panel shows the current state and a small
allowed-capability count; OS and hardware inventory, search, category filters, and the detailed
capability grid do not belong on this operator setting.

**This PC** sits under it (2026-11-12, **D111**): one bar — *Everything is in place*, *Setting
up*, or *Still to fetch on the next start*, with the count and the megabytes — and a chip per
thing `start.bat` puts here (the interface, the window, Node, each of Account Lab's tools), its state a
glyph and its detail a hover away, read every five seconds while the tab is open. It was the
first step of a first-run wizard that stood in front of sign-in; **there is no wizard any more**,
and a new PC opens on setting the app up.

**Login activity** leads with the rhythm: *Sign-ins, last 30 days* as one bar per day in the
accent ink (the app's own `Bars`, hover names the date and both counts; a day with a tick and no
bar is a day with nothing), beside four tiles whose breakdowns say what the headline is made of
— signed in (last week, first time), failed attempts (last day, last reason), last sign-in (the
device), from (the address, *this machine* for loopback, or the lockout if there is one). Under
them the last twenty attempts in the shared `LoginEventsTable` and the devices seen in thirty
days with a copyable address. All of it the person's own, by construction.

**A vault-key-only session gets the same card with an empty seat**: a dashed ring where the
picture goes, *Nobody yet* stamped *vault-key session*, three sentences on what claiming
changes and what it does not, and the one button that fills the seat. This is the page a person
goes to when they wonder who the app thinks they are; the answer belongs here with its remedy,
not in a grey box.

A person signed in with a temporary password is sent here on arrival and can reach nothing
else until the password is theirs; both Profile and Security say so in amber.

### 4.11 Users

Owners and admins only (`users.read` to look, `users.manage` to touch). **Users**
(`features/people/UsersPage.tsx`) is a table — person with picture, email, role stamp, status
stamp (active · deactivated · locked out · temporary password), two-factor, last sign-in,
sign-ins with failures beside them, the team label — filtered by a search box, a role segment
and a status segment. A row opens the person in a drawer: details form (name, username,
email, phone, team), role select and the grants
checklist (keys the role already carries are shown ticked and greyed; only an owner may tick
more), a *Sign-ins* card with the counters and an expandable list of their recent attempts,
and a *Standing* card — deactivate or reactivate, remove (type the username). What the person
asking may not do is not drawn: an admin looking at an owner reads a note instead of buttons.
Nobody is added and no password is reset here since **D115**: a person appears the first time
they sign in with their Saba MoBeLa account, and their password is reset on the website.

The **Sign-in log** tab (`audit.read`) is everyone's attempts: four tiles — signed in, failed and
locked out over 24 hours with the week beside each, and *unknown names* this week, the figure
that reads as someone guessing — over the same table with the person column added, a search
across name, email, address and browser, and a result segment with *Failed* one click away.

**There is no Teams page** (2026-09-05, **D60**). It opened with the one sentence the word
needed — a team carries no permission of its own — and the operator made one team and could
not say what it was for. A team is a label on the person now: a field on the Users drawer, a
column, a `?team=` filter. `/teams` redirects to Users.

### 4.12 Activity log

*2026-11-04 (UI redesign): on the rail as **Audits & Logs**, pinned to its foot with Settings.
Its Proxy Exits and Audit Reports tabs are gone; the exits live on Connects → Proxy, and
`/activity?tab=exits` lands there.*

The append-only record, server-paged and server-filtered, with a row opening on the payload
verbatim. **It is read in the operator's words, not the database's** (2026-09-07, §182) — the
audit row keeps every original string, and each of these has the raw value on the cell's hover,
in the column filter, and in the drawer.

| Column | What it shows |
|---|---|
| **When** | `06:19:42`, and the day in front of it when the row is not from today. |
| **Action** | The event in words — *Prices read*, *Other devices signed out*, *Sold by hand*. |
| **Entity** · **Subject** | What it was about. A buyer by its name, a row by `#id`, a number in full. |
| **Actor** | The person, or *this app*, or *on a timer*. |
| **Run** | Drawn only when a row on the page belongs to a run. |
| **Detail** | The payload, empty keys dropped and the rest named as the operator names them. |

Each of those replaced something that did not work on the operator's own log:

* **`27m ago` on every row.** A burst of work writes twenty-five rows inside one minute, so
  twenty-five rows read the same and none could be ordered or matched against anything off this
  screen. The clock to the second does both, in less room; *how long ago* is on the hover.
* **`DESKTOP-IPQ2GLC:16368` on 35 of 50 rows**, wrapped onto a second line. That is the
  worker's **lease** — a hostname and a process id, the string that stops two workers claiming
  one task — handed on as the actor. The lease is still on the row and in the drawer, where
  *which worker* is a question asked about twice a year.
* **`ACCOUNT.VERIFY UNREACHABLE`** — the database's name, shouted, with a dot in some codes and
  a space in others. 61 actions carry words; anything unmapped still reads as words rather than
  as a column name.
* **`liveness: alive · availability: sellable · detail:`** — ending on a key with nothing after
  it. A key with no value says less than no key at all.
* **A `Run` column that was an em dash fifty times.**

### 4.12b Activity — the log, and the exits (§219)

*Superseded on 2026-10-07: the exits moved on to **Connects → Proxy** (§4.8b), where a new one
can be added beside them. Activity is the log alone again, and `/activity?tab=exits` redirects
there. What follows is the record of §219.*

*Two tabs. The log is unchanged; **Exits** moved here from Settings at the operator's request.*

The move is the right way round. Settings is where you **decide** things, and an exit's health
decides nothing — it is something that happened to the machine, the same kind of fact as the
rows beside it. They are also read together: *why did that run fail at 04:05* and *was the exit
dead at 04:05* are one question asked twice, and they used to live two pages apart.

* The tab carries a **count of exits that are not answering**, so an outage is visible from the
  rail without opening it.
* The log's search, date range and entity filter are drawn **only on the log**. Over a
  four-row table of endpoints they would filter nothing, and a control that lies about what it
  does is worse than no control.
* `?tab=exits` is in the URL, like every other tab here, and **`/settings?tab=exits`
  redirects to it** — an old link that lands somewhere plausible but wrong is worse than one
  that lands nowhere.

### 4.12c Account Lab — a real Telegram, through the account's exit

*Rebuilt 2026-10-20 (`docs/TODO.md`, the Account Lab review).* Two columns.

**Left.** The search — the server's: any part of a phone, a name, `@username`, or a two-letter
country code — with the count of every account, 100 a page and *Show more*. A compact status filter
row narrows the same server-paged query to **All · Frozen · Banned · 2FA Waiting**; its count names
the result set, not just the rows loaded so far. Changing status never leaves the previous status's
rows visible while the new query loads. Above the list, the selected account's card: number (copy),
name, country, the 2FA / status / availability badges, then
**Open** — one primary button, with a two-icon toggle beside it for the client it opens
(Portable · Android, remembered). Under it **the light**, the bridge's own word:

| Light | Means |
|---|---|
| green *Connected through the exit · N connections* | Telegram is on the bridge now |
| amber *Waiting for Telegram — enable the proxy it offered* | the bridge is up, nothing on it yet |
| amber *Not connected now — last activity …* | Telegram was on it and is not now |
| red *The exit refused: …* | the exit's own words — nothing it can carry |
| grey *Not open* | no bridge |

Then a **status-specific next-step panel** for restricted accounts: Frozen says inspect Telegram and
keep quarantine until the restriction is confirmed lifted; Banned points to Telegram's official
appeal path and says Account Lab cannot clear it; 2FA distinguishes a stored password, a recoverable
signed-in password gap, and a session that never passed the password wall. The panel explains rather
than silently changing inventory state. Then *Signed in in its Portable profile* when the profile
says so, the code panel (listening · the code, digit by digit, already on the clipboard · *No code
came* with why · *Listen for a code*), and the 2FA password (reveal · copy).

When **2FA Waiting** is active, the list adds per-row checkboxes and a bounded batch workbench:
select loaded rows or individual accounts across pages (maximum 500), preview, inspect eligible ·
already active · blocked counts and per-row reasons, then explicitly attest authority before
confirming. Preview creates no Telegram tasks and expires after ten minutes. Confirmation rechecks
each account server-side; stale or newly restricted rows are skipped, and only eligible signed-in
sessions queue Telegram's official reset. Durable progress survives a reload and distinguishes
queued · running · completed · failed · safely skipped; an existing reset timer is never restarted.
The panel never changes a frozen or banned disposition and never offers a bypass around Telegram's
password-wall or appeal process.

**Right.** With no client chosen, two cards — *Telegram Portable*, *Telegram Android* — each one
click to open. With one chosen: a Portable · Android switch, the target number, the light again,
and the client's panel. *Portable*: Open through exit · Profile folder · **Close** (this account's
Telegram only), and — when the bridge is up and nothing is on it for 10 s — *Send the proxy again*.
*Android*: Open through exit · Live screen mirror · Sideload · Show APK; the auto-input rows (type
the number, the code, the 2FA password into the focused field) with *Type the code into the app
when it arrives*; the devices, *Connect ADB*, and — with none attached — one line saying to connect one
(no emulator since 2026-11-09). After an open, a panel with the account's phone, country, recorded device, what
was done with the APK, and the steps.

**From Inventory.** The account drawer's header has a flask button, *Open in Account Lab*: it selects the
account there and opens nothing.

There is no Telegram Web panel and no Desktop panel: one was a mock sign-in, the other the
operator's own Telegram (T2).

### 4.13 The gate — set up, sign in, the vault key, the code

*Everything in front of the shell. `features/account/Gate.tsx`, §216.*

**One secret per screen.** The old form asked for a username, a password *and* the vault key at
once, and a refusal never said which of the three was wrong. Now the password says who you are;
if that lands and the vault is shut, a screen of its own asks for the key. That split is a real
server step, not a client trick — see **D79** for why, and what it would otherwise have written
into `login_events`.

**Two columns, not a card adrift.** 840px wide with a **482px floor**, so the code step — one
field and a button — is the same shape as the owner step's six fields rather than a letterbox.
The left column is the rail's own dark paper in both themes, carrying the mark, one sentence on
what the screen is for, the step rail, and the only two facts worth printing at a door:
`127.0.0.1 only · Chrome 152 on Windows`, read from `/auth/session` and never invented. Below
`md` the dark column becomes a brand strip and the step rail becomes a dot row.

**The step rail grows honestly.** It draws the doors this browser is being asked to open, as it
learns them: *Your account · The vault* when the vault asks for one more answer. A one-step
sign-in draws no rail at all.

**Sign-in is the same on every PC, the first run included** (**D115**, **D118**): the brand over
a dark rule, then *Sign in* and *Email*, *Password*, *Authenticator code*, and a full-width *Sign in*
bar. Who switches the app on is the help icon's tooltip, not a line on the page. A wrong code keeps
the password and clears the code. **In local mode** (**D261**, while the sign-in server gives no
answer) the same screen carries a note above the form — *The sign-in server is not answering, so
this PC checks the sign-in itself: local mode* — its lead and its help speak of this PC's email and
password, its foot says when local mode ends, no code screen follows, and neither *Forgot
password?* nor the browser's button is drawn. On a PC nobody has signed in on, the lead is *Choose
the email and password for this PC* and a *Repeat password* field stands under the password; what
the second one lacks is said before anything is sent. In local mode the setup's *From center*
panel says that nothing can be brought from center now and to connect the accounts on this PC, in
place of *Looking…*, and draws no *Check center again*. The first sign-in on a new PC goes on to *Save your recovery
key*: the key in the mono on the sunken paper, wrapping only between its groups, with *Copy*,
*Download* and *Print* as icons, each saying in a line under the key what it did, one warning
line, and *I saved it somewhere safe* to tick before *Continue* (**D112**). Until it is ticked
*Continue* is drawn as a button that cannot be pressed, and a press says to tick the box and
moves the focus there (**D244**). A button that cannot be pressed is grey with a faint label
everywhere, never its own colour dimmed. A new key in My
account shows the same box, and its dialog does not close by a stray click or Escape until the
box is ticked (**D244**). *Continue* tells the server, and a window that closed before it is asked
at the next sign-in: *Recovery key not saved*, with *Make a new recovery key* (the password) and
*I saved that one somewhere safe* (**D244**). The vault screen — *Recovery key or previous password* — is for a password
changed on the website, once. It waits thirty minutes from the password and says until when at
its foot; a wrong answer stays in the field, selected, to be put right; and a step that ran out
is named on the sign-in form it falls back to (**D245**). A session opened without the gateway says so in the status strip,
in amber, and until when (**D119**).

**A person with no PIN chooses one before the app opens** (A3, **D113**): *Choose your
screen-lock PIN* — the PIN twice and the password, one button — for anyone the first run did
not already give one. *My account → Security* offers *Change PIN* and no longer *Remove it*.

**Then, until a Telegram account and a proxy account have been connected, the journey is the
app** (A4, **D114**, **D118**): *Connect Telegram*, then *Connect proxy* — kookeey or NodeMaven,
either finishes it — in the same frame as sign-in, one step at a time, each opening the same
modal *Connects* opens, and then *You're ready*. The shell is not drawn at all, so nothing needs
a padlock (the padlocked rail and *Start here → Set up* of D114 went with D118). The top bar
carries help, *My account* — a drawer with the PIN, the sessions and the password — and sign
out. Once both have been in, the journey is not drawn again on that installation (**D243**): a
connection lost later shows on the Dashboard's checklist and in the bell. A read of the setup
that fails keeps a PC waiting, with *Try again*, rather than opening every page.

**Connecting Telegram ends in the first sync** (**D243**): one line per task, five, each saying
what its task did — *Done*, *Done · 2 problems*, *Skipped* or *Failed*, with the task's own words
under it. Only a sync whose every step went through moves on to the bots and channels. One that
did not stays, says what to do (on a first run, usually: open each buyer's bot in Telegram and
press Start), and offers *Try again* and *Continue*. A click on the dimmed page or Escape does not
close the code, password or sync step; *Continue in the background* does, and the sync leaves a
*First sync* line on the next step, the account's card and its page that opens it again. A
running step says which buyer it is on and for how long — *Asking TG-Lion · 2 of 4 · 1m 35s* —
and a waiting one says why, in the worker's words: Telegram's wait, an account in use, or the
scan it waits for. After two minutes the screen says the sync can be left to run (S5, S6).

The paragraphs below describe the first run as it was from §217 until then.

**First run is three steps** — the owner and their PIN · the vault key, **typed twice**, with a
length-and-variety strength read · a review, where the one irreversible button sits behind *I
have written the vault key down somewhere safe*. The owner comes first because "create your
account" is the least alarming way to start, and it puts *there is no recovery* immediately
before the button that cannot be taken back. The old single form had no confirm box at all.

**The word on screen is the vault key.** The wire, the database and the CLI still say
`passphrase`; renaming a field across forty tests and a CLI flag buys nothing a person can see.

### 4.14 The screen lock

*A curtain over your own session. `features/account/ScreenLock.tsx`, §217, **D80**.*

**Two locks, and they are not the same lock.** The rail's padlock covers *this* screen —
instantly, on a click or `Ctrl+Shift+L`, with no dialog, because a lock you have to agree to is
a lock nobody uses. The *vault* lock drops the data key and ends everyone's session; it lives in
the account menu beside *Sign out*, where an action with that reach belongs, and it kept its
confirmation.

**What it draws:** the mark, `SCREEN LOCKED`, the time and the date, the PIN field, *Unlock*,
and two ways out — *Forgotten it? Use your password* and *Sign out*. Nothing else. **No name**:
a locked screen that says whose desk it is has told a passer-by something for nothing. **No
reassurance paragraph** either; the app is still running and nobody was asking.

**The address bar goes with it.** Locking on `/inventory?availability=sellable` left that
address standing over a lock screen — contradicting what was drawn and naming what the last
person was doing. It reads `/locked` now; the page is remembered in `sessionStorage` and
unlocking lands back on it, filters and all. Signing out clears it to `/`.

**And the shell is not built behind it.** The gate draws the lock *instead of* the shell, so
nothing of the session's data is left in the DOM, and the polls and the live stream stop on
their own.

**Every sign-in ends here** for anyone holding a PIN: password → vault key → lock screen → PIN →
the portal. Somebody with no PIN signs straight in, and the first run's own session is never
locked.

## 5. Forms

**Every password and vault-key field carries an eye** (`SecretInput`, 2026-09-05, §157) —
show me what I typed, then hide it again. A key entered blind and wrong costs one of the
vault's five attempts, and since §216 the gate never asks for two long secrets on one screen,
so the eye is about the one field in front of you rather than about telling two apart. The eye
is a real button, named and `aria-pressed`, and a mouse click on it keeps the caret in the
field. The one field that starts revealed is the password an owner types to hand to somebody
else. It also **says when Caps Lock is on** (§216, opt-in and only the gate asks): two long
secrets typed blind is how a wrong key costs an attempt that was never a guess.

**The PIN fields mask with asterisks** (§217). `type="password"` draws whatever dot the browser
fancies and `-webkit-text-security` offers disc, circle and square and nothing else, so the
field holds the mask and the digits live in React state beside it. Five characters, so the
field is either full or not — which is the whole reason the PIN has one length rather than a
range.


- Labels above inputs, one column, grouped, help text under the field.
- **A field is wired, not wrapped (§253).** `Field` gives its control the label as its name and
  nothing else, the help text (or the error) as its description, and on an error
  `aria-invalid`, which every box built on `inputClass` draws as the bad border and ring; the
  error is announced as it appears. A set of checkboxes under one label is a named group. A
  control with no visible label — a table's row box, a filter — still has a name: a placeholder
  is not one, because it goes at the first keystroke.
- Validation on blur; submit disabled only while a request is in flight.
- Errors inline and specific, from the API's `errors[]` ("Pattern is not a valid regex:
  unbalanced parenthesis at position 12").
- Save/Cancel bottom-right, `Esc` cancels, unsaved changes prompt on navigation.
- Optimistic updates only where the server cannot refuse (notes).
- **Secrets are write-only**: `••••••` with a Replace action; the stored value never returns
  (**I7**).

### 5b. A table's corners (§218)

**Top right, in this order: the page stepper, then View.** Both are where an operator working
down a list reaches for them, and both stay put while the table scrolls.

* The stepper is `‹ 1 / 2 ›` and **is drawn on a single-page table too**, greyed, reading
  `1 / 1`. It used to vanish below two pages, so it was on Inventory's *Sold* tab and absent on
  *Active* — which reads as the control being missing rather than as there being nowhere
  to go. A control that moves between the tabs of one table costs more than a pair of dead
  arrows.
* **View is the glyph alone.** The word was the only spelt-out control in a row of icons; the
  tooltip and the `aria-label` still say it, and a small accent dot — which the word never
  carried — says that a column is hidden.
* **Rows per page lives inside View**, under *Rows*, beside *Compact rows* and *Striped rows*.
  It came off the footer with the count, and dropping it would have left `?size=` reachable
  only by typing a URL.

**Bottom: the money, and nothing else.** `1–50 of 61 accounts` came off on the operator's
instruction — the count is already on the tab they clicked to get here — and what is there
instead is the sum. Other pages (Sales, Users, Activity, an account's own tabs) still carry the
older footer strip with the range and the controls; they were not part of this instruction.

## 6. Tables

Server-side pagination, sorting and filtering; the client only virtualises. Curated column
sets, no column builder. Row click opens the drawer; explicit actions live in a right-aligned
menu so nothing fires on a mis-click. Below 1100px tables collapse to stacked cards with the
primary three fields — this is a workstation tool and it is honest about that.

**Multi-select does *not* persist across pages**, and this paragraph said it did until §214.
Inventory clears the selection whenever the URL moves — page, filter, tab, sort or search — and
deliberately: the floating bar acts immediately on whatever is ticked, so a selection made under
a filter that has since changed, or on a page that has been left, is a set the operator can no
longer see. What that costs is real and worth naming: a bulk action reaches one page at a time,
so the 2,225 set-aside accounts on this installation are twelve rounds at 200 rows a page, and
`BulkAction.phones` caps at 500 in any case. **A *"select all N matching this view"* is the one
change here that would remove clicking rather than move it** — it would page the phones the way
the CSV export already does. Not built.

**A day in a filter is a day on the operator's PC**, as it is in the columns. The address keeps the
plain day (`imported_from=2026-12-26`), and the page sends the server the first or the last moment of
that day (`edgeOfDay`). Sent as it was written, the server took it for a day in UTC: at UTC+6 what came
in before six in the morning was shown under one day and found under the day before.

**The bulk actions wait only when two answers to one question differ.** Inventory holds the list's
total against the counts, and it can do that only for a list the counts know: a tab, or one of a few
filters by itself. With any other filter on there is nothing to compare, and nothing is paused
(`expectedInventoryResultTotal`).

**A search that reaches the server waits for a pause; one the browser answers does not**
(§214). Nothing debounced the box before: on Inventory every keystroke rewrote the URL and
re-ran the query, so a twelve-digit number was twelve full requests — each a `LIKE '%…%'` over
every account, a `COUNT` of the same, a readiness pass and a sales join — and eleven were thrown
away before they landed. 220ms after the typing stops, once. Clearing is never delayed: the ✕
is a deliberate act with one obvious result.

**A page number past the end walks itself back** (§214). `page` lives in the URL and the page
count comes from the answer, so they part company whenever the answer shrinks — stock sells, a
fate is applied, a link from yesterday is opened today. Everything about the screen then lied at
once: the empty state blamed the filters, the range read `101–20 of 20 accounts`, and the
stepper was *gone*, because it draws nothing at one page — leaving no control to get back with.
It now moves to the last page that exists, and only when the answer is the current query's own;
a genuinely empty result still belongs to the empty state.

**A column can be off the screen for three reasons, and *View* names all three** (2026-09-07,
§183). The operator hid it; the column is `defaultHidden` and they have not asked for it; or
the window is narrower than its `hideBelow` tier.

Only the first two used to count. `hideBelow` drops a column through a CSS media query, so it
stayed in the array and kept its **tick** in the View menu while not being drawn — and a
preference cannot override a media query, so there was no way back to it. On the operator's
own 1270px window the Imports history defined eight columns, drew six, and the chip read
*"1 hidden"*: *Taken in* — the denominator of that page — was absent from the screen, absent
from the count, ticked as though present, and unreachable.

Visibility is decided in TypeScript now rather than in CSS, so all three reasons answer in one
place. The chip counts what is actually missing; a column the window is too narrow for is drawn
without a tick and marked **too narrow**; and clicking it shows it anyway, because asking for a
column at a width its author would have dropped it at is a choice the operator is allowed to
make. The table scrolls to accommodate it, which is the ordinary behaviour of a table that does
not fit.

## 7. State catalogue

Acceptance criteria, not polish. Every screen implements all eight.

| State | Rule |
|-------|------|
| First-run empty | Explains the screen and offers the one action that fills it |
| No results | Distinguishes "nothing exists" from "nothing matches"; offers clear-filters |
| Loading | Skeletons matching the final layout; no layout shift |
| Partial | The table renders while counters still load |
| Background work | A persistent, non-blocking banner ("Verifying 24 accounts… 12 done") |
| Stale | Prices and verifications past their window are amber with their age — never silently trusted |
| Error | Human message + code + retry + copy diagnostics; never a raw exception |
| Degraded | The backend not answering is a screen of its own, not a banner behind a working-looking app: `/auth/session` failing shows a retry, and until `/health` answers the status row says *checking…* rather than asserting "Worker stopped · Safe mode OFF", which it used to do on every cold start. The live feed (`GET /events`, **D58**) is one direction and advisory: when it drops, the Prices page's dot reads *reconnecting*, the session is read again at once (so a vault that has locked draws the gate instead of leaving the signed-in screens up, in a background window too), the stream is tried again on a wait that doubles from five seconds to a minute, and every screen keeps its own timer — nothing on screen depends on the stream being up (review L1) |

## 8. Accessibility and the small things

- Keyboard: `/` focuses search, `j`/`k` move rows, `Enter` opens the drawer, `Esc` closes,
  `Ctrl+Enter` submits. Full tab order; focus trapped in modals and returned on close.
- Tabs and segmented controls are one tab stop each; ← → (and Home/End) move the choice (§252).
- **The open segment is a solid accent pill, and it slides** (2026-09-18, §269, the operator on
  Inventory's state tabs: *"right now confusing which tab I am, make it more modern UI and add
  little animation"*). It was `bg-surface` on `bg-sunken` — in the dark theme #141c17 on
  #111814, a difference nobody could find. One pill is drawn under the buttons and moves to the
  segment chosen in 260ms with a small overshoot, so the move itself says where you went; it is
  placed without a transition on first draw, so no page opens on a sliding pill, and reduced
  motion drops the slide. Counts carry a tone where the segment names a kind of thing — on
  Inventory, the colour of the Status stamp on the rows each tab counts, from the one map both
  read (`AVAILABILITY_TONE`, since §271, when five tabs disagreed with their own rows): *Active*
  green, *2FA Waiting*, *Held* and *Frozen* amber, *Offered* blue, *Sold* violet, *Dead*,
  *Banned* and *Set aside* red, *Deleted*, *Duplicate* and *Unverified* plain — and the open
  segment's count inverts onto the pill. When the filter is one the bar has no tab for, no pill
  is drawn at all. Every segmented control shares it: the Sales slice and range, the Prices
  windows, the rest.
  A menu opens on its first item — ↓ or ↑ on its trigger opens it too — and ↑ ↓ Home End and a
  typed letter move between items; Escape, Tab or a choice hand the focus back to the trigger. A
  disabled item is still reached, and does nothing. A dropdown that is not a menu is a labelled
  dialog that takes the focus. A control that appears on hover also appears on focus, and is
  always shown on a touch screen.
- Contrast ≥ 4.5:1, every text token on every surface, both themes — measured (§10); text is
  never dimmed with opacity. State never colour-only.
- Type on one named scale, nothing under 10px (§10). A value too long for its row wraps; it is
  not cut.
- Dark mode from tokens — the operator works at night.
- Phones, prices and ids are selectable and copyable everywhere.
- Relative timestamps with the absolute value in a tooltip.
- Tooltips reach the keyboard and a touch screen as well as the pointer (§3, `Tooltip`). A fact
  stated only in a tooltip, outside a table row, sits on something focusable; a disabled
  button keeps its place in the tab order so its reason can be read.
- The tab title does **not** carry live progress yet. This line used to say it did
  (`(12/18) Selling — Saba Center`); nothing writes `document.title` while a run goes
  (2026-11-18, F14). A backgrounded window reports through the minimised run's pill and the
  board.

## 9. The second table, and the tour

*Added 2026-08-24, after the operator's review: "the pages look normal, especially the
table."*

### The table

One toolbar instead of three filter surfaces. Left to right: a search box (`/` focuses it),
**quick tabs** for the one dimension everyone filters by (state, with counts), a **Filters**
panel listing every filterable column — countries as a checklist with full names, states as
any-of, health as one-of — and chips for whatever is applied. On the right: the
count, **View** (columns, compact rows, stripes, row numbers, all remembered per table).

Headings are menus: sort ascending or descending, a filter for that column, hide. The sort
arrow is always drawn faintly; a filtered column shows a funnel. The identity column is
pinned left and the **actions column is pinned right** — sell by hand, and a menu with verify,
hold and release — so a row stays recognisable and actionable while the middle scrolls. Copying
the number is *not* there (removed 2026-09-01): the Number column already carries a copy button
that fades in on hover, and the hand-sale drawer opens on a large *Copy number* of its own, so a
third door to the same clipboard was spending width the real actions needed. A floating bar over the table carries the bulk actions while rows are
ticked — *Verify*, *Sell*, and a `⋯` holding everything an operator does to a **set**: a fresh
exit, a typed exit, the other devices, *clear all data*, hold, release, the five fates, and the
sale's own sign-out (**D71**); the toolbar does not jump. `j`/`k`/`Enter` walk the rows.

Country cells carry a real SVG flag (Windows draws no flag emoji), the country's **name**,
and the **dial code · ISO** underneath. Health is one glance: alive/dead, when it was last
proved, and whether its exit answers.

### The tour, and getting started

A spotlight tour of eleven stops walks the order the work happens in — connect your own
Telegram, connect the proxy account, import (with the preview scan), inventory and selling by
hand, prices, buyers with their markers and one switch, and what to check before going live —
navigating between screens as it goes. There is no rehearsal stop, because there is no
rehearsal step. It offers itself once, on first unlock, and lives under **Help** with a "how a
sale works" walkthrough, the shortcuts and the API reference. The Dashboard keeps a six-step
checklist — seller, proxy account, import, verify, prices, a buyer that can sell live — read
from the tables rather than ticked by hand, until every step is done; Help brings it back at any
time (`/dashboard?checklist=1`). The bell says *No Telegram account* and *No proxy account* for
as long as each is true. **Ctrl+K** jumps to any screen or finds a number.

*Brought up to the project on 2026-10-08 (`todo.md` §9–§10).* Every tour stop now has an anchor
on its page (the Telegram stop's never had one, so it hung for three seconds and sat centred), the
shortcuts list the rail's real `g` letters, and the walkthrough and welcome say the tick (**D90**)
and the two buyer switches (§275) instead of the typed name and the rehearsal.

### Selling by hand

A drawer with three numbered steps, and — since the reservation — a sale the server knows
about for as long as it is open (§4.2): copy the number (with the buyer's own entry method
spelled out), **get the login code** — a task that dials the account through its own exit,
reads the account's service chat first and listens second, then shows the code once, big,
with a copy button — and record the sale, with the listed price prefilled and a sign-out
option that goes through settlement with a typed confirmation. Below the steps, a fourth
section records the *other* outcome — the buyer refused it or the account is gone — as a
reversible fate (**Frozen · Banned · Dead · Deleted**); see §4.2 and **D42**.

That last clause was not true until 2026-08-26. The drawer sent `sign_out: true`
unconditionally and fired it from an always-armed footer button with no confirmation at
all — while the *automated* path made you type the buyer's name. The sign-out is a choice
now, defaulted from the buyer's own `requires_sign_out`, and destroying a credential asks.

**It asks with yes/cancel, not a typed phrase**, and the difference from a run was
deliberate until **D90** (2026-09-18), when a run's phrase became a tick for the same reason
given here. A run destroys a batch chosen by a filter, so typing the buyer's name is
proportionate: it is the only moment anyone reads the list. A hand-sale is one account the
operator picked, is looking at, and whose number is printed in the dialog — the phrase there
bought no safety and cost real friction. The first operator to meet it typed `RG GET` for
`TG GET`, which is the failure mode a phrase gate produces: not more care, just a retry.

## 10. The look

*Rewritten 2026-11-04 for the UI redesign (`docs/superpowers/specs/2026-11-04-ui-redesign-design.md`),
and again 2026-11-13 when the app became **Saba Center** and took the website's brand (**D117**,
**D121**, **D122**). Everything visual is decided once, in `app/web/src/styles.css` (the tokens) and
`components/ui.tsx` (the vocabulary). The ledger-green paper, the cut-tab rail and the № mark of
2026-09-01 (D47) are gone; this is what replaced them.*

**The website's brand, two lamps** (**D117**, **D122**). The app wears sabamobela.com's look so
the two read as one company. By day: white panels on a near-white canvas (`--c-app` `#F5F5F3`,
`--c-surface` `#FFFFFF`, fields on `--c-sunken` `#EFEEEC`, hairlines `#E4E2DF`), framed by a rail
in ink (`--c-rail` `#1C1A19`, its text `#F5F5F3`). The warm grey-on-grey of the first brand day was
too flat — page, field and rail sat a few shades apart and nothing separated. By night the same
family turned over (`#0F0E0E`, panels `#171515`). There is one accent, the website's red
(`#C9230A` by day, `#F26A52` by night), for what can be pressed, focused or is selected. Green, amber and red keep their meanings (sold or verified · waiting or stale · failed
or destructive) and each tone has a soft tint, a line and an ink token. Every colour on a screen
is a token and every fill is opaque; **no gradients, no palette names** — the style gate fails a
build that writes a gradient, a hex literal, an `rgba(` or a palette name. `paper` is the one constant: white in both themes, for a QR code a phone must read.

**Contrast is measured, not judged.** `scripts/check-contrast.mjs` checks 52 text-on-surface
pairs per theme — every ink on app, surface, raised and sunken, each tone on its own tint, each
filled ink on its fill, the rail — and all are at least 4.5:1. Text is never dimmed with opacity.

**Corners are square** (**D117**). The brand draws no rounded corners, so the three radius names
— `rounded-control` (buttons, inputs, chips, badges), `rounded-panel` (panels, cards),
`rounded-float` (dialogs, menus) — are all 0. They stay names, so the shape is still decided in one
place; a radius written in pixels fails the gate. Dots and avatars stay round.

**Titles are Archivo 800, the rest IBM Plex** (**D117**) — the website's display face for page and
dialog titles, the first-run titles and the wordmark; Plex sans for words and mono for figures,
because the tables are read for an hour at a time and Plex's digits are the better ones. A red
`.eyebrow` in Archivo capitals is the one other display use. Plex runs on the eleven-step scale of §250
(`2xs` 10 through `5xl` 40). Nothing is set under 10px and nothing by hand; the lock screen's
clock is the `5xl`.

**Motion answers something.** One curve (`--ease-out`), short; a menu, dialog, drawer, toast or
tooltip opening may move, a page opening does not, and nothing pulses or pings.

**The mark moves, and only the mark** (**D121**, `components/motion.tsx`, *the mark moves* in
`styles.css`). Saba Center's own motion, worked out from anime.js's vocabulary and kept to the
brand — CSS only, no library:
- *Waiting* — `MarkLoader`: the four squares take turns, clockwise, a wave crossing a grid. It is
  the loader for a screen (`LoadingScreen`), a page opening and a panel (`Loading`), and the
  desktop startup window. It loops only while something is genuinely being waited for.
- *Welcome* — `BrandIntro`: the squares assemble with a small spring, then the name rises letter by
  letter. Once per opening of the app, on the first screen that draws the brand.
- *Done* — `DrawCheck`: a tick that draws itself in a square, on *You're ready*; the items beside
  it arrive one after another (`.stagger`).
The reduced-motion rule stops every one of them; the person sees the mark and the words, still.

**Upper case belongs to the stamp.** A `Pill` is a stamp — mono, upper case, letterspaced, on a
flat tint — and it is the one place upper case is used. Labels, headings and meta are sentence
case; the gate fails a stray `uppercase` utility.

**The rail is grouped by what you are doing**, collapses to icons from 1024 to 1279px and becomes
an off-canvas drawer below 1024 (§6 of the spec). App settings and Audits & Logs are pinned to its
foot, above you · lock · theme · collapse. The open item is drawn in the rail's own colours with
the red bar (`.nav-active`), so it reads on the ink rail in either theme. The mark is the
website's four squares — two accent, two in the colour of the text around them — beside the name
in Archivo (`BrandMark`, `BrandWord`); on the collapsed rail, the squares alone.

**No banners** (**D119**). Nothing runs across the top of every page. What used to — *Development
instance — Telegram is simulated*, *Signed in offline*, *The worker is not running* — is said in the
status strip at the foot: `· Telegram simulated`, `· offline sign-in until 20 Nov` in amber with the
full sentence on hover, `worker stopped` in red. A problem on one screen is said on that screen.

**One close button** (**D124**). The top bar ends with our × (*Stop Saba Center*) only when the
native window frame has actually been taken off (`/system/window/strip-frame` answered
`frame_stripped` or `already_frameless`). Where the frame stays — a browser tab, a window the server
could not find — its own × is the close, and ours is not drawn.

**One line of copy.** A control, label or hint is one line; an explanation is a tooltip. A
server sentence is cut to its fact (`components/format.ts` `shortReason`) with the full sentence
on hover. Empty states are one title, one line, one action; errors say what failed, with Retry.

**What the gate enforces.** `app/web/scripts/style-gate.mjs` fails on hex colours outside the
token blocks, gradients, palette names, `text-[…]` and `rounded-[…]`, `animate-pulse`/`ping`,
`uppercase`, `h-screen`/`w-screen`, native `title=` tooltips and ad-hoc `rgba(`. Its allow-list
is empty.

### The Imports history names the delivery · 2026-09-15

Asked for by hand: *"in import page history table, add import batch number also in to show in
history table colum"*. Added as the leading **Batch** column, `#11`, monospace and sortable.

The number was on the row object the whole time and on no column, while the rest of the app used
it as the delivery's name: the report modal, `report.csv`, the quarantine rows that cite it, and
`GET /imports/{id}` — the whole API for a delivery. So *import #11* was already the app's own way
of referring to one, and the single screen that lists deliveries was the only place that would
not say it. Two runs of the same folder on the same day were otherwise told apart by a clock
alone, which is a worse handle than a number that never repeats.


### Import speed and service-state messaging

The Imports page treats file intake and Telegram health scanning as separate stages. The copy counter settles when the `import_path` task finishes; the health card remains live until verification and proxy checks settle, so an operator never mistakes "copied" for "sellable". ZIP review and acceptance reuse a validated unchanged archive extraction, while a changed archive is rescanned.

If the worker is stopped or the project virtual environment is stale, the launcher repairs the environment or reports the service state instead of leaving an unexplained indefinite import indicator. Refresh recovery continues to use the persisted task and import identifiers rather than transient browser state.

### The selling window, the rail and Imports on the server · 2026-11-18

- **The selling window shows whole numbers and exact words.** The operator: *"in the modal need
  show the number full"*, *"exact real conversation … exact text"*. Each account's row, the
  conversation's header and the skipped list print the whole number (from the live answer's
  `phone`); every line is the buyer's or our words exactly, numbers whole; a line about another
  number names it in full. The Sales page's conversation does the same. The login code is still
  the five dots: it is never stored, so it cannot be shown.
- **"no reply within Ns" says how long was listened to** — it read *60s* after 4.5 seconds.
- **Account Lab sits at the foot of the rail, just above App settings**, at the operator's word.
- **Imports on the server** offers only the upload box (*Choose folder*, *Choose ZIP/files*), with
  one line saying the server cannot open a folder on the PC.

### A sale the buyer re-checks in 24 hours reads waiting, not blocked · 2026-11-18

TG GET answers a hand-over whose number still has another device signed in (the registration
tool's, as a rule) with *"❗️ Cannot verify the account … you have an active session you haven't
logged out from. Please wait 24 hours to verify the number"*, and the app files it as *blocked*
with the deadline moved a day on. On both connected accounts' record that sentence came 508
times: **437 were paid exactly 24 hours later**, 20 refused, 51 not yet decided. The operator:
*"that means they will payment us after 24 hours"*. So on the Sold tab, the Sales page and the
selling window it reads **waiting 24h** in the waiting colour, its window counts down to the
re-check (*re-check · another device*), its money reads *Pending · re-check*, and the Sales
page's mix calls it *waiting 24h*. The state keeps its name in the API (`status=blocked`).

---

## 11. 2026-11-29 UI & Architecture Delta

* **Inventory column-header filtering, unified footer & 2FA removal (`bbd2c4d5`, `56f83cf1`):**
  - Removed the separate `InventoryFilterBar` band above the table; all filtering now lives directly inside `DataTable` column headers (`InventoryColumnTools.tsx`: `MultiStateFilter` on Status & Readiness, `DateRangeFilter` on Registered/Imported/Sold, disjunctive facet counts from `GET /api/v1/accounts/facets`, Asc/Desc quick sort, search clear, `Selected` toggle, and active-count header badges).
  - Smart Presets & Saved Views (`InventoryViewsMenu`) and Export CSV sit in `PageHeader` actions.
  - Exported `StatusIndicator()` from `StatusStrip.tsx` and suppressed `<StatusStrip />` on `/inventory` (`App.tsx`) so `/inventory` renders **one unified bottom footer bar** combining live status, `PageRange` + selection/ready counts, `RowsPerPage` + `PageStepper`, and monetary totals.
  - Added drawer **Remove 2FA** (`AccountActions.tsx`, `POST /accounts/{phone}/cloud-password/remove`) and readiness labels for `twofa_held`, `offered_elsewhere`, and `sold_elsewhere`.
* **Live Runs (`/runs`, `734ade45`):** Rebuilt `RunsPage.tsx` with a 5-card KPI strip (`KpiTile`), status `Segmented` control, buyer selector, search box, Cards/Table toggle, `RunTile` progress/outcome cards, and responsive `PastRunsTable` inside `.table-scroll`.
* **Server-only Screens (`center.sabamobela.com`):**
  - **Hub (`/hub*`, `HubPage.tsx`):** Overview, Installations, Deliveries, Clients, Accounts, Assignments, Alerts, Event log (with daily anchors), Kill switch.
  - **API keys (`/api-keys`, `ApiKeysPage.tsx`):** Tenant binding (`D234`), 90-day default expiry, revoke-before-delete (`D211`), and approval requests.
  - **Assistant (`/assistant`, `AssistantPage.tsx`, `734ade45`):** Positioned in bottom rail section right after `/api-keys`; Fast/Deep mode & Claude/Gemini provider selectors, searchable date-grouped thread rail, starter prompts, live SSE streaming card (`POST /api/v1/ai/ask/stream`) with tool-activity chips & elapsed timings, Stop/Retry/Copy, follow-up pills, plus Dashboard `BriefCard` & drawer *Explain*.
* **Settings, My account & Sign-in (`D207`, `D208`, `D210`, `D219`, `D236`, `D247`):** App settings adds **Updates** (*Restart to update* from `0.2.3+`), **AI** keys (server-only), and desktop **Hub** switches (*Work from the hub*, *Send imports to the hub*); reverse-tunnel controls are gone; desktop `My account` is read-only; Gate supports two-step sign-in, *Keep me signed in* PIN resume, and *Sign in with Saba MoBeLa* browser flow.
* **Spacing & contrast (`734ade45`, §10):** Standardized `PageHeader`, `tools`, `PageFill`, and `Panel` responsive gutters/spacing across all screens; `check-contrast.mjs` verifies 52 text pairs + 4 focus pairs in both themes.
