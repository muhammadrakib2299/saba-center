# Saba Center — the exe signs in through the browser — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Saba Center exe signs in through the person's own browser (sabamobela.com → consent →
back to the exe on `127.0.0.1`), every gateway token is bound to this installation's own key, and a
returning sign-in opens the vault with no password.

**Architecture:** The website half (HB-12: `/device/authorize`, the consent page, `/device/token`) is
live and is not touched. The exe gains (1) an Ed25519 installation key, sealed by Windows DPAPI, that
signs RFC 9449 DPoP proofs; (2) a gateway client that sends a proof on every call and picks `DPoP` or
`Bearer` per token; (3) an installation-sealed copy of the vault key — the PC twin of D129's server
copy — kept whenever the vault is open and used to open a shut vault for a person the gateway has just
vouched for; (4) a loopback flow: the window starts it, the system browser carries the code back to
the exe's own `127.0.0.1` callback, and the window claims the session. The first sign-in on a PC stays
the password form (the owner's decision, spec §2c).

**Tech Stack:** Python 3.12–3.14, FastAPI, SQLAlchemy, `cryptography` 50.0.2, `PyJWT` 2.15.1, httpx
(`MockTransport` in tests), pytest; React + TypeScript (Vite), `node --test` with type stripping;
Electron 45.

**Spec:** `docs/superpowers/specs/2026-11-23-saba-center-browser-signin-design.md` — §2b and §2c
supersede earlier lines where they differ.

## Global Constraints

- **Exe only.** No website change: `tg_sell` is already `kind="desktop"` for the device flow, and
  `/desktop/sign-in` already reads a DPoP proof (`center/routes.py:218`).
- **No new dependencies:** `cryptography==50.0.2`, `PyJWT==2.15.1`.
- **Project key** `tg_sell` (`center.PROJECT`).
- **DPoP proof:** one JWT; header `typ` = `dpop+jwt`, `alg` = `EdDSA`, `jwk` = `{"crv": "Ed25519",
  "kty": "OKP", "x": …}` (public members only); claims `htm`, `htu`, `iat`, `jti`, and `ath` only when
  a token is presented. `jti` = `secrets.token_urlsafe(18)`. `ath` = unpadded base64url(SHA-256(the
  access token)). `htu` = the exact URL requested: `f"{center.base_url()}{path}"`.
- **JWK thumbprint (RFC 7638):** unpadded base64url(SHA-256(`json.dumps(jwk, sort_keys=True,
  separators=(",", ":"))`)).
- **Scheme per token:** the access token's `cnf.jkt` claim present → `Authorization: DPoP <token>`
  plus a proof with `ath`; absent → `Authorization: Bearer <token>`. Read with `jwt.decode(token,
  options={"verify_signature": False})`; a token that is not a JWT counts as unbound.
- **`/token/refresh`:** a proof (no `ath`) and **no** `Authorization` header, on every call.
- **Redirect URI:** `http://127.0.0.1:<port>/api/v1/auth/device/callback` — the literal `127.0.0.1`,
  never `localhost`; `<port>` = `request.url.port or 80` of the request that started it.
- **PKCE as `begin_handoff`:** `state = secrets.token_urlsafe(32)`, `verifier =
  secrets.token_urlsafe(48)`, `challenge` = unpadded base64url(SHA-256(verifier)).
- **Pending device sign-ins live 15 minutes** (the website's request lives 10).
- **Install key file:** `<data_dir>/installation.key`, JSON `{"version": 1, "private": …, "secret": …,
  "sealed": bool}`, the private key and the 32-byte device secret each DPAPI-sealed and base64-encoded.
  Off Windows (CI's Linux) `dpapi` passes bytes through and says so (`dpapi.SEALS = False`).
- **Vault copy:** `SettingRow` key `vault.installation_copy` (`secrets.INSTALLATION_COPY_KEY`), holding
  the sealed key **and** `vault_marker` = SHA-256 hex of `json.dumps(SettingRow("vault.key").value,
  sort_keys=True, separators=(",", ":"))` at sealing time. Removed by *Lock the vault*; **not** by Sign
  out (the browser path re-authenticates at the website each time).
- **Device routes are a PC's only** (`pc_only`); on a server they do not exist and D128 is unchanged.
- **One backend process on a PC:** the pending store is in memory, as `_handoffs` is.
- **Web modules imported by `.test.mjs` use erasable TypeScript only** (no `enum`, no parameter
  properties) — the tests run `.ts` through Node's type stripping (`gateFace.test.mjs` imports
  `./gateFace.ts`).
- **Decision record:** **D210**.

## Review Focus

1. **A copy older than the vault** (rekeyed, or its password changed since the copy was made): a
   returning browser sign-in leaves the vault shut, removes the stale copy, and sends the person to the
   form — never unlocks with the wrong key. Tests in Task 3 and Task 4.
2. **Sessions from before this change** (unbound — e.g. yesterday's kept sign-in): `/me` and
   `/sign-out` still go as `Bearer` and succeed; refresh still succeeds carrying a proof. Test in Task 2.
3. **Consent denied, or the browser tab abandoned:** the window says why and offers the form; nothing
   is claimable; the pending entry is gone after 15 minutes. Tests in Task 4.
4. **A state the window did not start** (forged, replayed, a second click's stale one), and **a second
   claim**: nothing written, nothing returned. Tests in Task 4.
5. **The gateway unreachable at the exchange** (offline after the click): the entry fails as
   `center_unreachable`, the vault stays as it was, the window offers the form. Test in Task 4.

---

## File structure

| File | Responsibility |
|---|---|
| `app/server/infra/dpapi.py` (new) | Seal/unseal bytes with Windows DPAPI; a stated pass-through elsewhere. |
| `app/server/infra/installation_key.py` (new) | This installation's Ed25519 key and device secret at rest under DPAPI; JWK, thumbprint, proofs. |
| `app/server/infra/center.py` | `device_authorize_url`, `device_token`, `is_bound`; a proof on every call; scheme per token. |
| `app/server/infra/secrets.py` | `INSTALLATION_COPY_KEY`, `seal_for_the_installation`, `open_for_the_installation`. |
| `app/server/services/installation_vault.py` (new) | The PC twin of `server_vault.py`: keep a current copy, open a shut vault with it, drop a stale one. |
| `app/server/services/auth.py` | Device sign-in begin/finish/status/claim beside the D128 hand-off; `_finish_with` shared; `_admit_by_handoff` step 4 tries the copy; the copy kept in `_complete_login`, dropped in `lock_vault`. |
| `app/server/api/routes/auth.py`, `app/server/api/schemas.py` | The four `/auth/device/*` routes; `SessionOut.browser_sign_in_ready`. |
| `tests/fake_center.py`, `tests/conftest.py` | The fake gateway learns the device flow, JWT-shaped tokens, proofs and schemes; per-test resets. |
| `app/web/src/features/account/deviceSignIn.ts` (new), `gateFace.ts`, `Gate.tsx`, `app/web/src/api/client.ts` | Start, open the browser, poll, claim; which face the gate shows. |

---

### Task 1: The installation key and its DPoP proofs

**Files:**
- Create: `app/server/infra/dpapi.py`
- Create: `app/server/infra/installation_key.py`
- Modify: `tests/conftest.py` — in the autouse fixture `_throwaway_data_dir` (line 31), call
  `installation_key.reset_for_tests()` beside `center_service.reset_for_tests()`
- Test: `tests/test_installation_key.py`

**Interfaces:**
- Consumes: `get_settings().data_dir` (`Path`).
- Produces:
  - `dpapi.SEALS: bool`; `dpapi.protect(data: bytes) -> bytes`; `dpapi.unprotect(blob: bytes) -> bytes`
    (raises `dpapi.DpapiError` for a blob this Windows user cannot open)
  - `installation_key.public_jwk() -> dict[str, str]`
  - `installation_key.thumbprint() -> str`
  - `installation_key.dpop_proof(*, htm: str, htu: str, access_token: str | None = None) -> str`
  - `installation_key.device_secret() -> bytes` (32 bytes)
  - `installation_key.reset_for_tests() -> None` (forgets the in-memory copy only)

- [ ] **Step 1: Write the failing tests** in `tests/test_installation_key.py` (helper `b64url(b) =
  base64.urlsafe_b64encode(b).rstrip(b"=").decode()`):

```python
def test_the_key_is_made_once_and_kept():
    first = installation_key.thumbprint()
    installation_key.reset_for_tests()
    assert installation_key.thumbprint() == first
    assert (get_settings().data_dir / "installation.key").exists()

def test_the_thumbprint_is_rfc_7638():
    jwk = installation_key.public_jwk()
    assert jwk.keys() == {"crv", "kty", "x"} and (jwk["kty"], jwk["crv"]) == ("OKP", "Ed25519")
    canonical = json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode()
    assert installation_key.thumbprint() == b64url(hashlib.sha256(canonical).digest())

def test_a_proof_carries_what_the_gateway_requires():
    htu = "https://center.sabamobela.com/api/v1/center/device/token"
    proof = installation_key.dpop_proof(htm="POST", htu=htu)
    header = jwt.get_unverified_header(proof)
    assert header["typ"] == "dpop+jwt" and header["alg"] == "EdDSA"
    assert header["jwk"] == installation_key.public_jwk()
    claims = jwt.decode(proof, jwt.PyJWK(header["jwk"]).key, algorithms=["EdDSA"])
    assert claims["htm"] == "POST" and claims["htu"] == htu
    assert 16 <= len(claims["jti"]) <= 128 and abs(claims["iat"] - time.time()) < 5
    assert "ath" not in claims

def test_ath_is_the_hash_of_the_token_it_travels_with():
    proof = installation_key.dpop_proof(htm="GET", htu="https://x/api/v1/center/me", access_token="a.b.c")
    claims = jwt.decode(proof, options={"verify_signature": False})
    assert claims["ath"] == b64url(hashlib.sha256(b"a.b.c").digest())

def test_every_proof_has_its_own_jti():
    jtis = {jwt.decode(installation_key.dpop_proof(htm="GET", htu="https://x/me"),
                       options={"verify_signature": False})["jti"] for _ in range(3)}
    assert len(jtis) == 3

def test_the_device_secret_is_32_bytes_and_kept():
    secret = installation_key.device_secret()
    installation_key.reset_for_tests()
    assert len(secret) == 32 and installation_key.device_secret() == secret

def test_a_key_file_this_pc_cannot_open_is_set_aside_and_replaced(monkeypatch):
    first = installation_key.thumbprint()
    installation_key.reset_for_tests()
    monkeypatch.setattr(dpapi, "unprotect", _raise(dpapi.DpapiError("another user")))
    assert installation_key.thumbprint() != first
    assert list(get_settings().data_dir.glob("installation.key.unreadable-*"))

@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows'")
def test_on_windows_the_file_holds_no_key_in_the_clear():
    installation_key.thumbprint()
    stored = json.loads((get_settings().data_dir / "installation.key").read_text())
    assert dpapi.SEALS and stored["sealed"] is True
    assert len(base64.b64decode(stored["private"])) > 32   # a DPAPI blob, not the raw 32 bytes
```

  (`_raise(exc)` returns a function that raises `exc` whatever it is given. The replacement test's
  `monkeypatch` must leave `dpapi.protect` working, so the new key is written.)

- [ ] **Step 2: Run to see them fail**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_installation_key.py -v`
  Expected: FAIL — `ModuleNotFoundError: No module named 'app.server.infra.installation_key'`

- [ ] **Step 3: Implement `app/server/infra/dpapi.py`.** On `sys.platform == "win32"`:
  `crypt32.CryptProtectData` / `CryptUnprotectData` through `ctypes`, flag `CRYPTPROTECT_UI_FORBIDDEN
  = 0x1`, no entropy, per-user scope, output freed with `kernel32.LocalFree`; failure raises
  `DpapiError`. Elsewhere `SEALS = False` and both functions return their input. The plumbing:

```python
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

def _through(fn, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not fn(ctypes.byref(src), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise DpapiError(ctypes.FormatError())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)
```

- [ ] **Step 4: Implement `app/server/infra/installation_key.py`.** Load `<data_dir>/installation.key`
  once per process (module cache + `threading.Lock`); absent → make `Ed25519PrivateKey.generate()` and
  `secrets.token_bytes(32)`, write the JSON of the Global Constraints atomically (temp file in the same
  folder + `os.replace`). A file `dpapi.unprotect` refuses → rename it to
  `installation.key.unreadable-<UTC yyyymmddTHHMMSS>`, log `installation_key.replaced`, make a new one.
  Proofs: `jwt.encode(claims, private_key, algorithm="EdDSA", headers={"typ": "dpop+jwt", "jwk":
  public_jwk()})`, `iat = int(time.time())`.

- [ ] **Step 5: Add the reset to `tests/conftest.py`** (Files above).

- [ ] **Step 6: Run to see them pass**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_installation_key.py -v`
  Expected: PASS (8 passed on Windows; 7 passed, 1 skipped elsewhere)

- [ ] **Step 7: Commit**

```bash
git add app/server/infra/dpapi.py app/server/infra/installation_key.py tests/test_installation_key.py tests/conftest.py
git commit -m "feat(desktop): this installation's own key, sealed by Windows, signs DPoP proofs (D210, D186)"
```

---

### Task 2: The gateway client proves the key on every call

**Files:**
- Modify: `app/server/infra/center.py` — `sign_in` (:239), `refresh` (:322), `me` (:336), `sign_out`
  (:349); add `device_authorize_url`, `device_token`, `is_bound`
- Modify: `tests/fake_center.py`
- Test: `tests/test_the_gateway_client_binds_every_call.py`

**Interfaces:**
- Consumes: Task 1 `installation_key.dpop_proof`, `installation_key.thumbprint`.
- Produces:
  - `center.device_authorize_url(*, state: str, challenge: str, redirect_uri: str, device: Device) -> str`
    — `f"{base_url()}/device/authorize?" + urlencode({"project": PROJECT, "state", "code_challenge",
    "dpop_jkt": thumbprint(), "redirect_uri", "device_name", "platform", "client_version"})`,
    `device_name` left out when `None`; `platform` / `client_version` from `device.platform` /
    `device.version`.
  - `center.device_token(*, code: str, verifier: str, redirect_uri: str, device: Device) -> SignedIn`
    — `POST /device/token`, JSON `{"project": PROJECT, "code", "code_verifier": verifier,
    "redirect_uri", "device": _device(device)}`, header `DPoP`; answer and refusals built exactly as
    `exchange` builds them.
  - `center.is_bound(access_token: str) -> bool`
  - `sign_in`, `refresh`, `me`, `sign_out` keep their signatures; the proof and scheme are inside.
  - `FakeCenter.device_code(email: str, challenge: str, *, redirect_uri: str, jkt: str, project: str
    = "tg_sell") -> str`; `FakeCenter.unbound_session(email: str) -> center.Tokens` (a live session made
    with no proof, as every session was before D210); `FakeCenter.last_request(path: str) ->
    httpx.Request` (the transport keeps every request it was given); access tokens
    JWT-shaped — `jwt.encode({"sid": …} | ({"cnf": {"jkt": jkt}} if bound else {}), "fake-center",
    algorithm="HS256")`, bound when the call that made the session carried a proof; `_bearer`
    generalised to `_authorized(request)`, which refuses a bound token as `Bearer` and an unbound one as
    `DPoP` with `401 INVALID_TOKEN` (as `center/auth.py:46–65`); `/device/token` checks the code, the
    verifier against its challenge, the `redirect_uri`, and that the proof's `jwk` thumbprint equals the
    code's `jkt`.

- [ ] **Step 1: Write the failing tests** (`fake` = a `FakeCenter` wired with
  `center.use_transport_for_tests(fake.transport())`, with member `E` / password `P` made by
  `fake.member(E, P)`; `D = center.Device(reference="test-pc", name="TEST-PC", platform="windows",
  architecture="x64")`; `V = "v" * 64`; `R = "http://127.0.0.1:8765/api/v1/auth/device/callback"`;
  `_claims(proof) = jwt.decode(proof, options={"verify_signature": False})`; `_bound_tokens(fake)` =
  `center.device_token(code=fake.device_code(E, challenge_of(V), redirect_uri=R,
  jkt=installation_key.thumbprint()), verifier=V, redirect_uri=R, device=D).tokens`; `challenge_of`
  from `tests/fake_center.py`):

```python
def test_a_form_sign_in_carries_a_proof_without_ath(fake):
    center.sign_in(email=E, password=P, code=fake.code(E), device=D)
    claims = _claims(fake.last_request("/desktop/sign-in").headers["dpop"])
    assert claims["htm"] == "POST" and claims["htu"] == center.base_url() + "/desktop/sign-in"
    assert "ath" not in claims

def test_a_device_code_is_spent_with_the_key_it_was_issued_to(fake):
    code = fake.device_code(E, challenge_of(V), redirect_uri=R, jkt=installation_key.thumbprint())
    answer = center.device_token(code=code, verifier=V, redirect_uri=R, device=D)
    assert answer.member.email == E and center.is_bound(answer.tokens.access_token)

def test_a_device_code_issued_to_another_key_is_refused(fake):
    code = fake.device_code(E, challenge_of(V), redirect_uri=R, jkt="another-installation")
    with pytest.raises(center.CenterRefusal):
        center.device_token(code=code, verifier=V, redirect_uri=R, device=D)

def test_refresh_carries_a_proof_and_no_authorization(fake):
    tokens = _bound_tokens(fake)
    center.refresh(tokens.refresh_token)
    sent = fake.last_request("/token/refresh")
    assert "authorization" not in sent.headers and "ath" not in _claims(sent.headers["dpop"])

def test_me_and_sign_out_go_as_dpop_with_ath_for_a_bound_token(fake):
    token = _bound_tokens(fake).access_token
    center.me(token)
    center.sign_out(token)
    for path in ("/me", "/sign-out"):
        sent = fake.last_request(path)
        assert sent.headers["authorization"] == f"DPoP {token}"
        assert _claims(sent.headers["dpop"])["ath"] == b64url(hashlib.sha256(token.encode()).digest())

def test_an_unbound_token_still_goes_as_bearer(fake):          # Review Focus 2
    old = fake.unbound_session(E)                                # a center.Tokens
    assert center.me(old.access_token).email == E
    assert fake.last_request("/me").headers["authorization"] == f"Bearer {old.access_token}"
    assert center.refresh(old.refresh_token).access_token          # a proof sent binds nothing

def test_the_authorize_url_names_this_key_and_the_loopback():
    url = center.device_authorize_url(state="s" * 43, challenge="c" * 43, redirect_uri=R, device=D)
    parts, query = urlsplit(url), parse_qs(urlsplit(url).query)
    assert parts.path.endswith("/api/v1/center/device/authorize")
    assert query["project"] == ["tg_sell"] and query["dpop_jkt"] == [installation_key.thumbprint()]
    assert query["redirect_uri"] == [R]
```

- [ ] **Step 2: Run to see them fail**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_the_gateway_client_binds_every_call.py -v`
  Expected: FAIL — `AttributeError: module 'app.server.infra.center' has no attribute 'device_token'`

- [ ] **Step 3: Extend `tests/fake_center.py`** as the Produces block says; every existing route keeps
  its behaviour for a call with no proof.

- [ ] **Step 4: Implement the client changes in `app/server/infra/center.py`.** Two private helpers:
  `_proof_header(method: str, path: str, *, access_token: str | None = None) -> dict[str, str]`
  (`{"DPoP": dpop_proof(htm=method, htu=f"{base_url()}{path}", access_token=…)}`) and
  `_authorization(method: str, path: str, access_token: str) -> dict[str, str]` (DPoP scheme + proof
  with `ath` when `is_bound`, else `Bearer` and no proof). `sign_in`, `device_token`, `refresh` send
  `_proof_header`; `me`, `sign_out` send `_authorization`.

- [ ] **Step 5: Run the new tests, then the whole suite** (every sign-in now carries a proof)

  Run: `.venv/Scripts/python.exe -m pytest tests/test_the_gateway_client_binds_every_call.py -v`
  Expected: PASS (7 passed)
  Run: `.venv/Scripts/python.exe -m pytest -q`
  Expected: all pass (the hub's PostgreSQL tests skip without `SABA_HUB_TEST_DATABASE_URL`)

- [ ] **Step 6: Commit**

```bash
git add app/server/infra/center.py tests/fake_center.py tests/test_the_gateway_client_binds_every_call.py
git commit -m "feat(center): every call to the sign-in server proves this installation's key; DPoP or Bearer per token (D210)"
```

---

### Task 3: An installation copy of the vault key

**Files:**
- Modify: `app/server/infra/secrets.py` — beside `SERVER_COPY_KEY` (:409) and `seal_for_the_server`
  (:430)
- Create: `app/server/services/installation_vault.py`
- Modify: `tests/conftest.py` — `installation_vault.reset_for_tests()` in `_throwaway_data_dir`
- Test: `tests/test_the_installation_copy_of_the_vault_key.py`

**Interfaces:**
- Consumes: Task 1 `installation_key.device_secret()`; `secret_box` (`unlock`, `lock`, `unlocked`,
  `key_to_wrap`); `SettingRow`; `SETTINGS_KEY` (`"vault.key"`).
- Produces:
  - `secrets.INSTALLATION_COPY_KEY = "vault.installation_copy"`
  - `secrets.seal_for_the_installation(dek: bytes) -> dict` / `secrets.open_for_the_installation(copy:
    dict) -> bytes | None` — AES-GCM under KEK = HKDF-SHA256(`device_secret()`, salt `None`, info
    `b"saba-center installation copy of the vault key"`, length 32), a fresh 12-byte nonce, the same
    dict shape `seal_for_the_server` returns (it has a `ciphertext` member); `None` for a copy this
    installation's secret does not open.
  - `installation_vault.wanted() -> bool` — `not get_settings().server_mode`
  - `installation_vault.vault_marker(session) -> str | None`
  - `installation_vault.keep(session) -> bool` — as `server_vault.keep` (:71): while wanted and open,
    write `seal_for_the_installation(secret_box.key_to_wrap()) | {"vault_marker": …, "written_at": …}`
    unless the copy there is current (opens to the key in memory **and** carries today's marker); audit
    `vault.installation_copy_written`; `True` when written.
  - `installation_vault.ready(session) -> bool` — wanted, a copy present, its marker today's, and it
    opens.
  - `installation_vault.open_for(session, *, whom: str) -> bool` — as `server_vault.open_for` (:105):
    `True` when already open; `False` unwanted or no copy; a copy with another marker or one that does
    not open is **removed** (audit `vault.installation_copy_removed`, `{"reason": "stale" |
    "unreadable"}`) and `False`; else `secret_box.unlock(dek)`, audit `vault.unlocked` `{"with":
    "installation_copy", "for": whom[:120]}`, `rearm_vault_jobs(session)`, `True`.
  - `installation_vault.forget(session, *, reason: str) -> bool`
  - `installation_vault.reset_for_tests() -> None`

- [ ] **Step 1: Write the failing tests** (the vault set up with `auth.setup(db, "the owner's
  passphrase")`, which leaves it open; `db` = the database session fixture the vault tests in
  `tests/test_a_kept_sign_in_comes_back_with_the_pin.py` use):

```python
def test_a_copy_kept_with_the_vault_open_opens_it_again(db):
    assert installation_vault.keep(db)
    secret_box.lock()
    assert installation_vault.ready(db)
    assert installation_vault.open_for(db, whom="owner@example.com") and secret_box.unlocked

def test_nothing_is_kept_with_the_vault_shut(db):
    secret_box.lock()
    assert not installation_vault.keep(db) and not installation_vault.ready(db)

def test_a_current_copy_is_not_written_again(db):
    assert installation_vault.keep(db) and not installation_vault.keep(db)

def test_a_copy_older_than_the_vault_opens_nothing_and_is_removed(db):      # Review Focus 1
    installation_vault.keep(db)
    row = db.get(SettingRow, SETTINGS_KEY)
    row.value = secrets.under_a_new_passphrase(
        WrappedKey.from_dict(row.value), secret_box.key_to_wrap(), "a new passphrase").to_dict()
    secret_box.lock()
    assert not installation_vault.ready(db)
    assert not installation_vault.open_for(db, whom="o") and not secret_box.unlocked
    assert db.get(SettingRow, INSTALLATION_COPY_KEY) is None

def test_a_copy_from_another_installation_opens_nothing(db):
    installation_vault.keep(db)
    secret_box.lock()
    (get_settings().data_dir / "installation.key").unlink()
    installation_key.reset_for_tests()                         # a new device secret
    assert not installation_vault.open_for(db, whom="o") and not secret_box.unlocked

def test_a_server_keeps_no_installation_copy(db, server):  # `server` as tests/test_the_app_on_a_server.py:55
    assert not installation_vault.keep(db) and not installation_vault.ready(db)
```

- [ ] **Step 2: Run to see them fail**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_the_installation_copy_of_the_vault_key.py -v`
  Expected: FAIL — `ModuleNotFoundError: No module named 'app.server.services.installation_vault'`

- [ ] **Step 3: Implement the two sealing functions in `secrets.py`**, then
  **`installation_vault.py`** after `server_vault.py`'s shape (its module docstring states the trade, as
  D129's does: whoever controls this Windows user and the data folder opens the vault through a
  browser sign-in the website accepted — without the password).

- [ ] **Step 4: Run to see them pass**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_the_installation_copy_of_the_vault_key.py -v`
  Expected: PASS (6 passed)

- [ ] **Step 5: Commit**

```bash
git add app/server/infra/secrets.py app/server/services/installation_vault.py tests/test_the_installation_copy_of_the_vault_key.py tests/conftest.py
git commit -m "feat(vault): a copy of the vault key sealed to this installation, dropped when the vault changes (D210)"
```

---

### Task 4: The device sign-in, beside the hand-off

**Files:**
- Modify: `app/server/services/auth.py` — `finish_handoff` (:1816) split into a verifier lookup and a
  shared `_finish_with`; `_admit_by_handoff` (:1874) step 4 and a `via` parameter; `_complete_login`
  (:835) keeps the copy; `lock_vault` (:1989) forgets it; new device sign-in functions beside
  `begin_handoff` (:1707)
- Modify: `tests/conftest.py` — clear the device store (`auth.reset_device_sign_ins_for_tests()`)
- Test: `tests/test_a_desktop_signs_in_through_the_browser.py` (service half)

**Interfaces:**
- Consumes: Task 2 `gateway.device_authorize_url`, `gateway.device_token`; Task 3
  `installation_vault.keep`, `ready`, `open_for`, `forget`.
- Produces (in `app/server/services/auth.py`):
  - `DEVICE_SIGN_IN_TTL = timedelta(minutes=15)`
  - `@dataclass(frozen=True) class DeviceSignInStarted: state: str; authorize_url: str`
  - `@dataclass(frozen=True) class DeviceSignInClaim: token: str; kept_token: str | None`
  - `begin_device_sign_in(session, *, redirect_uri: str, keep: bool) -> DeviceSignInStarted` — raises
    `HandOffStopped("new_installation")` when `not is_initialised(session)`;
    `HandOffStopped("password_first")` when the vault is shut and `not installation_vault.ready(session)`;
    `HandOffStopped("unreachable")` when `gateway.base_url()` refuses. Stores the verifier,
    `redirect_uri`, `keep` and `utcnow()` under the state.
  - `finish_device_sign_in(session, *, state: str, code: str, error: str, client_ip: str, user_agent:
    str) -> None` — never raises to its caller: the outcome is written on the entry — `completed` with
    the session token (and, when `keep`, `kept_sign_ins.keep(session, user, ip=…, user_agent=…)`'s
    token), or `failed` with the gate's reason (`HandOffStopped.reason`). An unknown, used or expired
    state writes nothing (logged `auth.device_sign_in_unknown_state`).
  - `device_sign_in_status(state: str) -> tuple[Literal["waiting", "completed", "failed", "unknown"],
    str | None]`
  - `claim_device_sign_in(state: str) -> DeviceSignInClaim | None` — once.
  - `reset_device_sign_ins_for_tests() -> None`
  - `_finish_with(session, *, exchange: Callable[[], gateway.SignedIn], code: str, error: str,
    client_ip: str, user_agent: str, via: str) -> str` — the body of `finish_handoff` from the `error`
    check on (address lock check stays first in both); `finish_handoff` = state/cookie verifier lookup +
    `_finish_with(exchange=lambda: gateway.exchange(…), via="handoff")`.
  - `_admit_by_handoff(…, via: str = "handoff")` — step 4 reads `not secret_box.unlocked and not
    server_vault.open_for(…) and not installation_vault.open_for(session, whom=…)`; the session is
    written down as `via` (`"browser"` for the device path).
  - `_complete_login`: after the session is made, `installation_vault.keep(session)` — so the form's
    first sign-in lays the copy down.
  - `lock_vault`: `installation_vault.forget(session, reason="vault_locked")` beside
    `kept_sign_ins.forget_everybody` (:1999).

- [ ] **Step 1: Write the failing tests** (`fake` as Task 2; `R` as Task 2; `start(keep=False)` =
  `auth.begin_device_sign_in(db, redirect_uri=R, keep=keep)`; `approve(started)` = `fake.device_code(OWNER,
  parse_qs(urlsplit(started.authorize_url).query)["code_challenge"][0], redirect_uri=R,
  jkt=installation_key.thumbprint())`; `come_back(state, code="", error="")` =
  `auth.finish_device_sign_in(db, state=state, code=code, error=error, client_ip="127.0.0.1",
  user_agent="test")`; `OWNER = "owner@example.test"` (the default of `sign_in_as_the_owner`,
  `tests/fake_center.py:337`); `client` and `csrf` as Task 5 makes them;
  `signed_in_on_the_form_then_out()` = `sign_in_as_the_owner(client, fake, csrf)` then
  `client.post("/api/v1/auth/logout", headers=csrf)` — the last session ends, so the vault shuts and
  the installation copy stays):

```python
def test_the_first_sign_in_on_a_pc_is_the_password(fake, db):
    with pytest.raises(auth.HandOffStopped) as stopped:
        start()
    assert stopped.value.reason == "new_installation"

def test_the_form_sign_in_lays_the_copy_down(fake, db):
    signed_in_on_the_form_then_out()
    assert installation_vault.ready(db)

def test_a_returning_sign_in_through_the_browser_opens_the_vault(fake, db):
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state) == ("completed", None)
    claim = auth.claim_device_sign_in(started.state)
    assert claim is not None and claim.token and secret_box.unlocked
    assert auth.claim_device_sign_in(started.state) is None            # Review Focus 4

def test_keep_me_signed_in_holds_through_the_browser(fake, db):
    signed_in_on_the_form_then_out()
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert auth.claim_device_sign_in(started.state).kept_token

def test_consent_denied_fails_and_claims_nothing(fake, db):              # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, error="access_denied")
    assert auth.device_sign_in_status(started.state)[0] == "failed"
    assert auth.claim_device_sign_in(started.state) is None and not secret_box.unlocked

def test_a_state_this_pc_did_not_start_writes_nothing(fake, db):         # Review Focus 4
    come_back("x" * 43, code="whatever")
    assert auth.device_sign_in_status("x" * 43) == ("unknown", None)

def test_a_pending_sign_in_is_gone_after_fifteen_minutes(fake, db, monkeypatch):   # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state) == ("unknown", None)

def test_the_sign_in_server_unreachable_at_the_exchange_fails_cleanly(fake, db):   # Review Focus 5
    signed_in_on_the_form_then_out()
    started = start()
    code = approve(started)
    fake.reachable = False          # FakeCenter._handle then raises httpx.ConnectError
    come_back(started.state, code=code)
    assert auth.device_sign_in_status(started.state) == ("failed", "center_unreachable")
    assert not secret_box.unlocked

def test_a_copy_older_than_the_vault_asks_for_the_password_first(fake, db):      # Review Focus 1
    signed_in_on_the_form_then_out()
    row = db.get(SettingRow, SETTINGS_KEY)
    row.value = {**row.value, "rewrapped": True}      # the vault record changed since the copy
    with pytest.raises(auth.HandOffStopped) as stopped:
        start()
    assert stopped.value.reason == "password_first"

def test_lock_the_vault_drops_the_copy(fake, db):
    signed_in_on_the_form_then_out()
    auth.lock_vault(db, actor="owner")
    assert not installation_vault.ready(db)
```

- [ ] **Step 2: Run to see them fail**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_a_desktop_signs_in_through_the_browser.py -v`
  Expected: FAIL — `AttributeError: module 'app.server.services.auth' has no attribute 'begin_device_sign_in'`

- [ ] **Step 3: Implement the Produces block in `services/auth.py`.** The store mirrors `_handoffs`
  (:274) and is swept by age with `utcnow()` on every read, so the monkeypatched clock governs it.
  `finish_device_sign_in` takes the verifier **and spends the state** before anything else, then
  `_finish_with(exchange=lambda: gateway.device_token(code=code, verifier=verifier,
  redirect_uri=entry.redirect_uri, device=center.device(session)), via="browser")`; it catches
  `HandOffStopped` into `failed`.

- [ ] **Step 4: Run the new tests, then the whole suite** (`finish_handoff` was refactored)

  Run: `.venv/Scripts/python.exe -m pytest tests/test_a_desktop_signs_in_through_the_browser.py -v`
  Expected: PASS (10 passed)
  Run: `.venv/Scripts/python.exe -m pytest -q`
  Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add app/server/services/auth.py tests/test_a_desktop_signs_in_through_the_browser.py tests/conftest.py
git commit -m "feat(auth): a returning sign-in through the browser opens the vault with this installation's copy (D210, D185)"
```

---

### Task 5: The four routes, and what the gate is told

**Files:**
- Modify: `app/server/api/routes/auth.py` — beside `/handoff/start` (:377); import `ConflictError`
  beside `NotFoundError` (:33)
- Modify: `app/server/api/schemas.py` — `SessionOut` and four small models
- Test: `tests/test_a_desktop_signs_in_through_the_browser.py` (route half)

**Interfaces:**
- Consumes: Task 4's functions; `_set_cookie`, `_settle_kept`, `_state`, `_guard_csrf`, `pc_only`.
- Produces:
  - `DeviceStartIn{keep: bool = False}`, `DeviceStartOut{state: str, authorize_url: str}`,
    `DeviceStatusOut{status: Literal["waiting", "completed", "failed", "unknown"], reason: str | None}`,
    `DeviceClaimIn{state: str}`
  - `POST /api/v1/auth/device/start` — `pc_only`, `_guard_csrf`; `redirect_uri =
    f"http://127.0.0.1:{request.url.port or 80}{request.app.url_path_for('device_callback')}"`;
    `HandOffStopped` → `ConflictError("Browser sign-in is not available here yet.",
    code="auth.browser_sign_in_unavailable", details={"reason": stopped.reason})`.
  - `GET /api/v1/auth/device/callback` (route name `device_callback`) — `pc_only`, **no CSRF** (a
    navigation from the system browser); query `code`, `state`, `error`; `HTMLResponse`, **no cookie**,
    `Cache-Control: no-store`, `Referrer-Policy: no-referrer`; completed → the page reads "You're signed
    in to Saba Center. You can close this tab and go back to the app."; anything else → "Saba Center
    could not sign you in from here. Go back to the app to try again." No script, no external resource.
  - `GET /api/v1/auth/device/status?state=` — `pc_only` → `DeviceStatusOut`.
  - `POST /api/v1/auth/device/claim` — `pc_only`, `_guard_csrf`; `None` →
    `ConflictError("That sign-in is not waiting here.", code="auth.browser_sign_in_not_waiting")`;
    else `_set_cookie(response, claim.token)`, `_settle_kept(request, response, claim.kept_token)`,
    return `_state(session, request, token=claim.token)`.
  - `SessionOut.browser_sign_in_ready: bool = False`, set in `_state`: `not server_mode and
    is_initialised(session) and (secret_box.unlocked or installation_vault.ready(session))`.

- [ ] **Step 1: Write the failing tests** (`client = TestClient(create_app(),
  base_url="http://127.0.0.1:8765")` and `csrf = {"X-Requested-With": "tg-sell"}`, as
  `tests/test_a_sign_in_asks_for_the_code_second.py:32,58` make them; `_started_and_approved(client,
  fake)` = after `signed_in_on_the_form_then_out()`, `started = client.post("/api/v1/auth/device/start",
  json={}, headers=csrf).json()` and `code = fake.device_code(OWNER,
  parse_qs(urlsplit(started["authorize_url"]).query)["code_challenge"][0], redirect_uri=R,
  jkt=installation_key.thumbprint())`, returning `(started, code)`; `server_client` = the same client
  under the `server` fixture of `tests/test_the_app_on_a_server.py:55`):

```python
def test_start_sends_the_browser_back_to_127_0_0_1_never_localhost(client, fake):
    signed_in_on_the_form_then_out()
    answer = client.post("/api/v1/auth/device/start", json={"keep": False}, headers=csrf).json()
    back = parse_qs(urlsplit(answer["authorize_url"]).query)["redirect_uri"][0]
    assert back == "http://127.0.0.1:8765/api/v1/auth/device/callback"

def test_start_on_a_new_installation_says_why(client, fake):
    r = client.post("/api/v1/auth/device/start", json={}, headers=csrf)
    assert r.status_code == 409 and r.json()["code"] == "auth.browser_sign_in_unavailable"

def test_the_callback_sets_no_cookie_and_says_to_go_back(client, fake):
    started, code = _started_and_approved(client, fake)
    r = client.get("/api/v1/auth/device/callback", params={"state": started["state"], "code": code})
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert r.headers["cache-control"] == "no-store" and "close this tab" in r.text

def test_the_window_claims_the_session_once(client, fake):
    started, code = _started_and_approved(client, fake)
    client.get("/api/v1/auth/device/callback", params={"state": started["state"], "code": code})
    assert client.get("/api/v1/auth/device/status", params={"state": started["state"]}).json()["status"] == "completed"
    first = client.post("/api/v1/auth/device/claim", json={"state": started["state"]}, headers=csrf)
    assert first.status_code == 200 and SESSION_COOKIE in first.cookies and first.json()["authenticated"]
    again = client.post("/api/v1/auth/device/claim", json={"state": started["state"]}, headers=csrf)
    assert again.status_code == 409

def test_the_session_says_when_browser_sign_in_is_ready(client, fake):
    assert client.get("/api/v1/auth/session").json()["browser_sign_in_ready"] is False
    signed_in_on_the_form_then_out()
    assert client.get("/api/v1/auth/session").json()["browser_sign_in_ready"] is True

def test_there_are_no_device_routes_on_a_server(server_client):
    for method, path in (("POST", "/api/v1/auth/device/start"), ("GET", "/api/v1/auth/device/callback"),
                         ("GET", "/api/v1/auth/device/status"), ("POST", "/api/v1/auth/device/claim")):
        assert server_client.request(method, path).status_code == 404
```

- [ ] **Step 2: Run to see them fail**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_a_desktop_signs_in_through_the_browser.py -v`
  Expected: the six new tests FAIL with `404` on `/api/v1/auth/device/start`

- [ ] **Step 3: Implement the routes and schemas** (Produces block).

- [ ] **Step 4: Run to see them pass**

  Run: `.venv/Scripts/python.exe -m pytest tests/test_a_desktop_signs_in_through_the_browser.py -v`
  Expected: PASS (16 passed)

- [ ] **Step 5: Commit**

```bash
git add app/server/api/routes/auth.py app/server/api/schemas.py tests/test_a_desktop_signs_in_through_the_browser.py
git commit -m "feat(auth): /auth/device/start, callback, status and claim -- the browser brings the code, the window takes the session (D210)"
```

---

### Task 6: The gate — one button, a wait, a way back to the form

**Files:**
- Create: `app/web/src/features/account/deviceSignIn.ts`
- Create: `app/web/src/features/account/deviceSignIn.test.mjs`
- Modify: `app/web/src/features/account/gateFace.ts`, `gateFace.test.mjs`
- Modify: `app/web/src/api/client.ts`
- Modify: `app/web/src/features/account/Gate.tsx`

**Interfaces:**
- Consumes: Task 5's routes and `SessionOut.browser_sign_in_ready`.
- Produces:
  - `deviceSignIn.ts`: `POLL_INTERVAL_MS = 1500`; `POLL_TIMEOUT_MS = 15 * 60 * 1000`;
    `type DeviceStatus = { status: "waiting" | "completed" | "failed" | "unknown"; reason: string | null }`;
    `pollUntilSettled(status: (state: string) => Promise<DeviceStatus>, state: string, opts: {
    intervalMs: number; timeoutMs: number; signal?: AbortSignal; sleep?: (ms: number) => Promise<void>;
    now?: () => number }): Promise<{ outcome: "completed" | "failed" | "timeout" | "cancelled"; reason:
    string | null }>` — `unknown` settles `failed` with reason `"expired"`; `deviceSignInMessage(reason:
    string | null): string` (the words below).
  - `client.ts`: `api.deviceStart(keep: boolean)`, `api.deviceStatus(state: string)`,
    `api.deviceClaim(state: string)` — following the file's own auth calls (the CSRF header as
    `/auth/login` sends it).
  - `gateFace.ts`: the signed-out face is `"browser"` when `browser_sign_in_ready`, otherwise the form
    as today.

- [ ] **Step 1: Write the failing tests**

```js
// deviceSignIn.test.mjs
import { pollUntilSettled, deviceSignInMessage } from "./deviceSignIn.ts";
const replies = (...xs) => { let i = 0; return async () => xs[Math.min(i++, xs.length - 1)]; };
const fast = { intervalMs: 1, timeoutMs: 1000, sleep: async () => {} };

test("settles completed when the app says so", async () => {
  const r = await pollUntilSettled(replies({status: "waiting", reason: null}, {status: "completed", reason: null}), "s", fast);
  assert.deepEqual(r, { outcome: "completed", reason: null });
});
test("a failure settles failed with its reason", async () => {
  const r = await pollUntilSettled(replies({status: "failed", reason: "access_denied"}), "s", fast);
  assert.deepEqual(r, { outcome: "failed", reason: "access_denied" });
});
test("unknown settles failed as expired", async () => {
  assert.equal((await pollUntilSettled(replies({status: "unknown", reason: null}), "s", fast)).reason, "expired");
});
test("gives up at the timeout", async () => {
  let t = 0;
  const r = await pollUntilSettled(replies({status: "waiting", reason: null}), "s",
    { intervalMs: 10, timeoutMs: 50, sleep: async (ms) => { t += ms; }, now: () => t });
  assert.equal(r.outcome, "timeout");
});
test("an abort settles cancelled and stops asking", async () => {
  const c = new AbortController(); let asked = 0;
  const status = async () => { asked++; if (asked === 2) c.abort(); return { status: "waiting", reason: null }; };
  const r = await pollUntilSettled(status, "s", { ...fast, signal: c.signal });
  assert.equal(r.outcome, "cancelled"); assert.equal(asked, 2);
});
test("each reason reads as words", () => {
  assert.equal(deviceSignInMessage("access_denied"), "Sign-in was declined in the browser.");
  assert.equal(deviceSignInMessage("password_first"), "The first sign-in on this PC uses your password.");
});
```

  Add to `gateFace.test.mjs`: `"a PC ready for browser sign-in shows the browser face"` (`{...signedOut,
  browser_sign_in_ready: true}` → `"browser"`) and `"a PC not ready shows the form"`.

- [ ] **Step 2: Run to see them fail**

  Run: `cd app/web && npm test`
  Expected: FAIL — `Cannot find module './deviceSignIn.ts'`

- [ ] **Step 3: Implement `deviceSignIn.ts`, the three client calls, and the face.** Messages:
  `access_denied` → "Sign-in was declined in the browser."; `password_first` → "The first sign-in on
  this PC uses your password."; `center_unreachable` / `unreachable` → "Saba MoBeLa could not be reached
  — check the connection, or use your password."; `expired` → "That sign-in timed out. Try again.";
  anything else → "Sign-in did not finish. Try again, or use your password."

- [ ] **Step 4: Build the browser face in `Gate.tsx`.** Primary button **Sign in with Saba MoBeLa**,
  the existing *Keep me signed in* tick beside it, and **Sign in with a password instead** below
  (switches to the form face). Click → `api.deviceStart(keep)` → `window.open(authorize_url, "_blank",
  "noopener")` → a waiting panel ("Waiting for your browser…", "Finish signing in on sabamobela.com,
  then come back here.", **Cancel**, **Use a password instead**) → on `completed`,
  `api.deviceClaim(state)` and the same handling as the form's success, then `window.focus()`; on
  anything else back to the browser face with `deviceSignInMessage(reason)`. A `409` from start shows
  its reason's words and the form. In the installed app, `window.open` of an `https:` address already
  goes to the system browser (`whatAPageMayOpen`, `desktop/main.cjs` ~:239–260); under `start.bat` it
  opens a tab and this one keeps polling — no Electron change.

- [ ] **Step 5: Run the web checks**

  Run: `cd app/web && npm test && npm run typecheck && npm run build && npm run gate && npm run contrast`
  Expected: all pass

- [ ] **Step 6: Commit**

```bash
git add app/web/src/features/account/deviceSignIn.ts app/web/src/features/account/deviceSignIn.test.mjs app/web/src/features/account/gateFace.ts app/web/src/features/account/gateFace.test.mjs app/web/src/api/client.ts app/web/src/features/account/Gate.tsx
git commit -m "feat(gate): Sign in with Saba MoBeLa -- the browser, a calm wait, and the password one click away (D210)"
```

---

### Task 7: The whole gate, the real thing, and the record

**Files:**
- Modify: `docs/DECISIONS.md` (D210), `todo.md`, `SESSION.md`, `lessons.md`, `README.md`

- [ ] **Step 1: Run the project's whole gate**

  Run: `.venv/Scripts/python.exe scripts/check.py`
  Expected: every step green — the same gate CI's release gate runs.

- [ ] **Step 2: Live, against sabamobela.com, on this PC** (`start.bat`, then the installed-style
  window `cd desktop && npm start`): (1) a fresh data folder → the gate shows the form; sign in with
  the password → in; sign out. (2) The gate shows **Sign in with Saba MoBeLa** → the system browser
  opens sabamobela.com → the consent page names Saba Center and this PC → **Allow** → the tab says it
  can be closed → the app is in, the vault open, no password typed. (3) Again, choosing **Deny** → the
  app says it was declined and offers the password. (4) `sabamobela.com/admin/security-events` shows
  this sign-in's `center.device_*` events, succeeded. Write down what was seen.

- [ ] **Step 3: Write the record.** `DECISIONS.md` **D210**: what was built; option A (password once
  per PC, then the browser); every exe session bound, DPoP or Bearer per token; the installation copy
  (its trade, stated as D129's is), removed by *Lock the vault* and by any change of the vault record,
  not by Sign out; the 15-minute window; DPAPI from Python rather than Electron's `safeStorage` (the
  same protection, and it works under `start.bat`). `SESSION.md`: today's entry — and the missing entry
  for the night of 2026-11-22/23 (D207–D209, PR #117) — and correct `todo.md`'s top line that still
  calls that work "not committed yet". `lessons.md`: "a builder's read before the plan found the vault".
  `README.md`: the status block.

- [ ] **Step 4: Commit and push `dev`**

```bash
git add docs/DECISIONS.md todo.md SESSION.md lessons.md README.md
git commit -m "docs: D210 -- the exe signs in through the browser; the night of 22-23 Nov written down"
git push origin dev
```

  Merging `dev` into `main` and deploying stay the owner's.
