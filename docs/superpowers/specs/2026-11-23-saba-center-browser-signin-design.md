# Saba Center — the desktop exe signs in through the browser (2026-11-23)

**Status:** design, awaiting the owner's approval. Nothing built yet.
**Repositories:** `saba-center` (the exe — the whole job) · `Saba-MoBela-Website` (the gateway — already built, read-only here).
**Realises:** **D185** (a desktop signs in through the person's own browser) and **D186** (every
installation has its own key; every token is bound to it), which the todo has deferred for weeks as
*"the app's own step."*

---

## 1. Intent and why

**The owner, 2026-11-23:**

> "user login center.sabamobela.com - then after download exe in login page there add a new option,
> a button 'login with web' or 'login with center'. when user click that button I will be redirect
> the browser and that browser need login that account, if account login — must be verify is account
> login or not, if everything ok then login successful in exe. … find the best solutions, best
> workflows, user friendly, clean, dynamic, modern."

Today the exe collects the person's email, password and authenticator code in **its own form** and
posts them to the gateway (D115, D207). The owner wants a second way in: a button that opens the
person's **real browser** on `sabamobela.com`, lets them sign in there (where the password is only
ever typed on the genuine address), and signs the exe in once the website confirms it — **without a
password or code ever being typed into the exe**.

**Why it is worth doing:**

- **Phishing-resistant.** The password is typed only on the true `sabamobela.com`. A fake exe cannot
  harvest it, because the exe never sees it.
- **One sign-in page to defend** instead of one per program; passkeys become possible later.
- **"Must verify is account login or not"** is answered by two independent facts, not one: the person
  **approved in the browser**, and the exe **proves it holds this installation's private key**. A
  stolen code is worth nothing to anyone who cannot prove the key (D186). This is the platform's
  *"top-level security"* goal made real for the desktop.
- It is the modern, familiar flow (GitHub CLI, `gcloud`, VS Code all do exactly this).

---

## 2. The key finding that shapes everything

**The website half is already built and live** (HB-12, RFC 8252), and exercised in production (the
`center.device_authorize_denied` security events are this flow). On `sabamobela.com`:

| Endpoint (under `/api/v1/center`) | What it does |
|---|---|
| `GET /device/authorize` | The exe's browser arrives with `project, state, code_challenge, dpop_jkt, redirect_uri, device_name, platform, client_version`. Signs the person in (a **team** project — `tg_sell` — is sent through the authenticator; a client project is not), validates the loopback `redirect_uri`, begins a request, and redirects to the consent page `/device/approve?request=<id>`. |
| `GET /device/requests/{id}` | What the consent page shows: program name, device name, platform, version. |
| `POST /device/requests/{id}/decide` | The person's Allow/Deny → returns the loopback `redirect_to` carrying the one-time `code` and the program's `state`. |
| `POST /device/token` | The exe presents `code, code_verifier, redirect_uri`, **a DPoP proof of its installation key**, and device info → tokens. **There is no unbound variant**: the code was issued against the key, and only that key may spend it. |
| `POST /token/refresh`, `GET /me`, `POST /sign-out` | Honour the same DPoP proof for a key-bound token. |

The consent pages `/device/approve` and `/device/declined` exist in the web app. The project
registry has `tg_sell` (team) and `saba_mobela` (clients).

**Consequence:** because `/device/token` *requires* a key proof, **D185 and D186 cannot be
separated** — to use the browser flow the exe must mint and hold an installation key. The desktop
side is the entire remaining job.

**Loopback rules the website enforces** (`device.check_redirect_uri`, RFC 8252 §7.3/§8.3): scheme
`http`, host literal `127.0.0.1` or `[::1]` (**never** `localhost`), **any** port, any path. The
exe's backend port is **stable** across restarts (`desktop/port.cjs` keeps it in
`data/desktop-port`; `start.bat`'s port is fixed), so the registered redirect is stable.

**DPoP proof shape the website verifies** (`center/dpop.py`): one JWT, `typ=dpop+jwt`, `alg=EdDSA`
(Ed25519) — ES256/P-256 also accepted; header `jwk` carries the **public** key only; claims `htm`
(method), `htu` (the gateway address called), `iat` (recent, within the server's max-age/skew), and
`ath` (access-token hash) when a token is presented. The exe already ships `cryptography==50.0.2` and
`PyJWT==2.15.1` (EdDSA-capable) — **no new dependencies**.

---

## 2b. What the builder review caught (2026-11-23) — corrections

A fresh reviewer read this design against both codebases before any build. Five findings. Four are
folded in here as the builder's marching orders (they **supersede** any earlier line that differs);
one is an open decision for the owner (§2c). The reviewer confirmed the rest is sound: the endpoint
shapes/params, the loopback rules, `tg_sell` already enabled for the device flow (no website change),
the live consent page, and "no new dependencies".

- **Vault unlock on the browser path — OPEN, see §2c.** The exe's vault opens only with the password
  / previous password / recovery key, or while already open; there is **no** install-key unlock today,
  and the existing password-less admission (`_admit_by_handoff`, `services/auth.py`) refuses on a fresh
  install (`no_vault`) and opens nothing when the vault is shut. So browser sign-in **cannot** be the
  cold-start primary sign-in exactly as §5.5/§5.6 first described. Resolution in §2c.
- **Bind every exe session, not only the browser one.** The website binds a session only if a DPoP
  proof is sent (`center/service.py:225`). To avoid a fragile two-mode session model, the exe sends a
  proof on **every** gateway call, so the form path becomes key-bound too — D186 ("every token bound
  to it") in full. The install key is available pre-vault, so this costs nothing extra. (Supersedes
  §5.2's "when the session is key-bound".)
- **`/me` and `/sign-out`: `Authorization: DPoP <token>` + a proof carrying `ath`.** A bound token
  sent as `Bearer` is refused (`center/auth.py`, `bound_token_as_bearer`). `ath =
  base64url(sha256(access_token))`. `/token/refresh` instead takes a proof with **no** `ath` and **no**
  auth header (the refresh token is in the body). The gateway client switches scheme accordingly.
- **Every DPoP proof carries a random `jti`.** The verifier requires `jti` (string, 16–128 chars)
  beside `htm`/`htu`/`iat`. The helper becomes `dpop_proof(*, htm, htu, access_token=None) -> str` and
  mints a fresh `jti = secrets.token_urlsafe(18)` per proof. (Supersedes §5.1's `dpop_proof` signature
  and the `htm/htu/iat (+ath)` lists in §2/§8.)
- **The pending store lives ≥ 10 minutes.** The website's device request lives `REQUEST_TTL = 10 min`
  (`center/device.py`); the exe's pending-`state` store must outlive it — use **15 min**, not the
  5-min `HANDOFF_TTL` §5.3 points at.

## 2c. The open decision — how a returning sign-in opens the vault

Browser sign-in cleanly handles the **identity** half (the person authenticates on the real website,
with MFA, and the exe proves its install key). What it cannot do by itself is open the **local
encrypted vault**, which today is sealed under the password. Two ways to resolve it:

- **A — Form first on each PC, then browser (RECOMMENDED).** The *first* sign-in on a PC is the
  password form, which creates/opens the vault (unavoidable with D112). On that success the exe wraps
  the vault key under the **DPAPI-sealed installation key** — the same kind of wrap D208 already lays
  down for the PIN (`vault_keys.py` / `kept_sign_ins.py`). Every *later* launch: the browser button
  authenticates the person on the web and the install key unwraps the vault — no password typed.
  Offline and first-run use the form (which we already keep as the fallback). Honest, keeps the vault
  password-sealed at rest until you opt in on that PC, and reuses a mechanism already approved (D208).
- **B — Browser even on first run.** The vault is keyed to the install key from the very first launch,
  so the browser button works with no password ever typed on this PC. Most convenient, but the local
  vault becomes openable by anyone who controls this Windows user account — a larger at-rest downgrade
  than D208, for a one-time first-run saving.

**Decided: A** (the owner, 2026-11-23: *"Password once, then browser"*). The common case (a
returning operator reopening the app) is one click → Allow → in, with no password; only the very
first sign-in per PC asks for the password, which also sets up everything the vault needs. The
install-key copy of the vault key is a `SettingRow` (`installation_vault_copy`) beside the server's
own copy (D129), sealed by `secrets.seal_for_the_installation` — no migration.

**One more rule found while planning (supersedes §2b's scheme line where they differ):** the
gateway refuses an **unbound** token sent as `DPoP` just as it refuses a **bound** one sent as
`Bearer` (`center/auth.py`, `require_center`). So the client picks the scheme **per token**, from
the access token's own `cnf.jkt` claim (read, not verified — it is the exe's own token): present →
`DPoP` + proof with `ath`; absent → `Bearer`. Sessions made before this change (unbound — e.g. a
kept sign-in) keep working through the transition; a proof sent with an unbound refresh token
"binds nothing" (`center/service.py`, `refresh`), so refresh always carries one.

---

## 3. Goals, non-goals, anti-goals

**Goals**
- A primary button in the exe's gate: **"Sign in with Saba MoBeLa"** → system browser → approve →
  signed in, nothing typed in the exe.
- Each installation mints an **Ed25519 key on first run**, kept by Windows (DPAPI), used to sign
  DPoP proofs. Tokens are bound to it.
- Reuse the live website flow unchanged. All new code is in the exe (Electron + its Python backend +
  the web gate). *"The api part"* = the exe's own backend and gateway client.
- The existing email/password/code form **stays as a fallback** (owner's choice).
- Keep-me-signed-in (D208) and the 7 offline days (D115) keep working after a browser sign-in.

**Non-goals**
- The clients' `saba_mobela` desktop build (H-23) — it does not exist yet; out of scope (owner's
  choice). The same mechanism will serve it later with no rework.
- Changing anything on the website (HB-12 is done) beyond confirming `tg_sell` is enabled for the
  device flow and adding tests if a gap is found.
- A TPM-held key, passkeys, code-signing — later (H-60, D186 "reconsider if").
- The server-mode copy at `center.sabamobela.com` — it uses the D128 hand-off and is untouched.

**Anti-goals (would make this a failure even if it "works")**
- The password or authenticator code ever reaching the exe on the browser path.
- A sign-in that completes without proving the installation key (an unbound token).
- Breaking offline first-run or re-auth (hence the fallback form stays).
- The session cookie landing in the **external** browser instead of the app window (see §5.3).

---

## 4. Constraints

- The website pins the mechanism (loopback + PKCE + DPoP). We conform; we do not invent.
- Two runtimes for the exe: **Electron** (opens a *separate* system browser) and **`start.bat`**
  (the UI already runs in the user's browser). The design must serve both.
- The install key must be usable **before the vault is unlocked** (it is needed to sign in, and the
  vault opens only after sign-in). So the key cannot live in the vault.
- Windows-first (the only shipped platform today), but no Windows-only Python API in the hot path
  beyond DPAPI, which is wrapped.
- No new runtime dependencies.

---

## 5. The design

### 5.1 The installation key (D186)

- On first start the exe's backend generates an **Ed25519** key pair (`cryptography`).
- The **private** half is sealed at rest with **Windows DPAPI** (`CryptProtectData`, per-user scope)
  and written beside the data folder as an opaque blob — **not** inside the vault, so it is available
  pre-sign-in. (D186's letter says "DPAPI through Electron `safeStorage`"; `safeStorage` *is* DPAPI.
  Owning the key in Python gives identical protection, avoids Electron↔Python IPC, and works under
  `start.bat` where there is no `safeStorage`. This divergence is noted for the owner.)
- The **public** half yields the JWK thumbprint (RFC 7638) = `dpop_jkt`, sent at authorize time and
  proven at token time.
- A new module `app/server/infra/installation_key.py`: `thumbprint()`, `public_jwk()`,
  `dpop_proof(htm, htu, ath=None)`. Rotation/`reset` for tests.

### 5.2 The exe's gateway client (`app/server/infra/center.py`)

Add, beside the existing `sign_in`/`authorize_url`/`exchange`:
- `device_authorize_url(*, state, challenge, redirect_uri, jkt, device)` → builds
  `{base}/device/authorize?...`.
- `device_token(*, code, verifier, redirect_uri, device, proof)` → POSTs `/device/token` with a DPoP
  proof header → `SignedIn`.
- Attach a DPoP proof to `refresh`, `me`, `sign_out` when the session is key-bound.

### 5.3 The exe's backend auth routes (`app/server/api/routes/auth.py`)

A small in-process pending store (mirror of the existing `_handoffs`): `state → {verifier, status,
result}`. Three routes, **PC-mode only** (`start.bat`/Electron; the server copy keeps D128):

1. `POST /auth/device/start` → make `state` + PKCE `verifier`/`challenge`, store pending, return the
   `authorize_url` **and** the `state` to the window. (The window, not the backend, opens the URL —
   Electron via `shell.openExternal`, `start.bat` via `window.open` — so the app tab stays alive to
   poll.)
2. `GET /auth/device/callback?code&state` ← hit by the **browser** returning from the gateway.
   Validate `state` against the pending store, call `center.device_token(...)` with the verifier and
   a fresh DPoP proof, and **stash the resulting session in the pending entry** (do **not** set a
   cookie here — this response goes to the *external* browser, the wrong cookie jar). Respond with a
   friendly "You're signed in — return to Saba Center" HTML page. On any failure, mark the pending
   entry failed with a gate reason and show a short "you can close this tab" page.
3. `GET /auth/device/status?state` (poll) and `POST /auth/device/claim` (CSRF-guarded, same-origin
   from the app window): when the pending entry is `completed`, `claim` sets the **session cookie on
   this response** — i.e. in the app window's own jar — exactly as the form sign-in does, honours
   *Keep me signed in* (D208) if the window asked for it, and clears the pending entry.

This browser-delivers-code / window-claims-session bridge is what makes the Electron case correct
(separate browser) and the `start.bat` case correct (new tab), with one mechanism.

### 5.4 Electron (`desktop/main.cjs`)

- Open the authorize URL in the **external** browser (`shell.openExternal`) — the existing
  `whatAPageMayOpen`/`will-navigate` guards already keep https navigations out of the app window.
- **Focus/raise** the app window when it regains focus or the poll completes, so the person lands
  back on a "Signed in as …" screen. No custom `saba-center://` protocol is registered (loopback is
  simpler and safer — §6).

### 5.5 The web gate (`app/web/src/features/account/Gate.tsx`)

- New **primary** button **"Sign in with Saba MoBeLa"** → calls `/auth/device/start`, opens the URL,
  shows a calm **"Waiting for your browser…"** state (with *Cancel* and a *having trouble? use a
  password* link), and polls `/auth/device/status`; on completion calls `/auth/device/claim` and
  enters the app.
- The existing **D207 two-step email/password/code form stays**, demoted to the fallback link, and
  is the automatic choice when there is no sign-in server reachable / offline (D115) or no server
  mode. *Keep me signed in* (D208) applies to both paths.

### 5.6 What the person sees

```
Gate:   [  Sign in with Saba MoBeLa  ]   ← primary
        ───────────────  or  ───────────────
        Sign in with a password instead      ← link → the D207 form (fallback, offline)

click → system browser opens sabamobela.com
   already signed in?  → "Allow Saba Center on THIS-PC to sign in?"  [Allow]
   not signed in?      → email + password + authenticator, then Allow
   → browser: "Signed in — return to Saba Center"  (app window was polling)
   → app: "Signed in as <name>"  → vault opens (via §2c option A), app loads.
```

> **Note (per §2b/§2c):** this picture is the *returning* sign-in — the common case. The **first**
> sign-in on a PC is the password form (it creates the vault); the browser button then becomes the
> primary path for every launch after. The gate shows the browser button as primary but routes a PC
> with no install-key vault wrap yet to the form first.

---

## 6. Approaches considered

- **A — Authorization code + PKCE + DPoP over a loopback redirect (RFC 8252). CHOSEN.** Reuses the
  live website flow wholesale; the exe already runs a local HTTP server, so the loopback listener is
  free; best UX (click → Allow → done); industry standard. All new code is in the exe.
- **B — Device Authorization Grant (RFC 8628 — show/enter a code, poll).** Scaffolding part-exists,
  but it is for apps that *cannot* host a loopback listener (TVs, headless). The exe can, so B adds a
  code to read for no benefit. Rejected.
- **C — Custom URL scheme (`saba-center://callback`).** RFC 8252 prefers loopback where available;
  custom schemes on Windows are registration-fragile and any app can claim the scheme. More code,
  weaker. Rejected.

The website having no unbound token endpoint effectively settles this on A; B and C are recorded so
the choice is legible.

---

## 7. Security properties

- **Replay-proof:** the one-time code is bound to `dpop_jkt` at authorize and spent only with a DPoP
  proof of that key at `/device/token`. A code sniffed off the loopback is useless without the
  private key, which never leaves the PC.
- **PKCE** protects the code in transit; **`state`** ties the callback to the window that started it
  and is a high-entropy secret only that window knows.
- **MFA preserved:** `tg_sell` is a team project, so the website forces the authenticator before
  consent — browser sign-in is not a way around 2FA.
- **Loopback-only redirect**, `127.0.0.1`/`[::1]`, enforced by the website.
- **Right cookie jar:** the session is claimed by the app window, never set on the external browser.
- **Consent screen** names the program, device and version, so the person authorises *this* PC.

---

## 8. What is left to the builder

- Match `center/dpop.py` exactly: `typ=dpop+jwt`, `alg=EdDSA`, `jwk` header (public OKP/Ed25519),
  `htm`/`htu`/`iat` and `ath` when a token is sent; `htu` must equal the gateway address the exe
  actually calls.
- Confirm `tg_sell` is enabled for the device flow on the website (`device.browser_project`); if not,
  enable it there (small, team-side) with a test.
- The exact DPAPI wrapper (ctypes `CryptProtectData`/`CryptUnprotectData`, `CRYPTPROTECT_UI_FORBIDDEN`).
- Tests: a fake gateway for the device flow (mirror `tests/fake_center.py`); start → callback →
  status → claim happy path; wrong/stale/replayed `state`; a refused/denied consent; DPoP proof
  accepted by a verifier built from `center/dpop.py`'s rules; offline falls back to the form;
  Electron `port.cjs` unchanged; web unit test for the gate's new states.
- Docs to update on completion: `docs/DECISIONS.md` (D185/D186 marked built, plus the DPAPI-in-Python
  divergence and the browser-delivers/window-claims bridge as sub-decisions), `todo.md`, `SESSION.md`,
  `lessons.md`, `README.md` status, and the website's `TODO.md`/`CHANGELOG.md` only if a gap is found
  there.

---

## 9. Build order (tracer-bullet slices)

1. **Install key** — `installation_key.py` + DPAPI at rest + thumbprint/JWK/`dpop_proof`, with tests.
2. **Gateway client** — `device_authorize_url` + `device_token` + proof on refresh/me/sign-out, against a fake gateway.
3. **Backend routes** — start/callback/status/claim + pending store, PC-mode only, with tests.
4. **Electron** — open external browser + focus on return.
5. **Gate UI** — primary button, waiting state, fallback link; D208 across both paths.
6. **End-to-end** against the live website on `dev`, then docs.

Each slice is independently reviewable; 1–3 are the "api part" the owner named.
