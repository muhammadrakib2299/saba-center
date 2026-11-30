import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  choosable,
  clientChoiceLabel,
  clientDetail,
  clientPageUrl,
  clientTitle,
  isClientId,
  newClientUrl,
  offeredScopes,
  searchable,
  sendByApi,
  whoseMissing,
} from "./keyClients.ts";

/* D252, D254: a delivery key on the site says whose accounts it sends -- the team's own or one
   client's -- or it is not made. On 30 Nov 2026 nobody could make one: the hub had met no
   client and no page showed the id the dialog asked for. */

const ID = "5f0c1d2e-0000-4000-8000-00000000000a";

test("an Account ID is 32 hex digits, with or without its dashes", () => {
  assert.equal(isClientId(ID), true);
  assert.equal(isClientId(ID.replaceAll("-", "").toUpperCase()), true);
  assert.equal(isClientId(" " + ID + " "), true);
  for (const not of ["", "asha@example.test", "5f0c1d2e-0000-4000-8000", "g".repeat(32)]) {
    assert.equal(isClientId(not), false, not);
  }
});

test("a search needs two characters, as the website asks", () => {
  assert.equal(searchable("a"), false);
  assert.equal(searchable(" as "), true);
});

test("a client is called by the team's name, the website's, or their address", () => {
  const base = { tenant_id: ID, status: "active", accounts: 0 };
  assert.equal(clientTitle({ ...base, label: "Asha", name: "Asha Rahman", email: "a@example.test" }), "Asha");
  assert.equal(clientTitle({ ...base, label: "", name: "Asha Rahman", email: "a@example.test" }), "Asha Rahman");
  assert.equal(clientTitle({ ...base, label: "", name: "", email: "a@example.test" }), "a@example.test");
  assert.equal(clientTitle({ ...base, label: "" }), "Unnamed client");
});

test("the line under a client says their address and where they stand at the hub", () => {
  const asha = { tenant_id: ID, label: "", name: "Asha Rahman", email: "a@example.test", status: "active", accounts: 1200 };
  assert.equal(clientDetail(asha), "a@example.test · 1,200 accounts at the hub");
  assert.equal(clientDetail({ ...asha, accounts: 0, status: "unknown" }), "a@example.test · new to the hub");
  assert.equal(clientDetail({ ...asha, status: "suspended" }), "a@example.test · suspended at the hub");
  assert.match(clientDetail({ ...asha, website_status: "pending" }), /email not confirmed yet/);
});

test("a plain choice says who, a short id, and what they hold", () => {
  assert.equal(
    clientChoiceLabel({ tenant_id: ID, label: "Asha Rahman", status: "active", accounts: 1200 }),
    "Asha Rahman · 5f0c1d2e… · 1,200 accounts",
  );
  assert.equal(
    clientChoiceLabel({ tenant_id: ID, label: "", status: "suspended", accounts: 0 }),
    "Unnamed client · 5f0c1d2e… · suspended at the hub",
  );
});

test("a client suspended at the hub, or blocked or closed on the website, is not chosen", () => {
  const base = { tenant_id: ID, label: "", status: "active", accounts: 0 };
  assert.equal(choosable(base), true);
  assert.equal(choosable({ ...base, status: "suspended" }), false);
  assert.equal(choosable({ ...base, website_status: "suspended" }), false);
  assert.equal(choosable({ ...base, website_status: "closed" }), false);
  assert.equal(choosable({ ...base, website_status: "pending" }), true);
});

test("a delivery key says whose accounts only where the hub takes deliveries", () => {
  const base = { delivers: true, hubConnected: true, mayTie: true, whose: null, client: "" };
  assert.match(whoseMissing(base), /Our team, or a client/);
  assert.equal(whoseMissing({ ...base, whose: "team" }), null);
  assert.match(whoseMissing({ ...base, whose: "client" }), /Find the client/);
  assert.match(whoseMissing({ ...base, whose: "client", client: "client 7" }), /not an Account ID/);
  assert.equal(whoseMissing({ ...base, whose: "client", client: ID }), null);
  assert.match(whoseMissing({ ...base, mayTie: false, whose: "team" }), /manage the hub/);
  assert.equal(whoseMissing({ ...base, hubConnected: false }), null);
  assert.equal(whoseMissing({ ...base, delivers: false }), null);
});

test("on a server only the permissions a key can use from another machine are offered", () => {
  const scopes = [
    { key: "imports.run", label: "Import", description: "", remote: true },
    { key: "settings.manage", label: "Change settings", description: "", remote: false },
  ];
  assert.deepEqual(offeredScopes(scopes, true).map((s) => s.key), ["imports.run"]);
  assert.equal(offeredScopes(scopes, false).length, 2);
});

test("a client's page and the Clients page are the website's own", () => {
  assert.equal(
    clientPageUrl("https://sabamobela.com/", ID.toUpperCase()),
    `https://sabamobela.com/admin/clients/${ID}`,
  );
  assert.equal(clientPageUrl(null, ID), null);
  assert.equal(clientPageUrl("https://sabamobela.com", "not-an-id"), null);
  assert.equal(newClientUrl("https://sabamobela.com"), "https://sabamobela.com/admin/clients");
});

test("Send by API names the real routes and sends the key as a header", () => {
  const lines = sendByApi("https://center.example/", "tgs_abc_def");
  assert.match(lines[0].line, /-H "x-api-key: tgs_abc_def" https:\/\/center\.example\/api\/v1\/imports\/key$/);
  assert.match(lines[1].line, /-F "file=@accounts\.zip".*https:\/\/center\.example\/api\/v1\/imports\/upload$/);
});

test("the key list offers to set whose where a key needs it, not a hint to go and edit", () => {
  const source = readFileSync(new URL("./ApiKeys.tsx", import.meta.url), "utf8");
  assert.match(source, /needs_client/);
  assert.match(source, /function SetClientDialog/);
  assert.match(source, /function WhosePicker/);
  assert.doesNotMatch(source, /needs a client: Edit/);
  // The hint that sent people to an address's last characters is gone (D254).
  assert.doesNotMatch(source, /last part of their page's address/);
});

test("no dialog keeps a client out of sight: leaving A client forgets it (review of D254)", () => {
  const source = readFileSync(new URL("./ApiKeys.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(source, /onWhose=\{setWhose\}/);
  assert.equal(source.match(/chooseWhose\(next, setWhose, setClient, setClientLabel\)/g)?.length, 3);
});
