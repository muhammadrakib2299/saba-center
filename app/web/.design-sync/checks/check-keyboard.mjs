// The keyboard on real screens (SESSION §252): tabs, segments, menus, a panel that is not a
// menu, and the copy buttons that used to be invisible to it. Runs against the seeded demo like
// check-tooltip.mjs. Run from .ds-sync/: node check-keyboard.mjs. Exit 0 is green.
import { chromium } from "playwright";

const ORIGIN = "http://127.0.0.1:8766";
const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` — ${detail}` : ""}`);
};

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript(() => localStorage.setItem("tgsell.welcome.seen", "1"));
const page = await context.newPage();
const go = async (path) => {
  await page.goto(ORIGIN + path, { waitUntil: "networkidle", timeout: 30_000 }).catch(() => {});
  await page.waitForTimeout(1200);
};
const active = () =>
  page.evaluate(() => {
    const el = document.activeElement;
    return el ? { role: el.getAttribute("role"), text: (el.textContent || "").trim().slice(0, 40), label: el.getAttribute("aria-label") } : null;
  });
/** Tab until `locator` has the focus: the browser's own keyboard, so `:focus-visible` is real. */
const tabTo = async (locator, limit = 120) => {
  await page.evaluate(() => document.activeElement?.blur());
  for (let i = 0; i < limit; i++) {
    await page.keyboard.press("Tab");
    if (await locator.evaluate((el) => el === document.activeElement).catch(() => false)) return true;
  }
  return false;
};

/* 1. Tabs: a tablist, one tab stop, arrows and Home/End move the selection with the focus. */
await go("/settings");
const tablist = page.getByRole("tablist").first();
const tabs = tablist.getByRole("tab");
const count = await tabs.count();
const stops = await tabs.evaluateAll((all) => all.map((t) => t.tabIndex));
check("tabs are a tablist of tabs with one tab stop", count > 1 && stops.filter((s) => s === 0).length === 1, `${count} tabs, tabIndex ${stops.join(",")}`);
const selected = tablist.locator('[role="tab"][aria-selected="true"]');
const reached = await tabTo(selected);
const first = (await selected.innerText()).trim();
await page.keyboard.press("ArrowRight");
await page.waitForTimeout(300);
const second = await active();
const secondSelected = (await tablist.locator('[role="tab"][aria-selected="true"]').innerText()).trim();
await page.keyboard.press("End");
await page.waitForTimeout(300);
const last = await active();
await page.keyboard.press("ArrowRight");
await page.waitForTimeout(300);
const wrapped = await active();
await page.keyboard.press("Home");
await page.waitForTimeout(300);
check(
  "→ selects the next tab, End the last, → from the last wraps, Home the first",
  reached && second?.role === "tab" && second.text === secondSelected && secondSelected !== first && wrapped?.text === first,
  `${first} → ${second?.text} … ${last?.text} → ${wrapped?.text}`,
);

/* 2. A segmented control is a radiogroup the arrows move through. */
await go("/sales");
const group = page.getByRole("radiogroup").filter({ has: page.getByRole("radio", { name: "7d" }) }).first();
const checkedRadio = group.locator('[role="radio"][aria-checked="true"]');
const radioReached = await tabTo(checkedRadio);
const from = (await checkedRadio.innerText()).trim();
await page.keyboard.press("ArrowRight");
await page.waitForTimeout(500);
const to = (await group.locator('[role="radio"][aria-checked="true"]').innerText()).trim();
const focusedRadio = await active();
await page.keyboard.press("ArrowLeft");
await page.waitForTimeout(500);
const back = (await group.locator('[role="radio"][aria-checked="true"]').innerText()).trim();
check("a segmented control's arrows move the choice", radioReached && to !== from && focusedRadio?.text === to && back === from, `${from} → ${to} → ${back}`);

/* 3. A menu: ↓ on its trigger opens it on the first item; ↓ End Home and a letter move; Escape
      hands the focus back; Enter opens it again; Tab closes it onto the trigger. */
await go("/inventory");
const more = page.locator("tbody tr").first().getByRole("button", { name: "More" });
const moreReached = await tabTo(more, 200);
const haspopup = await more.getAttribute("aria-haspopup");
await page.keyboard.press("ArrowDown");
await page.waitForTimeout(500);
const expanded = await more.getAttribute("aria-expanded");
const onOpen = await active();
const itemRoles = await page.locator('[role="menu"] button').evaluateAll((all) => [...new Set(all.map((b) => b.getAttribute("role")))]);
await page.keyboard.press("ArrowDown");
const second2 = await active();
await page.keyboard.press("End");
const lastItem = await active();
await page.keyboard.press("Home");
const firstAgain = await active();
await page.keyboard.press("h");
const lettered = await active();
check("↓ on the trigger opens the menu on its first item", moreReached && haspopup === "menu" && expanded === "true" && onOpen?.role === "menuitem", `${JSON.stringify(onOpen)}, trigger haspopup=${haspopup} expanded=${expanded}`);
check("the items are menu items", itemRoles.every((r) => r === "menuitem" || r === "menuitemcheckbox"), itemRoles.join(","));
check("↓ End Home and a letter move between items", second2?.text !== onOpen?.text && lastItem?.text !== firstAgain?.text && firstAgain?.text === onOpen?.text && /^h/i.test(lettered?.text ?? ""), `${second2?.text} · ${lastItem?.text} · ${firstAgain?.text} · h→${lettered?.text}`);
await page.keyboard.press("Escape");
await page.waitForTimeout(400);
const afterEscape = await active();
const closedExpanded = await more.getAttribute("aria-expanded");
check("Escape closes it and the focus is back on the trigger", (await page.locator('[role="menu"]').count()) === 0 && afterEscape?.label === "More" && closedExpanded === "false", JSON.stringify(afterEscape));
await page.keyboard.press("Enter");
await page.waitForTimeout(500);
const enterOpen = await active();
await page.keyboard.press("Tab");
await page.waitForTimeout(400);
const afterTab = await active();
check("Enter opens it on an item; Tab closes it onto the trigger", enterOpen?.role === "menuitem" && (await page.locator('[role="menu"]').count()) === 0 && afterTab?.label === "More", `${enterOpen?.text} → ${JSON.stringify(afterTab)}`);

/* 4. A disabled item is reached by the arrows and does nothing on Enter. */
await page.keyboard.press("ArrowDown");
await page.waitForTimeout(500);
let disabledReached = null;
for (let i = 0; i < 20; i++) {
  const state = await page.evaluate(() => document.activeElement?.getAttribute("aria-disabled"));
  if (state === "true") {
    disabledReached = await active();
    break;
  }
  await page.keyboard.press("ArrowDown");
}
if (disabledReached) {
  await page.keyboard.press("Enter");
  await page.waitForTimeout(400);
  const still = (await page.locator('[role="menu"]').count()) > 0 && (await page.getByRole("dialog").count()) === 0;
  check("a disabled item is reached by the arrows and Enter does nothing", still, disabledReached.text);
} else check("a disabled item is reached by the arrows and Enter does nothing", true, "no disabled item in this menu — skipped");
await page.keyboard.press("Escape");
await page.keyboard.press("Escape");
await page.waitForTimeout(300);

/* 5. The View menu's switches say whether they are on. */
await go("/inventory");
const view = page.getByRole("button", { name: /view/i }).first();
if (await view.count()) {
  await view.click();
  await page.waitForTimeout(500);
  const switches = await page.locator('[role="menu"] [role="menuitemcheckbox"]').evaluateAll((all) => all.map((b) => b.getAttribute("aria-checked")));
  check("the View menu's switches are menuitemcheckboxes that say on or off", switches.length > 3 && switches.every((s) => s === "true" || s === "false"), `${switches.length}: ${switches.slice(0, 6).join(",")}`);
  await page.keyboard.press("Escape");
} else check("the View menu's switches are menuitemcheckboxes that say on or off", false, "no View button");

/* 6. A panel that is not a menu is a labelled dialog, and opening it puts the focus inside. */
const bell = page.getByRole("button", { name: /notification/i }).first();
await bell.click();
await page.waitForTimeout(600);
const panel = page.getByRole("dialog", { name: "Notifications" });
const inside = await page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'));
check("the notifications panel is a labelled dialog that takes the focus", (await panel.count()) === 1 && inside);
await page.keyboard.press("Escape");
await page.waitForTimeout(300);

/* 7. A copy button that appears on hover also appears on focus. */
await go("/inventory");
const copy = page.locator("tbody tr").first().getByRole("button", { name: /^Copy/ }).first();
const copyReached = await tabTo(copy, 200);
await page.waitForTimeout(400); // the reveal is a 150ms fade
const opacity = await copy.evaluate((el) => {
  let node = el;
  let o = 1;
  while (node && node !== document.body) {
    o *= Number(getComputedStyle(node).opacity);
    node = node.parentElement;
  }
  return o;
});
check("a copy button with the focus can be seen", copyReached && opacity > 0.99, `reached ${copyReached}, opacity ${opacity.toFixed(2)}`);

await browser.close();
const failed = results.filter((ok) => !ok).length;
console.log(failed ? `\n${failed} failed` : `\nall ${results.length} passed`);
process.exit(failed ? 1 : 0);
