"use strict";
/**
 * A batch as the window shows it: the hub's status, in plain words, with each problem file
 * named by the number it holds -- which only this PC knows (`send.cjs` keeps the index).
 */

const STATES = {
  open: "Sending",
  received: "Waiting to be checked",
  processing: "Being checked",
  done: "Done",
  failed: "Failed",
};

function count(value) {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.floor(number) : 0;
}

function when(value) {
  return typeof value === "string" && !Number.isNaN(Date.parse(value)) ? value : null;
}

function shapeBatch(raw, phones = null) {
  if (!raw || typeof raw !== "object") return null;
  const accounts = raw.accounts && typeof raw.accounts === "object" ? raw.accounts : {};
  const files = raw.files && typeof raw.files === "object" ? raw.files : {};
  const state = Object.prototype.hasOwnProperty.call(STATES, raw.state) ? raw.state : "unknown";
  const problems = Array.isArray(raw.problems) ? raw.problems.slice(0, 100) : [];
  return {
    batchId: typeof raw.batch_id === "string" ? raw.batch_id : "",
    state,
    label: STATES[state] || "Unknown",
    note: typeof raw.note === "string" ? raw.note : null,
    files: count(raw.file_count),
    bytes: count(raw.total_bytes),
    accepted: count(accounts.accepted),
    duplicate: count(accounts.duplicate),
    rejected: count(accounts.rejected),
    quarantined: count(accounts.quarantined),
    pending: count(files.pending),
    problems: problems.map((problem) => {
      const position = Number.isInteger(problem.position) ? problem.position : -1;
      const phone = phones && position >= 0 && typeof phones[position] === "string" ? phones[position] : null;
      return {
        position,
        phone,
        state: problem.state === "quarantined" ? "quarantined" : "rejected",
        reason: typeof problem.reason === "string" && problem.reason ? problem.reason : "Not accepted.",
      };
    }),
    createdAt: when(raw.created_at),
    committedAt: when(raw.committed_at),
    finishedAt: when(raw.finished_at),
    error: typeof raw.error === "string" ? raw.error : null,
  };
}

module.exports = { shapeBatch, STATES };
