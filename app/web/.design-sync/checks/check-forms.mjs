// Forms, as a screen reader meets them (SESSION §253). Runs against the seeded demo like
// check-tooltip.mjs. Run from .ds-sync/: node check-forms.mjs. Exit 0 is green.
//
// For every `Field` on the screens that have them, Chrome's own accessibility tree is asked what
// the control is called and what describes it: the name must be the label and nothing else (it
// used to be the label, the hint and the error run together), and the description the hint. Then
// a real mistake is made — two passwords that differ — and the control must say it is invalid,
// the sentence must be announced and describe it, and the box must turn the bad colour.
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

/** Name and description of the element with this id, from the accessibility tree. */
async function ax(id) {
  const client = await context.newCDPSession(page);
  try {
    const { root } = await client.send("DOM.getDocument", { depth: 0 });
    const { nodeId } = await client.send("DOM.querySelector", { nodeId: root.nodeId, selector: `[id="${id.replace(/"/g, '\\"')}"]` });
    if (!nodeId) return null;
    const { nodes } = await client.send("Accessibility.getPartialAXTree", { nodeId, fetchRelatives: false });
    const node = nodes[0];
    return { role: node.role?.value, name: (node.name?.value ?? "").trim(), description: (node.description?.value ?? "").trim(), invalid: node.properties?.find((p) => p.name === "invalid")?.value?.value };
  } finally {
    await client.detach();
  }
}

async function fieldsOn(path, open) {
  await go(path);
  if (open) await open();
  const fields = await page.evaluate(() =>
    [...document.querySelectorAll("label[for]")]
      .filter((label) => label.id.endsWith("-label"))
      .map((label) => {
        const control = document.getElementById(label.htmlFor);
        const note = control?.getAttribute("aria-describedby")?.split(" ").map((id) => document.getElementById(id)?.textContent?.trim() ?? "").join(" ");
        return { label: label.textContent.trim(), id: label.htmlFor, exists: !!control, note: note ?? "" };
      }),
  );
  let good = 0;
  const bad = [];
  for (const field of fields) {
    const got = field.exists ? await ax(field.id) : null;
    const nameOk = got && got.name === field.label;
    const descOk = got && got.description === field.note;
    if (nameOk && descOk) good++;
    else bad.push(`"${field.label}" → name "${got?.name}", description "${got?.description}" (hint "${field.note}")`);
  }
  check(`${path}: every field is named by its label and described by its hint`, fields.length > 0 && bad.length === 0, `${good}/${fields.length}${bad.length ? `; ${bad.slice(0, 3).join("; ")}` : ""}`);
}

// The screens that hold Fields in the demo's state (the vault key alone, no owner yet): the
// import wizard, the owner-account dialog, and a new API key.
await fieldsOn("/imports");
const claim = async () => {
  await page.getByRole("button", { name: "Create your account" }).first().click();
  await page.waitForTimeout(700);
};
await fieldsOn("/dashboard", claim);
const newKey = async () => {
  await page.getByRole("tab", { name: /API keys/ }).click();
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "New key" }).first().click();
  await page.waitForTimeout(700);
};
await fieldsOn("/settings", newKey);

/* A group of controls is labelled as a group. */
const group = page.getByRole("group", { name: "What may it do?" });
check("a set of checkboxes is one group, named by its label", (await group.count()) === 1, `${await group.count()} group(s)`);

/* A real mistake: two passwords that differ, in the owner-account dialog. */
await go("/dashboard");
await claim();
const first = page.getByLabel("Password", { exact: true });
const again = page.getByLabel("Password, again");
await first.fill("correct horse 1");
await again.fill("correct horse 2");
await page.waitForTimeout(300);
const againId = await again.getAttribute("id");
const state = await ax(againId);
const alert = page.getByRole("alert").filter({ hasText: "These do not match." });
const border = await again.evaluate((el) => getComputedStyle(el).borderTopColor);
const badColour = await page.evaluate(() => {
  const probe = document.createElement("span");
  probe.style.color = "var(--c-bad)";
  document.body.appendChild(probe);
  const colour = getComputedStyle(probe).color;
  probe.remove();
  return colour;
});
check(
  "a mismatch marks the box invalid, is announced, describes it, and draws the bad rule",
  state?.invalid === "true" && (await alert.count()) === 1 && state.description === "These do not match." && border === badColour,
  `invalid=${state?.invalid}, alerts ${await alert.count()}, description "${state?.description}", border ${border} vs ${badColour}`,
);
await again.fill("correct horse 1");
await page.waitForTimeout(300);
const fixed = await ax(againId);
check("putting it right clears all of it", fixed?.invalid !== "true" && (await alert.count()) === 0, `invalid=${fixed?.invalid}`);

await browser.close();
const failed = results.filter((ok) => !ok).length;
console.log(failed ? `\n${failed} failed` : `\nall ${results.length} passed`);
process.exit(failed ? 1 : 0);
