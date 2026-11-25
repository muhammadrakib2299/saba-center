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

/** The day a key was made, as the screens and its file say it. */
export function madeOnDay(when: Date, locale?: string): string {
  return when.toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
}

/** What a printout or a file of the key says: what it is, the key on a line of its own, what it
 *  opens, when it was made, and where it belongs. */
export function recoveryWords(
  recoveryKey: string,
  made: Date,
  locale?: string,
): { heading: string; key: string; about: string[] } {
  return {
    heading: "Saba Center — recovery key",
    key: recoveryKey,
    about: [RECOVERY_NOTE, `Made ${madeOnDay(made, locale)}.`, KEEP_IT_OFFLINE],
  };
}

/**
 * The downloaded file (A11). It used to end *Keep it away from the PC it opens* — while the
 * download put it in that PC's Downloads folder, in plain text, and nothing said to move it. A
 * file is the copy most likely to be left where the key must not stay, so the file says so of
 * itself. Windows line ends, for Notepad.
 */
export function recoveryFileText(recoveryKey: string, made: Date, locale?: string): string {
  const { heading, key, about } = recoveryWords(recoveryKey, made, locale);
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

/** Said under the key after *Print* (A11): whether a print window opened at all. */
export function afterPrint(opened: boolean): string {
  return opened
    ? "Printed? Keep the paper somewhere safe."
    : "The print window did not open here. Copy the key, or download it, instead.";
}

/** Save the key as a text file. A link of its own, as the browser downloads anything. */
export function downloadRecoveryKey(recoveryKey: string): void {
  const url = URL.createObjectURL(
    new Blob([recoveryFileText(recoveryKey, new Date())], { type: "text/plain" }),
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
 * **Says whether a print window opened** (A11). It said nothing either way, and whether a hidden
 * frame prints at all in the installed window is the one thing no test here can see. The
 * browser's `beforeprint` is it saying printing began; a print refused from here (a frame not
 * allowed to, prints asked too often) comes without one. Chromium sends it as `print()` starts,
 * and in the installed window, which has no print preview, `print()` holds until the print
 * dialog has closed. So the answer is in hand a moment after it returns, and the frame goes then,
 * as it always did. `afterprint` is not waited for: headless Chromium never sends it, and the
 * frame, with the key in it, would stay in the page.
 */
export function printRecoveryKey(recoveryKey: string): Promise<boolean> {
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
    const { heading, key, about } = recoveryWords(recoveryKey, new Date());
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
  copies_left?: string[];
};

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
 * The copy an update keeps of the database (D241) that could not be brought under the new key is
 * said apart from a folder not reached: such a copy, one that cannot be read, never comes back,
 * and waiting for it had the person make new key after new key. It is deleted once the update
 * has been checked (the review of 7e4d52a8).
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
  if (left.length > 0) {
    lines.push(
      `Not reached, so still opening with the old key: ${left.join(", ")}. Make a new key again once ${left.length === 1 ? "it is" : "they are"} back.`,
    );
  }
  const copies = answer.copies_left ?? [];
  if (copies.length > 0) {
    const one = copies.length === 1;
    lines.push(
      `Still opening with the old key: ${copies.join(", ")}, ${one ? "the copy" : "the copies"} of the data kept before the last update, which could not be brought under the new one. Check that the update went well, then delete ${one ? "it" : "them"}.`,
    );
  }
  lines.push(
    `A copy taken off ${place} before now, such as the backup folder on a USB stick, still opens with the old key, and what it opens would open today's data too. If the old key was seen, delete those copies.`,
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
 * The line under *Recovery key not saved* (D244): which key, by the day it was made, so a person
 * holding a printout or a file can tell whether theirs is the one asked about. `madeAt` is the
 * session's `recovery_key_unsaved`; a moment that cannot be read is said without a day.
 */
export function unsavedKeyLead(madeAt: string | null | undefined, locale?: string): string {
  const when = madeAt ? new Date(madeAt) : null;
  if (!when || Number.isNaN(when.getTime())) {
    return "The last one made was not marked saved, and it is not shown again.";
  }
  return `The one made on ${madeOnDay(when, locale)} was not marked saved, and it is not shown again.`;
}
