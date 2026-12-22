# Saba MoBeLa Desktop

The clients' own program (H-23, D225): a client signs in with their sabamobela.com account,
chooses a folder of account files, and sends them to the hub. Nothing of the team's program is in
it (D187) — no account is opened here, no Telegram is spoken; it checks, seals and sends.

> **Since 2026-12-22** the server this program signs in at and sends to is closed over a bill,
> with a new one planned ([`docs/OPERATIONS.md`](../docs/OPERATIONS.md) §13). Until a server
> answers again it can neither sign in nor deliver.

## What it does

1. **Sign in, in the browser** (D185). The program opens `center.sabamobela.com/api/v1/center/device/authorize`
   for the clients' project (`saba_mobela`) with a PKCE challenge and its key's thumbprint, and
   listens once on `127.0.0.1`. The person signs in on the website and approves the computer;
   the code comes back to the listener and is spent once for tokens bound to this installation's
   key (DPoP, D186). The program never sees a password.
2. **Check the folder** on this PC (`lib/scan.cjs`): each account is one `.session` file (SQLite)
   named by its number, with at most one `.json` sidecar. What the hub would refuse is shown and
   left out, before anything leaves.
3. **Seal** each account's files (`lib/seal.cjs`) to the hub's intake key — after checking that
   key's signature against the hub's signing key built into this copy. The sealed files go to an
   outbox in this Windows user's app folder, named `f00000.sealed`… — never by a number.
4. **Send** them (`lib/send.cjs`) in batches inside the hub's limits, in 4 MiB pieces, resuming
   where the hub got to after a dropped connection or a closed program; then commit, and delete
   the outbox's copy.
5. **Show** each delivery as the hub reports it: accepted, already there, refused, held — the
   refused ones by number, which only this PC knows.

## How it is kept safe

- The window runs nothing but its own page (`app://ui`): sandboxed, context-isolated, no Node, a
  content security policy that allows no connection, every permission refused, every navigation
  and new window refused. Every call to the website and the hub is made by the main process.
- The installation key and the sign-in are kept in one file encrypted by Windows for this user
  (`safeStorage`, DPAPI). Where that is not available, nothing is written.
- Refresh tokens are rotated by the website: only one refresh is ever in flight.
- A proof is dated by the server's clock, learned from each answer (D218).
- An installed copy talks only to the addresses and trusts only the key it was built with.
- The packaged program's Electron fuses are flipped (H-61, `scripts/after-pack.cjs`): no
  `ELECTRON_RUN_AS_NODE`, no `NODE_OPTIONS`, no `--inspect`, only its own `app.asar`. No source
  maps are shipped (there is no bundler; the files are the source).

## Working on it

Node 22 (on this PC: `.tools/node-v22.23.5-win-x64`).

```
npm install         # Electron, electron-builder, @electron/fuses
npm test            # the unit tests: Node alone, no Electron
npm run smoke       # the real program in Electron, against stand-ins of the hub and the gateway
npm start           # the program from the source tree
```

`npm test` needs no install and runs locally with Node alone; `.github/workflows/ci.yml` and
`deploy/ci-on-server.sh` run it in the release gate (restored in `a648b248` after the brief
`380aad73` skip). A copy run from the source tree may be pointed at a local hub and gateway with `SABA_DESKTOP_HUB`,
`SABA_DESKTOP_GATEWAY` and `SABA_DESKTOP_HUB_SIGNING_KEY`; an installed copy ignores them.

`tests/fixtures/client_app/vectors.json` (test keys only) holds a file sealed here and one sealed
by the hub's Python: both sides' tests open the other's, so the format cannot drift.

## Building the installer

The build needs the hub's public signing key — `HUB_SIGNING_PUBLIC_KEY` in the server's
`deploy/.env`, made by the deploy (43 characters; it is public):

```
SABA_HUB_SIGNING_PUBLIC_KEY=<the key> npm run dist
```

`dist/Saba-MoBeLa-Desktop-Setup-<version>.exe` is the installer. It is **not signed** until the
owner's code-signing certificate is in place (H-60): until then Windows SmartScreen warns on the
first run. Bump `version` in `package.json` for each release; the website's download page serves it.
