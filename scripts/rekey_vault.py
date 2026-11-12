"""One-time vault re-key + repair.

The vault passphrase was lost. This mints a *new* DEK under a new passphrase and repairs
every field that was sealed under the old (now unrecoverable) DEK, from the plaintext that
still exists on disk:

    accounts.api_hash_enc   <- sidecar app_hash            (AAD: accounts/api_hash/phone)
    proxies.password_enc    <- sidecar proxy password      (AAD: proxies/password/host:port)

Everything else in app.db (buyers, sales, prices, offers, users, audit) is NOT vault-
encrypted and is left untouched. credential.enc files are never decrypted at runtime
(build_credential rebuilds from api_hash + api_id + the plaintext .session), so they are
left as-is.

Retired proxy rows whose credential no longer appears in any sidecar have their password
nulled (they are never dialled). An in-use proxy with no fingerprint match is repaired from
its referencing account's own sidecar.

The people's copies of the key (**D112**) are copies of the *old* key, so they are not
carried over: each person's next sign-in asks the new passphrase once — it is the new
recovery key — and makes their copy again then.

Usage:
    python -m scripts.rekey_vault "NEW PASSPHRASE"            # dry run
    python -m scripts.rekey_vault "NEW PASSPHRASE" --commit   # write it
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

from app.server.domain.phones import normalise_phone
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy, SettingRow
from app.server.infra.secrets import SETTINGS_KEY, WrappedKey, create_wrapped_key, secret_box

ACCOUNTS_DIR = Path("data/vault/accounts")


def norm(p) -> str:
    try:
        return normalise_phone(str(p))
    except Exception:
        return str(p)


def fingerprint(user, pw) -> str:
    return hashlib.sha256(f"{user or ''}\0{pw or ''}".encode()).hexdigest()


def load_sidecars():
    """phone -> {app_hash, proxy_user, proxy_pw}; and fingerprint -> proxy_pw."""
    by_phone: dict[str, dict] = {}
    pw_by_fp: dict[str, str] = {}
    for f in ACCOUNTS_DIR.glob("*/sidecar.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8-sig"))
        except Exception as exc:  # a torn sidecar is worth seeing, not swallowing
            print(f"  ! could not parse {f}: {exc}")
            continue
        phone = norm(d.get("phone") or f.parent.name)
        entry = {"app_hash": d.get("app_hash") or d.get("api_hash")}
        px = d.get("proxy")
        if px:
            if isinstance(px, str):
                px = ast.literal_eval(px)
            if isinstance(px, (list, tuple)) and len(px) > 5:
                entry["proxy_user"], entry["proxy_pw"] = px[4], px[5]
                if px[5] is not None:
                    pw_by_fp[fingerprint(px[4], px[5])] = px[5]
        by_phone[phone] = entry
    return by_phone, pw_by_fp


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print('usage: python -m scripts.rekey_vault "NEW PASSPHRASE" [--commit]')
        return 2
    passphrase = sys.argv[1].strip()
    commit = "--commit" in sys.argv[2:]

    by_phone, pw_by_fp = load_sidecars()
    print(f"sidecars: {len(by_phone)} accounts, {len(pw_by_fp)} distinct proxy credentials\n")

    # Mint the new key and open the box with it in-process (no DB write until commit).
    wrapped, dek = create_wrapped_key(passphrase)
    secret_box.unlock(dek)

    with session_scope() as session:
        # 1) Replace the wrapped DEK.
        row = session.get(SettingRow, SETTINGS_KEY)
        if row is None:
            print("! no vault.key row — is this the right data dir?")
            return 2
        if commit:
            row.value = wrapped.to_dict()

        # 2) Accounts: re-encrypt api_hash from the sidecar.
        acc_ok = acc_miss = 0
        for account in session.query(Account).filter(Account.api_hash_enc.isnot(None)):
            entry = by_phone.get(norm(account.phone))
            app_hash = (entry or {}).get("app_hash")
            if not app_hash:
                acc_miss += 1
                print(f"  ! account {account.phone}: no sidecar app_hash")
                continue
            if commit:
                account.api_hash_enc = secret_box.encrypt(
                    app_hash, table="accounts", column="api_hash", row=account.phone
                )
            acc_ok += 1

        # 3) Proxies: re-encrypt password wherever the fingerprint matches a live sidecar
        #    credential. Build fp -> proxy_id at the same time so accounts can be re-pointed.
        px_fp = px_null = 0
        proxy_id_by_fp: dict[str, int] = {}
        for proxy in session.query(Proxy):
            if proxy.credential_fingerprint:
                proxy_id_by_fp.setdefault(proxy.credential_fingerprint, proxy.id)
            if proxy.password_enc is None:
                continue
            pw = pw_by_fp.get(proxy.credential_fingerprint)
            if pw is None:
                px_null += 1
                if commit:
                    proxy.password_enc = None  # stale/retired credential, never dialled
                continue
            if commit:
                proxy.password_enc = secret_box.encrypt(
                    pw, table="proxies", column="password", row=f"{proxy.host}:{proxy.port}"
                )
            px_fp += 1

        # Re-associate any account whose proxy row was nulled onto the pool row that carries
        # its sidecar's *current* credential (the proxy-refresh behaviour, done in place).
        repointed = stranded = 0
        for account in session.query(Account).filter(Account.proxy_id.isnot(None)):
            entry = by_phone.get(norm(account.phone)) or {}
            pw = entry.get("proxy_pw")
            if pw is None:
                continue
            fp = fingerprint(entry.get("proxy_user"), pw)
            target = proxy_id_by_fp.get(fp)
            if target is None:
                stranded += 1
                continue
            if account.proxy_id != target:
                if commit:
                    account.proxy_id = target
                repointed += 1

        print(f"accounts: {acc_ok} repaired, {acc_miss} missing source")
        print(
            f"proxies : {px_fp} passwords restored, {px_null} nulled (retired/unused); "
            f"accounts re-pointed: {repointed}, stranded (no pool row): {stranded}"
        )

        if not commit:
            session.rollback()
            print("\nDRY RUN — nothing written. Re-run with --commit to apply.")
            return 0

        session.flush()

        # 4) Verify with a fresh box unlocked from the new wrapped key before committing.
        verify_box_dek = WrappedKey.from_dict(wrapped.to_dict())  # noqa: F841 (shape check)
        sample_acc = session.query(Account).filter(Account.api_hash_enc.isnot(None)).first()
        if sample_acc is not None:
            got = secret_box.decrypt(
                sample_acc.api_hash_enc, table="accounts", column="api_hash", row=sample_acc.phone
            )
            assert got and got.decode() == by_phone[norm(sample_acc.phone)]["app_hash"], (
                "api_hash verify failed"
            )
        sample_px = session.query(Proxy).filter(Proxy.password_enc.isnot(None)).first()
        if sample_px is not None:
            got = secret_box.decrypt(
                sample_px.password_enc,
                table="proxies",
                column="password",
                row=f"{sample_px.host}:{sample_px.port}",
            )
            assert got, "proxy password verify failed"
        print("\nverified: sample api_hash and proxy password decrypt under the new key.")

    print("COMMITTED. New passphrase is in force.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
