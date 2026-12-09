/* What each place the app runs leaves off its screens (todo.md, V2b; 2026-11-25). */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  LAUNCHER_ONLY,
  PC_ONLY,
  SITE_ONLY,
  apiReferenceHere,
  offeredHere,
  shownHere,
  thisPlace,
} from "./onAServer.ts";

test("Account Lab is the site's page since 2026-11-25 -- the page and everything under it", () => {
  assert.equal(shownHere("/tglab", true), true);
  assert.equal(shownHere("/tglab/anything", true), true);
  assert.equal(shownHere("/tglab", false), false);
  assert.equal(shownHere("/tglab/anything", false), false);
  // An answer from before the field means a PC.
  assert.equal(shownHere("/tglab", undefined), false);
  // A page whose name only starts the same is not Account Lab.
  assert.equal(shownHere("/tglabs", false), true);
});

test("on a server, every page is there", () => {
  for (const path of ["/dashboard", "/inventory", "/imports", "/profile", "/settings", "/account", "/tglab"]) {
    assert.equal(shownHere(path, true), true, path);
  }
});

test("on a PC everything but the site's pages is there", () => {
  for (const path of ["/dashboard", "/inventory", "/imports", "/profile", "/settings", "/account"]) {
    assert.equal(shownHere(path, false), true, path);
  }
  // A page whose name only starts the same is not API keys.
  assert.equal(shownHere("/api-keys-help", false), true);
});

test("the parts left out are the ones the server refuses", () => {
  // `deps.pc_only` on the server: Account Lab's launchers, device access, the window, showing a
  // folder, and since 2026-11-19 the screen lock and a tunnel.
  assert.deepEqual([...PC_ONLY].sort(), [
    "accountLab",
    "deviceAccess",
    "screenLock",
    "selling",
    "showFolder",
    "window",
  ]);
});

test("selling is the exe's: nothing on the site sells, and Live run is a PC's page (2026-12-09)", () => {
  assert.equal(offeredHere("selling", true), false);
  assert.equal(offeredHere("selling", false), true);
  assert.equal(offeredHere("selling", false, true), true);
  assert.equal(shownHere("/runs", true), false);
  assert.equal(shownHere("/runs", false), true);
  assert.equal(shownHere("/inventory", true), true);
});

test("the parts a PC leaves out are the ones its server refuses (deps.site_only, 2026-11-25)", () => {
  assert.deepEqual([...SITE_ONLY].sort(), ["profileEdit"]);
});

test("changing one's own details is the site's: read-only on a PC (2026-11-25)", () => {
  assert.equal(offeredHere("profileEdit", true), true);
  assert.equal(offeredHere("profileEdit", false), false);
  // An answer from before the field means a PC.
  assert.equal(offeredHere("profileEdit", undefined), false);
});

test("Account Lab's launchers are offered nowhere: no page on a PC, refused on the server", () => {
  assert.equal(offeredHere("accountLab", true), false);
  assert.equal(shownHere("/tglab", false), false);
});

test("the screen lock is the desktop app's, and only there; remote access is nobody's (D219)", () => {
  assert.equal(PC_ONLY.has("remoteAccess"), false);
  for (const part of ["screenLock"]) {
    assert.equal(offeredHere(part, true), false, part);
    assert.equal(offeredHere(part, false), true, part);
    // An answer from before the field means a PC.
    assert.equal(offeredHere(part, undefined), true, part);
  }
});

test("API keys is the site's page, and not the desktop app's (2026-11-23)", () => {
  assert.equal(shownHere("/api-keys", true), true);
  assert.equal(shownHere("/api-keys", false), false);
  assert.equal(shownHere("/api-keys/anything", false), false);
  // An answer from before the field existed means a PC.
  assert.equal(shownHere("/api-keys", undefined), false);
});

test("the hub and the assistant are the site's, not the desktop app's (D220, D221)", () => {
  for (const page of ["/hub", "/hub/installations", "/hub/log", "/assistant", "/users", "/teams"]) {
    assert.equal(shownHere(page, true), true, page);
    assert.equal(shownHere(page, false), false, page);
    assert.equal(shownHere(page, undefined), false, page);
  }
  // A page whose name only begins the same is not one of them.
  assert.equal(shownHere("/hubbub", false), true);
});

test("start.bat's parts are offered only where start.bat started the app (D237)", () => {
  // The server refuses them in the installed app (`deps.launcher_only`, `app_settings`).
  assert.deepEqual([...LAUNCHER_ONLY].sort(), ["elevate", "runAsAdmin", "window"]);
  for (const part of LAUNCHER_ONLY) {
    // Started by start.bat: there, as before. An answer from before the field means that.
    assert.equal(offeredHere(part, false, false), true, part);
    assert.equal(offeredHere(part, false, undefined), true, part);
    assert.equal(offeredHere(part, undefined, undefined), true, part);
    // The installed app: its shell made the window, and there is no start.bat to read the
    // switch or to restart through.
    assert.equal(offeredHere(part, false, true), false, part);
    // The copy on a server has none of them.
    assert.equal(offeredHere(part, true, false), false, part);
  }
});

test("for everything else the installed app is a PC like any other (D237)", () => {
  for (const part of [...PC_ONLY, ...SITE_ONLY].filter((part) => !LAUNCHER_ONLY.has(part))) {
    assert.equal(offeredHere(part, false, true), offeredHere(part, false, false), part);
  }
  // Device access, the screen lock and showing a folder among them.
  for (const part of ["deviceAccess", "screenLock", "showFolder"]) {
    assert.equal(offeredHere(part, false, true), true, part);
  }
});

test("a sentence says this PC in the desktop app and this site on a server", () => {
  assert.equal(thisPlace(true), "this site");
  assert.equal(thisPlace(false), "this PC");
  // An answer from before the field means a PC.
  assert.equal(thisPlace(undefined), "this PC");
});

test("Help's API reference: the site's own on a server, center's on a PC, and none where center's may not be used", () => {
  // A server's session names no other address: the reference is its own.
  assert.equal(apiReferenceHere(true, null), "/api/docs");
  assert.equal(apiReferenceHere(true, undefined), "/api/docs");
  // A PC opens center's, as its session names it.
  const centers = "https://center.sabamobela.com/api/docs";
  assert.equal(apiReferenceHere(false, centers), centers);
  assert.equal(apiReferenceHere(undefined, centers), centers);
  // And never the PC's own /api/docs, which only sends whoever asks to center.
  assert.equal(apiReferenceHere(false, null), null);
  assert.equal(apiReferenceHere(false, undefined), null);
  assert.equal(apiReferenceHere(undefined, undefined), null);
});
