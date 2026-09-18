// Text newly cut off by its own box: the working build against a base build (SESSION §250).
//
// Unlike the other checks this one runs against the seeded demo instance, because clipping is a
// question about real screens with real rows in them. It needs three things:
//
//   1. the demo, from the repo root:  .venv/Scripts/python scripts/serve_demo.py --seed
//      (port 8766; it serves app/web/dist, so `npm run build` first puts the working build there)
//   2. the base build, from app/web:  git archive HEAD app/web | tar -x -C .design-sync/.cache/base
//      then link app/web/node_modules into .design-sync/.cache/base/app/web/ (a junction on
//      Windows) and run `node node_modules/vite/bin/vite.js build --outDir dist-base` in there
//   3. run from .ds-sync/:  node check-clipped.mjs ../.design-sync/.cache/base/app/web/dist-base
//
// The base build is served by answering every non-API request from its folder; both builds talk
// to the same live API. An element counts as clipped when its overflow is hidden and its content
// is wider or taller than its box. Numbers are masked before comparing, so "3m ago" becoming
// "4m ago" between the two passes is not news. Exit 1 when anything is clipped that was not.
import { chromium } from "playwright";
import { existsSync, readFileSync } from "node:fs";
import { extname, join } from "node:path";

const base = process.argv[2];
if (!base || !existsSync(join(base, "index.html"))) {
  console.error("usage: node check-clipped.mjs <base-dist> [width ...]   (no index.html in the base)");
  process.exit(2);
}
const widths = process.argv.slice(3).map(Number).filter(Boolean);
const ROUTES = ["/dashboard", "/inventory", "/prices", "/sales", "/buyers", "/imports", "/settings", "/runs", "/activity", "/users", "/teams", "/account", "/sell"];
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".png": "image/png", ".json": "application/json" };
const ORIGIN = "http://127.0.0.1:8766";

function clippedOnPage() {
  const out = [];
  for (const el of document.querySelectorAll("body *")) {
    if (!(el instanceof HTMLElement)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    const text = (el.innerText || "").trim().replace(/\s+/g, " ");
    if (!text) continue;
    const style = getComputedStyle(el);
    const x = style.overflowX === "hidden" || style.overflowX === "clip" ? el.scrollWidth - el.clientWidth : 0;
    const y = style.overflowY === "hidden" || style.overflowY === "clip" ? el.scrollHeight - el.clientHeight : 0;
    if (x > 1 || y > 1) out.push({ text: text.slice(0, 70), x, y, tag: el.tagName.toLowerCase() });
  }
  return out;
}

const browser = await chromium.launch();
let fresh = 0;
for (const width of widths.length ? widths : [1440, 1280]) {
  const seen = {};
  for (const build of ["base", "work"]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    await context.addInitScript(() => {
      localStorage.setItem("tgsell.theme", "light");
      localStorage.setItem("tgsell.welcome.seen", "1");
    });
    if (build === "base") {
      await context.route(/^http:\/\/127\.0\.0\.1:8766\/(?!api\/).*/, async (route) => {
        const url = new URL(route.request().url());
        let file = join(base, decodeURIComponent(url.pathname));
        if (url.pathname === "/" || !extname(file) || !existsSync(file)) file = join(base, "index.html");
        await route.fulfill({ status: 200, body: readFileSync(file), headers: { "content-type": TYPES[extname(file)] ?? "application/octet-stream" } });
      });
    }
    const page = await context.newPage();
    for (const path of ROUTES) {
      await page.goto(ORIGIN + path, { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
      await page.waitForTimeout(1500);
      seen[`${build} ${path}`] = await page.evaluate(clippedOnPage);
    }
    await context.close();
  }
  const key = (entry) => `${entry.tag}|${entry.text.replace(/\d+/g, "#")}`;
  for (const path of ROUTES) {
    const before = new Map(seen[`base ${path}`].map((entry) => [key(entry), entry]));
    const now = seen[`work ${path}`];
    const added = now.filter((entry) => !before.has(key(entry)));
    const longer = now.filter((entry) => {
      const was = before.get(key(entry));
      return was && (entry.x > was.x + 1 || entry.y > was.y + 1);
    });
    fresh += added.length;
    const line = `${width}px ${path}: ${before.size} clipped before, ${now.length} now`;
    console.log(added.length ? `FAIL ${line}` : `ok   ${line}`);
    for (const entry of added) console.log(`       newly clipped ${entry.tag} x${entry.x} y${entry.y} "${entry.text}"`);
    for (const entry of longer) {
      const was = before.get(key(entry));
      console.log(`       already clipped, ${Math.max(entry.x - was.x, entry.y - was.y)}px more: "${entry.text}"`);
    }
  }
}
await browser.close();
console.log(fresh ? `\n${fresh} newly clipped` : "\nnothing newly clipped");
process.exit(fresh ? 1 : 0);
