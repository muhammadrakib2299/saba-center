"use strict";
/**
 * Where this app signs in and sends, and the hub's signing key -- fixed when the app is built.
 *
 * `npm run configure` writes `build-config.json` (see `scripts/configure.cjs`); an installed copy
 * reads only that. A copy run from the source tree (`npm start`) may be pointed at a local hub
 * and gateway with `SABA_DESKTOP_GATEWAY`, `SABA_DESKTOP_HUB` and `SABA_DESKTOP_HUB_SIGNING_KEY`,
 * for testing; an installed one ignores them, so nothing on a client's PC can send their
 * accounts somewhere else.
 */

const DEFAULTS = Object.freeze({
  gateway: "https://center.sabamobela.com/api/v1/center",
  hub: "https://hub.sabamobela.com",
  project: "saba_mobela",
  hubSigningKey: "",
});

const KEY = /^[A-Za-z0-9_-]{43}$/;
const PROJECT = /^[a-z][a-z0-9_]{1,47}$/;

function address(value, { local }) {
  let url;
  try {
    url = new URL(String(value));
  } catch {
    return null;
  }
  const loopback = url.hostname === "127.0.0.1" || url.hostname === "localhost";
  if (url.protocol !== "https:" && !(local && url.protocol === "http:" && loopback)) return null;
  if (url.username || url.password || url.search || url.hash) return null;
  return url.toString().replace(/\/+$/, "");
}

/** The settings: built ones, then (from the source tree only) the environment's. */
function load({ packaged = true, env = {}, built = undefined } = {}) {
  let fromBuild = built;
  if (fromBuild === undefined) {
    try {
      fromBuild = require("./build-config.json");
    } catch {
      fromBuild = {};
    }
  }
  const chosen = { ...DEFAULTS };
  for (const name of Object.keys(DEFAULTS)) {
    if (typeof fromBuild[name] === "string") chosen[name] = fromBuild[name];
  }
  if (!packaged) {
    if (env.SABA_DESKTOP_GATEWAY) chosen.gateway = env.SABA_DESKTOP_GATEWAY;
    if (env.SABA_DESKTOP_HUB) chosen.hub = env.SABA_DESKTOP_HUB;
    if (env.SABA_DESKTOP_HUB_SIGNING_KEY) chosen.hubSigningKey = env.SABA_DESKTOP_HUB_SIGNING_KEY;
  }
  const local = !packaged;
  const gateway = address(chosen.gateway, { local });
  const hub = address(chosen.hub, { local });
  if (!gateway || !hub) throw new Error("The app's addresses are not usable: rebuild it.");
  if (!PROJECT.test(chosen.project)) throw new Error("The app's project is not usable: rebuild it.");
  return Object.freeze({
    gateway,
    hub,
    project: chosen.project,
    hubSigningKey: KEY.test(chosen.hubSigningKey) ? chosen.hubSigningKey : "",
  });
}

module.exports = { load, DEFAULTS };
