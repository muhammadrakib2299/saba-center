import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { REQUEST_CAP, sendInParts } from "./inParts.ts";

const phones = (count) => Array.from({ length: count }, (_, index) => `1555${String(index).padStart(7, "0")}`);

test("more than a request can carry goes in parts, and the answers are added up", async () => {
  const sent = [];
  const answer = await sendInParts(phones(1201), async (part) => {
    sent.push(part.length);
    return { action: "hold", changed: part.length - 1, skipped: [{ phone: part[0], reason: "sold" }] };
  });
  assert.deepEqual(sent, [500, 500, 201]);
  assert.deepEqual([answer.action, answer.changed, answer.skipped.length], ["hold", 1198, 3]);
});

test("one that fits is one request, and its refusal is the caller's", async () => {
  let asked = 0;
  await assert.rejects(
    sendInParts(phones(3), async () => {
      asked += 1;
      throw new Error("no");
    }),
    /no/,
  );
  assert.equal(asked, 1);
});

test("a later part that fails does not hide what the first ones did", async () => {
  let asked = 0;
  const answer = await sendInParts(phones(1200), async (part) => {
    asked += 1;
    if (asked === 2) throw new Error("the server went away");
    return { action: "hold", changed: part.length, skipped: [] };
  });
  assert.equal(asked, 2, "nothing more is sent after a failure");
  assert.equal(answer.changed, 500);
  assert.equal(answer.skipped.length, 700);
  assert.match(answer.skipped[0].reason, /not sent.*the server went away/i);
});

test("every act over the ticked rows is sent through it, and the server's cap is this one", () => {
  const client = readFileSync(new URL("./client.ts", import.meta.url), "utf8");
  const calls = client.match(/request<BulkResult>\("\/accounts\/bulk"/g)?.length;
  assert.equal(calls, 2);
  assert.equal(client.match(/sendInParts\(phones, /g)?.length, calls);
  const server = readFileSync(new URL("../../../server/api/schemas.py", import.meta.url), "utf8");
  const body = server.slice(server.indexOf("class BulkAction(BaseModel)"));
  assert.equal(Number(/phones: list\[str\] = Field\(min_length=1, max_length=(\d+)\)/.exec(body)[1]), REQUEST_CAP);
});
