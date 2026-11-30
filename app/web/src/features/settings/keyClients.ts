/**
 * Whose accounts a delivery key sends (D234, D252, D254) — the small rules behind the dialog.
 *
 * A key that delivers on center.sabamobela.com says whose its files are, set once: **the team's
 * own** stock (the hub's house, as the desktop app's imports) or **one client's**. A client used
 * to be chosen from the clients the hub had met, or by pasting an id copied off the end of their
 * page's address in the website's Admin Portal. On 30 Nov 2026 the hub had met nobody and no
 * page showed the id, so no delivery key could be made at all. Clients are found by name or
 * email on sabamobela.com now, and an id typed instead is confirmed there before it is used.
 */

import type { KeyClient, ScopeRow } from "../../api/client";

type Choice = Pick<KeyClient, "tenant_id" | "label" | "status" | "accounts"> &
  Partial<Pick<KeyClient, "name" | "email" | "website_status">>;

export type Whose = "team" | "client" | null;

const UUID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$/i;

/** A client's Account ID as the server takes one: 32 hex digits, with or without the dashes. */
export function isClientId(value: string): boolean {
  return UUID.test(value.trim());
}

/** Long enough to search for: two characters, as the website asks. */
export function searchable(text: string): boolean {
  return text.trim().length >= 2;
}

/** What a client is called here: the team's name for them, the website's, or their address. */
export function clientTitle(client: Choice): string {
  return client.label.trim() || client.name?.trim() || client.email?.trim() || "Unnamed client";
}

/** The line under a client's name: their address, and where they stand at the hub. */
export function clientDetail(client: Choice): string {
  const parts: string[] = [];
  const title = clientTitle(client);
  if (client.email && client.email !== title) parts.push(client.email);
  if (client.website_status === "pending") parts.push("email not confirmed yet");
  if (client.status === "suspended") parts.push("suspended at the hub");
  else if (client.accounts > 0) parts.push(`${client.accounts.toLocaleString("en-US")} accounts at the hub`);
  else if (client.status === "unknown") parts.push("new to the hub");
  return parts.join(" · ");
}

/** One line in a plain list: who, a short id to tell two apart, and stock. */
export function clientChoiceLabel(client: Choice): string {
  const parts = [clientTitle(client), `${client.tenant_id.slice(0, 8)}…`];
  if (client.accounts > 0) parts.push(`${client.accounts.toLocaleString("en-US")} accounts`);
  if (client.status === "suspended") parts.push("suspended at the hub");
  return parts.join(" · ");
}

/** Whether a client may be chosen: the hub takes nothing for a suspended one. */
export function choosable(client: Choice): boolean {
  return client.status !== "suspended" && client.website_status !== "suspended" && client.website_status !== "closed";
}

/** What stops the key being made as the dialog stands, or null: a delivery key on a site that
 *  hands deliveries to the hub says whose accounts it sends, chosen by a person who may. */
export function whoseMissing(opts: {
  delivers: boolean;
  hubConnected: boolean;
  mayTie: boolean;
  whose: Whose;
  client: string;
}): string | null {
  if (!opts.delivers || !opts.hubConnected) return null;
  if (!opts.mayTie) return "Saying whose accounts a key delivers needs the permission to manage the hub. Ask an owner.";
  if (opts.whose === null) return "Choose whose accounts it delivers: Our team, or a client.";
  if (opts.whose === "team") return null;
  if (!opts.client.trim()) return "Find the client by name or email, or paste their Account ID.";
  if (!isClientId(opts.client)) return "That is not an Account ID: 32 letters and digits, in five groups.";
  return null;
}

/** The permissions the dialog offers: on a server only those a key can use from another
 *  machine (D254), since every caller is one there; on a PC, all of them. */
export function offeredScopes(scopes: ScopeRow[], onAServer: boolean): ScopeRow[] {
  return onAServer ? scopes.filter((scope) => scope.remote) : scopes;
}

/** A client's page in the website's Admin Portal, or null without the website's address. */
export function clientPageUrl(websiteUrl: string | null | undefined, accountId: string): string | null {
  if (!websiteUrl || !isClientId(accountId)) return null;
  return `${websiteUrl.replace(/\/+$/, "")}/admin/clients/${accountId.trim().toLowerCase()}`;
}

/** Where a new client is added in the Admin Portal, or null. */
export function newClientUrl(websiteUrl: string | null | undefined): string | null {
  return websiteUrl ? `${websiteUrl.replace(/\/+$/, "")}/admin/clients` : null;
}

/** The requests a partner's program makes with a delivery key (D252, D254), as lines to copy:
 *  check the key, then send account files. `origin` is this site's own address. */
export function sendByApi(origin: string, token: string): { label: string; line: string }[] {
  const site = origin.replace(/\/+$/, "");
  return [
    {
      label: "Check the key (it says whether it can deliver, and where to)",
      line: `curl -H "x-api-key: ${token}" ${site}/api/v1/imports/key`,
    },
    {
      label: "Send a ZIP of .session and .json pairs",
      line: `curl -H "x-api-key: ${token}" -F "file=@accounts.zip" -F "note=Batch 1" ${site}/api/v1/imports/upload`,
    },
  ];
}
