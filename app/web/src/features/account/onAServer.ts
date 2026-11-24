/**
 * What each place the app runs leaves off its screens (`todo.md`, V2b).
 *
 * Account Lab opens a real Telegram on this PC's desktop, device access asks Windows for rights,
 * the window buttons drive the app's own window, and *show the folder* opens Explorer. The copy
 * at `center.sabamobela.com` has none of those, and its server refuses each of them in one
 * sentence (`deps.pc_only`). The screens read `on_a_server` from `/auth/session` and do not
 * offer them there; on a PC nothing is left out.
 *
 * One more since 2026-11-19, at the owner's word ("in this site we don't need the screen lock,
 * keep this in the desktop app"): the **screen lock**, a curtain for a PC a person steps away
 * from, where on a website signing out is the answer. (*Remote access*, a tunnel that gave a PC
 * an address outside its WiFi, was here too; since D219 a PC opens no door, and it is gone.)
 *
 * **And one the other way since 2026-11-23**: the **API keys** page is the site's, not the
 * desktop app's (the owner: "in desktop app ... that app don't need the API Keys in sidebar
 * remove that page — keep API Key in center.sabamobela.com"). On a PC it is not in the rail, the
 * palette or a shortcut, and its address goes to the dashboard. The server's routes stay: a
 * program holding a key made before still works.
 *
 * Pure, so the node tests hold it; the screens only ask it.
 */

/** The parts the server refuses on a server — kept in step with `deps.pc_only` by hand. */
export const PC_ONLY = new Set(["accountLab", "deviceAccess", "window", "showFolder", "screenLock"] as const);

export type PcOnlyPart = typeof PC_ONLY extends Set<infer P> ? P : never;

/** The pages that are wholly one of those parts. */
const PC_ONLY_PAGES = ["/tglab"];

/** The pages that are the site's alone: left off the desktop app -- API keys (2026-11-23), the
 *  hub's pages (D220), the assistant (D221) and the people (SP-03: who signs in is the
 *  website's, D181). Center manages; the desktop works (D219). */
const SERVER_ONLY_PAGES = ["/api-keys", "/hub", "/assistant", "/users", "/teams"];

function under(path: string, pages: readonly string[]): boolean {
  return pages.some((page) => path === page || path.startsWith(`${page}/`));
}

/** Whether a page is offered here: all but Account Lab on a server, all but API keys on a PC. */
export function shownHere(path: string, onAServer: boolean | undefined): boolean {
  return onAServer ? !under(path, PC_ONLY_PAGES) : !under(path, SERVER_ONLY_PAGES);
}

/** Whether a Windows-only part is offered here. */
export function offeredHere(part: PcOnlyPart, onAServer: boolean | undefined): boolean {
  return !onAServer || !PC_ONLY.has(part);
}

/**
 * What a sentence calls the place the app runs: *this PC* in the desktop app, *this site* on
 * the copy on a server.
 *
 * The vault step told a person at `center.sabamobela.com` that it asks *once on this PC*, and
 * My account that *this PC* asks for the recovery key (`docs/TODO.md`, the leftover of V2b).
 * They were at a website, on whichever computer they happened to have: the PC the sentence
 * meant is a server they will never see.
 */
export function thisPlace(onAServer: boolean | undefined): "this PC" | "this site" {
  return onAServer ? "this site" : "this PC";
}
