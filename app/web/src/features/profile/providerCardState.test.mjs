import { test } from "node:test";
import assert from "node:assert/strict";

import {
  accountNotice,
  balanceFigure,
  canDisconnect,
  dialChip,
  doorsLabel,
  disconnectedToast,
  funds,
  gatewayLine,
  planLine,
  providerState,
  traffic,
} from "./providerCardState.ts";

const exits = { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 };

/* The server cannot disconnect an identity read from `.env` (`proxy_provider.disconnect` raises
   "No proxy account is connected in the app."): the card offered it anyway, and the confirm
   ended in an error toast. */

test("a Kookeey identity from the environment cannot be disconnected here", () => {
  assert.equal(canDisconnect("kookeey", { connected: true, source: "env", exits }), false);
});

test("an identity connected in the app can be disconnected", () => {
  assert.equal(canDisconnect("kookeey", { connected: true, source: "app", exits }), true);
  assert.equal(canDisconnect("nodemaven", { connected: true, exits }), true);
});

test("nothing connected offers no disconnect", () => {
  assert.equal(canDisconnect("kookeey", { connected: false, exits }), false);
});

test("the state word tells the environment apart from the app", () => {
  assert.equal(providerState({ connected: true, source: "env", exits }).word, "from the environment");
  assert.equal(providerState({ connected: true, source: "app", exits }).word, "connected");
  assert.equal(providerState({ connected: false, exits }).word, "not connected");
  assert.equal(providerState({ connected: true, locked: true, exits }).word, "vault locked");
});

test("disconnecting the app identity over an environment one says dials fall back to it", () => {
  assert.deepEqual(disconnectedToast("kookeey", { source: "env" }), {
    title: "Kookeey disconnected",
    detail: "Dials use the environment's identity again",
  });
  assert.deepEqual(disconnectedToast("nodemaven", null), { title: "NodeMaven disconnected", detail: undefined });
});

/* ------------------------------------------------------------------ the balance (2026-11-09) */

const account = (over = {}) => ({
  provider: "nodemaven",
  connected: true,
  ok: true,
  traffic: { left_bytes: 999_686_292, total_bytes: null, updated_at: null },
  funds: null,
  plan: { name: "Start", status: "active", valid_until: "2026-11-18T13:43:00Z" },
  can_dial: true,
  reason: "Proxy requests are allowed.",
  gateway_check: null,
  ...over,
});

test("traffic reads in decimal units, the way the providers sell it", () => {
  assert.equal(traffic(999_686_292), "1.00 GB");
  assert.equal(traffic(1_580_000_000), "1.58 GB");
  assert.equal(traffic(3_140_000_000), "3.14 GB");
  assert.equal(traffic(25_400_000_000), "25.4 GB");
  assert.equal(traffic(856_000_000), "856 MB");
  assert.equal(traffic(4_200_000), "4.2 MB");
  assert.equal(traffic(-18_671_428), "−19 MB"); // NodeMaven's dashboard says −19 MB
  assert.equal(traffic(null), "—");
});

test("money carries its own currency sign", () => {
  assert.equal(funds(176, "CNY"), "¥1.76");
  assert.equal(funds(1060, "USD"), "$10.60");
  assert.equal(funds(-5, "CNY"), "−¥0.05");
  assert.equal(funds(500, "THB"), "THB 5.00");
});

test("the headline is the traffic left, toned by how much", () => {
  assert.deepEqual(
    { ...balanceFigure(account({ traffic: { left_bytes: 1_580_000_000, total_bytes: 2_000_000_000 } })), tip: undefined },
    {
      value: "1.58 GB",
      tone: "good",
      caption: "of 2.00 GB",
      tip: undefined,
      meter: { value: 1_580_000_000, max: 2_000_000_000 },
    },
  );
  // no total bought, no bar to fill
  assert.equal(balanceFigure(account()).meter, undefined);
  assert.equal(balanceFigure(account({ traffic: { left_bytes: 150e6, total_bytes: null } })).tone, "warn");
  const overdrawn = balanceFigure(account({ traffic: { left_bytes: -18_671_428, total_bytes: null } }));
  assert.equal(overdrawn.tone, "bad");
  assert.equal(overdrawn.caption, "overdrawn");
  const spent = balanceFigure(account({ traffic: { left_bytes: -5e6, total_bytes: 2e9 } }));
  assert.deepEqual(spent.meter, { value: 0, max: 2e9 });
});

test("with no traffic figure the money is the headline", () => {
  const figure = balanceFigure(account({ traffic: null, funds: { cents: 176, currency: "CNY", unbilled_cents: 10 } }));
  assert.equal(figure.value, "¥1.76");
  assert.equal(figure.caption, "funds");
  assert.match(figure.tip, /¥0\.10 not yet billed/);
});

test("a read that failed shows no figure it does not have", () => {
  const figure = balanceFigure(account({ ok: false, error: "kookeey answered 10059: Signature error" }));
  assert.equal(figure.value, "—");
  assert.equal(figure.tip, "kookeey answered 10059: Signature error");
  assert.equal(balanceFigure(account({ connected: false })), null);
});

test("the plan line says how long is left", () => {
  const now = Date.parse("2026-11-09T12:00:00Z");
  assert.equal(planLine(account(), now), "Start · active · 9 days left");
  // a plan read seconds after it was bought for 21 days still has 21 days, not 20
  const almost21 = new Date(now + 21 * 86_400_000 - 30_000).toISOString();
  assert.equal(planLine(account({ plan: { name: "Starter", status: null, valid_until: almost21 } }), now), "Starter · 21 days left");
  const hours = new Date(now + 5 * 3_600_000).toISOString();
  assert.equal(planLine(account({ plan: { name: "Start", status: "active", valid_until: hours } }), now), "Start · active · last day");
  assert.equal(planLine(account({ plan: { name: "Starter", status: null, valid_until: "2026-11-01T00:00:00Z" } }), now), "Starter · expired");
  assert.equal(planLine(account({ plan: { name: "", status: "unknown", valid_until: null } }), now), null);
});

test("the dial chip and the gateway line say what was found", () => {
  assert.deepEqual(dialChip(account()), { tone: "good", text: "Traffic allowed" });
  // the provider's sentence is the tooltip; the chip itself stays short
  assert.deepEqual(dialChip(account({ can_dial: false, reason: "Traffic limit reached. Top up or raise the limit." })), {
    tone: "bad",
    text: "Traffic blocked",
  });
  assert.equal(dialChip(account({ can_dial: null })), null);
  assert.deepEqual(gatewayLine(null), { tone: "neutral", text: "Gateway not checked yet" });
  assert.deepEqual(gatewayLine({ ok: true, ms: 382, code: "reachable", detail: "" }), {
    tone: "good",
    text: "Gateway verified · 382 ms",
  });
  assert.equal(gatewayLine({ ok: false, ms: 0, code: "auth_failed", detail: "refused" }).text, "Gateway failed · refused");
});

test("the notice asks for the developer token before anything else", () => {
  assert.deepEqual(accountNotice(account({ ok: false, needs: "developer_token", error: "Add the developer ID" })), {
    tone: "warn",
    short: "Add the developer token to read the balance",
  });
  assert.deepEqual(accountNotice(account({ ok: false, error: "NodeMaven refused the API key (HTTP 401)" })), {
    tone: "bad",
    short: "NodeMaven refused the API key (HTTP 401)",
  });
  assert.equal(accountNotice(account()), null);
});

/* NodeMaven has two doors into one pool — SOCKS5 1080 and HTTP 8080. The connect dialog asked
   the operator to pick one until 2026-11-09; now both are dialled, and the card says which
   answer, the door in use first. An account connected before then knows only its own door. */
test("the card says which of NodeMaven's doors answer, the one in use first", () => {
  const view = { connected: true, exits };
  const doors = (socks5, http) => ({ socks5: { port: 1080, ok: socks5 }, http: { port: 8080, ok: http } });
  assert.equal(doorsLabel({ ...view, gateway_scheme: "socks5" }), "SOCKS5", "connected before both were dialled");
  assert.equal(doorsLabel({ ...view, gateway_scheme: "socks5", gateways: doors(true, true) }), "SOCKS5 + HTTP");
  assert.equal(doorsLabel({ ...view, gateway_scheme: "http", gateways: doors(true, true) }), "HTTP + SOCKS5");
  assert.equal(doorsLabel({ ...view, gateway_scheme: "http", gateways: doors(false, true) }), "HTTP");
  assert.equal(doorsLabel({ ...view, gateway_scheme: "socks5", gateways: doors(false, false) }), "SOCKS5");
  assert.equal(doorsLabel({ ...view }), "SOCKS5", "no door said at all");
});
