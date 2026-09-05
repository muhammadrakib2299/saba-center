"""One-shot: concurrent runs, one per connected account."""

from pathlib import Path

# ==================================================== 1. who is already running
p = Path("app/server/services/selling.py")
s = p.read_text(encoding="utf-8")

anchor = "def start_run("
NEW = '''def sellers_running(session: Session) -> dict[int, int]:
    """Which connected accounts are mid-run, and which run holds each.

    The one thing that makes concurrent selling safe. Two runs sharing a connected account
    would interleave in the **same buyer chat** — `/sell`, a number, a code, all of it — and
    the buyer's dialogue is a sequence, not a set. Different accounts have different chats
    with the same bot, so they cannot collide; the same account twice is the only shape that
    can, and it is the one refused.

    Returns ``{seller_account_id: run_id}``, so a caller can name the run rather than saying
    "busy".
    """
    rows = session.execute(
        select(SellRun.seller_account_id, SellRun.id)
        .where(SellRun.state == RunState.RUNNING, SellRun.seller_account_id.is_not(None))
        .order_by(SellRun.id)
    ).all()
    held: dict[int, int] = {}
    for seller_id, run_id in rows:
        held.setdefault(int(seller_id), int(run_id))
    return held


'''
assert anchor in s, "start_run not found"
s = s.replace(anchor, NEW + anchor, 1)

# The guard itself, right after the seller is resolved.
old = '''        seller_phone = seller.phone

        markers = live_markers(session, buyer)'''
new = '''        seller_phone = seller.phone

        # One live run per connected account (see `sellers_running`). Concurrency across
        # *different* accounts is the point — an operator selling twenty German numbers through
        # one and thirty Venezuelan through another is two conversations in two chats — but the
        # same account twice is one chat with two scripts talking over each other.
        busy = sellers_running(session)
        if seller.id in busy:
            raise ConflictError(
                f"{seller.label or seller.phone} is already selling — run #{busy[seller.id]} is "
                "still going. Pick another connected account, or wait for it to finish.",
                code="run.seller_busy",
            )

        markers = live_markers(session, buyer)'''
assert old in s, "seller_phone assignment not found"
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("selling.py: one live run per connected account")

# ==================================================== 2. the picker says who is busy
p = Path("app/server/api/routes/selling.py")
s = p.read_text(encoding="utf-8")

old = '''        sellers=[
            SellerChoiceOut(
                phone=row.phone,
                phone_masked=mask(row.phone),
                label=row.label,
                username=row.username,
                eligible=ok,
                reason=reason,
                is_default=bool(row.is_default),
            )
            for row, ok, reason in choices
        ],'''
new = '''        # An account already mid-run is not eligible for a second one, and the picker has to
        # say so *before* the operator picks it — `eligible`/`reason` is the shape that
        # already exists for a cooldown or a lost authorisation, so being busy uses it too.
        sellers=[
            SellerChoiceOut(
                phone=row.phone,
                phone_masked=mask(row.phone),
                label=row.label,
                username=row.username,
                eligible=ok and row.id not in busy_sellers,
                reason=(
                    f"already selling — run #{busy_sellers[row.id]}"
                    if row.id in busy_sellers
                    else reason
                ),
                is_default=bool(row.is_default),
            )
            for row, ok, reason in choices
        ],'''
assert old in s, "sellers block not found"
s = s.replace(old, new, 1)

old = '''    return RunPreviewOut('''
new = '''    busy_sellers = selling.sellers_running(session)
    return RunPreviewOut('''
assert old in s, "RunPreviewOut return not found"
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("selling route: the picker marks busy accounts")

# ==================================================== 3. runs may share the worker
p = Path("app/server/worker.py")
s = p.read_text(encoding="utf-8")
old = '''        # One open sale's buyer chat. Read-only, network-bound, and independent of every other
        # sale — and it must not queue behind a two-minute verification, because a live
        # workflow that lags by one slow neighbour is the thing it exists to stop being.
        "watch_hand_sale",
    }
)'''
new = '''        # One open sale's buyer chat. Read-only, network-bound, and independent of every other
        # sale — and it must not queue behind a two-minute verification, because a live
        # workflow that lags by one slow neighbour is the thing it exists to stop being.
        "watch_hand_sale",
        # A selling run. Safe **because of the guard, not despite it**: `start_run` refuses a
        # second live run on a connected account that already has one, so two runs here are
        # always two different accounts, holding two different chats with the buyer. Without
        # that guard this line would interleave two scripts in one conversation.
        "sell_run",
    }
)'''
assert old in s, "PARALLEL_KINDS tail not found"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("worker.py: runs may share the worker")
