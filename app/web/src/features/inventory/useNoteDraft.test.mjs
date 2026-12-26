import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { queryDefaults } from "../../api/queryDefaults.ts";
import { cursorAtTheEnd, notSaved, showNote, useNoteDraft } from "./useNoteDraft.ts";

/* What went wrong with a note was the order of things: Escape, and the blur that came right after
   it; a tab that closed over a box with words in it. A rule tested by itself cannot show that, so
   the hook is run by the real React here. It draws nothing, so the page it needs is a stand-in
   with nothing on it but what React asks a page for. */
const page = { nodeType: 9, activeElement: null, defaultView: globalThis, addEventListener() {} };
page.documentElement = page.body = { nodeType: 1, ownerDocument: page };
Object.assign(globalThis, {
  window: globalThis,
  document: page,
  HTMLIFrameElement: class {},
  IS_REACT_ACT_ENVIRONMENT: true,
});

/** One editor over one number's note, as the table's cell and the panel's tab hold it. */
async function openEditor(phone, note, answers = {}) {
  const written = [];
  const over = [];
  const said = [];
  let editor;
  function Editor(props) {
    editor = useNoteDraft(phone, props.note, {
      write: async (text, seen) => {
        written.push(text);
        over.push(seen);
        if (answers.refuse) throw new Error(answers.refuse);
        return "what the server answered";
      },
      saved: (answer) => {
        assert.equal(answer, "what the server answered");
        // The new note is shown before the box closes, or the old words are there for a moment.
        assert.notEqual(editor.text, null);
        said.push("saved");
      },
      refused: (error) => said.push(error.message),
    });
    return null;
  }
  const root = createRoot({
    nodeType: 1,
    nodeName: "DIV",
    tagName: "DIV",
    namespaceURI: "http://www.w3.org/1999/xhtml",
    ownerDocument: page,
    addEventListener() {},
  });
  const client = new QueryClient({ defaultOptions: queryDefaults });
  const draw = (text) =>
    act(async () => {
      root.render(createElement(QueryClientProvider, { client }, createElement(Editor, { note: text })));
    });
  await draw(note);
  const on = {
    written,
    /** The note each save says it was typed over: the server keeps what was added since. */
    over,
    said,
    /** Whether words that could not be saved wait for this number. */
    kept: () => editor.kept,
    /** What is in the box; `null` when no box is open. */
    box: () => editor.text,
    /** One thing the browser does. Everything in it sees the page as it was last drawn. */
    now: (what) => act(async () => what(editor)),
    /** The note has changed on the server, and the page has read it again. */
    noteIs: draw,
    /** Another tab, the panel closed, the row gone from the list. */
    goesAway: () => act(async () => root.unmount()),
  };
  if (!answers.closed) await on.now((it) => it.open());
  return on;
}

const LINE = "2026-12-26 04:02Z — TG GET: received";

/* ---------------------------------------------------------------- saved when it should not be */

test("Escape throws away what was typed, and the blur that follows it saves nothing", async () => {
  const cell = await openEditor("880100000001", "the saved note");
  await cell.now((it) => it.type("half typ"));
  // The browser does both before anything is drawn again: the key, and the box losing the focus.
  await cell.now((it) => {
    it.discard();
    it.leave();
  });
  assert.deepEqual(cell.written, []);
  assert.equal(cell.box(), null);
});

test("a note that was only opened is not saved over the line the app wrote meanwhile", async () => {
  const cell = await openEditor("880100000002", "the saved note");
  await cell.noteIs(`the saved note\n${LINE}`);
  await cell.now((it) => it.leave());
  assert.deepEqual(cell.written, []);
});

test("typing the same words back is not a change", async () => {
  const cell = await openEditor("880100000003", "the saved note");
  await cell.now((it) => it.type("the saved note, changed"));
  await cell.now((it) => it.type(" the saved note "));
  await cell.now((it) => it.leave());
  assert.deepEqual(cell.written, []);
  assert.equal(cell.box(), null);
});

/* ------------------------------------------------------------------ lost when it should be kept */

test("a note typed and not saved is saved when its editor goes away", async () => {
  const panel = await openEditor("880100000004", "the saved note");
  await panel.now((it) => it.type("typed in the panel"));
  await panel.goesAway();
  assert.deepEqual(panel.written, ["typed in the panel"]);
  assert.deepEqual(panel.said, ["saved"]);
});

test("an editor that goes away after Escape, or with nothing typed, saves nothing", async () => {
  const thrownAway = await openEditor("880100000005", "the saved note");
  await thrownAway.now((it) => it.type("half typ"));
  await thrownAway.now((it) => it.discard());
  await thrownAway.goesAway();
  assert.deepEqual(thrownAway.written, []);

  const onlyRead = await openEditor("880100000006", "the saved note");
  await onlyRead.goesAway();
  assert.deepEqual(onlyRead.written, []);
});

test("Save and another tab right after it are one save", async () => {
  const panel = await openEditor("880100000007", null);
  await panel.now((it) => it.type("typed in the panel"));
  await panel.now((it) => {
    it.leave();
    it.leave();
  });
  await panel.goesAway();
  assert.deepEqual(panel.written, ["typed in the panel"]);
});

/* The server puts the two together (`domain/notes.py`): the page has not always read the line. A
   check that comes back dead writes it and takes the row away in one step. */
test("a save says which note it was typed over, so the line written meanwhile is kept", async () => {
  const gone = await openEditor("880100000008", "the saved note");
  await gone.now((it) => it.type("the saved note, and more\n"));
  await gone.goesAway();
  assert.deepEqual(gone.written, ["the saved note, and more"]);
  assert.deepEqual(gone.over, ["the saved note"]);

  const read = await openEditor("880100000016", "the saved note");
  await read.now((it) => it.type("the saved note, and more"));
  await read.noteIs(`the saved note\n${LINE}`);
  await read.now((it) => it.leave());
  assert.deepEqual(read.over, ["the saved note"], "the note as it was opened, not as it is now");
});

test("a save that is refused leaves the words in the box, to be saved again", async () => {
  const answers = { refuse: "The database is busy." };
  const panel = await openEditor("880100000009", "the saved note", answers);
  await panel.now((it) => it.type("typed in the panel"));
  await panel.now((it) => it.leave());
  assert.deepEqual(panel.said, ["The database is busy."]);
  assert.equal(panel.box(), "typed in the panel");

  answers.refuse = null;
  await panel.now((it) => it.leave());
  assert.deepEqual(panel.written, ["typed in the panel", "typed in the panel"]);
  assert.equal(panel.box(), null);
});

test("a save refused after its editor is gone: the number's next editor opens with the words", async () => {
  const panel = await openEditor("880100000010", "the saved note", { refuse: "The database is busy." });
  await panel.now((it) => it.type("typed in the panel"));
  await panel.goesAway();
  assert.deepEqual(panel.said, ["The database is busy."]);

  const another = await openEditor("880100000011", "another number's note");
  assert.equal(another.box(), "another number's note");

  const cell = await openEditor("880100000010", `the saved note\n${LINE}`);
  assert.equal(cell.box(), "typed in the panel");
  await cell.now((it) => it.leave());
  assert.deepEqual(cell.written, ["typed in the panel"]);
  assert.deepEqual(cell.over, ["the saved note"], "the note those words were typed over");

  // Saved now, so it is not offered a third time.
  const later = await openEditor("880100000010", "typed in the panel");
  assert.equal(later.box(), "typed in the panel");
  await later.now((it) => it.type("half typ"));
  await later.now((it) => it.discard());
  await later.now((it) => it.open());
  assert.equal(later.box(), "typed in the panel");
});

/* ------------------------------------------------------------------------ what was right before */

test("Enter, Save and a click elsewhere save what was typed, once and without its edges", async () => {
  const cell = await openEditor("880100000012", null);
  await cell.now((it) => it.type("  ask Rahim first \n"));
  await cell.now((it) => it.leave());
  assert.deepEqual(cell.written, ["ask Rahim first"]);
  assert.deepEqual(cell.said, ["saved"]);
  assert.equal(cell.box(), null);
});

test("a note that is emptied is taken away", async () => {
  const cell = await openEditor("880100000013", "the saved note");
  await cell.now((it) => it.type("  "));
  await cell.now((it) => it.leave());
  assert.deepEqual(cell.written, [null]);
});

/* Read from the source, because the two editors are TSX, which `node --test` does not run. */
for (const name of ["InventoryPage.tsx", "AccountDrawer.tsx"]) {
  test(`the note in ${name} has these rules, and none of its own`, () => {
    const source = readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
    const has = (pattern) => pattern.test(source);
    assert.ok(has(/= useNoteDraft\(phone, note, \{/), "it asks the one hook");
    assert.ok(has(/event\.key === "Escape"[^}]*editor\.discard\(\)/), "Escape throws away");
    assert.equal(source.match(/\{ notes: /g)?.length, 1, "a note is written in one place");
    assert.ok(has(/api\.patchAccount\(phone, \{ notes: text, notes_seen: seen \}\)/), "and says over what");
    assert.ok(has(/showNote\(queryClient, phone, account\.notes\)/), "the saved note is shown at once");
  });
}

/* The panel is opened over the table, with the cell's box still there under it. The words are in one
   of the two boxes only: in both, what the panel did with them was undone by the other. */
for (const [phone, what, act, written] of [
  ["880100000020", "saved", (it) => it.leave(), ["typed in the cell, at 6"]],
  ["880100000021", "thrown away", (it) => it.discard(), []],
]) {
  test(`words refused in the table and ${what} in the panel do not come back from the table`, async () => {
    const cell = await openEditor(phone, "the saved note", { refuse: "The database is busy." });
    await cell.now((it) => it.type("typed in the cell"));
    await cell.now((it) => it.leave());
    assert.equal(cell.box(), "typed in the cell");

    const panel = await openEditor(phone, "the saved note");
    assert.equal(panel.box(), "typed in the cell");
    assert.equal(cell.box(), null, "they are in the panel's box now");
    await panel.now((it) => it.type("typed in the cell, at 6"));
    await panel.now(act);
    assert.deepEqual(panel.written, written);

    await cell.goesAway();
    assert.deepEqual(cell.written, ["typed in the cell"], "the one that was refused, and no other");
    const later = await openEditor(phone, "the note by then");
    assert.equal(later.box(), "the note by then");
  });
}

test("the words changed after a refusal are the ones that are kept", async () => {
  const cell = await openEditor("880100000022", "the saved note", { refuse: "The database is busy." });
  await cell.now((it) => it.type("typed in the cell"));
  await cell.now((it) => it.leave());
  await cell.now((it) => it.type("typed in the cell, and more"));
  const panel = await openEditor("880100000022", "the saved note");
  assert.equal(panel.box(), "typed in the cell, and more");
});

test("an editor with no box open says whether words are kept for its number", async () => {
  const panel = await openEditor("880100000023", "the saved note", { refuse: "The database is busy." });
  await panel.now((it) => it.type("typed in the panel"));
  await panel.goesAway();
  const again = await openEditor("880100000023", "the saved note", { closed: true });
  assert.equal(again.box(), null);
  assert.equal(again.kept(), true);
  await again.now((it) => it.open());
  assert.equal(again.box(), "typed in the panel");
  assert.equal(again.kept(), false);
});

/* ------------------------------------------------------------------------------- after a save */

test("a saved note is in every list and in the panel before anything is read again", () => {
  const client = new QueryClient();
  const row = (phone, notes) => ({ phone, notes });
  client.setQueryData(["accounts", { page: 1 }], { total: 2, items: [row("1", "old"), row("2", "other")] });
  client.setQueryData(["account", "1"], { phone: "1", notes: "old", country: "UA" });
  showNote(client, "1", "new");
  assert.deepEqual(client.getQueryData(["accounts", { page: 1 }]), {
    total: 2,
    items: [row("1", "new"), row("2", "other")],
  });
  assert.deepEqual(client.getQueryData(["account", "1"]), { phone: "1", notes: "new", country: "UA" });
  // A panel that has never been opened has nothing to change, and gets nothing.
  showNote(client, "2", "new too");
  assert.equal(client.getQueryData(["account", "2"]), undefined);
});

test("with no network on the PC a note is still saved: the server is on this PC", async () => {
  onlineManager.setOnline(false);
  try {
    const cell = await openEditor("880100000024", "the saved note");
    await cell.now((it) => it.type("typed in the cell"));
    await cell.now((it) => it.leave());
    assert.deepEqual(cell.written, ["typed in the cell"]);
    assert.equal(cell.box(), null);
  } finally {
    onlineManager.setOnline(true);
  }
});

/* ------------------------------------------------------------------------ where the cursor is */

test("a note opens with the cursor after its last word, and a word chosen by a double click stays chosen", () => {
  const box = {
    value: "first line\nsecond line",
    chosen: null,
    // What a browser does with a box that is given the focus: the cursor is before the first word.
    focus() {
      page.activeElement = this;
      this.chosen = [0, 0];
    },
    setSelectionRange(from, to) {
      this.chosen = [from, to];
    },
  };
  cursorAtTheEnd(box);
  assert.equal(page.activeElement, box, "what is typed next is in the box");
  assert.deepEqual(box.chosen, [22, 22]);
  // The double click has put the focus in the box by itself, and chosen a word there.
  box.chosen = [6, 10];
  cursorAtTheEnd(box);
  assert.deepEqual(box.chosen, [6, 10]);
  cursorAtTheEnd(null); // React hands the box back so when it goes away
  page.activeElement = null;
});

test("the two editors put it there, and not by `autoFocus`", () => {
  const between = (name, from, to) => {
    const source = readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
    assert.ok(source.includes(from) && source.includes(to), `${name} still has ${from}`);
    return source.slice(source.indexOf(from), source.indexOf(to));
  };
  const cell = between("InventoryPage.tsx", "function NoteCell(", "const NOTE_DOT");
  const tab = between("AccountDrawer.tsx", "function NoteSection(", "function LoginCodePanel(");
  assert.ok(/ref=\{cursorAtTheEnd\}/.test(cell));
  assert.ok(/if \(editing\) cursorAtTheEnd\(box\.current\)/.test(tab));
  // In the panel it acts once, on a box that is read-only then; in the cell, before the first word.
  assert.ok(!/\sautoFocus\n/.test(cell) && !/\sautoFocus=/.test(tab));
});

/* ---------------------------------------------------------------------------- what is said of it */

test("a refused save says that the words are kept, and then why it was refused", () => {
  const kept = notSaved(undefined);
  assert.match(kept, /What you typed is kept/);
  assert.equal(notSaved("The database is busy."), `${kept} The database is busy.`);
  for (const name of ["InventoryPage.tsx", "AccountDrawer.tsx"]) {
    const source = readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
    assert.ok(/toast\.error\("Couldn't save the note", notSaved\(/.test(source), name);
  }
});

/* -------------------------------------------------------------------------- every key and button */

test("each key and button of the two editors does what it says", () => {
  const between = (name, from, to) => {
    const source = readFileSync(new URL(`./${name}`, import.meta.url), "utf8").replace(/\r\n/g, "\n");
    return source.slice(source.indexOf(from), source.indexOf(to));
  };
  const cell = between("InventoryPage.tsx", "function NoteCell(", "const NOTE_DOT");
  // Enter takes the cursor out of the box, so this one line saves on Enter and on a click elsewhere.
  assert.match(cell, /onBlur=\{editor\.leave\}/);
  assert.match(cell, /"Enter" && !event\.shiftKey\) \{\s+event\.preventDefault\(\);\s+event\.currentTarget\.blur\(\);/);

  const tab = between("AccountDrawer.tsx", "function NoteSection(", "function LoginCodePanel(");
  assert.match(tab, /onClick=\{editor\.discard\}[^>]*>\s*Cancel/);
  assert.match(tab, /onClick=\{editor\.leave\}[^>]*>\s*Save/);
  assert.match(tab, /event\.ctrlKey \|\| event\.metaKey\)\) \{\s+event\.preventDefault\(\);\s+editor\.leave\(\);/);
  assert.match(tab, /if \(editor\.kept\) editor\.open\(\)/, "words kept for the number are shown, not hidden");

  const drawer = readFileSync(new URL("./AccountDrawer.tsx", import.meta.url), "utf8");
  assert.match(drawer, /<NoteSection key=\{phone\} phone=\{phone\}/, "one editor to a number");
});
