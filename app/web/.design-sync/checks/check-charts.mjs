// Behaviour check for §248 (item 4): the chart faults. Run from app/web/.ds-sync/ after a
// design-sync build (see README.md beside this file). Writes charts-price.png for a look at the
// canvas chart, which the DOM cannot be asked about.
import { chromium } from "playwright";
const { serveDir } = await import(new URL("./storybook/http-serve.mjs", import.meta.url).href);
const { srv, port } = await serveDir("../ds-bundle");
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 900, height: 900 }, deviceScaleFactor: 2 });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(`http://127.0.0.1:${port}/`);
await page.setContent(`<!doctype html><html><head><link rel="stylesheet" href="/styles.css">
  <style>html,body{height:auto;overflow:auto}</style></head><body><div id="app" style="padding:16px"></div>
  <script src="/_vendor/react.js"></script><script src="/_ds_bundle.js"></script>
  <script>
    const h = React.createElement;
    const { AreaLine, HBars, PriceChart, money } = window.TGSell;
    const linear = Array.from({ length: 12 }, (_, i) => ({ label: String(i + 1), value: 100 + i * 25 }));
    const rising = [820,1140,960,1430,1210,1680,1520,1390,1760,2010,1880,1650,1920,2240,2080].map((v, i) => ({ label: String(i), value: v }));
    const HOUR = 3600000, END = Date.UTC(2026, 8, 18, 12), START = END - 7 * 24 * HOUR;
    const steps = (m) => m.map(([hours, value]) => ({ t: START + hours * HOUR, value }));
    ReactDOM.createRoot(document.getElementById("app")).render(h("div", null,
      h("div", { id: "linear", style: { width: 480 } }, h(AreaLine, { data: linear, height: 150 })),
      h("div", { id: "rising", style: { width: 480 } }, h(AreaLine, { data: rising, height: 150 })),
      h("div", { id: "hbars", style: { width: 480 } }, h(HBars, { data: [
        { label: "Germany", value: 140 }, { label: "Fiji", value: 0, display: "no buyer" }, { label: "Tiny", value: 1 } ], format: money })),
      h("div", { id: "price", style: { width: 760, background: "var(--c-surface)" } }, h(PriceChart, {
        height: 260, from: START, to: END, fitKey: "DE",
        series: [
          { key: "a", label: "TG GET", color: "var(--c-accent)", points: steps([[0,125],[30,130],[52,135],[90,130],[118,140],[168,140]]) },
          { key: "b", label: "TG-LioN", color: "var(--c-good)", points: steps([[0,110],[20,115],[70,125],[100,120],[140,125],[168,125]]) },
        ] })),
    ));
  </script></body></html>`);
await page.waitForTimeout(1600);
const results = [];
const expect = (label, ok, detail) => results.push(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? `: ${detail}` : ""}`);

// A linear series must be drawn as a straight line: sample the stroke, measure the worst
// distance from the chord through its ends.
const linear = await page.evaluate(() => {
  const path = [...document.querySelectorAll("#linear path")].find((p) => p.getAttribute("fill") === "none");
  const total = path.getTotalLength();
  const a = path.getPointAtLength(0), b = path.getPointAtLength(total);
  let worst = 0;
  for (let i = 1; i < 200; i++) {
    const p = path.getPointAtLength((total * i) / 200);
    const y = a.y + ((p.x - a.x) / (b.x - a.x)) * (b.y - a.y);
    worst = Math.max(worst, Math.abs(p.y - y));
  }
  return worst;
});
expect("a linear series draws straight", linear < 0.5, `${linear.toFixed(2)}px worst deviation`);

// Monotone between samples: between two points that rise, the curve never falls back (SVG y
// grows downward, so "never rises in y"), and it never leaves the pair's value range.
const mono = await page.evaluate(() => {
  const path = [...document.querySelectorAll("#rising path")].find((p) => p.getAttribute("fill") === "none");
  const total = path.getTotalLength();
  const pts = Array.from({ length: 800 }, (_, i) => path.getPointAtLength((total * i) / 799));
  const d = path.getAttribute("d");
  const knots = [...d.matchAll(/(-?[\d.]+),(-?[\d.]+)(?=\s*(?:C|$))/g)].map((m) => [+m[1], +m[2]]);
  let overshoot = 0;
  for (let k = 0; k < knots.length - 1; k++) {
    const [x0, y0] = knots[k], [x1, y1] = knots[k + 1];
    const lo = Math.min(y0, y1), hi = Math.max(y0, y1);
    for (const p of pts) if (p.x > x0 + 0.5 && p.x < x1 - 0.5) overshoot = Math.max(overshoot, lo - p.y, p.y - hi);
  }
  return { overshoot, knots: knots.length };
});
expect("no overshoot between samples", mono.overshoot < 0.6, `${mono.overshoot.toFixed(2)}px beyond a pair's range over ${mono.knots} points`);

const bars = await page.evaluate(() =>
  [...document.querySelectorAll("#hbars .grow-x")].map((el) => el.style.width));
expect("a zero draws no bar", bars[1] === "0%", `widths ${bars.join(", ")}`);
expect("a small positive still shows", bars[2] === "2%", `tiny = ${bars[2]}`);

const shot = await page.locator("#price").screenshot({ path: "charts-price.png" });
expect("price chart drawn", shot.length > 5000, `${shot.length} bytes -> .ds-sync/charts-price.png`);

console.log(results.join("\n"));
if (errors.length) console.log("PAGE ERRORS:\n" + errors.join("\n"));
await browser.close();
srv.close();
process.exit(results.some((r) => r.startsWith("FAIL")) || errors.length ? 1 : 0);
