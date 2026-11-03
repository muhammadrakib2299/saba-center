# Captured buyer messages

Verbatim, captured read-only from the operator's own Telegram on 2026-08-24. These are the
corpus the classifier and the price parsers are tested against — the real wording, not a
paraphrase of it.

**Nothing was sent to any bot to obtain these.** Every line came from existing chat history.

| File | What it establishes |
|------|---------------------|
| `prices/tglion_list_sell.txt` | TG-Lion `/list → Sell`: `🇺🇿+998–UZ: 0.40$`, and **`→ Full`** as an inline capacity marker |
| `prices/tg_get2_cap.txt` | TG GET `/cap`: `🇽🇰XK +383 → $1` |
| `prices/tglion_channel.txt` | The @TGLion_API channel post format: `+7 \| 🇷🇺 \| Russia \| 1.4$` |
| `tglion/sold.txt` | TG-Lion sale confirmation — the price is in the same line |
| `tglion/failed_freeze.txt` | **`Freeze … No Add`** — a rejection with no payment, absent from the inherited audit |
| `tg_get2/received.txt` | Acknowledgement carrying the price *and* the verification deadline |
| `tg_get2/sold.txt` | TG GET's confirmation, with the amount credited |
| `tg_get2/blocked_active_session.txt` | The `blocked` verdict, and the reason sign-out is part of the sale rather than bookkeeping |

Excerpts are truncated: the full `/cap` reply lists ~200 countries and the full `/list`
reply ~180. The parser tests need the shapes, not the volume.
