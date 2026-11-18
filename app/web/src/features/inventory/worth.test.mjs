import { test } from "node:test";
import assert from "node:assert/strict";

import { PRICE_MAX_AGE_MS, worthByCountry } from "./worth.ts";

const NOW = Date.parse("2026-11-18T12:00:00Z");
const ago = (hours) => new Date(NOW - hours * 3600_000).toISOString();
const BUYERS = [
  { key: "tglion", active: true, short_name: "TG_Lion", display_name: "TG-LioN | API" },
  { key: "tg_get2", active: true, short_name: null, display_name: "TG GET" },
];
const price = (buyer, iso, cents, hours) => ({
  buyer,
  country_iso: iso,
  price_cents: cents,
  capacity: "open",
  closed_by: null,
  observed_at: ago(hours),
});

/* The owner's decision F: Worth and the selection total took every price however old, while a
   run refuses one older than six hours. A stale price is shown as stale, not added up. */
test("a price older than six hours is not worth anything, and the country says it is stale", () => {
  const { best, stale } = worthByCountry([price("tglion", "MX", 45, 7)], BUYERS, NOW);
  assert.equal(best.get("MX"), undefined);
  assert.equal(stale.get("MX"), ago(7));
});

test("a fresh price is worth its figure, and a stale one beside it is left out", () => {
  const { best, stale } = worthByCountry(
    [price("tglion", "MX", 90, 8), price("tg_get2", "MX", 40, 1)],
    BUYERS,
    NOW,
  );
  assert.equal(best.get("MX")?.cents, 40);
  assert.equal(best.get("MX")?.name, "TG GET");
  assert.deepEqual(best.get("MX")?.runnersUp, []);
  assert.equal(stale.has("MX"), false);
});

test("six hours is the line readiness draws", () => {
  assert.equal(PRICE_MAX_AGE_MS, 6 * 3600_000);
  assert.equal(worthByCountry([price("tglion", "MX", 45, 5.9)], BUYERS, NOW).best.get("MX")?.cents, 45);
});

test("ties and the next price are kept, as the column draws them", () => {
  const { best } = worthByCountry(
    [price("tglion", "DE", 100, 1), price("tg_get2", "DE", 100, 1), price("tglion", "VE", 30, 1)],
    BUYERS,
    NOW,
  );
  assert.deepEqual(best.get("DE")?.tied.map((offer) => offer.name), ["TG GET", "TG_Lion"]);
});
