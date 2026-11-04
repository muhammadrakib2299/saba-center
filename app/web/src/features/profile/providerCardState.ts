import type { Tone } from "../../components/ui";

export type ProviderView = {
  connected: boolean;
  source?: string | null;
  locked?: boolean;
  gateway?: string | null;
  balance_cents?: number | null;
  exits: { total: number; ok: number; degraded: number; dead: number; unknown: number };
};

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

/** Whether Disconnect is offered. The server cannot remove an identity read from `.env`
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
