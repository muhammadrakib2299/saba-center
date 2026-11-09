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
| `prices/newone_channel.txt` | NewOne's channel posts: `+964 \| Iraq \| 2.00$ \| 🇮🇶` — the **flag last**, and the noise around the prices |
| `prices/botstar_cap.txt` | BOT - STAR `/cap` of 2026-11-05, all 212 lines: `🇫🇰+500 FK → $8` — TG GET's arrow with the **dial code first**. Not captured by hand: these are the lines the app's own hourly `/cap` stored in `price_alerts` when it could not read them (machine *Combosoft*, 2026-11-09) |
| `tglion/sold.txt` | TG-Lion sale confirmation — the price is in the same line |
| `tglion/failed_freeze.txt` | **`Freeze … No Add`** — a rejection with no payment, absent from the inherited audit |
| `tg_get2/received.txt` | Acknowledgement carrying the price *and* the verification deadline |
| `tg_get2/sold.txt` | TG GET's confirmation, with the amount credited |
| `tg_get2/blocked_active_session.txt` | The `blocked` verdict, and the reason sign-out is part of the sale rather than bookkeeping |

Excerpts are truncated: the full `/cap` reply lists ~200 countries and the full `/list`
reply ~180. The parser tests need the shapes, not the volume.
