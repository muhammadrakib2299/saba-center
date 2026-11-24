"use strict";
/**
 * Words and numbers for the window. Plain functions: the window loads this file as a script,
 * and the tests require it.
 */
(function (root) {
  function bytes(value) {
    const size = Number(value) || 0;
    if (size < 1024) return `${size} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let amount = size / 1024;
    let unit = 0;
    while (amount >= 1024 && unit < units.length - 1) {
      amount /= 1024;
      unit += 1;
    }
    return `${amount >= 100 ? Math.round(amount) : amount.toFixed(1)} ${units[unit]}`;
  }

  function plural(count, one, many) {
    return `${Number(count).toLocaleString("en")} ${count === 1 ? one : many}`;
  }

  /** `{text, batch, percent}` for a progress event; null when there is nothing to show. */
  function progressText(progress) {
    if (!progress || typeof progress !== "object") return null;
    const total = Number(progress.total) || 0;
    const done = Number(progress.done) || 0;
    const percent = total > 0 ? Math.max(0, Math.min(100, Math.round((done / total) * 100))) : 0;
    const batch = Number(progress.batches) > 1 ? `Batch ${progress.batch} of ${progress.batches}` : "";
    if (progress.step === "sealing") {
      return { text: `Sealing ${done.toLocaleString("en")} of ${plural(total, "account", "accounts")}`, batch, percent };
    }
    if (progress.step === "sending") return { text: `Sending ${bytes(done)} of ${bytes(total)}`, batch, percent };
    if (progress.step === "committing") return { text: "Finishing", batch, percent: 100 };
    return null;
  }

  function initials(member) {
    const name = member && (member.display_name || member.email) ? String(member.display_name || member.email) : "";
    const parts = name.split(/[\s@._-]+/).filter(Boolean);
    const letters = parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2);
    return letters.toUpperCase() || "?";
  }

  function when(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }

  /** The shares of a batch's accounts, for its bar: `[{kind, percent}]`, empty kinds left out. */
  function shares(batch) {
    const kinds = ["accepted", "duplicate", "rejected", "quarantined"];
    const total = kinds.reduce((sum, kind) => sum + (Number(batch[kind]) || 0), 0);
    if (!total) return [];
    return kinds
      .filter((kind) => Number(batch[kind]) > 0)
      .map((kind) => ({ kind, percent: (Number(batch[kind]) / total) * 100 }));
  }

  const api = { bytes, plural, progressText, initials, when, shares };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SabaFormat = api;
})(typeof window !== "undefined" ? window : globalThis);
