"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { Clock } = require("../lib/clock.cjs");
const { Gateway, loopback, pkce } = require("../lib/gateway.cjs");
const { newKey, publicJwk, thumbprint } = require("../lib/keys.cjs");
const { Session, SignedOut } = require("../lib/session.cjs");
const { fakeGateway } = require("./helpers.cjs");

test("the browser is sent to the gateway with everything it needs, and nothing secret", () => {
  const key = newKey();
  const gateway = new Gateway({ base: "https://center.sabamobela.com/api/v1/center/", project: "saba_mobela", privateKey: key, version: "0.1.0", deviceName: "OFFICE-PC" });
  const { challenge, state } = pkce();
  const url = new URL(gateway.authorizeUrl({ state, challenge, redirectUri: "http://127.0.0.1:5000/callback" }));
  assert.equal(url.origin + url.pathname, "https://center.sabamobela.com/api/v1/center/device/authorize");
  assert.equal(url.searchParams.get("project"), "saba_mobela");
  assert.equal(url.searchParams.get("state"), state);
  assert.equal(url.searchParams.get("code_challenge"), challenge);
  assert.equal(url.searchParams.get("dpop_jkt"), thumbprint(publicJwk(key)));
  assert.equal(url.searchParams.get("redirect_uri"), "http://127.0.0.1:5000/callback");
  assert.equal(url.searchParams.get("device_name"), "OFFICE-PC");
  assert.match(url.searchParams.get("platform"), /^[a-z][a-z0-9_]{1,31}$/);
  assert.equal(url.searchParams.get("client_version"), "0.1.0");
  assert.equal(url.searchParams.has("code_verifier"), false);
});

test("the loopback takes one answer, with this sign-in's state, and then closes", async () => {
  const listener = await loopback({ state: "s".repeat(43) });
  assert.match(listener.redirectUri, /^http:\/\/127\.0\.0\.1:\d+\/callback$/);
  const page = await fetch(`${listener.redirectUri}?state=${"s".repeat(43)}&code=the-code`);
  assert.equal(page.status, 200);
  assert.match(await page.text(), /Signed in/);
  assert.equal(await listener.wait(), "the-code");
  await assert.rejects(fetch(`${listener.redirectUri}?state=x&code=y`));
});

test("an answer with another state is no sign-in", async () => {
  const listener = await loopback({ state: "s".repeat(43) });
  const waiting = listener.wait();
  await fetch(`${listener.redirectUri}?state=${"t".repeat(43)}&code=stolen`);
  await assert.rejects(waiting, /not finished/);
});

test("the code is spent for tokens bound to this key; a clock minutes out is learned and put right", async () => {
  const site = await fakeGateway({ clockAhead: 600, refuseFirstProof: true });
  try {
    const clock = new Clock();
    const gateway = new Gateway({ base: site.base, project: "saba_mobela", privateKey: newKey(), version: "0.1.0", clock });
    const answer = await gateway.token({ code: "c", verifier: "v".repeat(43), redirectUri: "http://127.0.0.1:1/callback" });
    assert.equal(answer.access_token, "access-1");
    assert.equal(answer.member.display_name, "A Client");
    assert.equal(site.calls.length, 2, "refused once, then sent again with the server's time");
    const [first, second] = site.proofs;
    assert.ok(second.iat - first.iat >= 590, "the second proof is dated by the server's clock");
    assert.ok(Math.abs(clock.offset - 600) < 3);
    const body = site.calls[1].body;
    assert.equal(body.project, "saba_mobela");
    assert.equal(body.code_verifier, "v".repeat(43));
    assert.match(body.device.platform, /^[a-z][a-z0-9_]{1,31}$/);
  } finally {
    await site.close();
  }
});

test("signing out sends a proof for the address without its query", async () => {
  const site = await fakeGateway();
  try {
    const gateway = new Gateway({ base: site.base, project: "saba_mobela", privateKey: newKey(), version: "0.1.0" });
    await gateway.signOut("access-x");
    assert.equal(site.calls[0].path, "/api/v1/center/sign-out");
    assert.equal(site.calls[0].query, "?project=saba_mobela");
    assert.equal(site.proofs[0].htu, `${site.origin}/api/v1/center/sign-out`);
  } finally {
    await site.close();
  }
});

test("one refresh at a time: the website's refresh tokens are spent once", async () => {
  const site = await fakeGateway();
  try {
    const gateway = new Gateway({ base: site.base, project: "saba_mobela", privateKey: newKey(), version: "0.1.0" });
    const kept = [];
    const session = new Session({ gateway, onChange: async (tokens) => kept.push(tokens) });
    await session.adopt(await gateway.token({ code: "c", verifier: "v".repeat(43), redirectUri: "http://127.0.0.1:1/callback" }));
    const tokens = await Promise.all([session.accessToken({ fresh: true }), session.accessToken({ fresh: true }), session.accessToken({ fresh: true })]);
    assert.deepEqual(tokens, ["access-2", "access-2", "access-2"]);
    assert.equal(site.calls.filter((call) => call.path.endsWith("/token/refresh")).length, 1);
    assert.equal(kept.at(-1).refresh_token, "refresh-2", "the new refresh token is kept");
    assert.equal(kept.at(-1).member.display_name, "A Client", "who signed in is kept across refreshes");
    assert.equal(await session.accessToken(), "access-2", "a token with minutes left is used as it is");
  } finally {
    await site.close();
  }
});

test("a refresh the website refuses ends the sign-in; a network failure does not", async () => {
  let answer = () => Promise.reject(Object.assign(new Error("offline"), { status: 0 }));
  const gateway = { refresh: () => answer() };
  const changes = [];
  const session = new Session({
    gateway,
    saved: { access_token: "a", refresh_token: "r", expires_at: 0, member: null },
    onChange: async (tokens) => changes.push(tokens),
  });
  await assert.rejects(session.accessToken(), /offline/);
  assert.ok(session.signedIn);
  answer = () => Promise.reject(Object.assign(new Error("The credential is not valid."), { status: 401 }));
  await assert.rejects(session.accessToken(), SignedOut);
  assert.equal(session.signedIn, false);
  assert.deepEqual(changes, [null]);
});
