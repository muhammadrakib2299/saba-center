/* The buyer's card: one switch, one word, and no buyer out of sight (D266). */

import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { byReach, cardStatus, isKnownBot, presetsFor, sellsLive, shortName } from "./buyerWords.ts";

const READY = {
  active: true,
  peer_id: 1,
  sources: [{ phone: "1" }],
  live_runs_enabled: true,
  supports_automated_settlement: true,
};

test("live runs are on when a run may both sell and settle, and off for anything less", () => {
  assert.equal(sellsLive(READY), true);
  assert.equal(sellsLive({ ...READY, live_runs_enabled: false }), false);
  assert.equal(sellsLive({ ...READY, supports_automated_settlement: false }), false);
});

test("the card says the first thing that stands between the buyer and a sale", () => {
  const word = (changes) => cardStatus({ ...READY, ...changes }).word;
  assert.equal(word({}), "ready");
  assert.equal(word({ live_runs_enabled: false }), "by hand");
  assert.equal(word({ supports_automated_settlement: false }), "by hand");
  assert.equal(word({ sources: [], live_runs_enabled: false }), "no route");
  assert.equal(word({ peer_id: null, sources: [] }), "not pinned");
  assert.equal(word({ active: false, peer_id: null }), "paused");
  assert.equal(cardStatus(READY).tone, "good");
  assert.notEqual(cardStatus({ ...READY, live_runs_enabled: false }).tone, "good", "green is for ready alone");
});

test("a buyer the chosen account does not reach is still on the page", () => {
  const [a, b, c] = [["1"], ["2"], []].map((phones, id) => ({ id, sources: phones.map((phone) => ({ phone })) }));
  assert.deepEqual(byReach([a, b, c], "1"), { reached: [a], others: [b, c] });
  assert.deepEqual(byReach([a, b, c], ""), { reached: [a, b, c], others: [] });
});

test("a known bot is offered in Add buyer only while it is not in the list", () => {
  const all = presetsFor([]);
  const left = presetsFor(all.filter((preset) => preset.key !== "tg_cheetah"));
  assert.deepEqual(left.map((preset) => preset.key), ["tg_cheetah"]);
  assert.deepEqual(presetsFor([{ bot_handle: "@elitetgbot" }]).length, all.length - 1);
});

test("the bots the page knows are the ones the server knows", () => {
  // A deleted known buyer stays deleted, so this list is the way back for every one of them.
  const seeds = readFileSync(new URL("../../../../server/services/buyers.py", import.meta.url), "utf8");
  const theirs = [...seeds.matchAll(/^ {8}key="(\w+)",[\s\S]*?^ {8}bot_handle="(@\w+)",/gm)].map((m) => m.slice(1));
  assert.ok(theirs.length >= 7);
  assert.deepEqual(presetsFor([]).map((preset) => [preset.key, preset.bot_handle]), theirs);
});

test("Add buyer does not ask what the server answers itself for a known bot", () => {
  assert.equal(isKnownBot(" elitetgbot "), true);
  assert.equal(isKnownBot("@like_star_bot"), false);
  assert.equal(isKnownBot(""), false);
  const page = readFileSync(new URL("./BuyersPage.tsx", import.meta.url), "utf8");
  assert.match(page, /setStep\(known \? 4 : 3\)/);
  assert.match(page, /known && s === 4 \? 2 :/, "and Back skips it too");
  assert.doesNotMatch(page, /"Immediate"/, "a window nobody has said is not no window");
});

test("seven buyers' prices fit beside the best one", () => {
  // Headed with their full names they pushed *Best* off a 1500 px screen.
  assert.equal(shortName({ short_name: " Super ", display_name: "TGIN BOT (Super Receiver)" }), "Super");
  assert.equal(shortName({ short_name: "  ", display_name: "TG GET" }), "TG GET");
  assert.equal(shortName({ short_name: null, display_name: "TG GET" }), "TG GET");
  const page = readFileSync(new URL("../prices/PricesPage.tsx", import.meta.url), "utf8");
  assert.match(page, /header: shortName\(buyer\),\s+title: buyer\.display_name,\s+width: "96px"/);
});

test("there is one switch on the card, and no page speaks of a second", () => {
  const src = new URL("../../", import.meta.url);
  const read = (name) => readFileSync(new URL(name, src), "utf8");
  const card = read("features/buyers/BuyerCard.tsx");
  assert.equal(card.match(/<Toggle\b/g)?.length, 1);
  // The server turns settling on with it, and leaves it on when live runs go off.
  assert.match(card, /api\.patchBuyer\(buyer\.key, \{ live_runs_enabled: enabled \}\)/);
  assert.match(card, /signs the account out/, "what the one switch allows is said before it is on");

  const files = readdirSync(fileURLToPath(src), { recursive: true }).filter((name) => /\.tsx?$/.test(name));
  assert.ok(files.length > 100);
  for (const name of files) {
    const drawn = read(name.replaceAll("\\", "/")).replace(/\/\*[\s\S]*?\*\//g, "");
    assert.equal(drawn.match(/auto-settle|two switches/i), null, name);
  }
});

test("the sell dialog reads the same one switch", () => {
  const dialog = readFileSync(new URL("../inventory/SellSelection.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(dialog, /\.live_runs_enabled|\.supports_automated_settlement/);
  assert.match(dialog, /sellsLive\(/);
});
