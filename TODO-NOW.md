# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-09

**Today's job: selling to NewOne automatically. [Q13] is answered.**

The thing that has blocked this buyer since the beginning — *nobody has ever seen what the mini
app calls* — was read today **from the operator's own browser, read-only, with no account
submitted and no sale spent.** The app is a Vite build that ships its whole API in one file, and
the live API then answered directly.

The write-up is **`docs/capture/newone-miniapp.md`**. Headlines:

| | |
|---|---|
| **Backend** | `https://numbernewone.com/api/v2` (front end `newonereceiver.netlify.app`, `receiver-v2`) |
| **Auth** | `POST /auth/twa/authenticate {"init_data": ...}` -> bearer + refresh. **200, confirmed live** |
| **Endpoints** | **33, the complete list**, with methods |
| **The sale** | `POST /telegram/send-code` -> `GET /telegram/{id}` -> `/sign-in` -> `/check-password` |
| **Outcomes** | `POST /events/ticket` + `GET /events/changes` — the one piece still unread |
| **Errors** | one envelope, `{error_code, message, data}` — `error_code` is what a classifier matches |
| **Order book** | **195 orders over 194 countries, $0.15-$10.00**, each with capacity, delay and rules |

### Three things that change what we believed

1. **The 24-hour deadline is not flat.** Delays come per country: `86400`, `60000`, `120000`.
   We seeded one number for the buyer. Their own `average_approve_delay_seconds` is 86400.
2. **A refusal destroys the account.** The sell screen says *"Rejected accounts are deleted
   right away and can't be returned."* Pre-flight matters more here than with any chat buyer.
3. **The buyer enforces B6 for us.** The API takes an idempotency key and answers
   `idempotency_key_reused` / `idempotency_in_progress`.

### Their books, read live

`12 accounts submitted · 11 accepted · 1 rejected · 91.67% · $11 earned, all withdrawn, $0 pending`

---

## Steps

- [x] **1** Explore the project, find what actually blocks selling to NewOne
- [x] **2** Open the mini app live, confirm the record (`/start` + "Choose an app below", nothing else)
- [x] **3** Read the backend, base URL and all 33 endpoints out of the bundle
- [x] **4** Read the field, status and refusal vocabulary
- [x] **5** Confirm auth live (200) and read `/me`, `/dashboard`, `/membership`, `/orders`, `/accounts/`
- [x] **6** Read the *Sell account* screen and its rules — **no number entered**
- [x] **7** Write `docs/capture/newone-miniapp.md`. **Not committed yet**
- [x] **8** Shape decided with the operator: **prices first**, selling after
- [x] **9** The mini-app port — `app/server/infra/miniapp/` (`gateway` · `http_gateway` · `fake`),
      one seam `get_miniapp()`, same shape as `infra/telegram/`. Imports and parses clean
- [x] **10** `SellerSession.mini_app_init_data(peer)` — Telethon's `requestWebView`, plus the
      fragment reader, plus a fake that hands back a *different* blob every time
- [x] **11** `GET /orders` is this buyer's price + capacity source. `price_sync` dispatches on
      `transport`, so the hourly pass and the Prices refresh button both ask the app;
      `pricing.ingest_quotes` shares every rule with the text path but skips the parser
- [x] **12** **17 new tests, all green**, plus 208 in the price/buyer/seller neighbourhood.
      `ruff check` and `ruff format` clean over `app` and `tests`
- [~] **13** Run it live once against the real buyer, read-only
- [ ] **14** Then the selling path; dry run; `supports_automated_settlement = 1`

**A bug the tests caught before a screen did:** `to_cents` refuses a bare number with no
currency mark, on purpose — in a chat message a bare number is as likely to be a count. The
buyer sends `"income_all_time": "11"`, so reading it that way turned **$11 into $0.00**.
`bare_to_cents` is the right one for a field that is money by its name.

## Still unknown (all four are small)

1. The **event stream** frames — the access token aged out before a frame arrived
2. What a **completed sale** returns, end to end — one real sale, as OPERATIONS §8 says
3. The **refusal envelopes** on the wire (the words are known from the bundle)
4. Whether **Telethon's `requestWebView` initData** is accepted — the browser's is

## The money, honestly

Against stock actually held, switching those countries to NewOne's live prices is worth about
**+$13.40** — real but small, because the stock is small. **The bigger thing is correctness:**

- **11 of the 17 countries we hold stock in had no NewOne price in our database at all.** The
  channel never posted them. Routing has been blind there.
- NewOne is **not** always best — Suriname is $0.30/account *worse* over 24 accounts. The live
  list makes routing right, not just richer.
- **194 countries against 44.** This buyer's routing table more than quadruples.

## Owed, from before today

`[!]` **PR #20 into `main`** — still yours. `dev` is 22 commits ahead of the last merge.
Gates were clean at §199; nothing has been run today.

**Last saved** 2026-09-09, after step 7. Uncommitted: `TODO-NOW.md`, `docs/capture/`.
