// Behaviour check for §246 (item 2): a toast slides in once, and reduced motion stops it.
// Run from app/web/.ds-sync/ after a design-sync build (see README.md beside this file).
import { chromium } from "playwright";
const { serveDir } = await import(new URL("./storybook/http-serve.mjs", import.meta.url).href);
const { srv, port } = await serveDir("../ds-bundle");
const browser = await chromium.launch();
const results = [];
const expect = (label, got, want) =>
  results.push(`${got === want ? "PASS" : "FAIL"}  ${label}: ${got}${got === want ? "" : `  (wanted ${want})`}`);

for (const reducedMotion of ["no-preference", "reduce"]) {
  const page = await browser.newPage({ reducedMotion });
  await page.goto(`http://127.0.0.1:${port}/`);
  await page.setContent(`<!doctype html><html><head><link rel="stylesheet" href="/styles.css"></head>
    <body><div id="app"></div>
    <script src="/_vendor/react.js"></script><script src="/_ds_bundle.js"></script>
    <script>
      const h = React.createElement;
      const { ToastProvider, useToast } = window.TGSell;
      function Raise() {
        const toast = useToast();
        return h("button", { id: "raise", onClick: () => toast.success("Sold 12 accounts to TG GET") }, "Raise");
      }
      ReactDOM.createRoot(document.getElementById("app")).render(h(ToastProvider, null, h(Raise)));
    </script></body></html>`);
  await page.click("#raise");
  await page.waitForSelector(".toast-in");
  const style = await page.evaluate(() => {
    const cs = getComputedStyle(document.querySelector(".toast-in"));
    return { name: cs.animationName, duration: cs.animationDuration, iterations: cs.animationIterationCount };
  });
  expect(`${reducedMotion}: animation`, style.name, "slide-in-right");
  expect(`${reducedMotion}: plays once`, style.iterations, "1");
  expect(`${reducedMotion}: duration`, style.duration, reducedMotion === "reduce" ? "1e-06s" : "0.2s");
  await page.close();
}

console.log(results.join("\n"));
await browser.close();
srv.close();
process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
