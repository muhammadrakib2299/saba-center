/**
 * The two per-country reports as one table: how often a number is found gone, and how often
 * its login code arrives. Pure, so the thresholds and the order can be pinned.
 */
import type { DecayReport, OtpCountry } from "../../api/client";

export type HealthRow = {
  country: string;
  checks: number;
  lost: number;
  lossRate: number | null;
  asked: number;
  arrived: number;
  arrivalRate: number | null;
};

/** Fewer than this and a percentage is noise: one lost of two reads as "50%". */
export const ENOUGH = 5;

/** The two reports as one row a country, worst first: most lost, then fewest codes arriving. */
export function healthRows(decay: DecayReport | undefined, codes: OtpCountry[] | undefined): HealthRow[] {
  const rows = new Map<string, HealthRow>();
  const row = (country: string) => {
    const found = rows.get(country);
    if (found) return found;
    const made: HealthRow = { country, checks: 0, lost: 0, lossRate: null, asked: 0, arrived: 0, arrivalRate: null };
    rows.set(country, made);
    return made;
  };
  for (const item of decay?.by_country ?? []) {
    const target = row(item.country);
    target.checks = item.checks;
    target.lost = item.deaths;
    target.lossRate = item.checks >= ENOUGH ? item.death_rate : null;
  }
  for (const item of codes ?? []) {
    const target = row(item.country);
    target.asked = item.offers;
    target.arrived = item.received;
    target.arrivalRate = item.offers >= ENOUGH ? item.rate : null;
  }
  return [...rows.values()]
    .filter((item) => item.checks >= ENOUGH || item.asked >= ENOUGH)
    .sort(
      (a, b) =>
        b.lost - a.lost || (a.arrivalRate ?? 1) - (b.arrivalRate ?? 1) || a.country.localeCompare(b.country),
    );
}
