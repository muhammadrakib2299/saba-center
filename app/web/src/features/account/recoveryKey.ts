/**
 * The vault's recovery key, in the words every screen that shows it uses (D112, D127, D244).
 *
 * Shown in two places — the first run's *Save your recovery key* (`Gate.tsx`) and an owner's
 * *Your new recovery key* (`VaultKeyCard.tsx`) — through one box (`RecoveryKeyBox.tsx`), and asked
 * about in a third, when nobody has said the newest one is saved. The words, the file and the
 * dialog's rules are pure, so the node tests hold them; `downloadRecoveryKey` and
 * `printRecoveryKey` are the two that touch the page.
 */

/** What the key is for, in one sentence: the help on the screens that show it. */
export const RECOVERY_NOTE =
  "It opens this installation's encrypted store when no password can, and a backup on a new PC.";

/** The name a downloaded key is saved under. */
export const RECOVERY_FILE = "saba-center-recovery-key.txt";

/** The box ticked once a key is kept, in the same words wherever a key is shown. */
export const SAVED_LABEL = "I saved it somewhere safe";

/** Said when *Continue* is pressed before that box is ticked (the vault review's A2). A
 *  disabled button used to swallow the press and say nothing, and closing the app there lost the
 *  key; the press is told what to do instead. */
export const TICK_FIRST = `Tick "${SAVED_LABEL}" first. This key is not shown again.`;

/** Where a kept key belongs: off the PC it opens, and off the network. */
const KEEP_IT_OFFLINE =
  "Keep it offline and away from the PC it opens: on paper, or on a USB stick kept somewhere safe.";

/**
 * When a key was made, to the minute and with its time zone, as the screens, its file and its
 * printout all say it: `25 November 2026 at 15:30 GMT+6`.
 *
 * By the day alone, two keys made the same day read the same (the second review of the vault
 * work). The likeliest next step after a key is seen is a new one that same day, and a printout
 * of the dead key said the same date as the gate's question about the live one, so *I saved that
 * one* could be said of a key nobody held. The moment is the server's own `made_at`, never the
 * moment of the download or the print. `timeZone` is for the tests; the screen's own is used.
 */
export function madeAtMinute(when: Date, locale?: string, timeZone?: string): string {
  const day = when.toLocaleDateString(locale, {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone,
  });
  const time = when.toLocaleTimeString(locale, {
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
    timeZone,
  });
  return `${day} at ${time}`;
}

/** A key's `made_at` as the server sent it, or `null` when there is none to read. */
export function madeAtOf(madeAt: string | null | undefined): Date | null {
  const when = madeAt ? new Date(madeAt) : null;
  return when && !Number.isNaN(when.getTime()) ? when : null;
}

/** What a printout or a file of the key says: what it is, the key on a line of its own, what it
 *  opens, when it was made (when that is known), and where it belongs. */
export function recoveryWords(
  recoveryKey: string,
  made: Date | null,
  locale?: string,
  timeZone?: string,
): { heading: string; key: string; about: string[] } {
  return {
    heading: "Saba Center — recovery key",
    key: recoveryKey,
    about: [
      RECOVERY_NOTE,
      ...(made ? [`Made ${madeAtMinute(made, locale, timeZone)}.`] : []),
      KEEP_IT_OFFLINE,
    ],
  };
}

/**
 * The downloaded file (A11). It used to end *Keep it away from the PC it opens* — while the
 * download put it in that PC's Downloads folder, in plain text, and nothing said to move it. A
 * file is the copy most likely to be left where the key must not stay, so the file says so of
 * itself. Windows line ends, for Notepad.
 */
export function recoveryFileText(
  recoveryKey: string,
  made: Date | null,
  locale?: string,
  timeZone?: string,
): string {
  const { heading, key, about } = recoveryWords(recoveryKey, made, locale, timeZone);
  return [
    heading,
    "",
    key,
    "",
    ...about,
    "If this file is on that PC, move it to the USB stick, then delete it there.",
    "",
  ].join("\r\n");
}

/** Said under the key after *Download* (A11). The page cannot see the Save dialog's answer, so
 *  it names the file and says where it belongs rather than claiming it was saved. */
export const AFTER_DOWNLOAD = `Saved as ${RECOVERY_FILE}? Keep it offline: move it to a USB stick, then delete the downloaded copy.`;

/** Said under the key after *Print* (A11). `opened` is false only when the browser refused to
 *  print; true is not a printed page, so the person is asked to look. */
export function afterPrint(opened: boolean): string {
  return opened
    ? "Printed? Check the paper, and keep it somewhere safe."
    : "The print window did not open here. Copy the key, or download it, instead.";
}

/** Save the key as a text file. A link of its own, as the browser downloads anything. `madeAt`
 *  is the server's, from the answer that carried the key. */
export function downloadRecoveryKey(recoveryKey: string, madeAt: string | null): void {
  const url = URL.createObjectURL(
    new Blob([recoveryFileText(recoveryKey, madeAtOf(madeAt))], { type: "text/plain" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = RECOVERY_FILE;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * Print through a frame of its own, so the printout is the key and nothing of the app. Built with
 * DOM calls and `textContent` only — no markup is ever parsed from a string.
 *
 * **Says when the browser refused to print** (A11). It said nothing either way, and whether a hidden
 * frame prints at all in the installed window is the one thing no test here can see. The
 * browser's `beforeprint` is it saying printing began; a print refused from here (a frame not
 * allowed to, prints asked too often) comes without one. Chromium sends it as `print()` starts,
 * and in the installed window, which has no print preview, `print()` holds until the print
 * dialog has closed. So the answer is in hand a moment after it returns, and the frame goes then,
 * as it always did. `afterprint` is not waited for: headless Chromium never sends it, and the
 * frame, with the key in it, would stay in the page.
 */
export function printRecoveryKey(recoveryKey: string, madeAt: string | null): Promise<boolean> {
  return new Promise((resolve) => {
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    Object.assign(frame.style, { position: "fixed", width: "0", height: "0", border: "0" });
    document.body.appendChild(frame);
    const target = frame.contentWindow;
    const doc = frame.contentDocument;
    if (!target || !doc) {
      frame.remove();
      resolve(false);
      return;
    }
    const { heading, key, about } = recoveryWords(recoveryKey, madeAtOf(madeAt));
    doc.title = heading;
    Object.assign(doc.body.style, { fontFamily: "sans-serif", padding: "32px" });
    const add = (tag: string, text: string, style?: Partial<CSSStyleDeclaration>) => {
      const node = doc.createElement(tag);
      node.textContent = text;
      if (style) Object.assign(node.style, style);
      doc.body.appendChild(node);
    };
    add("h2", heading);
    add("p", key, { fontFamily: "monospace", fontSize: "20px", letterSpacing: "2px" });
    about.forEach((line) => add("p", line));

    let opened = false;
    target.addEventListener("beforeprint", () => {
      opened = true;
    });
    try {
      target.focus();
      target.print();
    } catch {
      // A browser that will not print from here may say so by throwing: it opened nothing.
    }
    window.setTimeout(() => {
      resolve(opened);
      frame.remove();
    }, 1000);
  });
}

/* ---------------------------------------------------------- a new key's dialog (A4, D127) */

/** What the server says it did to the backups with a new key (`RecoveryKeyOut`). */
export type BackupsRewrapped = {
  backups_rewrapped?: number;
  backups_left?: string[];
  /** Whether the database file was rebuilt without the retired key's row. */
  old_row_wiped?: boolean;
};

/** The copy an update keeps of the database before it migrates (D241, `app.pre-<revision>.db`,
 *  or `.db.part` where a start was stopped half way), or the server's word for it when it could
 *  not even be looked for. */
export function isAnUpdateCopy(where: string): boolean {
  return (
    /app\.pre-[^\\/]*\.db(\.part)?$/.test(where) || where === "the copy kept before the last update"
  );
}

/** A backup's own key file (`backup.kind_of`: `key-<stamp>.json`) that the server could not read
 *  or write, or could not tell is this installation's. It is here, not a folder that comes back
 *  (rev:copy-rewrap-2): it needs its own advice. */
export function isAKeyFile(where: string): boolean {
  return /(^|[\\/])key-[^\\/]*\.json$/.test(where);
}

/**
 * What the key before a new one still opens, said under the new one (the vault review's A3, D245).
 *
 * The dialog said only that *a backup made before now still opens with the old one*. That was
 * true of every backup on the PC, and it was not the fact a person replacing a key that was seen
 * needed: the data key such a backup gives also opens today's data. The server now brings the
 * key file of every backup it can reach under the new key as the key is saved, so the old one
 * opens nothing there; what it cannot reach is named; and what nothing here can reach — a copy
 * taken off before — is said plainly, with what to do about it. `place` is `thisPlace`'s word.
 *
 * A copy an update kept (D241) named in `backups_left` is told apart by `isAnUpdateCopy`: it is a
 * file here, not a folder that comes back, so the dialog says to delete it once the PC has run
 * well since the update (the review of 7e4d52a8).
 */
export function whatTheOldKeyStillOpens(answer: BackupsRewrapped, place: string): string[] {
  const done = answer.backups_rewrapped ?? 0;
  const left = answer.backups_left ?? [];
  const backups = done === 1 ? "the backup" : `the ${done} backups`;
  const lines = [
    done > 0
      ? `Shown once. The old key no longer opens this vault, or ${backups} on ${place}.`
      : "Shown once. The old key no longer opens this vault.",
  ];
  // The copy an update keeps of the database (D241) is not a folder that comes back: it is a
  // file here that could not be read or written, and is named again at every new key. It is only
  // there to go back to if that update failed, so it is said apart, with what to do about it.
  const copies = left.filter(isAnUpdateCopy);
  const keyFiles = left.filter((where) => !isAnUpdateCopy(where) && isAKeyFile(where));
  // The server's word for all of them, where bringing them under the new key failed outright.
  const none = left.includes("the backup folder");
  const folders = left.filter(
    (where) => !isAnUpdateCopy(where) && !isAKeyFile(where) && where !== "the backup folder",
  );
  if (none) {
    lines.push(
      "The backups here could not be brought under the new key, so they still open with the old one. Make a new key again.",
    );
  }
  if (folders.length > 0) {
    lines.push(
      `Not reached, so still opening with the old key: ${folders.join(", ")}. Make a new key again once ${folders.length === 1 ? "it is" : "they are"} back.`,
    );
  }
  if (keyFiles.length > 0) {
    lines.push(
      `Could not be read or written, so still opening with the old key: ${keyFiles.join(", ")}. Check that ${keyFiles.length === 1 ? "it is" : "they are"} not read-only or open in another program and make a new key again, or delete ${keyFiles.length === 1 ? "it" : "them"} with the backup ${keyFiles.length === 1 ? "it belongs" : "they belong"} to.`,
    );
  }
  if (copies.length > 0) {
    lines.push(
      `Could not be brought under the new key, so still opening with the old one: ${copies.join(", ")}, the data as it was before the last update, kept in case that update had to be undone. Once ${place} has run well since the update, delete it.`,
    );
  }
  if (answer.old_row_wiped === false) {
    lines.push(
      "The database was busy, so its file still holds the old key's row, which the right tool could read and the old key open. Make a new key again when nothing is running.",
    );
  }
  const such = place === "this PC" ? ", such as the backup folder on a USB stick," : "";
  lines.push(
    `A copy taken off ${place} before now${such} still opens with the old key, and what it opens would open today's data too. If the old key was seen, delete those copies.`,
  );
  return lines;
}

/** Where a dialog that makes and shows a new key stands. */
export type KeyDialogState = {
  /** A key has been made and is on screen; the one before it already opens nothing. */
  made: boolean;
  /** *I saved it somewhere safe* is ticked. */
  saved: boolean;
  /** The request that makes it has not answered yet. */
  making: boolean;
};

/**
 * Whether a click on the dimmed page or Escape may close the dialog (A4). Not while a key is on
 * screen that nobody has said is saved — the only copy of it, with the one before already dead —
 * and not while one is being made, whose answer would arrive to no dialog, the key with it.
 */
export function keyDialogDismissible(state: KeyDialogState): boolean {
  if (state.making) return false;
  return !state.made || state.saved;
}

/**
 * What closing the dialog on purpose does (A4): the ✕, *Cancel*, or a dismissal it allows.
 *
 * - `close`: nothing has been made; nothing is lost.
 * - `nothing`: it is being made; the answer is on its way.
 * - `confirm`: a key is on screen that nobody has said is saved; ask before it goes.
 * - `say-saved`: ticked, so closing is saying it is saved (D244), and then it goes.
 */
export function closingTheKeyDialog(
  state: KeyDialogState,
): "close" | "nothing" | "confirm" | "say-saved" {
  if (state.making) return "nothing";
  if (!state.made) return "close";
  return state.saved ? "say-saved" : "confirm";
}

/**
 * The line under *Recovery key not saved* (D244): which key, by the minute it was made, so a
 * person holding a printout or a file can tell whether theirs is the one asked about — the file
 * and the printout say the same minute (`madeAtMinute`). `madeAt` is the session's
 * `recovery_key_unsaved`; a moment that cannot be read is said without one.
 */
export function unsavedKeyLead(
  madeAt: string | null | undefined,
  locale?: string,
  timeZone?: string,
): string {
  const when = madeAtOf(madeAt);
  if (!when) return "The last one made was not marked saved, and it is not shown again.";
  const made = madeAtMinute(when, locale, timeZone);
  return `The one made on ${made} was not marked saved, and it is not shown again.`;
}

/* ------------------------------------------------- saying a key is saved (D244) */

/** A key on screen, and when it was made: what *I saved it* is said of. */
export type ShownKey = { key: string; madeAt: string | null };

/** A key made at the gate in place of another, with what the old one still opens, in sentences. */
export type MadeKey = ShownKey & { oldKey?: string[] };

/** The key a sign-in's answer carries, with its moment, or `null` when it carries none. */
export function keyInAnswer(answer: {
  recovery_key?: string | null;
  recovery_key_made_at?: string | null;
  recovery_key_unsaved?: string | null;
}): ShownKey | null {
  if (!answer.recovery_key) return null;
  return {
    key: answer.recovery_key,
    madeAt: answer.recovery_key_made_at ?? answer.recovery_key_unsaved ?? null,
  };
}

/** What a screen does when *I saved it* is refused. */
export type SavedRefusal =
  /** Signed out meanwhile: nothing can be said now, and the next sign-in asks. */
  | { kind: "signed-out" }
  /** A newer key was made since this one was shown: this one opens nothing, and the newer one
   *  is still unsaved. */
  | { kind: "replaced"; text: string }
  | { kind: "error"; text: string };

/** Said when the key on screen has been replaced by a newer one (`vault.recovery_key_replaced`). */
export const KEY_REPLACED =
  "A newer recovery key was made after this one was shown, so this one no longer opens the vault. Continue, and you will be asked about the newer one.";

/** Said on *Recovery key not saved* when the key it named was replaced while it was on screen:
 *  the line above now names the newer one. */
export const ASKED_KEY_REPLACED =
  "A newer recovery key has been made since this was shown. The line above now names that one.";

export function savedRefusal(
  problem: { status?: number; code?: string; detail?: string } | null | undefined,
): SavedRefusal {
  if (problem?.status === 401) return { kind: "signed-out" };
  if (problem?.code === "vault.recovery_key_replaced") return { kind: "replaced", text: KEY_REPLACED };
  return { kind: "error", text: problem?.detail ?? "That did not go through. Try again." };
}

/* --------------------------------------------- a key on screen that is not saved yet (D244) */

/**
 * The mark a key on screen leaves on the page, for the installed window's *Exit*: while
 * `document.body.dataset.unsavedKey` is set, the key shown is its only copy. The desktop shell
 * reads it before its close dialog, to warn that the key has not been saved and is not shown
 * again (A1, SI3; `desktop/quit.cjs`, `keyOnScreen`).
 */
export const UNSAVED_KEY_FLAG = "unsavedKey";

type Page = { body: { dataset: Record<string, string | undefined> } };
type Leaving = { preventDefault(): void; returnValue?: unknown };
type Window = {
  addEventListener: (type: "beforeunload", listener: (event: Leaving) => void) => void;
  removeEventListener: (type: "beforeunload", listener: (event: Leaving) => void) => void;
};

/**
 * Hold a key on screen: mark the page, and on the copy on a server ask before the tab goes.
 * Returns what lets it go, for the effect that called it.
 *
 * A closed tab dropped the key as *Exit* did in the installed window. The browser's own *Leave
 * site?* stands for the copy on a server only (`onAServer`): in the installed window a
 * `beforeunload` that asks is answered by nobody, and cancels *Exit* without a word.
 */
export function holdTheKeyOnScreen(page: Page, win: Window, onAServer: boolean): () => void {
  page.body.dataset[UNSAVED_KEY_FLAG] = "1";
  const ask = (event: Leaving) => {
    event.preventDefault();
    // Chromium before 119 asks only when this is set.
    event.returnValue = "";
  };
  if (onAServer) win.addEventListener("beforeunload", ask);
  return () => {
    delete page.body.dataset[UNSAVED_KEY_FLAG];
    if (onAServer) win.removeEventListener("beforeunload", ask);
  };
}
