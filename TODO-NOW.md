# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-09

**§200 is done, committed and pushed to `dev`.** NewOne — the buyer the app could never sell to
— now has the best price list of the four, read from its own API.

**[Q13] is closed for reading.** The thing that blocked this buyer from the beginning was that
nobody had ever seen what its mini app calls. It was read today **from the operator's own
browser, with no account submitted and no sale spent**: their app is a Vite build that ships its
whole API in one bundle, and the live API then answered directly.

| | |
|---|---|
| **Backend** | `https://numbernewone.com/api/v2` |
| **Auth** | `POST /auth/twa/authenticate {"init_data": …}` → bearer, **`expires_in` 300** |
| **Endpoints** | **33, the complete list**, in `docs/capture/newone-miniapp.md` |
| **Prices** | `GET /orders` — **194 countries, was 44**, with capacity and per-country delays |
| **Selling** | `send-code` → poll → `sign-in` → `check-password`. **Not built yet** |

### The first live pass

```
miniapp.authenticated  expires_in=300
prices.ingested        buyer=newone source=orders
                       195 prices · 155 changed · 0 full · 0 unreadable · 4 delisted
newone: they flag freeze risk on UA — sell those elsewhere
```

---

## Done today

- [x] Explore, and find what actually blocks selling to NewOne
- [x] Read the app live in Chrome; confirm the record, read the bundle, call the live API
- [x] `docs/capture/newone-miniapp.md` — the artefact **D20** asked for
- [x] `app/server/infra/miniapp/` — a transport beside `bot_chat`, not a class per buyer
- [x] `SellerSession.mini_app_init_data` — Telethon's `requestWebView`, minted per pass
- [x] `price_sync` dispatches on `transport`; `pricing.ingest_quotes` shares every rule
      with the text path and skips only the parser
- [x] **17 new tests green**, 208 in the neighbourhood still green, lint and format clean
- [x] Live pass against the real buyer: **44 countries → 194**
- [x] Documents: DECISIONS (D20), ANALYSIS ([Q13], [Q15], N9, N11), BUYERS, ARCHITECTURE,
      TECHNOLOGY, OPERATIONS, TODO, SESSION §200

## Next, when the work resumes

- [ ] **1 · The selling path.** `POST /telegram/send-code` → `GET /telegram/{id}` →
      `/sign-in` → `/check-password`, over the same port, behind the same offer and
      transcript machinery. **Pre-flight matters more here than anywhere else**: their sell
      screen says *"Rejected accounts are deleted right away and can't be returned."*
- [ ] **2 · `[!]` One real sale**, to read the three things a bundle cannot give: the event
      stream's frames (`/events/ticket` → `/events/changes`), what a completed sale returns,
      and the refusal envelopes on the wire. Only the operator can decide to spend one.
- [ ] **3 · Routing does not act on `high_freeze_risk`.** It is read and reported (Ukraine
      today) and nothing stops stock going there.
- [ ] **4 · Per-country verification delays are read and thrown away.** The buyer row carries
      one number for all of them; the book says `86400`, `60000` and `120000`.
- [ ] **5 · `GET /dashboard` is written and unused.** It is **D24**'s independent check in one
      call — their count of our accounts and our money (12 · 11 accepted · 1 rejected ·
      91.67% · $11 earned, all withdrawn).
- [ ] **6 · From before today:** the account drawer's twelve sections want tabs; the Dashboard
      still scrolls; Inventory and Sales are wider than a laptop window.

## Owed to the operator

`[!]` **PR #20 into `main`.** `dev` is ahead of the last merge (`e61efc0`, PR #19) by
everything since — including today's work.

**Last saved** 2026-09-09, after the push.
