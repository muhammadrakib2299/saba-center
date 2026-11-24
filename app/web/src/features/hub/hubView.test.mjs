/* The hub's pages: their tabs, links and words (H-16, D220). */
import assert from "node:assert/strict";
import { describe, it, test } from "node:test";

import {
  HUB_TABS,
  accountState,
  alertWords,
  batchState,
  bytes,
  dataLine,
  familyOf,
  lastFourteenDays,
  leaseEnd,
  manageUrl,
  phoneTail,
  shortId,
  tabOf,
  timeLeft,
  typeFilter,
} from "./hubView.ts";

test("a path opens its tab, and anything else under /hub is the overview", () => {
  assert.equal(tabOf("/hub"), "overview");
  assert.equal(tabOf("/hub/installations"), "installations");
  assert.equal(tabOf("/hub/log"), "log");
  assert.equal(tabOf("/hub/deliveries"), "deliveries");
  assert.equal(tabOf("/hub/clients"), "clients");
  assert.equal(tabOf("/hub/alerts"), "alerts");
  assert.equal(tabOf("/hub/elsewhere"), "overview");
});

test("a client's installation is managed under the client; the team's under the team", () => {
  assert.equal(
    manageUrl({ kind: "client", tenant_id: "5f0c1d2e-0000-4000-8000-000000000001" }),
    "https://sabamobela.com/admin/customers/5f0c1d2e-0000-4000-8000-000000000001",
  );
  assert.equal(manageUrl({ kind: "team", tenant_id: null }), "https://sabamobela.com/admin/team");
  assert.equal(manageUrl({ kind: "client", tenant_id: null }), "https://sabamobela.com/admin/team");
});

test("an id keeps its ends, and a short one is left alone", () => {
  assert.equal(shortId("DV-0123456789abcdef"), "DV-012…abcdef");
  assert.equal(shortId("DV-1234"), "DV-1234");
});

test("a word in the type box is a family; a dotted type is itself; blank is everything", () => {
  assert.equal(typeFilter("sale"), "sale.");
  assert.equal(typeFilter(" Sale.Completed "), "sale.completed");
  assert.equal(typeFilter("  "), undefined);
  assert.equal(familyOf("sale.completed"), "sale");
  assert.equal(familyOf("heartbeat"), "heartbeat");
});

test("an event's data reads in one short line", () => {
  assert.equal(dataLine({ to: "sold", price: 1.5 }), "to: sold · price: 1.5");
  assert.equal(dataLine({ note: "x".repeat(200) }, 20).length, 20);
});

test("fourteen days, every one of them, a quiet day a zero", () => {
  const days = lastFourteenDays(
    [
      { day: "2026-11-24", count: 5 },
      { day: "2026-11-20", count: 2 },
    ],
    new Date(Date.UTC(2026, 10, 24, 15)),
  );
  assert.equal(days.length, 14);
  assert.deepEqual(days.at(-1), { label: "11-24", value: 5 });
  assert.deepEqual(days.at(-5), { label: "11-20", value: 2 });
  assert.equal(days[0].label, "11-11");
  assert.equal(days.filter((day) => day.value === 0).length, 12);
});

test("a size reads in its best unit", () => {
  assert.equal(bytes(950), "950 B");
  assert.equal(bytes(12_700), "12 KB");
  assert.equal(bytes(3.1 * 1024 * 1024), "3.1 MB");
});

test("a batch's state is a word and a tone", () => {
  assert.deepEqual(batchState("received"), { label: "Waiting", tone: "accent" });
  assert.deepEqual(batchState("failed"), { label: "Failed", tone: "bad" });
  assert.equal(batchState("something new").label, "something new");
});

test("an alert says what it is about", () => {
  assert.equal(alertWords("limit.daily_limit"), "A limit refused a client");
  assert.equal(alertWords("limits.changed"), "Limits changed");
  assert.equal(alertWords("sync.lag"), "sync lag");
});


describe("accounts and leases (H-30)", () => {
  it("open their own tabs", () => {
    assert.equal(tabOf("/hub/accounts"), "accounts");
    assert.equal(tabOf("/hub/assignments"), "assignments");
    assert.ok(HUB_TABS.some((tab) => tab.value === "accounts"));
  });

  it("say an account's state in a word with its tone", () => {
    assert.deepEqual(accountState("review"), { label: "In review", tone: "warn" });
    assert.deepEqual(accountState("available"), { label: "Free", tone: "good" });
    assert.equal(accountState("odd").label, "odd");
  });

  it("show a number by its last digits only", () => {
    assert.equal(phoneTail("0445"), "…0445");
  });

  it("say how long a lease has left", () => {
    const now = new Date("2026-11-24T10:00:00Z");
    assert.equal(timeLeft("2026-11-24T10:04:00Z", now), "4 min");
    assert.equal(timeLeft("2026-11-24T10:00:40Z", now), "40 s");
    assert.equal(timeLeft("2026-11-24T09:59:00Z", now), "ran out");
    assert.equal(timeLeft(null, now), "");
  });

  it("say why a lease ended", () => {
    assert.equal(leaseEnd("silent", null), "Ran out: the computer went silent");
    assert.equal(leaseEnd("completed", "gone"), "Finished: gone");
    assert.equal(leaseEnd("released", null), "Given back");
  });
});
