/**
 * Which connected Telegram account a page follows, and how one is named.
 *
 * Three pages "follow the default account" — Sales, Buyers, and the sell dialog. The flag on
 * `seller_accounts.is_default` is an ordering the operator sets on Profile, and the server keeps
 * it on a connected account (D56). This is the browser's half of the same rule: a signed-out
 * account never leads a page, whatever flag it carries, and with one account connected that
 * account is what the page is about — without a picker having to be drawn to say so.
 */

import type { SellerRow, SellerState } from "../../api/client";

export const STATE_WORD: Record<SellerState, string> = {
  connected: "connected",
  paused: "paused",
  cooldown: "cooling down",
  needs_reconnect: "signed out",
  error: "error",
};

export function accountName(row: {
  label: string;
  username?: string;
  phone_masked: string;
}): string {
  return row.label || (row.username ? `@${row.username}` : "") || row.phone_masked;
}

export function connectedOf(rows: SellerRow[]): SellerRow[] {
  return rows.filter((row) => row.authorized);
}

/** The account a page follows until the operator chooses: the default if it is connected,
 *  else the first connected one in the API's own order (default first, then age). */
export function effectiveDefault(rows: SellerRow[]): SellerRow | undefined {
  const connected = connectedOf(rows);
  return connected.find((row) => row.is_default) ?? connected[0];
}
