// Motion on opening a screen, the working build against a base build (SESSION §254).
//
// Every `animationstart` from the moment the page begins is recorded (an init script), for twelve
// screens in both builds. Entrances — `rise`, the charts' `grow-*` and `draw`, and any other
// one-shot animation — are counted; what runs for ever to show a state (a spinner, a live dot,
// the unread ring, a loading shimmer) is not an entrance and is left out. The rule is at most one
// entrance per screen. Then the other half of the rule: motion that answers something the
// operator did still plays — a chart asked for another range draws itself in.
//
// Same set-up as check-clipped.mjs. Run from .ds-sync/: node check-motion.mjs <base-dist>.
import { chromium } from "playwright";
import { existsSync, readFileSync } from "node:fs";
import { extname, join } from "node:path";

const base = process.argv[2];
if (!base || !existsSync(join(base, "index.html"))) {
  console.error("usage: node check-motion.mjs <base-dist>");
  process.exit(2);
}
const ORIGIN = "http://127.0.0.1:8766";
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".png": "image/png", ".json": "application/json" };
const ROUTES = ["/dashboard", "/inventory", "/prices", "/sales", "/buyers", "/imports", "/settings", "/runs", "/activity", "/users", "/teams", "/account"];
/** Animations that show a state for as long as it lasts, rather than arriving. */
const STATES = new Set(["spin", "pulse", "breathe", "live-pulse", "ping-ring"]);

const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` — ${detail}` : ""}`);
};

async function recorder(context) {
  await context.addInitScript(() => {
    localStorage.setItem("tgsell.welcome.seen", "1");
    window.__entrances = [];
    document.addEventListener(
      "animationstart",
      (event) => window.__entrances.push({ name: event.animationName, at: Math.round(performance.now()) }),
      true,
    );
  });
}

const browser = await chromium.launch();
const counts = {};
for (const build of ["base", "work"]) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await recorder(context);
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
    const all = await page.evaluate(() => window.__entrances);
    const entrances = all.filter((a) => !STATES.has(a.name));
    const names = {};
    for (const a of entrances) names[a.name] = (names[a.name] ?? 0) + 1;
    counts[`${build} ${path}`] = { total: entrances.length, names };
  }
  await context.close();
}

for (const path of ROUTES) {
  const before = counts[`base ${path}`];
  const now = counts[`work ${path}`];
  const show = (c) => Object.entries(c.names).map(([n, k]) => `${n}×${k}`).join(" ") || "none";
  check(`${path}: at most one entrance on opening`, now.total <= 1, `before ${before.total} (${show(before)}), now ${now.total} (${show(now)})`);
}

/* The other half: a chart asked for another range draws itself in. */
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await recorder(context);
const page = await context.newPage();
await page.goto(ORIGIN + "/sales", { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
await page.waitForTimeout(1500);
const opened = await page.evaluate(() => window.__entrances.length);
await page.getByRole("radio", { name: "30d" }).first().click();
await page.waitForTimeout(1500);
const after = await page.evaluate(() => window.__entrances.map((a) => a.name));
const drawn = after.slice(opened).filter((name) => ["draw", "grow-x", "grow-y"].includes(name));
check("a chart asked for another range draws itself in", drawn.length > 0, `${drawn.length} chart animation(s) after choosing 30d: ${[...new Set(drawn)].join(", ")}`);
await browser.close();

const failed = results.filter((ok) => !ok).length;
console.log(failed ? `\n${failed} failed` : `\nall ${results.length} passed`);
process.exit(failed ? 1 : 0);
