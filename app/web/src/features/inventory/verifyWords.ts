/**
 * What the last check answered, in words. The panel printed the server's own word beside *Last
 * proved*, so an account with no proxy read a bare `no_exit` (`todo.md` §53, 15).
 */
const WORDS: Record<string, string> = {
  alive: "signed in",
  dead: "the session is over",
  banned: "banned by Telegram",
  needs_2fa: "Telegram asks for its cloud password",
  unreachable: "no answer from Telegram",
  no_exit: "no exit, so it was not dialled",
  wrong_number: "it signs in as another number",
};

export function verifyWords(result: string | null): string | null {
  if (!result) return null;
  return WORDS[result] ?? result.replaceAll("_", " ");
}
