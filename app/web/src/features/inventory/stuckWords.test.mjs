import assert from "node:assert/strict";
import { test } from "node:test";

import { stuckWords } from "./stuckWords.ts";

/* A row of Inventory, as `GET /accounts` sends it: the last verdict, Telegram's own wait, and
   `retry_at` — when the app asks about it again by itself (D175), or null when it will not. */

const NOW = Date.parse("2026-11-18T12:00:00.000Z");
const at = (minutes) => new Date(NOW + minutes * 60_000).toISOString();
const row = (over = {}) => ({ verify_result: "unreachable", flood_until: null, retry_at: null, ...over });

test("a row that is not stuck has no words", () => {
  assert.equal(stuckWords(row({ verify_result: "alive" }), NOW), null);
  assert.equal(stuckWords(row({ verify_result: null }), NOW), null);
});

test("a stuck row the app is mending says when it tries again, and that nothing is to be done", () => {
  const words = stuckWords(row({ retry_at: at(125) }), NOW);
  assert.equal(words.text, "unreachable · retry in 2h 5m");
  assert.equal(words.tone, "warn");
  // The three things it tries, in order — a person reading the tip should not reach for the menu.
  assert.match(words.tip, /by itself/);
  assert.match(words.tip, /same provider/);
  assert.match(words.tip, /other connected provider/);
  assert.doesNotMatch(words.tip, /Try a fresh exit/);
});

test("a wait that is up says the next pass takes it, never 'in due now'", () => {
  const words = stuckWords(row({ retry_at: at(-10) }), NOW);
  assert.equal(words.text, "unreachable · retry due");
  assert.match(words.tip, /next hourly pass/);
  assert.doesNotMatch(words.text, /in due/);
});

test("a stuck row nothing retries says so, and names the two buttons", () => {
  // The switch is off, the fourteen days are over, or it is not one the app dials.
  const words = stuckWords(row(), NOW);
  assert.equal(words.text, "unreachable");
  assert.match(words.tip, /not retried by itself/i);
  assert.match(words.tip, /Fix stuck accounts automatically/);
  assert.match(words.tip, /Try a fresh exit/);
  assert.match(words.tip, /Change proxy/);
});

test("a wait Telegram named is not called unreachable, and its exit is not blamed", () => {
  const words = stuckWords(row({ flood_until: at(90), retry_at: at(90) }), NOW);
  assert.equal(words.text, "Telegram wait");
  assert.equal(words.tone, "info");
  assert.match(words.tip, /Its exit is fine and is not changed/);
  assert.match(words.tip, /asks again by itself/);
});

test("inside Telegram's wait with the fix switched off, it does not promise the app will ask", () => {
  const words = stuckWords(row({ flood_until: at(90) }), NOW);
  assert.equal(words.text, "Telegram wait");
  assert.doesNotMatch(words.tip, /by itself after|asks again by itself/);
  assert.match(words.tip, /Verify now/);
});

test("a wait that is over says who asks next", () => {
  const mending = stuckWords(row({ flood_until: at(-5), retry_at: at(-5) }), NOW);
  assert.equal(mending.text, "wait over");
  assert.match(mending.tip, /next hourly pass/);
  assert.match(mending.tip, /through the exit it has/);

  // It read "verified again on its own within the hour" while the ladder had been off for a month.
  const left = stuckWords(row({ flood_until: at(-5) }), NOW);
  assert.equal(left.text, "wait over");
  assert.doesNotMatch(left.tip, /on its own|by itself within/);
  assert.match(left.tip, /Verify now/);
});
