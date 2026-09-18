// Behaviour check for §245 (item 1): overlay focus. Runs the real compiled components
// (ds-bundle/_ds_bundle.js) in headless Chromium. Not part of the app; kept out of git.
import { chromium } from "playwright";
const { serveDir } = await import(new URL("./storybook/http-serve.mjs", import.meta.url).href);
const { srv, port } = await serveDir("../ds-bundle");
const browser = await chromium.launch();
const page = await browser.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(`http://127.0.0.1:${port}/`);
await page.setContent(`<!doctype html><html><head>
  <link rel="stylesheet" href="/styles.css"></head><body><div id="app"></div>
  <script src="/_vendor/react.js"></script><script src="/_ds_bundle.js"></script>
  <script>
    const h = React.createElement;
    const { ConfirmDialog, Modal, Button } = window.TGSell;
    function App() {
      const [open, setOpen] = React.useState(null);
      const [tick, setTick] = React.useState(0);
      // A parent that re-renders every 300ms, the way Inventory does on its 1.2s refetch.
      React.useEffect(() => { const t = setInterval(() => setTick((v) => v + 1), 300); return () => clearInterval(t); }, []);
      return h("div", { "data-tick": tick },
        h("button", { id: "open-confirm", onClick: () => setOpen("confirm") }, "Sell"),
        h("button", { id: "open-plain", onClick: () => setOpen("plain") }, "Details"),
        open === "confirm" && h(ConfirmDialog, {
          title: "Sell 12 accounts to TG GET?", body: "Irreversible.", phrase: "TG GET", tone: "danger",
          confirmLabel: "Sell", onConfirm: () => setOpen(null),
          onCancel: () => setOpen(null),          // inline: a new function on every render
        }),
        open === "plain" && h(Modal, { title: "Details", onClose: () => setOpen(null) }, h("p", null, "Body"), h("input", { id: "later" })),
      );
    }
    ReactDOM.createRoot(document.getElementById("app")).render(h(App));
  </script></body></html>`);
await page.waitForSelector("#open-confirm");
const active = () => page.evaluate(() => {
  const el = document.activeElement;
  if (el && el === document.querySelector('[role="dialog"] input')) return "the dialog's field";
  return el ? `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.getAttribute("aria-label") ? `[${el.getAttribute("aria-label")}]` : ""}` : "none";
});
const results = [];
const expect = (label, got, want) => { results.push(`${got === want ? "PASS" : "FAIL"}  ${label}: ${got}${got === want ? "" : `  (wanted ${want})`}`); };

// 1. Type-to-confirm: the phrase field has focus the moment the dialog opens.
await page.focus("#open-confirm");
await page.keyboard.press("Enter");
await page.waitForTimeout(150);
expect("focus on open", await active(), "the dialog's field");

// 2. It keeps it across parent re-renders while the phrase is typed, slowly.
for (const ch of "TG GET") { await page.keyboard.type(ch); await page.waitForTimeout(260); }
expect("focus after 6 re-renders", await active(), "the dialog's field");
expect("typed value", await page.evaluate(() => document.querySelector('[role="dialog"] input').value), "TG GET");
expect("confirm enabled", await page.evaluate(() => [...document.querySelectorAll("button")].find((b) => b.textContent === "Sell" && b.closest('[role="dialog"]'))?.disabled), false);

// 3. Escape closes it and focus goes back to the button that opened it.
await page.keyboard.press("Escape");
await page.waitForTimeout(150);
expect("dialog closed", await page.evaluate(() => !!document.querySelector('[role="dialog"]')), false);
expect("focus back on the opener", await active(), "button#open-confirm");

// 4. A dialog with no autoFocus still moves focus to its first control, and returns it.
await page.focus("#open-plain");
await page.keyboard.press("Enter");
await page.waitForTimeout(150);
expect("plain dialog focus", await active(), "button[Close]");
await page.waitForTimeout(700);
expect("plain dialog keeps focus across re-renders", await active(), "button[Close]");
await page.keyboard.press("Escape");
await page.waitForTimeout(150);
expect("focus back on the second opener", await active(), "button#open-plain");

console.log(results.join("\n"));
if (errors.length) console.log("PAGE ERRORS:\n" + errors.join("\n"));
await browser.close();
srv.close();
process.exit(results.some((r) => r.startsWith("FAIL")) || errors.length ? 1 : 0);
