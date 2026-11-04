import { Pill } from "./ui";

/** The proxy vendor an exit came from, when the app knows it. One stamp, neutral, everywhere —
 *  Inventory's Health cell, the drawer's exit row, the import review and the exits table each
 *  drew their own coloured badge, and an unknown vendor read "OTHER" on every row. */
export function ProviderBadge({ provider }: { provider?: string | null }) {
  const name = (provider ?? "").toLowerCase();
  if (name !== "nodemaven" && name !== "kookeey") return null;
  return <Pill value={name} kind="plain" size="sm" tone="neutral" />;
}
