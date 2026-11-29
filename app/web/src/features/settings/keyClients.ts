/**
 * Choosing whose files a delivery key sends (D234, D252) — the small rules behind the picker.
 *
 * A key that delivers on center.sabamobela.com is tied to one client, set once. It used to be
 * set by pasting 36 characters copied off the end of the client's page address on the website's
 * Admin Portal; the step was skipped, and the key was refused at /upload with the sender's 618
 * accounts already chosen. The picker offers the clients the hub knows, named as the team named
 * them on earlier keys, and keeps pasting for one the hub has not met.
 */

type Choice = {
  tenant_id: string;
  label: string;
  status: string;
  accounts: number;
};

const UUID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$/i;

/** A client's id as the server takes one: 32 hex digits, with or without the four dashes. */
export function isClientId(value: string): boolean {
  return UUID.test(value.trim());
}

/** One line in the picker: what the team calls them, a short id to tell two apart, and stock. */
export function clientChoiceLabel(client: Choice): string {
  const name = client.label.trim() || "Unnamed client";
  const id = `${client.tenant_id.slice(0, 8)}…`;
  const parts = [name, id];
  if (client.accounts > 0) parts.push(`${client.accounts.toLocaleString("en-US")} accounts`);
  if (client.status === "suspended") parts.push("suspended at the hub");
  return parts.join(" · ");
}

/** Whether a key may be created as the dialog stands: a delivery key on a site that hands
 *  deliveries to the hub needs a client, and a person who may tie one. */
export function clientMissing(opts: {
  delivers: boolean;
  hubConnected: boolean;
  mayTie: boolean;
  client: string;
}): string | null {
  if (!opts.delivers || !opts.hubConnected) return null;
  if (!opts.mayTie) return "Tying a key to a client needs the permission to manage the hub. Ask an owner.";
  if (!opts.client.trim()) return "Choose whose files this key will send.";
  if (!isClientId(opts.client)) return "That is not a client's ID: 32 letters and digits, in five groups.";
  return null;
}
