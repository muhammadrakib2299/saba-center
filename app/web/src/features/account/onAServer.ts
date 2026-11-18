/**
 * What the copy on a server leaves off the screens (`todo.md`, V2b).
 *
 * Account Lab opens a real Telegram on this PC's desktop, device access asks Windows for rights,
 * the window buttons drive the app's own window, and *show the folder* opens Explorer. The copy
 * at `center.sabamobela.com` has none of those, and its server refuses each of them in one
 * sentence (`deps.pc_only`). The screens read `on_a_server` from `/auth/session` and do not
 * offer them there; on a PC nothing is left out.
 *
 * Pure, so the node tests hold it; the screens only ask it.
 */

/** The parts the server refuses on a server — kept in step with `deps.pc_only` by hand. */
export const PC_ONLY = new Set(["accountLab", "deviceAccess", "window", "showFolder"] as const);

export type PcOnlyPart = typeof PC_ONLY extends Set<infer P> ? P : never;

/** The pages that are wholly one of those parts. */
const PC_ONLY_PAGES = ["/tglab"];

/** Whether a page is offered here: everything on a PC, all but Account Lab on a server. */
export function shownHere(path: string, onAServer: boolean | undefined): boolean {
  if (!onAServer) return true;
  return !PC_ONLY_PAGES.some((page) => path === page || path.startsWith(`${page}/`));
}

/** Whether a Windows-only part is offered here. */
export function offeredHere(part: PcOnlyPart, onAServer: boolean | undefined): boolean {
  return !onAServer || !PC_ONLY.has(part);
}
