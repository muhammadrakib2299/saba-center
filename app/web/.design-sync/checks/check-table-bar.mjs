// Behaviour check for §247 (item 3): the selection bar never covers the totals row or the foot
// strip. Run from app/web/.ds-sync/ after a design-sync build (see README.md beside this file).
import { chromium } from "playwright";
const { serveDir } = await import(new URL("./storybook/http-serve.mjs", import.meta.url).href);
const { srv, port } = await serveDir("../ds-bundle");
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1000, height: 1600 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(`http://127.0.0.1:${port}/`);
await page.setContent(`<!doctype html><html><head><link rel="stylesheet" href="/styles.css">
  <style>html,body{height:auto;overflow:auto}</style></head><body><div id="app"></div>
  <script src="/_vendor/react.js"></script><script src="/_ds_bundle.js"></script>
  <script>
    const h = React.createElement;
    const { DataTable, money } = window.TGSell;
    const rows = (n) => Array.from({ length: n }, (_, i) => ({ id: i + 1, buyer: i % 2 ? "TG GET" : "TG-LioN", price: 40 + i }));
    const columns = [
      { key: "buyer", header: "Buyer", width: "140px", value: (r) => r.buyer },
      { key: "price", header: "Quoted", width: "110px", align: "right", value: (r) => r.price,
        render: (r) => money(r.price), total: (all) => money(all.reduce((s, r) => s + r.price, 0)) },
    ];
    function Case({ id, n, height, totals, footer }) {
      const [selected, setSelected] = React.useState(new Set(["1", "2"]));
      return h("div", { id, style: { height, marginBottom: 24 }, className: "panel" },
        h(DataTable, { rows: rows(n), columns, getKey: (r) => r.id, totals, footer, searchable: false, controls: false,
          filterPanel: false, selected, onSelectedChange: setSelected,
          selectionActions: () => h("button", null, "Sell") }));
    }
    ReactDOM.createRoot(document.getElementById("app")).render(h("div", null,
      h(Case, { id: "tall", n: 30, height: 320, totals: true }),
      h(Case, { id: "short-room", n: 2, height: 360, totals: true }),
      h(Case, { id: "short-tight", n: 5, height: 300, totals: true }),
      h(Case, { id: "footer", n: 30, height: 320, footer: "30 sales" }),
      h(Case, { id: "both", n: 30, height: 320, totals: true, footer: "30 sales" }),
    ));
  </script></body></html>`);
await page.waitForTimeout(600);
const overlap = (a, b) => (a && b ? Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)) : 0);
const results = [];
const expect = (label, ok, detail) => results.push(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? `: ${detail}` : ""}`);
for (const id of ["tall", "short-room", "short-tight", "footer", "both"]) {
  const r = await page.evaluate((id) => {
    const box = document.getElementById(id);
    const rect = (el) => (el ? (({ top, bottom }) => ({ top, bottom }))(el.getBoundingClientRect()) : null);
    const bar = [...box.querySelectorAll(".float")].find((el) => el.textContent.includes("selected"));
    const foot = box.querySelector("tfoot");
    const strip = [...box.querySelectorAll("div")].find((el) => el.textContent === "30 sales");
    return { bar: rect(bar), foot: rect(foot), strip: rect(strip), boxBottom: box.getBoundingClientRect().bottom };
  }, id);
  const onFoot = overlap(r.bar, r.foot);
  const onStrip = overlap(r.bar, r.strip);
  expect(`${id}: bar clear of the totals row`, onFoot === 0, `${onFoot.toFixed(1)}px overlap`);
  expect(`${id}: bar clear of the foot strip`, onStrip === 0, `${onStrip.toFixed(1)}px overlap`);
  if (id === "short-room") {
    const gap = r.boxBottom - r.bar.bottom;
    expect(`${id}: bar still at the bottom when there is room`, gap < 30, `${gap.toFixed(1)}px from the edge`);
  }
}
console.log(results.join("\n"));
if (errors.length) console.log("PAGE ERRORS:\n" + errors.join("\n"));
await browser.close();
srv.close();
process.exit(results.some((r) => r.startsWith("FAIL")) || errors.length ? 1 : 0);
