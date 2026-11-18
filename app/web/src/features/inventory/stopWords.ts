/**
 * What a stop says it will do, in one place for the console and the Live runs board.
 *
 * The two screens said different things, and neither said what the server does
 * (`bugs.md`, 2026-11-18, F1 and F13). The console's dialog: *the rest go back in stock*. The
 * board's: *Halt Immediately*, then *the selling workflow was halted immediately*. What an
 * emergency stop does (`selling.request_stop`):
 *
 * - nothing more is offered, and the numbers still waiting go back in stock;
 * - the account in front of the buyer is kept back unless its login code has gone — then the
 *   buyer has it, and it is settled the way the run settles every account;
 * - and a run started with *Sign out at the end of the batch* stops before that sign-out, so
 *   **every account the buyer has received stays held and signed in**, waiting for a person to
 *   sign it out from Inventory. Those are not back in stock, and the words used to say they were.
 */

export type StopRun = {
  /** The run was started with *Sign out at the end of the batch* (`params.sign_out_at_end`). */
  sign_out_at_end?: boolean;
};

export type StopWords = {
  title: string;
  /** The dialog's body, one fact a line. */
  lines: string[];
  confirm: string;
  cancel: string;
  /** The toast once the server has taken the stop. */
  toastTitle: string;
  toastBody: string;
};

export function emergencyStopWords(run: StopRun | null | undefined): StopWords {
  const atTheEnd = !!run?.sign_out_at_end;
  return {
    title: "Stop the run now?",
    lines: atTheEnd
      ? [
          "Nothing more is offered; the numbers still waiting go back in stock.",
          "The account in front of the buyer is kept back unless its login code has gone.",
          "This run signs out at the end of the batch, so every account the buyer has received " +
            "stays held and signed in. Sign each one out from Inventory: the Held tab, then Sign out.",
        ]
      : [
          "Nothing more is offered; the numbers still waiting go back in stock.",
          "The account in front of the buyer is kept back unless its login code has gone. If it " +
            "has, the buyer has it, and it is signed out on the buyer's receipt as usual.",
        ],
    confirm: "Stop now",
    cancel: "Keep selling",
    toastTitle: "Run stopped",
    toastBody: atTheEnd
      ? "The accounts the buyer received are held and still signed in: sign them out from Inventory's Held tab"
      : "Numbers not yet handed over are back in stock",
  };
}

/** What *Stop after this account* does, as the server does it today (F4: words only).
 *
 *  The button said it *finishes the account it is on*, and the toast *never mid-settlement*.
 *  The server reads a stop before the number goes out and again while the login code is held
 *  (`selling.py`, review S4): the number not yet sent is not sent, and a code not yet sent is
 *  kept back, so the account in front of the buyer finishes only if its code had already gone.
 *  A run that signs out at the end of the batch still signs out what the buyer has. */
export function ordinaryStopWords(run: StopRun | null | undefined): {
  button: string;
  tip: string;
  toastTitle: string;
  toastBody: string;
} {
  const atTheEnd = !!run?.sign_out_at_end;
  return {
    button: "Stop after this account",
    tip: "Sends nothing more; the account in front of the buyer finishes only if its login code has gone",
    toastTitle: "Stopping",
    toastBody:
      "Nothing more is sent. The account in front of the buyer finishes only if its login code had gone" +
      (atTheEnd ? "; what the buyer received is still signed out at the end" : ""),
  };
}
