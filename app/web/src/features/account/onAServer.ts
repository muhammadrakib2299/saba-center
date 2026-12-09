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
 * **Two more the other way since 2026-11-25** (the owner: "in the exe TG Lab is in the sidebar,
 * remove that in the desktop exe, keep the TG Lab page in center.sabamobela.com only", and "in
 * the sidebar bottom keep only the logged-in user's information, read-only ... keep edit, update,
 * all those actions in center.sabamobela.com"):
 *
 * - **Account Lab** is the site's page now. What a server can do of it is there -- an account's
 *   number, its login code, its 2FA password, the 2FA recovery batch -- and what needs this PC's
 *   desktop is nowhere: Telegram Portable and Android were its launchers, and the server still
 *   refuses those routes (`deps.pc_only("Account Lab")`, hence `accountLab` below).
 * - **Changing one's own details** (name, username, email, phone, picture) is the site's: on a PC
 *   My account shows them read-only and links to center.sabamobela.com, and the desktop's server
 *   refuses the change (`deps.site_only`).
 *
 * **And a PC is one of two since 2026-11-25 (D237)**: started by `start.bat` from a copy of the
 * code, or the installed app, whose own shell starts the server and makes the window. Three parts
 * are `start.bat`'s and not the installed app's, which the session says (`installed_app`):
 *
 * - **the window**: the frame taken off a Chromium window found by its title, and the top bar's
 *   × that stops everything. The installed app's window has Windows' own frame and its own Exit;
 *   the server took that frame off right after sign-in, and nothing was left to close it with.
 * - **runAsAdmin**: *Start with Administrator rights*, a switch only `start.bat` reads.
 * - **elevate**: *Restart as Administrator*, which restarts the app through `start.bat`.
 *
 * **And selling since 2026-12-09** (the owner: "user can't or a member of team can't selling
 * account or start automatically selling in web ... all the things we keep in the exe"): on
 * center.sabamobela.com Inventory reads the stock and its states, and nothing on it sells --
 * no *Sell*, no *Sell by hand*, no run console, no *Live run* page. The server refuses the
 * routes that start or record a sale (`deps.pc_only("Selling")`, and `run_queue` for every
 * door). Stopping a run and cancelling a hand-sale are still answered there.
 *
 * Pure, so the node tests hold it; the screens only ask it.
 */

/** The parts the server refuses on a server — kept in step with `deps.pc_only` by hand. */
export const PC_ONLY = new Set([
  "accountLab",
  "deviceAccess",
  "window",
  "showFolder",
  "screenLock",
  "selling",
] as const);

export type PcOnlyPart = typeof PC_ONLY extends Set<infer P> ? P : never;

/** The parts a PC refuses — kept in step with `deps.site_only` by hand. */
export const SITE_ONLY = new Set(["profileEdit"] as const);

export type SiteOnlyPart = typeof SITE_ONLY extends Set<infer P> ? P : never;

/** The parts that are `start.bat`'s (D237) — kept in step by hand with what the installed app
 *  refuses: `deps.launcher_only` on the window buttons and the elevated restart, and
 *  `app_settings`' `launcher_only` on the switch. */
export const LAUNCHER_ONLY = new Set(["window", "runAsAdmin", "elevate"] as const);

export type LauncherOnlyPart = typeof LAUNCHER_ONLY extends Set<infer P> ? P : never;

/** The pages that are wholly a PC's: *Live run*, since selling is the exe's (2026-12-09). */
const PC_ONLY_PAGES: readonly string[] = ["/runs"];

/** The pages that are the site's alone: left off the desktop app -- API keys (2026-11-23), the
 *  hub's pages (D220), the assistant (D221), the people (SP-03: who signs in is the website's,
 *  D181) and Account Lab (2026-11-25). Center manages; the desktop works (D219). */
const SERVER_ONLY_PAGES = ["/api-keys", "/hub", "/assistant", "/users", "/teams", "/tglab"];

function under(path: string, pages: readonly string[]): boolean {
  return pages.some((page) => path === page || path.startsWith(`${page}/`));
}

/** Whether a page is offered here: everything on a server; on a PC all but the site's pages. */
export function shownHere(path: string, onAServer: boolean | undefined): boolean {
  return onAServer ? !under(path, PC_ONLY_PAGES) : !under(path, SERVER_ONLY_PAGES);
}

/** Whether a part is offered here: a Windows-only part everywhere but a server, a site-only
 *  part on the server alone, and a part of `start.bat`'s on a PC it started and nowhere else.
 *  An answer from before either field means a PC started by `start.bat`.
 *
 *  A part of `start.bat`'s cannot be asked about without saying whether this is the installed
 *  app: the types refuse it. Left out, the answer would be *offered*, which is how the installed
 *  app lost its title bar (D237). */
export function offeredHere(
  part: LauncherOnlyPart,
  onAServer: boolean | undefined,
  installedApp: boolean | undefined,
): boolean;
export function offeredHere(
  part: Exclude<PcOnlyPart | SiteOnlyPart, LauncherOnlyPart>,
  onAServer: boolean | undefined,
  installedApp?: boolean,
): boolean;
export function offeredHere(
  part: PcOnlyPart | SiteOnlyPart | LauncherOnlyPart,
  onAServer: boolean | undefined,
  installedApp?: boolean,
): boolean {
  if ((SITE_ONLY as ReadonlySet<string>).has(part)) return Boolean(onAServer);
  if ((LAUNCHER_ONLY as ReadonlySet<string>).has(part)) return !onAServer && !installedApp;
  return !onAServer || !(PC_ONLY as ReadonlySet<string>).has(part);
}

/**
 * Where Help's *API reference* is, or null where there is none to offer.
 *
 * On a server, its own `/api/docs`. On a PC, center.sabamobela.com's, which the session names
 * (`api_reference_url`, D219, D240): the screens open it there directly, and the installed app
 * hands it to the person's browser. Where the session names none, because the sign-in server's
 * address set on this PC may not be used, the item is not offered. Help fell back to the PC's own
 * `/api/docs`, which sends whoever asks to center: in the installed app that opened a window the
 * app then refused to take there, left empty on screen (install review, second pass).
 */
export function apiReferenceHere(
  onAServer: boolean | undefined,
  centers: string | null | undefined,
): string | null {
  return onAServer ? "/api/docs" : (centers ?? null);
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
