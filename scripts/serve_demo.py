"""A throwaway Saba Center instance for the design review.

Own data directory under ``data.demo/`` (gitignored), the in-memory fake Telegram, a dev-only auto-unlock,
and a middleware that hands the browser a session token so no passphrase is ever typed into a
field. Seeds a realistic stock through the app's own API and worker. Never touches data/.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data.demo" / "data"
PAIRS = REPO / "data.demo" / "pairs"
PORT = int(os.environ.get("DEMO_PORT", "8766"))

os.environ.update(
    {
        "TGSELL_DATA_DIR": str(DATA),
        "TGSELL_TELEGRAM_FAKE": "1",
        "TGSELL_PORT": str(PORT),
        "TGSELL_PASSPHRASE": "demo-throwaway-vault-2026",
        "TGSELL_LOG_JSON": "0",
        "TGSELL_SAFE_MODE": os.environ.get("DEMO_SAFE_MODE", "1"),
        "TGSELL_IMPORT_ALLOWED_ROOTS": "[]",
        # A throwaway proxy identity, so the first-run journey (A4) counts the proxy step done
        # and the review sees the app rather than its setup. The demo's exits never dial it.
        "TGSELL_KOOKEEY_MASTER_PASSWORD": "demo-throwaway-proxy-pass",
        "TGSELL_KOOKEEY_SECURITY_NAME": "demo-throwaway",
    }
)
os.chdir(REPO)
sys.path.insert(0, str(REPO))
# The log carries Cyrillic channel titles and flag emoji; a cp1252 console turns each into a
# logging traceback. Say UTF-8 before anything is configured.
for stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(Exception):
        stream.reconfigure(encoding="utf-8", errors="replace")

from app.server.api.deps import SESSION_COOKIE  # noqa: E402
from app.server.infra.telegram import get_gateway  # noqa: E402
from app.server.infra.telegram.gateway import DialogMeta, Message, VerifyOutcome  # noqa: E402
from app.server.main import create_app  # noqa: E402
from app.server.services import auth  # noqa: E402

FIX = REPO / "tests" / "fixtures" / "prices"
TGLION, TGGET, NEWONE, BOTSTAR = 7407502440, 7727979280, 6507648134, 7791593059
NEWONE_CH, TGLION_CH, TGLION_NEWS = 3962208686, 2335370166, 2482662293
SELLER, SELLER2 = "8801712345678", "8801912345678"

# ----------------------------------------------------------------- the stock
COUNTRIES = {
    "ua": ["380671234501", "380671234502", "380671234503", "380671234504", "380671234505"],
    "pl": [
        "48501234501",
        "48501234502",
        "48501234503",
        "48501234504",
        "48501234505",
        "48501234506",
    ],
    "de": ["4915212345601", "4915212345602", "4915212345603"],
    "it": ["393123456701", "393123456702", "393123456703"],
    "ro": ["40712345601", "40712345602", "40712345603"],
    "rs": ["381612345601", "381612345602"],
    "jp": ["819012345601", "819012345602"],
    "fi": ["358401234501", "358401234502"],
    "tn": ["21620123401", "21620123402"],
    "by": ["375291234501", "375291234502", "375291234503"],
    "gr": ["306912345601", "306912345602"],
    "ir": ["989121234501", "989121234502", "989121234503"],
    "tj": ["992901234501", "992901234502"],
    "id": ["628123456701", "628123456702", "628123456703", "628123456704"],
    "es": ["34612345601", "34612345602"],
    "kg": ["996501234501", "996501234502"],
    "uz": ["998901234501", "998901234502"],
}
DEAD = {"48501234506", "628123456704"}
BANNED = {"989121234503"}
TWOFA = {"380671234505", "375291234503"}
HELD = ["4915212345603", "819012345602", "358401234502"]
FROZEN = ["393123456703"]
FATE_DEAD = ["40712345603"]
SOLD = [
    ("48501234501", "tglion", 65, None),
    ("48501234502", "tglion", 65, 65),
    ("380671234501", "tglion", 160, None),
    ("4915212345601", "tg_get2", 110, 120),
    ("393123456701", "tg_get2", 50, None),
    ("40712345601", "tglion", 95, None),
    ("381612345601", "tglion", 120, None),
    ("306912345601", "tg_get2", 90, None),
    ("628123456701", "newone", 20, None),
    ("628123456702", "newone", 20, None),
    ("375291234501", "tglion", 170, None),
    ("34612345601", "tg_get2", 45, 55),
    ("996501234501", "tglion", 80, None),
    ("998901234501", "tg_get2", 40, None),
]
NAMES = [
    ("Custódio", "Sá"),
    ("Anna", "Kowalska"),
    ("Olena", "Shevchenko"),
    ("Marco", "Ricci"),
    ("Ioana", "Popescu"),
    ("Yuki", "Tanaka"),
    ("Mika", "Virtanen"),
    ("Amine", "Trabelsi"),
    ("Sergei", ""),
    ("Nikos", "Papadakis"),
    ("Reza", "Ahmadi"),
    ("Dilnoza", ""),
    ("Budi", "Santoso"),
    ("Lucía", "García"),
    ("Aibek", ""),
    ("Jasur", ""),
]
DEVICES = ["Motorola Moto G51 5G", "Samsung SM-A155F", "Xiaomi 23021RAA2Y", "Realme RMX3630"]
HOSTS = ["203.0.113.10", "203.0.113.20", "203.0.113.30", "203.0.113.40"]


def make_session_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE version (version integer primary key)")
        con.execute("INSERT INTO version VALUES (8)")
        con.execute(
            "CREATE TABLE sessions (dc_id integer primary key, server_address text, "
            "port integer, auth_key blob, takeout_id integer)"
        )
        con.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?)",
            (4, "149.154.167.92", 443, os.urandom(256), None),
        )
        con.execute("CREATE TABLE entities (id integer primary key, hash integer)")
        con.execute("CREATE TABLE sent_files (md5_digest blob)")
        con.execute("CREATE TABLE update_state (id integer primary key, pts integer)")
        con.commit()
    finally:
        con.close()


def make_sidecar(path: Path, phone: str, iso: str, index: int) -> None:
    first, last = NAMES[index % len(NAMES)]
    payload = {
        "phone": phone,
        "session_file": phone,
        "user_id": 8700000000 + index * 7919,
        "first_name": first,
        "last_name": last,
        "username": "",
        "api_id": 6,
        "api_hash": "0" * 32,
        "app_id": 6,
        "app_hash": "0" * 32,
        "app_version": "12.9.1 (69799)",
        "device": DEVICES[index % 4],
        "sdk": "SDK 33",
        "lang_code": "en",
        "system_lang_code": "en-us",
        "lang_pack": "android",
        "tz_offset": 0,
        "perf_cat": 3,
        "twoFA": "",
        "register_time": 1787111031 - index * 86400 * 3,
        "last_check_time": 1787111031,
        "time": "05:43:51(19.08.26)",
        "status": "Free",
        "sex": "m",
        "work": 0,
        "avatar": "img/default.png",
        "ipv6": False,
        "module": "Registrator",
        "program": "SABA MoBeLa V0.1",
        "reg_country": iso,
        "reg_operator": "any",
        "reg_service": "0257",
        "reg_outcome": "registered",
        "sessions_reset_due": 0,
        "proxy": [2, HOSTS[index % 4], 1000, True, "proxy-user", "proxy-password-secret"],
        "reg_provider": "durianrcs.com",
        "reg_activation_id": f"+{phone}|0257|2",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def write_pairs() -> None:
    if PAIRS.exists():
        return
    index = 0
    for iso, phones in COUNTRIES.items():
        for phone in phones:
            make_session_file(PAIRS / f"{phone}.session")
            make_sidecar(PAIRS / f"{phone}.json", phone, iso, index)
            index += 1


# ----------------------------------------------------------------- the fake
def script_the_exits() -> None:
    """The demo's exits answer.

    Its sidecars carry TEST-NET addresses (203.0.113.x), which by definition never answer, so
    the hourly sweep marks them dead and pre-flight then skips every account as *exit not
    working* — correct in the product, useless in a demo whose Telegram is already a fake.
    The probe is stubbed here, in the harness, for the same reason the gateway is.
    """
    from app.server.services import proxies

    proxies.probe = lambda value, *, timeout_s=0.0: proxies.ProxyProbe(
        True, "reachable", "the demo's exits always answer", 12
    )


def script_fake() -> None:
    fake = get_gateway()
    now = datetime.now(UTC)
    lion_list = (FIX / "tglion_list_sell.txt").read_text(encoding="utf-8")
    cap = (FIX / "tg_get2_cap.txt").read_text(encoding="utf-8")
    newone = (FIX / "newone_channel.txt").read_text(encoding="utf-8")
    lion_channel = (FIX / "tglion_channel.txt").read_text(encoding="utf-8")

    def stamp(days: int, hours: int = 0) -> str:
        return (now - timedelta(days=days, hours=hours)).isoformat()

    lion = fake.add_chat(TGLION, handle="@TGLionAPI_bot")
    lion.replies["/list"] = ["Select price list type:"]
    fake.add_button(TGLION, "Select price list type:", ("Sell", "Buy"), {"Sell": [lion_list]})
    lion.replies["/settings"] = [
        "Hello, here are your account details:\nAccount ID: 8852742852\nRank: VIP1\n"
        "Total sell: [17 account]\nBalance sell | 2.30 USD"
    ]
    # High ids: a session numbers the messages it sends from 1, and the inline-button click
    # looks a prompt up by id — a seeded message with the same id would be found first.
    lion.history.extend(
        [
            Message(id=900001, peer_id=TGLION, text="/sell", at=stamp(9), outgoing=True),
            Message(id=900002, peer_id=TGLION, text="[🇵🇱]-Send Code", at=stamp(9)),
            Message(
                id=900003,
                peer_id=TGLION,
                text="Account received +48501234501 ✅\nPrice (0.65$)",
                at=stamp(9),
            ),
            # The buyer's real wording — the credit that finishes a sale (_TGLION_SOLD).
            Message(
                id=900004, peer_id=TGLION, text="🎉 Congrats +48501234501 Add 0.65$", at=stamp(8, 6)
            ),
            Message(id=900005, peer_id=TGLION, text="/sell", at=stamp(4), outgoing=True),
            Message(
                id=900006,
                peer_id=TGLION,
                text="❄️ - The account +393123456703 is frozen by the company.",
                at=stamp(4),
            ),
        ]
    )
    get2 = fake.add_chat(TGGET, handle="@tg_get2_bot")
    get2.replies["/cap"] = [cap]
    get2.replies["/account"] = [
        "Your account\nID: 55512345\nTotal balance: 39.72 USD\nVerified accounts: 62\nUnverified accounts: 3"
    ]
    get2.history.extend(
        [
            Message(id=900001, peer_id=TGGET, text="+34612345601", at=stamp(2), outgoing=True),
            Message(
                id=900002,
                peer_id=TGGET,
                text="Account +34612345601 received. Price: 0.55$. It will be verified after 3600 seconds.",
                at=stamp(2),
            ),
            Message(
                id=900003,
                peer_id=TGGET,
                text="Cannot verify the account with number +34612345601, you have an active session you haven't logged out from. Please wait 24 hours",
                at=stamp(1, 22),
            ),
            # The credit for the number the UI's live run sold, so the whole chain — run →
            # receipt → sign-out → the buyer's own credit, read from the record — is visible.
            Message(
                id=900004,
                peer_id=TGGET,
                text="Congratulations, the number +48501234505 has been verified and 0.55$ has been added to your account ✅",
                at=stamp(0),
            ),
        ]
    )
    fake.add_chat(NEWONE, handle="@Virtual_Nuumberr_bot")
    fake.add_chat(BOTSTAR, handle="@STTAR1_BOT")
    fake.add_chat(NEWONE_CH, handle="").history.append(
        Message(id=900001, peer_id=NEWONE_CH, text=newone, at=stamp(0, 1))
    )
    fake.add_chat(TGLION_CH, handle="@TGLion_API").history.append(
        Message(id=900001, peer_id=TGLION_CH, text=lion_channel, at=stamp(0, 2))
    )
    fake.add_chat(TGLION_NEWS, handle="")

    conversations = [
        DialogMeta(
            peer_id=TGLION,
            is_bot=True,
            title="TG-LioN | API",
            username="TGLionAPI_bot",
            last_activity_at=now - timedelta(hours=3),
        ),
        DialogMeta(
            peer_id=TGGET,
            is_bot=True,
            title="TG GET",
            username="tg_get2_bot",
            last_activity_at=now - timedelta(days=1),
        ),
        DialogMeta(
            peer_id=NEWONE,
            is_bot=True,
            title="NewOne Receiver",
            username="Virtual_Nuumberr_bot",
            last_activity_at=now - timedelta(days=2),
        ),
        DialogMeta(
            peer_id=BOTSTAR,
            is_bot=True,
            title="BOT - STAR",
            username="STTAR1_BOT",
            last_activity_at=now - timedelta(days=40),
        ),
        DialogMeta(
            peer_id=NEWONE_CH,
            is_channel=True,
            title="NewOne Receiver News",
            participants=4120,
            last_activity_at=now - timedelta(hours=1),
        ),
        DialogMeta(
            peer_id=TGLION_CH,
            is_channel=True,
            title="TG-Liои We buy frом you",
            username="TGLion_API",
            participants=210433,
            last_activity_at=now - timedelta(hours=2),
        ),
        DialogMeta(
            peer_id=TGLION_NEWS,
            is_channel=True,
            title="TG-Liои Abouт новости",
            participants=88210,
            last_activity_at=now - timedelta(days=3),
        ),
        DialogMeta(
            peer_id=1001,
            is_user=True,
            title="Anwar Hossain",
            username="anwar_h",
            last_activity_at=now - timedelta(hours=5),
        ),
        DialogMeta(
            peer_id=1002, is_user=True, title="Sadia", last_activity_at=now - timedelta(days=6)
        ),
        DialogMeta(
            peer_id=2001,
            is_supergroup=True,
            title="Numbers Traders BD",
            participants=1843,
            last_activity_at=now - timedelta(minutes=20),
        ),
        DialogMeta(
            peer_id=2002,
            is_group=True,
            title="Family",
            participants=6,
            last_activity_at=now - timedelta(days=1),
        ),
        DialogMeta(
            peer_id=3001,
            is_channel=True,
            title="Telegram News",
            username="telegram",
            participants=9000000,
            last_activity_at=now - timedelta(hours=9),
        ),
    ]
    fake.set_seller(
        SELLER,
        authorized=True,
        user_id=1425822773,
        first_name="Md.",
        last_name="Rakib",
        username="Mdrakib5561",
        dialogs={"users": 41, "bots": 9, "groups": 6, "channels": 12},
        conversations=conversations,
    )
    fake.set_seller(
        SELLER2,
        authorized=False,
        user_id=1425822999,
        first_name="Rakib",
        last_name="(spare)",
        username="rkb_spare",
        dialogs={"users": 3, "bots": 2, "groups": 0, "channels": 1},
        conversations=conversations[:3],
    )

    # The selling dialogue, both bots, keyed on what we send. Each account gets its own login
    # code (its last five digits) so the receipt that answers the code can name the number —
    # `_handover_acknowledged` refuses a receipt about someone else.
    lion.replies["/sell"] = ["Send phone number"]
    index = 0
    for iso, phones in COUNTRIES.items():
        flag = "".join(chr(0x1F1E6 + ord(c) - 65) for c in iso.upper())
        for phone in phones:
            first, _last = NAMES[index % len(NAMES)]
            outcome = VerifyOutcome.ALIVE
            if phone in DEAD:
                outcome = VerifyOutcome.DEAD
            elif phone in BANNED:
                outcome = VerifyOutcome.BANNED
            elif phone in TWOFA:
                outcome = VerifyOutcome.NEEDS_2FA
            # Unique per account: the last five digits repeat across countries, and a code that
            # two numbers share answers with a receipt naming the wrong one.
            code = f"7{index:04d}"
            fake.set_account(
                phone,
                outcome=outcome,
                user_id=8700000000 + index * 7919,
                username=("" if index % 3 else f"{first.lower()}{index}"),
                login_code=code,
                dialogs={
                    "users": index % 5,
                    "bots": 1 + index % 3,
                    "groups": index % 2,
                    "channels": index % 4,
                },
                other_authorizations=(
                    ["Telegram Android, Samsung SM-A155F, 2026-08-20"] if index % 9 == 4 else []
                ),
                detail=("dead session" if outcome is VerifyOutcome.DEAD else ""),
            )
            lion.replies[phone] = [f"[{flag}]-Send Code +{phone}"]
            lion.replies[code] = [
                f"Account Received completed-[ {flag} ]\n• Number: +{phone}\n• Sell price: 0.65 USD ✓\n• Country wait time: 6 hrs"
            ]
            get2.replies[phone] = [f"The code sent to number +{phone}"]
            get2.replies[code] = [
                f"📥 - Account received - Number • +{phone} [ {flag} ] - Price ( 0.55 ) !\nIt will be verified after 3600 seconds."
            ]
            index += 1


# -------------------------------------------------------------------- seeding
def seed() -> None:
    import httpx
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import Buyer, BuyerChannel, Offer, Sale, SellerAccount
    from app.server.services import manual_sales

    def log(*parts: object) -> None:
        print("[seed]", *parts, flush=True)

    base = f"http://127.0.0.1:{PORT}/api/v1"
    for _ in range(120):
        try:
            if httpx.get(f"{base}/auth/session", timeout=2).status_code < 500:
                break
        except Exception:
            pass
        time.sleep(0.5)
    token = auth.issue_token_for_tests()
    client = httpx.Client(
        base_url=base,
        cookies={SESSION_COOKIE: token},
        headers={"x-requested-with": "tg-sell"},
        timeout=60,
    )

    with session_scope() as s:
        if s.scalar(select(SellerAccount).where(SellerAccount.phone == SELLER)) is None:
            s.add(
                SellerAccount(
                    phone=SELLER,
                    authorized=True,
                    active=True,
                    label="Rakib · main",
                    username="Mdrakib5561",
                    telegram_user_id=1425822773,
                    session_path=str(DATA / "seller_sessions" / f"{SELLER}.session"),
                )
            )
            s.add(
                SellerAccount(
                    phone=SELLER2,
                    authorized=False,
                    active=True,
                    label="Spare",
                    username="rkb_spare",
                    telegram_user_id=1425822999,
                    session_path=str(DATA / "seller_sessions" / f"{SELLER2}.session"),
                    last_error="The session was signed out from another device (AUTH_KEY_UNREGISTERED).",
                )
            )
        buyers = {b.key: b for b in s.scalars(select(Buyer))}
        have = {c.channel_peer_id for c in s.scalars(select(BuyerChannel))}
        if NEWONE_CH not in have and "newone" in buyers:
            s.add(
                BuyerChannel(
                    buyer_id=buyers["newone"].id,
                    channel_peer_id=NEWONE_CH,
                    title="NewOne Receiver News",
                    joined=True,
                    active=True,
                )
            )
        if TGLION_CH not in have and "tglion" in buyers:
            s.add(
                BuyerChannel(
                    buyer_id=buyers["tglion"].id,
                    channel_peer_id=TGLION_CH,
                    title="TG-Liои We buy frом you",
                    invite_or_handle="@TGLion_API",
                    joined=True,
                    active=True,
                )
            )
    log("sellers + channels in place")

    r = client.post(f"/sellers/{SELLER}/first-sync")
    log("first-sync", r.status_code)
    r = client.post(
        "/imports", json={"source_path": str(PAIRS), "note": "Batch 7 - design review stock"}
    )
    log("import", r.status_code, r.text[:120])

    import_id = None
    items: list = []
    for _ in range(240):
        runs = client.get("/imports", params={"limit": 5}).json()
        items = runs if isinstance(runs, list) else runs.get("items", [])
        if items:
            import_id = items[0]["id"]
            if items[0].get("status") in ("done", "completed", "finished", "failed", "complete"):
                break
        time.sleep(1)
    log("import run", import_id, items[0].get("status") if items else None)
    scan: dict = {}
    for _ in range(240):
        scan = client.get(f"/imports/{import_id}/scan").json() if import_id else {}
        if scan and scan.get("pending", 1) == 0 and not scan.get("reprocessing"):
            break
        time.sleep(1)
    log("scan", json.dumps(scan)[:240])

    r = client.post("/prices/refresh")
    log("prices refresh", r.status_code, r.text[:160])
    n = 0
    for _ in range(90):
        rows = client.get("/prices").json()
        n = len(rows) if isinstance(rows, list) else len(rows.get("items", []))
        if n > 20:
            break
        time.sleep(1)
    log("prices rows", n)

    log(
        "hold",
        client.post(
            "/accounts/bulk",
            json={"action": "hold", "phones": HELD, "reason": "Keep for a better price"},
        ).status_code,
    )
    log(
        "frozen",
        client.post(
            "/accounts/bulk",
            json={"action": "frozen", "phones": FROZEN, "reason": "TG-Lion: frozen by the company"},
        ).status_code,
    )
    log(
        "dead",
        client.post(
            "/accounts/bulk",
            json={
                "action": "dead",
                "phones": FATE_DEAD,
                "reason": "Session refused on the buyer side",
            },
        ).status_code,
    )

    now = datetime.now(UTC)
    days = [0, 0, 1, 1, 2, 3, 3, 5, 6, 8, 9, 11, 12, 13]
    sale_ids: list[int] = []
    for i, (phone, buyer, price, quoted) in enumerate(SOLD):
        try:
            with session_scope() as s:
                out = manual_sales.record(
                    s,
                    phone,
                    buyer_key=buyer,
                    price_cents=price,
                    quoted_price_cents=quoted,
                    sign_out=False,
                    note=("paid under the quote" if quoted and quoted > price else None),
                )
                sale_ids.append(out["sale_id"])
                when = now - timedelta(days=days[i], hours=(i * 5) % 20, minutes=(i * 17) % 60)
                sale = s.get(Sale, out["sale_id"])
                sale.sold_at = when
                sale.created_at = when
                offer = s.get(Offer, out["offer_id"])
                offer.queued_at = when - timedelta(minutes=4)
                offer.sent_at = when - timedelta(minutes=3)
                offer.replied_at = when
                offer.settled_at = when
                if buyer == "tg_get2" and i == 11:
                    sale.blocked_at = when + timedelta(hours=1)
                    sale.verification_deadline_at = when + timedelta(hours=1)
                elif days[i] >= 1 and i != 3:
                    sale.verified_at = when + timedelta(hours=1)
        except Exception as exc:
            log("sale failed", phone, repr(exc))
    log("sales", len(sale_ids))
    log("prices refresh again", client.post("/prices/refresh").status_code)
    print("SEEDED", flush=True)


if __name__ == "__main__":
    write_pairs()
    app = create_app()

    @app.middleware("http")
    async def demo_cookie(request, call_next):
        minted = None
        # Missing *or unknown*: sessions live in memory, so a browser that still holds the
        # cookie from the previous demo process sent a token this one has never seen and sat
        # on "Unlock workspace" — and the app's own sign-out could not clear it, because this
        # cookie was set at ``/`` while the app sets and deletes its own at ``/api``.
        held = request.cookies.get(SESSION_COOKIE)
        if not held or auth.principal_for(held) is None:
            minted = auth.issue_token_for_tests()
            headers = [(k, v) for k, v in request.scope["headers"] if k != b"cookie"]
            headers.append((b"cookie", f"{SESSION_COOKIE}={minted}".encode()))
            request.scope["headers"] = headers
        response = await call_next(request)
        if minted:
            response.set_cookie(
                SESSION_COOKIE, minted, httponly=True, samesite="strict", path="/api"
            )
        return response

    script_the_exits()
    script_fake()
    if "--seed" in sys.argv:
        threading.Thread(target=seed, daemon=True).start()

    # The app's own server rather than `uvicorn.run`, so Ctrl+C stops it with a tab open.
    from app.server import serving

    serving.run(app, host="127.0.0.1", port=PORT, log_level="warning")
