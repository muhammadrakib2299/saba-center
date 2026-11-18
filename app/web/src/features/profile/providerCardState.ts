import type { GatewayCheck, GatewayDoor, ProviderAccount } from "../../api/client";
import type { Tone } from "../../components/ui";

export type ProviderView = {
  connected: boolean;
  /** The operator's default proxy account — drawn, and offered, only when two are connected. */
  is_default?: boolean;
  source?: string | null;
  locked?: boolean;
  gateway?: string | null;
  balance_cents?: number | null;
  gateway_scheme?: string | null;
  gateways?: Record<string, Pick<GatewayDoor, "port" | "ok">> | null;
  ip_type?: string | null;
  developer_id?: string | null;
  security_name_hint?: string | null;
  proxy_username_hint?: string | null;
  connected_at?: string | null;
  exits: { total: number; ok: number; degraded: number; dead: number; unknown: number };
};

/** Which of NodeMaven's two doors (SOCKS5 1080, HTTP 8080) answered at the last dial, the one
 *  in use first — `SOCKS5 + HTTP`, or the door in use alone. An account connected before both
 *  were dialled (2026-11-09) knows only its own door, and says that one. */
export function doorsLabel(provider: ProviderView): string {
  const inUse = (provider.gateway_scheme || "socks5").toLowerCase();
  const doors = provider.gateways ?? {};
  const others = ["socks5", "http"].filter((scheme) => scheme !== inUse && doors[scheme]?.ok);
  const open = doors[inUse]?.ok ? [inUse, ...others] : [inUse];
  return open.map((scheme) => scheme.toUpperCase()).join(" + ");
}

export type Vendor = "kookeey" | "nodemaven";

export const VENDOR_NAME: Record<Vendor, string> = { kookeey: "Kookeey", nodemaven: "NodeMaven" };

/** The card's state stamp. An identity read from the environment is told apart from one
 *  connected here: only the second can be disconnected on this page. */
export function providerState(provider: ProviderView): { word: string; tone: Tone } {
  if (provider.locked) return { word: "vault locked", tone: "warn" };
  if (!provider.connected) return { word: "not connected", tone: "neutral" };
  if (provider.source === "env") return { word: "from the environment", tone: "good" };
  return { word: "connected", tone: "good" };
}

/** Whether Disconnect is offered. The server cannot remove an identity read from the process environment
 *  (`proxy_provider.disconnect` answers "No proxy account is connected in the app."). */
export function canDisconnect(vendor: Vendor, provider: ProviderView): boolean {
  if (!provider.connected) return false;
  return vendor === "nodemaven" || provider.source === "app";
}

/** The toast after a disconnect, read off the state the server answered with: when the
 *  environment also holds an identity, dials go back to it and the card still reads connected. */
export function disconnectedToast(
  vendor: Vendor,
  after: { source?: string | null } | null | undefined,
): { title: string; detail: string | undefined } {
  return {
    title: `${VENDOR_NAME[vendor]} disconnected`,
    detail: vendor === "kookeey" && after?.source === "env" ? "Dials use the environment's identity again" : undefined,
  };
}

/* ------------------------------------------------------------------ checking again */

/** The accounts a vendor's exits left unreachable, named by that vendor — the connect dialog's
 *  last step (bugs.md, 2026-11-18: it counted Kookeey's whichever vendor was connected). */
export function waitingWords(vendor: Vendor, waiting: number): string {
  const name = VENDOR_NAME[vendor];
  return waiting === 1 ? `1 ${name} account was unreachable` : `${waiting} ${name} accounts were unreachable`;
}

/** What asking them again queued — by the connect itself, or by *Verify them now*. */
export function recheckedWords(vendor: Vendor, queued: number, skipped = 0): string {
  const name = VENDOR_NAME[vendor];
  const left = skipped ? ` · ${skipped} skipped` : "";
  if (queued === 0) return `No ${name} account was queued${left}`;
  const asked = queued === 1 ? `1 ${name} account is` : `${queued} ${name} accounts are`;
  return `${asked} being checked again${left} · Inventory shows each verdict`;
}

/* ------------------------------------------------------------------ the balance */

/** Traffic as the providers sell it — decimal, 1 GB = 10⁹ bytes: `1.58 GB`, `856 MB`, `−18.7 MB`.
 *  Two decimals under 10 GB, one under 100, none above. (`format.bytes` is binary: a disk size.) */
export function traffic(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  const sign = bytes < 0 ? "−" : "";
  const abs = Math.abs(bytes);
  // 999.7 MB reads as 1.00 GB: a figure that would round to 1000 MB is shown in the next unit.
  if (abs >= 1e9 || Math.round(abs / 1e6) >= 1000) {
    const gb = abs / 1e9;
    return `${sign}${gb.toFixed(gb < 10 ? 2 : gb < 100 ? 1 : 0)} GB`;
  }
  if (abs >= 1e6) {
    const mb = abs / 1e6;
    return `${sign}${mb.toFixed(mb < 10 ? 1 : 0)} MB`;
  }
  if (abs >= 1e3) return `${sign}${Math.round(abs / 1e3)} KB`;
  return `${sign}${abs} B`;
}

const SYMBOL: Record<string, string> = { USD: "$", CNY: "¥", EUR: "€", GBP: "£" };

/** Money in hundredths of its currency, with the currency's own sign: `¥1.76`, `$10.60`. */
export function funds(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined || !Number.isFinite(cents)) return "—";
  const sign = cents < 0 ? "−" : "";
  const abs = Math.abs(cents);
  return `${sign}${SYMBOL[currency] ?? `${currency} `}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** Under this much traffic left the figure turns amber: about an evening's verifications. */
export const LOW_TRAFFIC_BYTES = 200e6;

export type Figure = {
  value: string;
  tone: "good" | "warn" | "bad" | "neutral";
  caption: string;
  tip: string;
  /** What is left of what was bought, when the provider says how much was bought. */
  meter?: { value: number; max: number };
};

/** The card's headline: the traffic left when the provider reports it, else the money. */
export function balanceFigure(account: ProviderAccount | undefined): Figure | null {
  if (!account?.connected) return null;
  if (!account.ok) {
    return { value: "—", tone: "neutral", caption: "balance unknown", tip: account.error ?? "Not read yet" };
  }
  const left = account.traffic?.left_bytes ?? null;
  const total = account.traffic?.total_bytes ?? null;
  const tip = [
    left !== null ? `${traffic(left)} traffic left` : null,
    total !== null ? `of ${traffic(total)} bought` : null,
    account.funds ? `funds ${funds(account.funds.cents, account.funds.currency)}` : null,
    account.funds?.unbilled_cents ? `${funds(account.funds.unbilled_cents, account.funds.currency)} not yet billed` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  if (left !== null) {
    return {
      value: traffic(left),
      tone: left <= 0 ? "bad" : left < LOW_TRAFFIC_BYTES ? "warn" : "good",
      caption: left < 0 ? "overdrawn" : total !== null ? `of ${traffic(total)}` : "left",
      tip: tip || "Traffic left",
      ...(total !== null && total > 0 ? { meter: { value: Math.max(0, left), max: total } } : {}),
    };
  }
  if (account.funds) {
    return {
      value: funds(account.funds.cents, account.funds.currency),
      tone: account.funds.cents > 0 ? "good" : "bad",
      caption: "funds",
      tip: tip || "Funds",
    };
  }
  return { value: "—", tone: "neutral", caption: "no balance", tip: "The provider reported no balance" };
}

/** The plan, in one line: `Start · active · 9 days left`, `Starter · expired`. Days are rounded,
 *  the way the providers' dashboards count them; under a day left reads `last day`. */
export function planLine(account: ProviderAccount | undefined, now = Date.now()): string | null {
  const plan = account?.plan;
  if (!plan) return null;
  let when: string | null = null;
  if (plan.valid_until) {
    const ms = Date.parse(plan.valid_until) - now;
    const days = Math.round(ms / 86_400_000);
    when = ms < 0 ? "expired" : ms < 86_400_000 ? "last day" : `${days} day${days === 1 ? "" : "s"} left`;
  }
  const status = plan.status && plan.status !== "unknown" ? plan.status : null;
  return [plan.name, status, when].filter(Boolean).join(" · ") || null;
}

/** Whether the provider carries traffic right now, as a chip; null when it did not say. The
 *  provider's own reason is the chip's tooltip: the chip stays one or two words. */
export function dialChip(account: ProviderAccount | undefined): { tone: "good" | "bad"; text: string } | null {
  if (!account?.ok || account.can_dial === null || account.can_dial === undefined) return null;
  return account.can_dial
    ? { tone: "good", text: "Traffic allowed" }
    : { tone: "bad", text: "Traffic blocked" };
}

/** The status line: the last gateway dial and what it found. */
export function gatewayLine(check: GatewayCheck | null | undefined): { tone: "good" | "bad" | "neutral"; text: string } {
  if (!check) return { tone: "neutral", text: "Gateway not checked yet" };
  if (check.ok) return { tone: "good", text: `Gateway verified · ${check.ms} ms` };
  return { tone: "bad", text: `Gateway failed · ${check.detail || check.code}` };
}

/** The error or warning under the card, or nothing. */
export function accountNotice(
  account: ProviderAccount | undefined,
): { tone: "bad" | "warn"; short: string; full?: string } | null {
  if (!account?.connected) return null;
  if (account.needs === "developer_token") return { tone: "warn", short: "Add the developer token to read the balance" };
  if (!account.ok && account.error) return { tone: "bad", short: account.error };
  if (account.warning) return { tone: "warn", short: account.warning };
  return null;
}
