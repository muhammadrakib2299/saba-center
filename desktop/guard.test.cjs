/*
 * What a page of the window may open, where it may go and what it may use (`guard.cjs`), run on
 * addresses and permissions, those it must refuse among them.
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped, by the tag build and by the
 * release gate. `main.cjs`'s wiring of these rules to Electron is held by
 * `tests/test_the_installer_is_built_the_same_way_twice.py`.
 */
const assert = require("node:assert/strict");
const test = require("node:test");

const { isTheApps, mayGoToTheBrowser, whatAPageMayUse } = require("./guard.cjs");

const APP = "http://127.0.0.1:18765";

test("the app's own address is the app's, at any path, and with the slash an origin is given with", () => {
  assert.equal(isTheApps(APP, APP), true);
  assert.equal(isTheApps(APP, `${APP}/inventory?availability=sellable#top`), true);
  assert.equal(isTheApps(APP, `${APP}/api/docs`), true);
  // Electron gives a permission check the page's origin as Chromium writes it, with a slash.
  assert.equal(isTheApps(APP, `${APP}/`), true);
});

test("nothing is the app's before its port is known", () => {
  assert.equal(isTheApps(null, `${APP}/`), false);
  assert.equal(isTheApps(null, "about:blank"), false);
});

test("an address that only looks like the app's is somebody else's", () => {
  for (const target of [
    // Another port, another host for the same machine, another scheme.
    "http://127.0.0.1:18766/",
    "http://localhost:18765/",
    "https://127.0.0.1:18765/",
    "http://[::1]:18765/",
    // The app's address as a user name in front of another host.
    "http://127.0.0.1:18765@evil.example/",
    "http://127.0.0.1:18765.evil.example/",
    // Center's, where a PC's reference is.
    "https://center.sabamobela.com/api/docs",
    // Not an address on the network at all.
    "javascript:alert(1)",
    "file:///C:/Windows/System32/calc.exe",
    "data:text/html,<p>hi</p>",
    "about:blank",
    "",
    "not an address",
  ]) {
    assert.equal(isTheApps(APP, target), false, target);
  }
});

test("only http and https go to the person's browser", () => {
  assert.equal(mayGoToTheBrowser("https://center.sabamobela.com/api/docs"), true);
  assert.equal(mayGoToTheBrowser("http://example.com/"), true);
  for (const url of [
    "javascript:alert(1)",
    "file:///C:/Windows/System32/calc.exe",
    "ms-settings:privacy",
    "mailto:someone@example.com",
    "data:text/html,<p>hi</p>",
    "\\\\server\\share\\program.exe",
    "C:\\Windows\\System32\\calc.exe",
    "",
    "not an address",
  ]) {
    assert.equal(mayGoToTheBrowser(url), false, url);
  }
});

test("a page at the app's address may write to the clipboard", () => {
  // The check is given the page's origin; the request, the page's whole address.
  assert.equal(whatAPageMayUse(APP, "clipboard-sanitized-write", `${APP}/`), true);
  assert.equal(whatAPageMayUse(APP, "clipboard-sanitized-write", `${APP}/account`), true);
});

test("and is given nothing else it asks for", () => {
  for (const permission of [
    "clipboard-read",
    "media",
    "geolocation",
    "notifications",
    "midi",
    "pointerLock",
    "fullscreen",
    "openExternal",
    "fileSystem",
    "hid",
    "serial",
    "usb",
    "",
  ]) {
    assert.equal(whatAPageMayUse(APP, permission, `${APP}/`), false, permission);
  }
});

test("a page anywhere else is given nothing, the clipboard included", () => {
  for (const address of [
    "https://center.sabamobela.com/",
    "http://127.0.0.1:18766/",
    "http://127.0.0.1:18765@evil.example/",
    "data:text/html,<p>hi</p>",
    "",
  ]) {
    assert.equal(whatAPageMayUse(APP, "clipboard-sanitized-write", address), false, address);
  }
  // Nor before the app's port is known.
  assert.equal(whatAPageMayUse(null, "clipboard-sanitized-write", `${APP}/`), false);
});
