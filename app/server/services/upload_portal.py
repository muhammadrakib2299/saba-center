"""The account delivery page (`/upload`): a folder of 100,000 accounts, or a ZIP of gigabytes, from
any browser anywhere (D198).

Opened by whoever was given a key's link — a partner abroad, a friend, the team — with no
account of their own on the website.

**The key is the address** (D255, the owner, 2026-12-01: *"Using direct API keys in the urls,
without api key if someone hit the urls Then nothing to shows"*): ``/upload/<key>``. The page is
drawn only for a key that is live and may deliver (`opens`); ``/upload`` itself, a wrong key, a
key turned off and a key made for something else all get the same bare 404 (`nothing_here`), so
the address says nothing about whether a delivery page is behind it. The key is still sent to
the API in a header, as before, never in a query; the address's copy is kept out of the access
log (``infra.logging``) and out of every Referer (``no-referrer``). It sends a delivery the way `delivery_uploads` takes one: opened once,
filled in pieces (a few hundred files per request, four requests at a time; or a ZIP in 16 MB
chunks that resume where a dropped line left them), and finished. What arrives waits on the
Imports page for the team to accept it -- or, for a key tied to a client where the hub takes
deliveries (D234), goes on to the hub as that client's.

**The key is checked first** (D252): ``GET /api/v1/imports/key`` the moment one is typed or
remembered, so a key that cannot deliver -- off, made for prices, or tied to no client -- says so
under the key, and *Deliver* stays off, before anybody chooses 600 accounts.

One inline script, opened by a nonce per response (``PORTAL_POLICY``); the key travels to the API
only in a header (``X-API-Key``), read from the address by the script. The browser keeps nothing:
a key the page once remembered (*Remember*, before D255) is wiped.
"""

from __future__ import annotations

import html
import secrets

from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from . import api_keys

#: The app's own policy (``main.SecurityHeaders``) with one change: this page's script may run.
#: That policy is ``script-src 'self'``, and this page is one inline script — so in a real
#: browser the form drew and *Deliver* did nothing. A nonce per response opens exactly
#: that script and nothing an injected tag could add. ``test_upload_portal_policy`` holds the
#: two policies to each other.
PORTAL_POLICY = (
    "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'self' 'nonce-{nonce}'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


#: What every address of the upload page answers when it opens nothing: no page, no form, no
#: word of a key or of Saba Center. The same for ``/upload``, a key that is wrong, off or for
#: something else, and the old ``/api/v1/imports/upload`` page.
NOT_FOUND = "Not Found"
_NOTHING_HEADERS = {
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "x-robots-tag": "noindex, nofollow",
}


def nothing_here() -> Response:
    """The answer of an upload address that opens nothing (D255)."""
    return PlainTextResponse(NOT_FOUND, status_code=404, headers=dict(_NOTHING_HEADERS))


def opens(token: str) -> bool:
    """Does this key open the delivery page? Live -- not revoked, not expired, its secret right
    -- and allowed to deliver (``imports.run``). A key that may deliver but is not ready yet (no
    client, D252) still opens it: the page then says what to ask the team for. Reads only:
    the page's own first request to the API is the counted, rate-limited use of the key."""
    scopes = api_keys.live_scopes(token)
    return scopes is not None and api_keys.DELIVERS in scopes


def portal_response() -> HTMLResponse:
    """The portal page, with the policy that lets its own script run. Only for a key `opens`."""
    nonce = secrets.token_urlsafe(18)
    return HTMLResponse(
        content=render_upload_portal(nonce=nonce),
        headers={
            "content-security-policy": PORTAL_POLICY.format(nonce=nonce),
            # The key is in the address; never let it leave in a Referer.
            "referrer-policy": "no-referrer",
            "cache-control": "no-store",
            "x-robots-tag": "noindex, nofollow",
        },
    )


def render_upload_portal(nonce: str = "") -> str:
    """The self-contained page. It holds no key: its script reads the key from the address."""
    return _PAGE.replace("__NONCE__", html.escape(nonce))


# A plain template, not an f-string: the script is full of braces.
_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Saba Center · Account delivery</title>
<style>
  :root {
    --bg: #0b0b0d; --panel: #141417; --line: #26262c; --line-strong: #34343c;
    --ink: #f2f2f4; --dim: #9a9aa6; --faint: #6b6b76;
    --accent: #ef6a50; --accent-ink: #1a0b07; --ok: #3ccf8e; --warn: #f2b84b; --bad: #ff6b6b;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; background: var(--bg); color: var(--ink);
    font: 14px/1.5 Inter, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .wrap { max-width: 760px; margin: 0 auto; padding: 24px 16px 48px; }
  header { display: flex; align-items: center; gap: 12px; padding-bottom: 16px;
    border-bottom: 1px solid var(--line); margin-bottom: 20px; }
  .mark { display: grid; grid-template-columns: 9px 9px; gap: 2px; }
  .mark i { width: 9px; height: 9px; background: var(--ink); display: block; }
  .mark i:nth-child(4) { background: var(--accent); }
  header h1 { font-size: 16px; margin: 0; font-weight: 650; letter-spacing: -0.01em; }
  header span { color: var(--dim); font-size: 13px; }
  .panel { background: var(--panel); border: 1px solid var(--line); padding: 18px; margin-bottom: 14px; }
  .label { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline;
    gap: 2px 8px; font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em;
    color: var(--dim); margin-bottom: 8px; }
  .label > * { min-width: 0; }
  .label small { text-transform: none; letter-spacing: 0; color: var(--faint); font-size: 12px;
    overflow-wrap: anywhere; }
  input[type=password], input[type=text], textarea {
    width: 100%; background: #0e0e11; color: var(--ink); border: 1px solid var(--line-strong);
    padding: 10px 12px; font: inherit; outline: none; border-radius: 0; }
  input:focus, textarea:focus { border-color: var(--accent); }
  textarea { resize: vertical; min-height: 44px; }
  .row { display: flex; gap: 8px; align-items: stretch; }
  .row > input { flex: 1; min-width: 0; font-family: var(--mono); font-size: 13px; }
  button { font: inherit; cursor: pointer; border-radius: 0; }
  .ghost { background: transparent; color: var(--ink); border: 1px solid var(--line-strong);
    padding: 9px 14px; white-space: nowrap; }
  .ghost:hover { border-color: var(--dim); }
  .check { display: flex; gap: 8px; align-items: center; margin-top: 10px; color: var(--dim); font-size: 13px; }
  .keystate { display: none; margin-top: 10px; padding: 8px 10px; font-size: 13px;
    border: 1px solid var(--line-strong); color: var(--dim); overflow-wrap: anywhere; }
  .keystate.show { display: block; }
  .keystate.ok { border-color: rgba(60,207,142,.45); color: var(--ok); background: rgba(60,207,142,.06); }
  .keystate.bad { border-color: rgba(255,107,107,.5); color: var(--bad); background: rgba(255,107,107,.06); }
  .keystate b { color: var(--ink); font-weight: 600; }
  .drop { border: 1px dashed var(--line-strong); padding: 26px 16px; text-align: center; transition: .15s; }
  .drop.over { border-color: var(--accent); background: rgba(239,106,80,.06); }
  .drop p { margin: 6px 0 14px; color: var(--dim); }
  .drop strong { font-size: 15px; }
  .pick { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; }
  .pick .ghost { flex: 0 1 auto; }
  .summary { display: none; margin-top: 14px; border-top: 1px solid var(--line); padding-top: 14px; }
  .summary.show { display: block; }
  .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .stat { background: #0e0e11; border: 1px solid var(--line); padding: 10px; }
  .stat b { display: block; font-size: 18px; font-weight: 650; }
  .stat span { color: var(--dim); font-size: 12px; }
  .note-line { margin-top: 10px; color: var(--dim); font-size: 13px; }
  .note-line.warn { color: var(--warn); }
  .send { width: 100%; background: var(--accent); color: var(--accent-ink); border: 0;
    padding: 13px 16px; font-weight: 650; font-size: 15px; display: flex; justify-content: center;
    align-items: center; gap: 8px; }
  .send:disabled { opacity: .45; cursor: not-allowed; }
  .progress { display: none; }
  .progress.show { display: block; }
  .bar { height: 8px; background: #0e0e11; border: 1px solid var(--line); overflow: hidden; }
  .bar i { display: block; height: 100%; width: 0; background: var(--accent); transition: width .3s; }
  .figures { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    margin-top: 8px; font-size: 13px; color: var(--dim); font-variant-numeric: tabular-nums; }
  .figures b { color: var(--ink); font-weight: 600; }
  .controls { display: flex; gap: 8px; margin-top: 12px; }
  .alert { display: none; border: 1px solid var(--bad); color: var(--bad); padding: 10px 12px;
    margin-bottom: 14px; background: rgba(255,107,107,.06); }
  .alert.show { display: block; }
  .done { display: none; }
  .done.show { display: block; }
  .done h2 { margin: 0 0 6px; font-size: 18px; color: var(--ok); }
  .kv { display: grid; grid-template-columns: 140px 1fr; gap: 6px 12px; margin: 14px 0;
    font-size: 13px; }
  .kv span { color: var(--dim); }
  .kv code { font-family: var(--mono); word-break: break-all; }
  footer { color: var(--faint); font-size: 12px; text-align: center; margin-top: 18px; }
  @media (max-width: 560px) {
    .wrap { padding: 16px 16px 40px; }
    .panel { padding: 14px; }
    .stats { grid-template-columns: repeat(2, 1fr); }
    .kv { grid-template-columns: 1fr; }
    .drop { padding: 20px 12px; }
    .pick .ghost { flex: 1 1 100%; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="mark" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
    <div><h1>Saba Center</h1><span>Account delivery</span></div>
  </header>

  <div id="alert" class="alert" role="alert"></div>

  <form id="form" autocomplete="off">
    <div class="panel">
      <div class="label"><span>Your key</span><small>From the link the Saba Center team gave you</small></div>
      <div class="row">
        <input type="password" id="key" value="" placeholder="tgs_..." spellcheck="false" readonly required>
        <button type="button" class="ghost" id="showKey">Show</button>
      </div>
      <div class="keystate" id="keyState" role="status" aria-live="polite"></div>
    </div>

    <div class="panel">
      <div class="label"><span>Account files</span><small>.session and .json files, a folder of them, or one .zip</small></div>
      <div class="drop" id="drop">
        <strong>Drop a folder, files or a ZIP here</strong>
        <p>Up to 250,000 files in one delivery &mdash; 100,000 accounts and more.</p>
        <div class="pick">
          <button type="button" class="ghost" id="pickFolder">Choose a folder</button>
          <button type="button" class="ghost" id="pickFiles">Choose files</button>
          <button type="button" class="ghost" id="pickZip">Choose a ZIP</button>
        </div>
        <input type="file" id="folderInput" webkitdirectory directory multiple hidden>
        <input type="file" id="filesInput" accept=".session,.json" multiple hidden>
        <input type="file" id="zipInput" accept=".zip" hidden>
      </div>
      <div class="summary" id="summary">
        <div class="stats">
          <div class="stat"><b id="sAccounts">0</b><span>accounts (pairs)</span></div>
          <div class="stat"><b id="sSessions">0</b><span>.session files</span></div>
          <div class="stat"><b id="sJsons">0</b><span>.json files</span></div>
          <div class="stat"><b id="sSize">0 B</b><span>to send</span></div>
        </div>
        <div class="note-line" id="sNote"></div>
        <div class="controls"><button type="button" class="ghost" id="clear">Choose something else</button></div>
      </div>
    </div>

    <div class="panel">
      <div class="label"><span>Note for the team</span><small>Shown on the team's Imports page</small></div>
      <textarea id="note" maxlength="200" rows="2" placeholder="e.g. 5,000 accounts, Batch 12"></textarea>
    </div>

    <button type="submit" class="send" id="send" disabled>Deliver accounts</button>

    <div class="panel progress" id="progress" style="margin-top:14px">
      <div class="label"><span id="pTitle">Sending</span><small id="pState"></small></div>
      <div class="bar"><i id="pBar"></i></div>
      <div class="figures">
        <span id="pCount"></span><span id="pBytes"></span><span id="pSpeed"></span><span id="pEta"></span>
      </div>
      <div class="controls">
        <button type="button" class="ghost" id="pause">Pause</button>
        <button type="button" class="ghost" id="cancel">Cancel</button>
      </div>
    </div>
  </form>

  <div class="panel done" id="done">
    <h2>Delivered</h2>
    <div id="dWhere">The Saba Center team will review it and accept it on their Imports page.</div>
    <div class="kv">
      <span>Delivery</span><code id="dId"></code>
      <span>Accounts (pairs)</span><b id="dPairs"></b>
      <span>Files</span><b id="dFiles"></b>
      <span>Size</span><b id="dSize"></b>
      <span>Note</span><span id="dNote" style="color:var(--ink)"></span>
    </div>
    <button type="button" class="send" id="again">Send another delivery</button>
  </div>

  <footer>Saba Center &middot; the key is checked before anything is sent</footer>
</div>

<script nonce="__NONCE__">
(function () {
  "use strict";
  var API = "/api/v1/imports/uploads";
  var BATCH_FILES = 500, BATCH_BYTES = 24 * 1024 * 1024, PARALLEL = 4;
  var ZIP_CHUNK = 16 * 1024 * 1024, MAX_TRIES = 8, MAX_BYTES = 8 * 1024 * 1024 * 1024;
  var $ = function (id) { return document.getElementById(id); };

  var key = $("key"), note = $("note"), alertBox = $("alert");
  var state = { files: [], zip: null, ignored: 0, reading: false, running: false, paused: false,
                cancelled: false, upload: null, xhrs: [], sent: 0, total: 0, done: 0,
                skipped: 0, samples: [] };

  // (D255) The key is the address: /upload/<key>. The server drew this page only because that
  // key opens it; the script takes it from there and sends it to the API in a header.
  var PAGE_PATH = "/upload/";
  var fromPath = location.pathname.indexOf(PAGE_PATH) === 0
    ? location.pathname.slice(PAGE_PATH.length).split("/")[0] : "";
  try { fromPath = decodeURIComponent(fromPath); } catch (e) {}
  key.value = fromPath;
  try {
    // What the pages before D255 kept in this browser: a key belongs to its link now.
    localStorage.removeItem("tgsell_api_key");
    localStorage.removeItem("saba_center_upload_key");
  } catch (e) {}

  $("showKey").onclick = function () {
    key.type = key.type === "password" ? "text" : "password";
    this.textContent = key.type === "password" ? "Show" : "Hide";
  };

  // ---------------------------------------------------------------- the key, checked first
  // (D252) Asked the moment a key is typed: whether it is on, may deliver, and -- where
  // deliveries go on to the hub -- is tied to a client. A key that cannot deliver was found
  // out only at "Deliver", with every account already chosen.
  var KEY_API = "/api/v1/imports/key";
  var keyBox = $("keyState");
  var keyCheck = { value: "", ok: null, hub: false, seq: 0, timer: 0, pending: null };
  var UNCHECKED = "The key could not be checked just now; it is checked again when you deliver.";
  function setKeyState(kind, text, name) {
    keyBox.className = "keystate show" + (kind ? " " + kind : "");
    keyBox.textContent = "";
    if (name) {
      var b = document.createElement("b");
      b.textContent = name;
      keyBox.appendChild(b);
      keyBox.appendChild(document.createTextNode(" \\u2014 "));
    }
    keyBox.appendChild(document.createTextNode(text));
  }
  function clearKeyState() { keyBox.className = "keystate"; keyBox.textContent = ""; }
  function checkKey() {
    var k = key.value.trim();
    clearTimeout(keyCheck.timer);
    if (!k) {
      keyCheck.seq++; keyCheck.value = ""; keyCheck.ok = null; keyCheck.pending = null;
      clearKeyState(); render();
      return Promise.resolve(null);
    }
    if (k === keyCheck.value && keyCheck.pending) return keyCheck.pending;
    if (k === keyCheck.value && keyCheck.ok !== null) return Promise.resolve(keyCheck.ok);
    var seq = ++keyCheck.seq;
    keyCheck.value = k; keyCheck.ok = null;
    setKeyState("", "Checking the key...");
    keyCheck.pending = new Promise(function (resolve) {
      var xhr = new XMLHttpRequest();
      xhr.open("GET", KEY_API, true);
      xhr.setRequestHeader("X-API-Key", k);
      xhr.timeout = 20000;
      xhr.onload = function () {
        if (seq !== keyCheck.seq) { resolve(null); return; }
        var data = {};
        try { data = JSON.parse(xhr.responseText || "{}"); } catch (err) {}
        if (xhr.status === 200) {
          keyCheck.ok = !!data.ready; keyCheck.hub = !!data.to_the_hub;
          setKeyState(data.ready ? "ok" : "bad",
                      data.detail || (data.ready ? "Key ready." : "This key cannot deliver accounts."),
                      data.name || "");
        } else if (xhr.status === 401) {
          keyCheck.ok = false;
          setKeyState("bad", "The key was not accepted. Check it with the person who gave it to you.");
        } else {
          keyCheck.ok = null;  // the check itself failed; the doors still ask on Deliver
          setKeyState("", UNCHECKED);
        }
        keyCheck.pending = null; render(); resolve(keyCheck.ok);
      };
      xhr.onerror = xhr.ontimeout = function () {
        if (seq === keyCheck.seq) {
          keyCheck.ok = null; keyCheck.pending = null; setKeyState("", UNCHECKED); render();
        }
        resolve(null);
      };
      xhr.send(null);
    });
    return keyCheck.pending;
  }
  key.addEventListener("input", function () {
    clearTimeout(keyCheck.timer);
    keyCheck.timer = setTimeout(checkKey, 500);
  });
  key.addEventListener("change", checkKey);

  function fmtBytes(n) {
    if (n < 1024) return n + " B";
    var u = ["KB", "MB", "GB", "TB"], i = -1;
    do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
    return n.toFixed(n < 10 ? 1 : 0) + " " + u[i];
  }
  function fmt(n) { return n.toLocaleString("en-US"); }
  function fmtTime(s) {
    if (!isFinite(s) || s < 0) return "";
    if (s < 60) return Math.ceil(s) + " s left";
    if (s < 3600) return Math.ceil(s / 60) + " min left";
    return (s / 3600).toFixed(1) + " h left";
  }
  function showAlert(msg) { alertBox.textContent = msg; alertBox.classList.add("show"); }
  function hideAlert() { alertBox.classList.remove("show"); alertBox.textContent = ""; }

  // ---------------------------------------------------------------- choosing
  var NOISE = { ".ds_store": 1, "thumbs.db": 1, "desktop.ini": 1 };
  function isAccountFile(name) {
    var n = name.toLowerCase();
    return (n.endsWith(".session") || n.endsWith(".json")) && n.charAt(0) !== "." && !NOISE[n];
  }
  function relPath(file, fallback) {
    var p = file.webkitRelativePath || fallback || file.name;
    return p.replace(/^\\/+/, "");
  }
  function take(list) {
    hideAlert();
    var zips = [], files = [], ignored = 0;
    list.forEach(function (item) {
      var name = item.file.name.toLowerCase();
      if (name.endsWith(".zip")) zips.push(item.file);
      else if (isAccountFile(item.file.name)) files.push({ file: item.file, path: item.path });
      else ignored++;
    });
    if (zips.length > 1 || (zips.length && files.length)) {
      showAlert("Send one ZIP on its own, or the account files without a ZIP. One delivery is one kind.");
      return;
    }
    state.zip = zips[0] || null;
    state.files = state.zip ? [] : files.sort(function (a, b) { return a.path < b.path ? -1 : 1; });
    state.ignored = ignored;
    state.reading = false;
    render();
  }
  function render() {
    var s = 0, j = 0, bytes = 0, stems = {};
    if (state.zip) bytes = state.zip.size;
    state.files.forEach(function (f) {
      bytes += f.file.size;
      var lower = f.path.toLowerCase();
      if (lower.endsWith(".session")) s++; else j++;
      stems[f.path.replace(/\\.(session|json)$/i, "")] = 1;
    });
    var chosen = state.zip || state.files.length;
    var showSummary = !!chosen || state.reading || state.ignored > 0;
    var tooManyFiles = !state.zip && state.files.length > 250000;
    var tooLarge = bytes > MAX_BYTES;
    $("summary").classList.toggle("show", showSummary);
    $("drop").style.display = chosen ? "none" : "";
    $("sAccounts").textContent = state.zip ? "in ZIP" : fmt(Object.keys(stems).length);
    $("sSessions").textContent = state.zip ? "in ZIP" : fmt(s);
    $("sJsons").textContent = state.zip ? "in ZIP" : fmt(j);
    $("sSize").textContent = fmtBytes(bytes);
    var lines = [];
    if (state.reading) lines.push("Reading the folder...");
    if (state.zip) lines.push(state.zip.name + " is counted by the server when it arrives.");
    if (!state.reading && !chosen && state.ignored > 0) {
      lines.push("No .session or .json account files found (" + fmt(state.ignored) + " file(s) ignored).");
    } else if (state.ignored) {
      lines.push(fmt(state.ignored) + " other file(s) will not be sent: only .session and .json are accounts.");
    }
    if (tooManyFiles) lines.push("That is more than 250,000 files: send it as two deliveries.");
    if (tooLarge) lines.push("That is larger than 8 GB: split it into smaller deliveries.");
    $("sNote").textContent = lines.join(" ");
    $("sNote").classList.toggle("warn", state.ignored > 0 || tooManyFiles || tooLarge);
    $("send").disabled = !chosen || state.reading || tooManyFiles || tooLarge || keyCheck.ok === false;
  }

  $("pickFolder").onclick = function (e) { e.stopPropagation(); $("folderInput").click(); };
  $("pickFiles").onclick = function (e) { e.stopPropagation(); $("filesInput").click(); };
  $("pickZip").onclick = function (e) { e.stopPropagation(); $("zipInput").click(); };
  ["folderInput", "filesInput", "zipInput"].forEach(function (id) {
    $(id).onchange = function () {
      take(Array.prototype.map.call(this.files, function (f) { return { file: f, path: relPath(f) }; }));
      this.value = "";
    };
  });
  $("clear").onclick = function () { state.files = []; state.zip = null; state.ignored = 0; state.reading = false; render(); };

  // Dropped folders are walked whole: a directory reader answers at most 100 entries a call.
  function walk(entry, out) {
    return new Promise(function (resolve) {
      if (entry.isFile) {
        entry.file(function (f) { out.push({ file: f, path: entry.fullPath.replace(/^\\/+/, "") }); resolve(); },
                   function () { resolve(); });
      } else if (entry.isDirectory) {
        var reader = entry.createReader();
        var next = function () {
          reader.readEntries(function (entries) {
            if (!entries.length) { resolve(); return; }
            Promise.all(entries.map(function (e) { return walk(e, out); })).then(next);
          }, function () { resolve(); });
        };
        next();
      } else resolve();
    });
  }
  var drop = $("drop");
  ["dragenter", "dragover"].forEach(function (n) {
    drop.addEventListener(n, function (e) { e.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (n) {
    drop.addEventListener(n, function (e) { e.preventDefault(); drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (e) {
    var items = e.dataTransfer && e.dataTransfer.items;
    if (items && items.length && items[0].webkitGetAsEntry) {
      var out = [], entries = [];
      for (var i = 0; i < items.length; i++) { var en = items[i].webkitGetAsEntry(); if (en) entries.push(en); }
      state.reading = true;
      render();
      Promise.all(entries.map(function (en) { return walk(en, out); })).then(function () { take(out); });
    } else if (e.dataTransfer && e.dataTransfer.files) {
      take(Array.prototype.map.call(e.dataTransfer.files, function (f) { return { file: f, path: f.name }; }));
    }
  });

  // ---------------------------------------------------------------- sending
  function request(method, url, body, onProgress) {
    return new Promise(function (resolve, reject) {
      var xhr = new XMLHttpRequest();
      state.xhrs.push(xhr);
      xhr.open(method, url, true);
      xhr.setRequestHeader("X-API-Key", key.value.trim());
      if (body && typeof body === "string") xhr.setRequestHeader("Content-Type", "application/json");
      if (body instanceof Blob && !(body instanceof File)) xhr.setRequestHeader("Content-Type", "application/octet-stream");
      if (onProgress) xhr.upload.onprogress = function (e) { if (e.lengthComputable) onProgress(e.loaded); };
      xhr.onload = function () {
        state.xhrs = state.xhrs.filter(function (x) { return x !== xhr; });
        var data = {};
        try { data = JSON.parse(xhr.responseText || "{}"); } catch (err) {}
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject({ status: xhr.status, data: data, retryAfter: Number(xhr.getResponseHeader("Retry-After")) || 0 });
      };
      xhr.onerror = xhr.ontimeout = function () {
        state.xhrs = state.xhrs.filter(function (x) { return x !== xhr; });
        reject({ status: 0, data: {} });
      };
      xhr.onabort = function () {
        state.xhrs = state.xhrs.filter(function (x) { return x !== xhr; });
        reject({ status: -1, data: {} });
      };
      xhr.timeout = 10 * 60 * 1000;
      xhr.send(body || null);
    });
  }
  function message(err) {
    var d = err.data || {};
    if (err.status === 401) return "The key was not accepted. Check it with the person who gave it to you.";
    if (err.status === 403) return d.detail || "This key may not send deliveries.";
    return d.detail || d.title || ("The server answered " + err.status + ".");
  }
  function retryable(err) { return err.status === 0 || err.status === 408 || err.status === 429 || err.status >= 500; }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function waitWhilePaused() {
    return new Promise(function (resolve) {
      (function check() { if (!state.paused || state.cancelled) resolve(); else setTimeout(check, 300); })();
    });
  }
  async function withRetry(fn) {
    for (var attempt = 1; ; attempt++) {
      await waitWhilePaused();
      if (state.cancelled) throw { status: -1, data: {} };
      try { return await fn(); }
      catch (err) {
        if (state.cancelled || err.status === -1) throw err;
        if (!retryable(err) || attempt >= MAX_TRIES) throw err;
        var wait = err.retryAfter ? err.retryAfter * 1000 : Math.min(30000, 1000 * Math.pow(2, attempt - 1));
        $("pState").textContent = "Line dropped or server busy — trying again in " + Math.ceil(wait / 1000) + " s";
        await sleep(wait);
        $("pState").textContent = "";
      }
    }
  }

  var inflight = {};
  function tick() {
    var moving = state.sent;
    Object.keys(inflight).forEach(function (k) { moving += inflight[k]; });
    var now = Date.now();
    state.samples.push([now, moving]);
    while (state.samples.length > 2 && now - state.samples[0][0] > 15000) state.samples.shift();
    var first = state.samples[0], speed = 0;
    if (first && now > first[0]) speed = (moving - first[1]) / ((now - first[0]) / 1000);
    var pct = state.total ? Math.min(100, (moving / state.total) * 100) : 0;
    $("pBar").style.width = pct.toFixed(1) + "%";
    $("pBytes").innerHTML = "<b>" + fmtBytes(moving) + "</b> of " + fmtBytes(state.total);
    $("pSpeed").textContent = speed > 0 ? fmtBytes(speed) + "/s" : "";
    $("pEta").textContent = speed > 0 ? fmtTime((state.total - moving) / speed) : "";
    if (state.zip) $("pCount").innerHTML = "<b>" + pct.toFixed(0) + "%</b>";
    else $("pCount").innerHTML = "<b>" + fmt(state.done) + "</b> of " + fmt(state.files.length) + " files";
  }

  function batches(files) {
    var out = [], cur = [], size = 0;
    files.forEach(function (f) {
      if (cur.length && (cur.length >= BATCH_FILES || size + f.file.size > BATCH_BYTES)) { out.push(cur); cur = []; size = 0; }
      cur.push(f); size += f.file.size;
    });
    if (cur.length) out.push(cur);
    return out;
  }

  async function sendFiles(id) {
    var queue = batches(state.files), next = 0, failure = null;
    async function worker(n) {
      while (!failure && !state.cancelled && next < queue.length) {
        var batch = queue[next++], bytes = 0;
        batch.forEach(function (f) { bytes += f.file.size; });
        await withRetry(function () {
          var form = new FormData();
          batch.forEach(function (f) { form.append("files", f.file, f.path); });
          inflight[n] = 0;
          return request("POST", API + "/" + id + "/files", form, function (loaded) { inflight[n] = loaded; tick(); });
        }).then(function (resp) {
          inflight[n] = 0; state.sent += bytes; state.done += batch.length;
          if (resp && resp.skipped && resp.skipped.length) state.skipped += resp.skipped.length;
          tick();
        }, function (err) { inflight[n] = 0; failure = failure || err; });
      }
    }
    var workers = [];
    for (var i = 0; i < PARALLEL; i++) workers.push(worker(i));
    await Promise.all(workers);
    if (failure) throw failure;
  }

  async function sendZip(id) {
    var file = state.zip, offset = 0;
    while (offset < file.size) {
      if (state.cancelled) throw { status: -1, data: {} };
      var end = Math.min(file.size, offset + ZIP_CHUNK);
      try {
        await withRetry(function () {
          return request("PUT", API + "/" + id + "/zip?offset=" + offset, file.slice(offset, end),
                         function (loaded) { inflight.zip = loaded; tick(); });
        });
        inflight.zip = 0; offset = end; state.sent = offset; tick();
      } catch (err) {
        inflight.zip = 0;
        // The server says how far it has got (problem+json `errors[0].received`); resume
        // from there instead of starting again.
        var told = err.status === 409 && err.data && err.data.errors && err.data.errors[0];
        if (told && typeof told.received === "number") {
          offset = told.received; state.sent = offset; tick(); continue;
        }
        throw err;
      }
    }
  }

  function setRunning(on) {
    state.running = on;
    $("send").disabled = on;
    $("progress").classList.toggle("show", on || state.paused);
    ["note", "clear"].forEach(function (id) { $(id).disabled = on; });
  }

  $("form").addEventListener("submit", async function (e) {
    e.preventDefault();
    hideAlert();
    var k = key.value.trim();
    if (!k) { showAlert("Open the link the Saba Center team gave you."); return; }
    // Asked again here: a key typed and sent at once has not been checked yet.
    var verdict = await checkKey();
    if (verdict === false) {
      showAlert(keyBox.textContent || "This key cannot deliver accounts.");
      key.focus();
      return;
    }
    state.cancelled = false; state.paused = false; state.sent = 0; state.done = 0; state.skipped = 0; state.samples = []; inflight = {};
    state.total = state.zip ? state.zip.size : state.files.reduce(function (a, f) { return a + f.file.size; }, 0);
    $("pTitle").textContent = "Sending"; $("pause").textContent = "Pause"; $("pState").textContent = "";
    setRunning(true); tick();
    try {
      var opened = await withRetry(function () {
        return request("POST", API, JSON.stringify({
          kind: state.zip ? "zip" : "files",
          note: note.value.trim() || null,
          filename: state.zip ? state.zip.name : null
        }));
      });
      state.upload = opened.upload_id;
      if (state.zip) await sendZip(state.upload); else await sendFiles(state.upload);
      $("pTitle").textContent = "Checking what arrived";
      var result = await withRetry(function () { return request("POST", API + "/" + state.upload + "/finish", "{}"); });
      state.upload = null;
      setRunning(false);
      $("form").style.display = "none";
      $("dId").textContent = result.delivery_id || "";
      $("dWhere").textContent = result.to_the_hub
        ? "It goes on to your Saba Center account, where every account is checked. Nothing more to do here."
        : "The Saba Center team will review it and accept it on their Imports page.";
      $("dPairs").textContent = fmt(result.pairs_count || 0);
      $("dFiles").textContent = fmt(result.file_count || 0);
      $("dSize").textContent = fmtBytes(result.size_bytes || state.total);
      var doneNote = result.note || "";
      if (state.skipped > 0) {
        doneNote = (doneNote ? doneNote + " · " : "") + fmt(state.skipped) + " file(s) skipped by server validation";
      }
      $("dNote").textContent = doneNote;
      $("done").classList.add("show");
    } catch (err) {
      setRunning(false);
      if (err && err.status === -1) { showAlert("Cancelled. Nothing was delivered."); return; }
      showAlert(message(err || {}));
    }
  });

  $("pause").onclick = function () {
    state.paused = !state.paused;
    this.textContent = state.paused ? "Resume" : "Pause";
    $("pState").textContent = state.paused ? "Paused — the batches already on their way finish first" : "";
  };
  $("cancel").onclick = function () {
    state.cancelled = true; state.paused = false;
    state.xhrs.forEach(function (x) { try { x.abort(); } catch (e) {} });
    if (state.upload) request("DELETE", API + "/" + state.upload).catch(function () {});
    state.upload = null;
  };
  $("again").onclick = function () {
    state.files = []; state.zip = null; state.ignored = 0; note.value = "";
    $("done").classList.remove("show"); $("form").style.display = ""; render();
  };
  window.addEventListener("beforeunload", function (e) {
    if (state.running) { e.preventDefault(); e.returnValue = ""; }
  });
  render();
  if (key.value.trim()) checkKey();
})();
</script>
</body>
</html>
"""
