// Controls with no accessible name: the working build against a base build (SESSION §251).
//
// A native `title` is also a name of last resort — an icon button with nothing else is called
// by its title. Moving titles into tooltips (which *describe*) can therefore leave a control with
// no name at all. This asks Chrome's own accessibility tree, on the same screens and states in
// both builds, which buttons, links, menu items, tabs and images have an empty name.
//
// Same set-up as check-clipped.mjs (the seeded demo on :8766, a base build of the committed
// tree). Run from .ds-sync/: node check-names.mjs <base-dist>. Exit 1 when a control has lost
// its name that had one before.
import { chromium } from "playwright";
import { existsSync, readFileSync } from "node:fs";
import { extname, join } from "node:path";

const base = process.argv[2];
if (!base || !existsSync(join(base, "index.html"))) {
  console.error("usage: node check-names.mjs <base-dist>");
  process.exit(2);
}
const ORIGIN = "http://127.0.0.1:8766";
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".png": "image/png", ".json": "application/json" };
const ROLES = new Set(["button", "link", "menuitem", "tab", "img", "checkbox", "switch", "combobox", "textbox", "radio"]);

/** Screens, and the states on them worth opening: the rail collapsed, a row's menu, a drawer. */
const STATES = [
  ["/dashboard", null],
  ["/inventory", null],
  ["/inventory", "menu"],
  ["/inventory", "drawer"],
  ["/prices", null],
  ["/sales", null],
  ["/buyers", null],
  ["/imports", null],
  ["/settings", null],
  ["/runs", null],
  ["/activity", null],
  ["/users", null],
  ["/teams", null],
  ["/account", null],
  ["/dashboard", "rail"],
];

async function open(page, state) {
  if (state === "menu") {
    await page.locator("tbody tr").first().locator("td").last().locator("button").last().click().catch(() => {});
  } else if (state === "drawer") {
    await page.locator("tbody tr").first().click().catch(() => {});
  } else if (state === "rail") {
    await page.evaluate(() => localStorage.setItem("tgsell.rail.collapsed", "1"));
    await page.reload({ waitUntil: "networkidle" }).catch(() => {});
    const collapse = page.getByRole("button", { name: /collapse/i });
    if (await collapse.count()) await collapse.first().click().catch(() => {});
  }
  await page.waitForTimeout(700);
}

async function unnamed(page) {
  const client = await page.context().newCDPSession(page);
  const { nodes } = await client.send("Accessibility.getFullAXTree");
  await client.detach();
  const out = [];
  for (const node of nodes) {
    const role = node.role?.value;
    if (!ROLES.has(role) || node.ignored) continue;
    const name = (node.name?.value ?? "").trim();
    if (name) continue;
    let where = "";
    if (node.backendDOMNodeId) {
      const c = await page.context().newCDPSession(page);
      try {
        const { object } = await c.send("DOM.resolveNode", { backendNodeId: node.backendDOMNodeId });
        const { result } = await c.send("Runtime.callFunctionOn", {
          objectId: object.objectId,
          functionDeclaration: "function () { const c = String(this.className || '').slice(0, 50); return this.tagName.toLowerCase() + (c ? '.' + c.split(' ').slice(0, 3).join('.') : '') + ' in ' + (this.closest('[data-tour], section, header, nav, [role=dialog], [role=menu], th, td')?.tagName.toLowerCase() ?? '?'); }",
          returnByValue: true,
        });
        where = result.value;
      } catch {
        where = "?";
      }
      await c.detach();
    }
    out.push(`${role} ${where}`);
  }
  return out;
}

const browser = await chromium.launch();
const seen = {};
for (const build of ["base", "work"]) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await context.addInitScript(() => localStorage.setItem("tgsell.welcome.seen", "1"));
  if (build === "base") {
    await context.route(/^http:\/\/127\.0\.0\.1:8766\/(?!api\/).*/, async (route) => {
      const url = new URL(route.request().url());
      let file = join(base, decodeURIComponent(url.pathname));
      if (url.pathname === "/" || !extname(file) || !existsSync(file)) file = join(base, "index.html");
      await route.fulfill({ status: 200, body: readFileSync(file), headers: { "content-type": TYPES[extname(file)] ?? "application/octet-stream" } });
    });
  }
  const page = await context.newPage();
  for (const [path, state] of STATES) {
    await page.goto(ORIGIN + path, { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
    await page.waitForTimeout(1200);
    if (state) await open(page, state);
    seen[`${build} ${path} ${state ?? ""}`] = await unnamed(page);
  }
  await context.close();
}
await browser.close();

let lost = 0;
for (const [path, state] of STATES) {
  const key = `${path} ${state ?? ""}`;
  const before = seen[`base ${key}`];
  const now = seen[`work ${key}`];
  const count = (list) => list.reduce((m, x) => m.set(x, (m.get(x) ?? 0) + 1), new Map());
  const b = count(before);
  const fresh = [];
  for (const [what, n] of count(now)) if (n > (b.get(what) ?? 0)) fresh.push(`${what} ×${n - (b.get(what) ?? 0)}`);
  lost += fresh.length;
  console.log(`${fresh.length ? "FAIL" : "ok  "} ${key.trim()}: ${before.length} unnamed before, ${now.length} now`);
  for (const f of fresh) console.log(`       newly unnamed: ${f}`);
}
console.log(lost ? `\n${lost} kinds of control lost their name` : "\nno control lost its name");
process.exit(lost ? 1 : 0);
