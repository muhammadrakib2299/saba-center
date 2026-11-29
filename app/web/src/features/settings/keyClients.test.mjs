import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { clientChoiceLabel, clientMissing, isClientId } from "./keyClients.ts";

/* D252: a delivery key on the site is made with its client or not at all. One made without was
   refused at /upload after the sender had chosen 618 accounts. */

const ID = "5f0c1d2e-0000-4000-8000-00000000000a";

test("a client's id is 32 hex digits, with or without its dashes", () => {
  assert.equal(isClientId(ID), true);
  assert.equal(isClientId(ID.replaceAll("-", "").toUpperCase()), true);
  assert.equal(isClientId(" " + ID + " "), true);
  for (const not of ["", "asha@example.test", "5f0c1d2e-0000-4000-8000", "g".repeat(32)]) {
    assert.equal(isClientId(not), false, not);
  }
});

test("a choice says who, a short id, and what they hold", () => {
  assert.equal(
    clientChoiceLabel({ tenant_id: ID, label: "Asha Rahman", status: "active", accounts: 1200 }),
    "Asha Rahman · 5f0c1d2e… · 1,200 accounts",
  );
  assert.equal(
    clientChoiceLabel({ tenant_id: ID, label: "", status: "suspended", accounts: 0 }),
    "Unnamed client · 5f0c1d2e… · suspended at the hub",
  );
});

test("a delivery key needs a client only where the hub takes deliveries", () => {
  const base = { delivers: true, hubConnected: true, mayTie: true, client: "" };
  assert.match(clientMissing(base), /Choose whose files/);
  assert.match(clientMissing({ ...base, client: "client 7" }), /not a client's ID/);
  assert.match(clientMissing({ ...base, mayTie: false, client: ID }), /manage the hub/);
  assert.equal(clientMissing({ ...base, client: ID }), null);
  assert.equal(clientMissing({ ...base, hubConnected: false }), null);
  assert.equal(clientMissing({ ...base, delivers: false }), null);
});

test("the key list offers Set client where a key needs one, not a hint to go and edit", () => {
  const source = readFileSync(new URL("./ApiKeys.tsx", import.meta.url), "utf8");
  assert.match(source, /needs_client/);
  assert.match(source, /function SetClientDialog/);
  assert.doesNotMatch(source, /needs a client: Edit/);
});
