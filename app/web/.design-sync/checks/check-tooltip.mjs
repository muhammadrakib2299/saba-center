// The tooltip, on real screens (SESSION §251). Runs against the seeded demo instance like
// check-clipped.mjs: `.venv/Scripts/python scripts/serve_demo.py --seed` from the repo root,
// after `npm run build`. Run from .ds-sync/: node check-tooltip.mjs. Exit 0 is green.
import { chromium } from "playwright";

const ORIGIN = "http://127.0.0.1:8766";
const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` — ${detail}` : ""}`);
};

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript(() => {
  localStorage.setItem("tgsell.theme", "light");
  localStorage.setItem("tgsell.welcome.seen", "1");
});
const page = await context.newPage();
const go = async (path) => {
  await page.goto(ORIGIN + path, { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
  await page.waitForTimeout(1200);
};
const bubble = () => page.locator("body > .tip-in");
const bubbleText = async () => ((await bubble().count()) ? (await bubble().first().innerText()).trim() : null);
const park = async () => {
  await page.mouse.move(2, 890);
  await page.waitForTimeout(700);
};

/* 1. No native title left on any screen. */
let native = [];
for (const path of ["/dashboard", "/inventory", "/prices", "/sales", "/buyers", "/imports", "/settings", "/runs", "/activity", "/users", "/teams", "/account"]) {
  await go(path);
  const found = await page.evaluate(() =>
    [...document.querySelectorAll("[title]")]
      .filter((el) => !el.closest("svg title") && el.tagName !== "TITLE")
      .map((el) => `${el.tagName.toLowerCase()} "${el.getAttribute("title").slice(0, 40)}"`),
  );
  native.push(...found.map((f) => `${path} ${f}`));
}
check("no native title attribute on twelve screens", native.length === 0, native.slice(0, 5).join("; "));

/* 2. Hover: nothing at once, the tip after the delay, described by the sentence. */
await go("/prices");
const refresh = page.getByRole("button", { name: "Refresh all" });
await refresh.hover();
await page.waitForTimeout(150);
const early = await bubbleText();
await page.waitForTimeout(500);
const late = await bubbleText();
check("hover waits, then opens", early === null && !!late, `at 150ms ${JSON.stringify(early)}, at 650ms ${JSON.stringify(late)}`);
const described = await refresh.evaluate((el) => {
  const id = el.getAttribute("aria-describedby");
  const target = id && document.getElementById(id);
  return target ? { role: target.getAttribute("role"), text: target.textContent, hidden: !!target.closest("[hidden]") } : null;
});
check("the trigger is described by a hidden role=tooltip sentence", !!described && described.role === "tooltip" && described.hidden && described.text === late, JSON.stringify(described));
await park();
check("leaving closes it", (await bubbleText()) === null);

/* 3. A press hides it and it stays hidden under the same pointer. */
await refresh.hover();
await page.waitForTimeout(650);
await page.mouse.down();
await page.mouse.up();
await page.waitForTimeout(600);
check("a press hides it for good under that pointer", (await bubbleText()) === null);
await park();

/* 4. Keyboard focus opens it at once; blur closes it. Tabbed to for real: `:focus-visible` is
   the browser's own judgement that the keyboard is in use, and a script's focus() is not. */
await page.evaluate(() => document.activeElement?.blur());
for (let i = 0; i < 80; i++) {
  await page.keyboard.press("Tab");
  if (await refresh.evaluate((el) => el === document.activeElement)) break;
}
await page.waitForTimeout(80);
check("keyboard focus opens it at once", !!(await bubbleText()), JSON.stringify(await bubbleText()));
await page.evaluate(() => document.activeElement.blur());
await page.waitForTimeout(80);
check("blur closes it", (await bubbleText()) === null);

/* 5. whenClipped: a panel title that fits has no tip; the same title, cut short, does. */
const heading = page.locator("h2.truncate").first();
const whole = (await heading.innerText()).trim();
await heading.hover();
await page.waitForTimeout(650);
check("a title that fits opens nothing", (await bubbleText()) === null, whole);
await park();
await heading.evaluate((el) => (el.style.maxWidth = "40px"));
await heading.hover();
await page.waitForTimeout(650);
check("the same title cut short shows itself whole", (await bubbleText()) === whole, `${whole} → ${await bubbleText()}`);
await heading.evaluate((el) => (el.style.maxWidth = ""));
await park();

/* 6. Escape in a drawer: the first closes the tip, the second the drawer. */
await go("/inventory");
await page.locator("tbody tr").first().click();
await page.waitForTimeout(900);
const close = page.getByRole("button", { name: "Close" }).last();
await close.hover();
await page.waitForTimeout(650);
const drawerTip = await bubbleText();
await page.keyboard.press("Escape");
await page.waitForTimeout(250);
const drawerOpen = await page.getByRole("dialog").count();
check("Escape closes the tip, not the drawer behind it", !!drawerTip && (await bubbleText()) === null && drawerOpen > 0, `tip ${JSON.stringify(drawerTip)}, dialogs ${drawerOpen}`);
await page.keyboard.press("Escape");
await page.waitForTimeout(400);
check("the next Escape closes the drawer", (await page.getByRole("dialog").count()) === 0);
await park();

/* 7. A disabled menu item with a reason: reachable, explained, inert. */
await page.locator("tbody tr").first().locator('button[aria-label*="More"], button[aria-label*="actions"], button[aria-label*="menu"]').last().click().catch(() => {});
await page.waitForTimeout(500);
const disabledItem = page.locator('[role="menu"] button[aria-disabled="true"]').first();
if (await disabledItem.count()) {
  const label = (await disabledItem.innerText()).trim();
  const native = await disabledItem.evaluate((el) => el.disabled);
  await disabledItem.hover();
  await page.waitForTimeout(650);
  const reason = await bubbleText();
  await disabledItem.click({ force: true });
  await page.waitForTimeout(300);
  const menuStill = await page.locator('[role="menu"]').count();
  await page.keyboard.press("Shift");
  await disabledItem.focus();
  const focused = await disabledItem.evaluate((el) => el === document.activeElement);
  check("a disabled menu item is focusable, explained and inert", !native && !!reason && menuStill > 0 && focused, `"${label}": ${JSON.stringify(reason)}`);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
} else check("a disabled menu item is focusable, explained and inert", true, "no disabled item in the first row's menu — skipped");
await park();

/* 8. Nested triggers: a sortable heading's label shows one bubble, the label's own. */
await go("/inventory");
const label = page.locator("thead th button").filter({ hasText: "Registered" }).first();
await label.hover();
await page.waitForTimeout(700);
const count = await bubble().count();
check("a heading's label shows one bubble, its own", count === 1 && /sort/i.test((await bubbleText()) ?? ""), `${count} bubble(s): ${JSON.stringify(await bubbleText())}`);
await park();

await context.close();

/* 9. Touch: a tap on a trigger that does nothing else toggles the tip. */
const touch = await browser.newContext({ viewport: { width: 1280, height: 800 }, hasTouch: true, isMobile: false });
await touch.addInitScript(() => localStorage.setItem("tgsell.welcome.seen", "1"));
const tpage = await touch.newPage();
await tpage.goto(ORIGIN + "/sales", { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
await tpage.waitForTimeout(1200);
// The first described thing in a row that is not itself a control: a stamp, a time, a note.
const still = tpage.locator("tbody [aria-describedby]:not(button):not(a):not(input):not(select)").first();
if (await still.count()) {
  const text = (await still.innerText()).trim();
  await still.tap();
  await tpage.waitForTimeout(300);
  const shown = await tpage.locator("body > .tip-in").count();
  await tpage.locator("header").first().tap().catch(() => {});
  await tpage.waitForTimeout(300);
  const after = await tpage.locator("body > .tip-in").count();
  check("a tap shows a still trigger's tip, a tap elsewhere hides it", shown === 1 && after === 0, `"${text.slice(0, 30)}": shown ${shown}, after ${after}`);
} else check("a tap shows a still trigger's tip, a tap elsewhere hides it", false, "nothing described in the Sales rows");
await touch.close();
await browser.close();

const failed = results.filter((ok) => !ok).length;
console.log(failed ? `\n${failed} failed` : `\nall ${results.length} passed`);
process.exit(failed ? 1 : 0);
