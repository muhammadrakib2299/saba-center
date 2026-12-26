/**
 * What a buyer's card says, apart from how it is drawn: `node --test` cannot load a component.
 */

import type { BuyerSummary } from "../../api/client";

type Switches = Pick<BuyerSummary, "live_runs_enabled" | "supports_automated_settlement">;
type Reach = Pick<BuyerSummary, "active" | "peer_id"> & { sources: readonly unknown[] };

/** Whether the one switch *Live runs* is on: a run may sell to this buyer and settle the sale.
 *  Two fields and one answer, as the server's `sells_live` has it (D266). */
export function sellsLive(buyer: Switches): boolean {
  return buyer.live_runs_enabled && buyer.supports_automated_settlement;
}

/**
 * The one word on the card: what stands between this buyer and a sale, the first thing first.
 *
 * The card had two green stamps, *connected* and *active*, on a buyer no run could sell to, and
 * the second of them was a button that paused the buyer when it was pressed.
 */
export function cardStatus(buyer: Switches & Reach): {
  word: string;
  tone: "good" | "warn" | "neutral";
  why: string;
} {
  if (!buyer.active)
    return { word: "paused", tone: "neutral", why: "Left out of runs and prices until it is turned back on" };
  if (buyer.peer_id === null)
    return { word: "not pinned", tone: "warn", why: "Nothing is sent until its Telegram id is pinned: Details" };
  if (buyer.sources.length === 0)
    return { word: "no route", tone: "warn", why: "None of the connected Telegram accounts has a chat with it" };
  if (!sellsLive(buyer))
    return { word: "by hand", tone: "neutral", why: "Live runs are off: sell to it by hand, from Inventory" };
  return { word: "ready", tone: "good", why: "A live run can sell to it" };
}

/** What a buyer is called where a column is narrow. The operator edits it on this page, and a buyer
 *  without one keeps its full name. */
export function shortName(buyer: Pick<BuyerSummary, "short_name" | "display_name">): string {
  return buyer.short_name?.trim() || buyer.display_name;
}

/** The buyers the chosen account reaches, and the rest. The rest were hidden behind a line of
 *  small print, so a buyer that had just been added was nowhere to be seen. */
export function byReach<B extends { sources: readonly { phone: string }[] }>(
  buyers: readonly B[],
  account: string,
): { reached: B[]; others: B[] } {
  const has = (buyer: B) => !account || buyer.sources.some((source) => source.phone === account);
  return { reached: buyers.filter(has), others: buyers.filter((buyer) => !has(buyer)) };
}

const PRESETS = [
  { key: "tglion", bot_handle: "@TGLionAPI_bot", display_name: "TG-LioN | API", short_name: "TG_Lion" },
  { key: "tg_get2", bot_handle: "@tg_get2_bot", display_name: "TG GET", short_name: "Tg_gete" },
  { key: "newone", bot_handle: "@Virtual_Nuumberr_bot", display_name: "NewOne Receiver", short_name: "New one" },
  { key: "botstar", bot_handle: "@STTAR1_BOT", display_name: "BOT - STAR", short_name: "Bot start" },
  { key: "tg_cheetah", bot_handle: "@TgCheetahAPI_bot", display_name: "TG-Cheetah | API", short_name: "Cheetah" },
  { key: "elite_tg", bot_handle: "@ELITETGBOT", display_name: "bot elite tg", short_name: "Elite" },
  {
    key: "super_receiver",
    bot_handle: "@SuperReceiverBot",
    display_name: "TGIN BOT (Super Receiver)",
    short_name: "Super",
  },
] as const;

/** The bots the app knows and the list does not have: they were deleted. The server sets one up as
 *  it knows it, by its handle, so only the names are here. */
export function presetsFor(buyers: readonly { bot_handle: string }[]) {
  const have = new Set(buyers.map((buyer) => buyer.bot_handle.toLowerCase()));
  return PRESETS.filter((preset) => !have.has(preset.bot_handle.toLowerCase()));
}

/** Whether the server sets this bot up by itself, whatever the form says: its script, how long it has
 *  to pay, and whether it pays before the sign-out. So the form does not ask for them. */
export function isKnownBot(handle: string): boolean {
  const name = handle.trim().replace(/^@/, "").toLowerCase();
  return PRESETS.some((preset) => preset.bot_handle.slice(1).toLowerCase() === name);
}
