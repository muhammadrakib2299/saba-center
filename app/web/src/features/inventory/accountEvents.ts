/**
 * An account's events, in words.
 *
 * The drawer's *Activity* printed the event's key with its underscores taken out — *sessions
 * ended*, *resolved*, *scrubbed* — which is the server's own shorthand shown to a person. One
 * entry for every `AccountEventKind` the server writes; `tests/test_the_screens_and_the_server_
 * agree.py` reads this table against that enum, so a new kind arrives with its words.
 */
export const ACCOUNT_EVENT_WORDS: Record<string, string> = {
  imported: "Imported",
  verified: "Checked with Telegram",
  held: "Held",
  released: "Put back on sale",
  offered: "Offered to a buyer",
  sold: "Sold",
  signed_out: "Our session signed out",
  sessions_ended: "Other devices signed out",
  scrubbed: "Data cleared at Telegram",
  quarantined: "Set aside",
  resolved: "State changed by hand",
  purged: "Files removed",
};

/** The words for an event; a kind this table has not met is shown as it came, spaced. */
export function accountEventWords(kind: string): string {
  return ACCOUNT_EVENT_WORDS[kind] ?? kind.replace(/_/g, " ");
}
