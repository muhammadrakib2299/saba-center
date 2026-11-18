/**
 * What a country is worth on Inventory, and to whom — from the prices a run would still route on.
 *
 * The *Worth* column and the selection's total took every price the list held, however old.
 * Readiness — and so the run — refuses a price older than six hours (`pricing.DEFAULT_MAX_AGE`):
 * the country reads *no live price* there, and here it read as money (`bugs.md`, 2026-11-18, the
 * owner's decision F). A stale price is now left out of the worth and shown as stale: a number
 * that will not be paid at that figure is not a number to add up.
 */

/** `pricing.DEFAULT_MAX_AGE`: older than this, readiness and routing refuse a price. */
export const PRICE_MAX_AGE_MS = 6 * 60 * 60 * 1000;

/** One buyer's offer for a country. */
export type Offer = { cents: number; buyer: string; name: string };

/** What a country is worth, and to whom — including the parts a single winner cannot say.
 *
 *  `tied` is every buyer paying the top price (one entry when nobody ties), so a free choice
 *  reads as a free choice. `runnersUp` is the same list one price down — what the country is
 *  still worth if the winner fills up, and *who* would pay it.
 *
 *  Both are lists for the same reason. A tie is not a detail: when three buyers pay $1.00 for
 *  Germany, naming whichever one the price list yielded first prints a decision that was never
 *  made. That is as true of the second price as of the first, and `runnerUp` used to be a
 *  single offer — so a second place shared by two buyers showed one of them and hid the other. */
export type BestPrice = Offer & { tied: Offer[]; runnersUp: Offer[] };

export type PriceLike = {
  buyer: string;
  country_iso: string;
  price_cents: number;
  capacity: string;
  closed_by: string | null;
  observed_at: string;
};

export type BuyerLike = { key: string; active: boolean; short_name?: string | null; display_name: string };

export type Worth = {
  /** country → the best live price and who pays it. */
  best: Map<string, BestPrice>;
  /** country → when its newest price was read, for a country whose every price a run would
   *  still take is older than six hours: it has a price, and no worth. */
  stale: Map<string, string>;
};

export function worthByCountry(
  prices: readonly PriceLike[],
  buyers: readonly BuyerLike[],
  now: number = Date.now(),
): Worth {
  /* Short names, because this ends up in a hundred-pixel cell under a price, on every row.
     `TG-LioN | API` truncates there; `TG_Lion` does not. `short_name` is a column on the
     buyer, editable on the Buyers page, and falling back to the display name means a buyer
     added later reads correctly without anyone remembering the field exists. */
  const names = new Map(buyers.map((b) => [b.key, b.short_name?.trim() || b.display_name]));
  const active = new Set(buyers.filter((b) => b.active).map((b) => b.key));

  /* Every offer per country, best first — not just the winner. One winner was two lies at once:
     buyers tie, and a single figure cannot answer *what if that buyer is full tomorrow*. */
  const byCountry = new Map<string, Offer[]>();
  const stale = new Map<string, string>();
  for (const row of prices) {
    // A country you shut for a buyer is not worth anything from that buyer (§242).
    if (!active.has(row.buyer) || row.capacity === "full" || row.closed_by) continue;
    const read = Date.parse(row.observed_at);
    if (Number.isNaN(read) || now - read > PRICE_MAX_AGE_MS) {
      const newest = stale.get(row.country_iso);
      if (!newest || Date.parse(newest) < read) stale.set(row.country_iso, row.observed_at);
      continue;
    }
    const list = byCountry.get(row.country_iso) ?? [];
    list.push({ cents: row.price_cents, buyer: row.buyer, name: names.get(row.buyer) ?? row.buyer });
    byCountry.set(row.country_iso, list);
  }

  const best = new Map<string, BestPrice>();
  for (const [iso, offers] of byCountry) {
    // Price descending, then name, so a tie is drawn in a stable order.
    offers.sort((a, b) => b.cents - a.cents || a.name.localeCompare(b.name));
    const top = offers[0];
    const tied = offers.filter((offer) => offer.cents === top.cents);
    // The *second price*, and everyone who pays it — not the second offer in the list. With
    // three buyers at $1.00 and two at $0.90, the runner-up is $0.90 and it is both of them.
    const nextCents = offers.find((offer) => offer.cents < top.cents)?.cents ?? null;
    const runnersUp = nextCents === null ? [] : offers.filter((offer) => offer.cents === nextCents);
    best.set(iso, { cents: top.cents, buyer: top.buyer, name: top.name, tied, runnersUp });
  }
  // A country with one live price is worth it, whatever else it has that went stale.
  for (const iso of best.keys()) stale.delete(iso);
  return { best, stale };
}
