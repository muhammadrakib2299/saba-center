/**
 * The connect flow's phases and its step strip (`ConnectAccountModal`), pure so the node tests
 * hold them; the dialog only draws what comes out of here.
 *
 *   phone or QR → code → (cloud password, only if the account has one) → first sync → done
 */

export type Phase = "qr" | "phone" | "code" | "password" | "syncing" | "done";

/** The strip. The sign-in code's step is *Code*: it was *Verify*, which two screens on — the
 *  Proxy step's "Without it nothing can be verified or sold" — means the accounts' health check
 *  (the setup review's S12). While the cloud password is asked for, the same step says so. */
export function connectSteps(phase: Phase): string[] {
  return ["Connect", phase === "password" ? "Password" : "Code", "Sync", "Done"];
}

/** Where a phase sits on the strip. The password phase is not a step of its own: most accounts
 *  skip it, and a step list that changes length halfway through is worse than one that stays put.
 *  After *Continue* on a sync that did not go through, the strip stays at *Sync*: it ticked all
 *  four over steps that had not done their work. */
export function stepOf(phase: Phase, synced: boolean): number {
  if (phase === "qr" || phase === "phone") return 0;
  if (phase === "code" || phase === "password") return 1;
  if (phase === "syncing" || !synced) return 2;
  return 4;
}

/** The line under the phone number: where else to turn when the code does not come. A PC was
 *  told about "the Telegram app on this server" too (S12); its Telegram app is the person's own. */
export function codeHelp(onAServer: boolean): string {
  return onAServer
    ? "If your code does not appear in the Telegram app on this server, switch to the QR code tab above · nothing is saved"
    : "Code not arriving? Try the QR code tab above";
}

/**
 * Whether a click on the dimmed page, or Escape, may close the dialog at this phase.
 *
 * Not while a sign-in waits for its code or cloud password, and not during the first sync (the
 * setup review's S4). Either closed the dialog at any phase: on the code step that cancelled the
 * sign-in and threw the typed code away, and during the sync it hid the progress with no way back
 * to it while the worker carried on. The ✕ and the dialog's own buttons still close it, on
 * purpose; the sync then leaves a line that opens it again (`FirstSyncLine`).
 */
export function dismissibleAt(phase: Phase): boolean {
  return phase !== "code" && phase !== "password" && phase !== "syncing";
}

/** Whether closing the dialog here throws away a sign-in that is under way: Telegram has sent a
 *  code, or waits for the cloud password. The ✕ and *Cancel* ended it without a word. */
export function asksBeforeClosing(phase: Phase): boolean {
  return phase === "code" || phase === "password";
}
