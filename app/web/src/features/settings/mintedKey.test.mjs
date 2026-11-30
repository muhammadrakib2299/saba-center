import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { mintedLink } from "./mintedKey.ts";

/* The minted key is shown once. The dialog drew it as a truncated value whose copy control was
   an 11 px icon hidden until hovered, so Done could be pressed with the key never copied. */

test("an import key's link is its own page: the key is the address, never a query (D255)", () => {
  const link = mintedLink("tgs_abc_secret", true, { public_url: "https://center.sabamobela.com" });
  assert.deepEqual(link, { label: "Upload link", value: "https://center.sabamobela.com/upload/tgs_abc_secret" });
  assert.doesNotMatch(link.value, /\?key=|#key=/);
});

test("a read-only key's link is the address alone", () => {
  assert.deepEqual(mintedLink("tgs_abc_secret", false, { lan_url: "http://192.168.1.5:8765" }), {
    label: "Address",
    value: "http://192.168.1.5:8765",
  });
});

test("a prices.read key's link points directly to the read-only realtime prices endpoint", () => {
  assert.deepEqual(
    mintedLink("tgs_abc_secret", false, { public_url: "https://center.sabamobela.com" }, true),
    {
      label: "Realtime prices API",
      value: "https://center.sabamobela.com/api/v1/prices/realtime",
    },
  );
});

test("the minted dialog offers one labelled Copy key and one labelled Copy link", () => {
  const source = readFileSync(new URL("./ApiKeys.tsx", import.meta.url), "utf8");
  const dialog = source.slice(source.indexOf("function MintedDialog"));
  assert.match(dialog, />\s*Copy key\s*</);
  assert.match(dialog, />\s*Copy link\s*</);
});
