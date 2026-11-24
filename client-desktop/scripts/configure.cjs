"use strict";
/**
 * Writes `build-config.json`: where this build signs in and sends, and the hub's signing key it
 * trusts (D225). An installed copy reads nothing else, so this is decided once, here.
 *
 *   SABA_HUB_SIGNING_PUBLIC_KEY  the hub's HUB_SIGNING_PUBLIC_KEY, from the server's deploy/.env
 *                                (43 characters, base64url) -- required for a release
 *   SABA_DESKTOP_GATEWAY         default https://center.sabamobela.com/api/v1/center
 *   SABA_DESKTOP_HUB             default https://hub.sabamobela.com
 *
 * `--release` refuses to write a build that could not send: no key, or an address that is
 * not https.
 */

const fs = require("node:fs");
const path = require("node:path");
const { DEFAULTS, load } = require("../config.cjs");

const release = process.argv.includes("--release");
const chosen = {
  gateway: process.env.SABA_DESKTOP_GATEWAY || DEFAULTS.gateway,
  hub: process.env.SABA_DESKTOP_HUB || DEFAULTS.hub,
  project: DEFAULTS.project,
  hubSigningKey: (process.env.SABA_HUB_SIGNING_PUBLIC_KEY || "").trim(),
};

let checked;
try {
  checked = load({ packaged: release, built: chosen });
} catch (error) {
  console.error(`refused: ${error.message}`);
  process.exit(1);
}
if (release && !checked.hubSigningKey) {
  console.error("refused: set SABA_HUB_SIGNING_PUBLIC_KEY to the hub's HUB_SIGNING_PUBLIC_KEY (43 characters).");
  process.exit(1);
}
const target = path.join(__dirname, "..", "build-config.json");
fs.writeFileSync(target, `${JSON.stringify(checked, null, 2)}\n`);
console.log(`build-config.json: gateway ${checked.gateway}, hub ${checked.hub}, signing key ${checked.hubSigningKey ? "set" : "NOT SET"}`);
