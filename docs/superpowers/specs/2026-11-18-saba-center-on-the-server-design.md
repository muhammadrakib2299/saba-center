# Saba Center on the server — `center.sabamobela.com` (2026-11-18)

**Status: the operator said to go ahead on 2026-11-18** — *"if the proeject is not ready to
deploy then make it ready first then deploy"* — and the decision is **D125** in
`DECISIONS.md`. **Built so far, on `dev`:** all of step 1 except S8 — the door, the count per
address, the server's pepper, the API document, and a test that tries every route as a
stranger — held by `tests/test_the_app_on_a_server.py`. **Not built yet:** S8 (the
Windows-only parts, which fail by themselves on Linux and are behind the sign-in) and steps 2
to 4. `todo.md` has the live state.

**Asked since, by the operator, and changing section 7:** *"if the user already login
sabamobela.com this site as a admin and also acces abnd permission for saba center then user
need to the full saba center in this https://center.sabamobela.com/"*. One sign-in for both
sites is wanted as the way in, not as a later nicety. It still comes after first light, so
that there is something to see, and it brings the vault question with it: a sign-in that
carries no password cannot open a vault that only a password opens.

## 1. What was asked, in the operator's words

- *"we need to deedploy this app also in server inside this https://center.sabamobela.com/ so
  firstly you deeply think and make proper plans … and then we go for step by step"*
- *"Normaly, user use the … saba-center app in their destop, but there need to download from
  center.sabamobela.com and in destop have we keep limitations and also in center.sabamobela.com
  we keep there extra features thoese are don't have the destop app"*
- *"frist we need complete the amdin portals auth both sabamobela and saba center — when compelte
  both then we will for for user portals - that's our clients portals"*
- *"super admin already login here* [sabamobela.com]*, so don't need to login
  https://center.sabamobela.com/ to acces the saba center"*
- *"so you directly depoly … saba-center this as it is have day by day we will udpate"*
- Who uses the app: **"Only my own team."**

So: this app runs on the server at `center.sabamobela.com`, for the team; it is brought up as it
stands and grown day by day; its sign-in comes first; the desktop app stays, and later gets less
than the server has.

## 2. Why "as it is" needs a few changes first

Put on the server unchanged, the app answers nobody. That is not a fault; it is what it was
built to do:

| What the code does today | Where |
|---|---|
| Lets a request through only when it comes **from this machine, addressed to this machine**. Everybody else gets the delivery routes and nothing more, and a session cookie from another machine is refused outright | `api/deps.py` (`request_allowed`, `REMOTE_ROUTES`, `require_operator`); `main.py` (`LoopbackOnly`) |
| Trusts a forwarded address only from `127.0.0.1` | `serving.py` |
| Sets its cookies `secure=False` | `api/routes/auth.py` |
| Counts wrong sign-ins per name only. The per-address count was removed on purpose until *"this app listens somewhere else"* | `services/auth.py` |
| Stops the whole server on a request that needs no sign-in, because only the PC could send it. `/health` and the API document need none either | `api/routes/window.py`, `api/routes/health.py`, `main.py` |
| Protects the vault's key with a secret kept by Windows. With no keyring — a Linux server — it falls back to a constant written in the source | `infra/secrets.py` (`NO_KEYRING_PEPPER`) |
| Shuts the vault when the last session ends, and at every restart, until a person signs in | `services/auth.py` (`_drop_token`) |
| Drives Windows itself for Account Lab, device access and the app's window | `services/softwares.py`, `device_permissions.py`, `services/window.py` |

And the documents say so on purpose: `PRODUCT.md` lists *"serving anyone but this operator, over
anything but `127.0.0.1`"* as a non-goal, and D75 says remote access is *"declined… or taken
properly, never half-taken"*. This design is the operator taking it, properly.

## 3. Goals, non-goals, anti-goals

**Goals**

1. `https://center.sabamobela.com` shows this app's sign-in, and a team member signs in there
   with their Saba MoBeLa email, password and authenticator code.
2. Signed in, every page that makes sense on a server works as it does on a PC.
3. A merge to `main` reaches the server by itself, is checked, and says which version is live.
4. A PC that runs the app today notices nothing: with the server setting absent, every rule
   above stands exactly as it is.

**Non-goals for this first step** — each is a later step, not a refusal

- One sign-in for `sabamobela.com` and `center.sabamobela.com` (section 7).
- The things only the server will have, and the desktop app's limits.
- Moving a PC's accounts and sales onto the server. It starts empty.
- Anything for clients.

**Anti-goals**

- A switch that opens the app without also closing what was safe only because nobody could
  reach it.
- The server looking like *this machine* to itself: a forwarded request counted as local.
- A vault on the server whose key rests on a constant anybody can read in the source.

## 4. Approaches

| | Way | What it trades |
|---|---|---|
| A | Build the server's pages in the website's own system and leave this app on PCs | Nothing sensitive on the server, and most of it exists there already. The operator chose it first on 18 Nov, then asked for this app itself to be deployed: it is not what he means by Saba Center on the server |
| B | A second, new web app in this repository | Rebuilds sign-in, sessions and team that exist twice already |
| **C** | **This app, on the server, with a server mode** | The whole app at once, in the look it has. It holds Telegram sessions, so its sign-in becomes the only wall, and the rules in section 2 have to change together |

**The operator chose C** (*"directly depoly … this as it is"*). What follows is the smallest
version of C that is safe to put on the internet.

## 5. Design

**One setting turns it on: `TGSELL_PUBLIC_URL`.** Unset — every PC — nothing below applies and
the app behaves as it does today. Set, the app is in *server mode*.

| # | In server mode | Why |
|---|---|---|
| S1 | **The public address reaches the app, and only signed-in people get anything.** A request addressed to the public host, arriving from the trusted proxy, is no longer refused at the door; every route that asks for a session still asks for it, and a cookie is accepted there | The door moves from *which machine* to *who* |
| S2 | **What needed no sign-in stays this machine's own.** Stopping the server, the window routes and the code-freshness route answer `127.0.0.1` only, never the proxy | They were safe because nobody else could call them. Now somebody can |
| S3 | **The proxy is trusted by its address, and nothing else is.** `TGSELL_TRUSTED_PROXY` names it (Caddy has a fixed address on the server's network). Only from it is a forwarded address believed; a request that reaches the app any other way is a stranger | One wrong setting here would make the whole internet look like one trusted machine |
| S4 | **Cookies are `Secure`.** Caddy serves HTTPS only and already sends the strict-transport header | The cookie is the session |
| S5 | **Wrong sign-ins are counted per address again**, by the address S3 establishes, beside the count per name | The code removed it *until the app listens somewhere else* |
| S6 | **An outsider reads nothing.** `/health` answers `{"status": …}` and no counts unless signed in; the API document needs a session | Today they show stock numbers to whoever asks |
| S7 | **The vault's pepper is a secret of the server**, `TGSELL_PEPPER`, generated on it and never in git. Server mode refuses to start without it | The fallback is a constant in the source |
| S8 | **Windows-only parts say so.** Account Lab, device access and the window are hidden from the rail and their routes refuse with one sentence | They act on a desktop the server does not have |
| S9 | **The sign-in is the one the app has**: email, password, authenticator code, checked by the gateway (D115). The first person to sign in on the server owns that installation, as on a PC | It works today, and the password is what opens the vault (D112) |
| S10 | **A restart shuts the vault until somebody signs in**, as on a PC. Every deploy is a restart, so after one, work waits for the next sign-in. `TGSELL_PASSPHRASE`, which opens it at start-up with nobody signed in, is refused together with server mode | Kept simple first. A vault the server opens by itself is part of section 7 |
| S11 | **A key from the public address delivers accounts and does nothing else**, as from any other device today | A key asks for no password and no code. Reaching the whole API with one from the internet would be a second door beside the sign-in |
| S12 | **Nobody signs in without the sign-in server.** The seven offline days are a PC's | On a server a password with no authenticator code would be a weaker sign-in, open whenever the gateway beside it restarts |

**Added by an independent read of this design, 2026-11-18**, each checked against the code:
S11 and S12 above (the first cut of S1 had let a key through, and the offline days would have
stood); the passphrase in S10; that S6 covers `/auth/session` too, which told anybody whether
the vault is open and how many people are in; that S8 includes *reveal in folder*, which starts
a file manager on the machine; that for the delivery routes any private address is still an
accepted name, which on a server means its neighbours — a key is still asked; and that a
stranger who knows a member's address can keep it locked out with wrong passwords, here as on
the website's own sign-in, which S5 narrows and does not end.

**Where it runs.** One container beside the website's on the same server: this app, its
interface built into the image, its data on a volume of its own (`app.db`, `vault/`, backups).
SQLite, one process, as now. Caddy sends `center.sabamobela.com` to it — except
`/api/v1/center/*`, which stays the gateway's and is passed on without the app's cookie. A test
here keeps this app from ever claiming a route under that path. The website's one page at that
address goes away.

**How it gets there.** A workflow in this repository: on a merge to `main`, the checks that run
today, then the source is sent to the server, the image built there, the container started, its
health asked from outside, and the version it reports compared with the commit. It signs in to
the server with a key of its own, for a user that can do that and nothing else — never root's
password (section 6). **That user and its key come before the first deploy**, not after: step 2
stops at *the image builds* until they exist.

**The app reaches the sign-in server at its public name.** Its own client insists on HTTPS
(`infra/center.py`), so inside the server's network that name is pointed at the proxy, and the
call goes container → proxy → gateway with the real certificate.

**What is written down.** D125, in the operator's words, replacing the non-goal in `PRODUCT.md`
and §193, and saying what D16 now allows: this app's own data on the operator's own server.

## 6. Before the app holds anything real there

The server was read on 18 Nov 2026: root signs in by password alone and that password has been
typed into chats; it refused 8,711 guesses in a week; a restart is waiting for a kernel update;
backups sit on the same disk. None of that stops the app being brought up **empty**. All of it
has to be closed before a Telegram account is connected there:

1. Deploys by SSH key; password sign-in off; root's password changed.
2. The pending restart.
3. A nightly copy of the data off the server.

Each needs the operator's yes, and the first needs him at the provider's console once.

## 7. After this step, in the order asked

1. **One sign-in for both admin sites.** Somebody signed in at `sabamobela.com` opens
   `center.sabamobela.com` and is in. It is its own design, because today the password typed
   into this app is also what opens its vault: a sign-in that brings no password needs the
   server to open the vault another way. The choice there is the operator's.
2. **What only the server has**: the desktop app's download and updates, the list of PCs,
   totals from every PC — and what the desktop app then loses.
3. **The clients' portals.**

## 8. Steps

| Step | Done when |
|---|---|
| **1 — server mode, in the app** | With the setting, the public address is answered to signed-in people and S2 to S8 hold, each with the test of its refusal written first. Without the setting, the whole suite passes untouched |
| **2 — the container and the road to it** | The image builds in CI; Caddy's change is merged in the website's repository; the workflow deploys |
| **3 — first light** | `https://center.sabamobela.com` shows the sign-in; the operator signs in and owns the installation; the recovery key is saved by him alone; the Dashboard opens |
| **4 — section 6** | Before any account is connected |

## 9. Risks

| Risk | What holds it |
|---|---|
| A forwarded request is taken for a local one | S3, with tests for a wrong proxy address, a forged header and a direct connection |
| Something that needed no sign-in is found from outside | S2 and S6, held by a test that walks every route as a stranger through the proxy |
| Telegram session files on an internet server | The operator's decision (D125). The sign-in asks a password and an authenticator code and counts wrong tries twice; section 6 comes before the first account |
| Everybody signing in through the server shares one address at the gateway, and its count of tries per address | A small team stays far below it; the app's own counts stand in front |
| After a deploy nobody signs in, and work waits | Said plainly in S10; removed by section 7, item 1 |
| A PC's behaviour changes by accident | The setting is off by default and the existing suite is the proof |

## 10. Left to the builder

- The names of the two settings and where server mode is read once.
- Whether `/health` is split in two routes or answers by caller.
- The image's layout and the workflow's steps, following the website's `bootstrap-vps` where it
  fits.

## 11. The operator's to decide

| # | Question | If nothing is said |
|---|---|---|
| 1 | Section 6: may the server be changed so, and when | The app is brought up empty and no account is connected there |
| 2 | Section 7, item 1: how the vault opens when no password is typed | Asked when that step starts |
