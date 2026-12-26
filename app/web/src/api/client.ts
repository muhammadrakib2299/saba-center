/**
 * The API client.
 *
 * Two rules live here:
 *  - every mutating request carries `X-Requested-With`, which the server requires (T5);
 *  - errors are RFC 9457 problem documents, so the UI switches on `code`, never on text.
 */

import { pcTime } from "../components/format";
import { sendInParts } from "./inParts";

export type Problem = {
  type: string;
  title: string;
  status: number;
  code: string;
  detail: string;
  errors: { field?: string; code?: string; message?: string; reason?: string }[];
  correlation_id: string;
};

export class ApiError extends Error {
  readonly problem: Problem;

  /** The server writes its times in UTC; here they are this PC's, for every screen at once. */
  constructor(problem: Problem) {
    const said = problem.detail ? { ...problem, detail: pcTime(problem.detail) } : problem;
    super(said.detail || said.title);
    this.problem = said;
  }
  get code() {
    return this.problem.code;
  }
  get isLocked() {
    return this.problem.code === "auth.locked";
  }
}

const BASE = "/api/v1";

/**
 * A request the server never answered — it is down, restarting, or the machine is offline.
 *
 * `fetch` rejects with a bare `TypeError` then, which has no `.problem`; and every toast and
 * error panel in the app reads `problemOf(error)?.detail` as its one line of explanation.
 * So a stopped server used to read as *"Could not stop it"* with no reason, on every screen.
 * One synthesised problem, with a `code` of its own, gives those call sites a sentence.
 */
function unreachable(): ApiError {
  return new ApiError({
    type: "about:blank",
    title: "The app is not answering",
    status: 0,
    code: "network.unreachable",
    detail: "The server did not answer. It may be restarting — try again in a moment.",
    errors: [],
    correlation_id: "",
  });
}

async function send(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${BASE}${path}`, init);
  } catch {
    throw unreachable();
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const mutating = !!init.method && !["GET", "HEAD"].includes(init.method);
  const response = await send(path, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...(mutating ? { "X-Requested-With": "tg-sell" } : {}),
      ...(init.headers ?? {}),
    },
  });

  if (!response.ok) {
    let problem: Problem;
    try {
      problem = (await response.json()) as Problem;
    } catch {
      problem = {
        type: "about:blank",
        title: "Network error",
        status: response.status,
        code: "network.error",
        detail: `The server answered ${response.status}.`,
        errors: [],
        correlation_id: "",
      };
    }
    throw new ApiError(problem);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** A file upload. `request` sets a JSON content type whenever there is a body; a multipart
 *  body must let the browser set its own boundary, so this is the one call that bypasses it. */
async function upload<T>(path: string, method: "PUT" | "POST", file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file, file.name);
  const response = await send(path, {
    method,
    credentials: "same-origin",
    headers: { "X-Requested-With": "tg-sell" },
    body: form,
  });
  if (!response.ok) {
    let problem: Problem;
    try {
      problem = (await response.json()) as Problem;
    } catch {
      problem = {
        type: "about:blank",
        title: "Network error",
        status: response.status,
        code: "network.error",
        detail: `The server answered ${response.status}.`,
        errors: [],
        correlation_id: "",
      };
    }
    throw new ApiError(problem);
  }
  return (await response.json()) as T;
}

export const qs = (params: Record<string, unknown>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => search.append(key, String(v)));
    else search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
};

export const api = {
  session: () => request<Session>("/auth/session"),
  lock: () => request<Session>("/auth/lock", { method: "POST" }),

  // --- the screen lock: a curtain over this session, not the vault (D80) -------------
  /** Cover this screen. Instant, and it asks nothing — that is the whole point of it. */
  lockScreen: () => request<Session>("/auth/screen/lock", { method: "POST" }),
  /** The PIN, or the account password when it is forgotten. Five wrong tries end it. */
  unlockScreen: (secret: { pin?: string; password?: string }) =>
    request<Session>("/auth/screen/unlock", {
      method: "POST",
      body: JSON.stringify({ pin: secret.pin ?? "", password: secret.password ?? "" }),
    }),
  screenPin: () => request<ScreenLock>("/auth/screen/pin"),
  /** Choose or change it, with the account password — the rule the second factor has. */
  setScreenPin: (password: string, pin: string) =>
    request<ScreenLock>("/auth/screen/pin", {
      method: "PUT",
      body: JSON.stringify({ password, pin }),
    }),

  // --- people: sign in with the Saba MoBeLa account, your own sessions (D115) -----------
  /**
   * The account's email and password, then — with the authenticator code — the sign-in.
   *
   * **Sent with no code it is the first half** (D207): the answer says `code_required` and
   * nobody is signed in; the form asks for the code and sends all three. A shut vault this
   * person's copy of the key cannot open comes back as `vault_required` with a
   * `vault_pending_id` rather than a refusal — the sign-in was right, and `vaultStep` is what
   * follows. The first sign-in on a PC carries the vault's `recovery_key`, once.
   *
   * `remember` is *Keep me signed in* (D208): on a PC the sign-in is kept, and the window comes
   * back with the PIN after the app was closed (`resume`).
   */
  login: (identifier: string, password: string, code?: string, remember = false) =>
    request<Session>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ identifier, password, code: code || undefined, remember }),
    }),
  /** A kept sign-in comes back (D208): the PIN, or the password. Which sign-in is the
   *  cookie's to say. `auth.kept_sign_in_ended` means the form is the way in again. */
  resume: (secret: { pin?: string; password?: string }) =>
    request<Session>("/auth/resume", {
      method: "POST",
      body: JSON.stringify({ pin: secret.pin ?? "", password: secret.password ?? "" }),
    }),
  /** Step two, once: the recovery key or the previous password (the wire calls it the
   *  passphrase), for a sign-in proven a moment ago. */
  vaultStep: (passphrase: string, pending_id?: string | null) =>
    request<Session>("/auth/vault", {
      method: "POST",
      body: JSON.stringify({ passphrase, pending_id: pending_id ?? undefined }),
    }),
  /** A new recovery key, for an owner with their password again (D127). In this answer
   *  once: the one before then opens nothing here, and the key files of the backups here are
   *  brought under the new one — how many, and where that could not be done (D245); and the
   *  copy an update kept of the database, named in `backups_left` when it could not be (D241),
   *  which `isAnUpdateCopy` tells apart. */
  newRecoveryKey: (password: string) =>
    request<{
      recovery_key: string;
      backups_rewrapped: number;
      backups_left: string[];
      old_row_wiped?: boolean;
      made_at: string;
    }>(
      "/auth/vault/recovery-key",
      {
        method: "POST",
        body: JSON.stringify({ password }),
      },
    ),
  /** An owner says the recovery key made at `madeAt` is saved (D244), so nothing asks about it
   *  again. The answer is the session, with `recovery_key_unsaved` gone. Said of one key: a 409
   *  `vault.recovery_key_replaced` when a newer one has been made since that one was shown. */
  recoveryKeySaved: (madeAt: string) =>
    request<Session>("/auth/vault/recovery-key/saved", {
      method: "POST",
      body: JSON.stringify({ made_at: madeAt }),
    }),
  logout: () => request<Session>("/auth/logout", { method: "POST" }),
  /** *Sign in with Saba MoBeLa* (D210): where to send the system browser, and the state to ask
   *  about. The window's own cookie rides along; script never reads it. A 409
   *  `auth.browser_sign_in_unavailable` carries the gate's word in `errors[0].reason`. */
  deviceStart: (keep: boolean) =>
    request<{ state: string; authorize_url: string }>("/auth/device/start", {
      method: "POST",
      body: JSON.stringify({ keep }),
    }),
  deviceStatus: (state: string) =>
    request<{ status: "waiting" | "completed" | "failed" | "unknown"; reason: string | null }>(
      `/auth/device/status${qs({ state })}`,
    ),
  /** Take a finished browser sign-in as this window's session. */
  deviceClaim: (state: string) =>
    request<Session>("/auth/device/claim", {
      method: "POST",
      body: JSON.stringify({ state }),
    }),
  /** The window gives up on a browser sign-in it started (D218). */
  deviceCancel: (state: string) =>
    request<void>("/auth/device/cancel", {
      method: "POST",
      body: JSON.stringify({ state }),
    }),
  mySessions: () => request<SessionInfo[]>("/auth/sessions"),
  revokeOtherSessions: () =>
    request<{ revoked: number }>("/auth/sessions/revoke-others", { method: "POST" }),

  // --- my account -------------------------------------------------------------------
  me: () => request<User>("/me"),
  updateMe: (patch: ProfilePatch) =>
    request<User>("/me", { method: "PATCH", body: JSON.stringify(patch) }),
  /** A URL, because the browser fetches the image itself. 404 means initials. */
  myAvatarUrl: (at: string | null) => `${BASE}/me/avatar${at ? `?v=${encodeURIComponent(at)}` : ""}`,
  /** Multipart, so not through `request`: a PNG or JPEG under 1 MB, checked by its bytes. */
  uploadAvatar: (file: File) => upload<User>("/me/avatar", "PUT", file),
  removeAvatar: () => request<User>("/me/avatar", { method: "DELETE" }),
  myLoginActivity: () => request<LoginActivity>("/me/login-activity"),

  // --- users and teams (owners and admins) --------------------------------------------
  permissions: () => request<PermissionInfo[]>("/permissions"),
  users: (params: UserQuery) => request<Page<User>>(`/users${qs(params)}`),
  user: (id: number) => request<User>(`/users/${id}`),
  updateUser: (id: number, patch: UserPatch) =>
    request<User>(`/users/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  activateUser: (id: number) => request<User>(`/users/${id}/activate`, { method: "POST" }),
  deactivateUser: (id: number) => request<User>(`/users/${id}/deactivate`, { method: "POST" }),
  deleteUser: (id: number) => request<User>(`/users/${id}`, { method: "DELETE" }),
  userAvatarUrl: (id: number, at: string | null) =>
    `${BASE}/users/${id}/avatar${at ? `?v=${encodeURIComponent(at)}` : ""}`,
  userLoginHistory: (id: number, params: { status?: string; page?: number; page_size?: number }) =>
    request<Page<LoginEvent>>(`/users/${id}/login-history${qs(params)}`),

  health: () => request<Health>("/health"),
  /** Show the log folder in this PC's Explorer, with `app.jsonl` chosen. No path travels: the
   *  server opens its own (D239). Refused on the copy on a server (`showFolder`). */
  openLogFolder: () => request<LogFolder>("/system/logs/open-folder", { method: "POST" }),
  backups: () => request<BackupFile[]>("/backups"),
  onboarding: () => request<Onboarding>("/onboarding"),

  /** `with_counts`: `accountStats` with the rows, read in the same moment. */
  accounts: (params: AccountQuery & { with_counts?: boolean }) =>
    request<Page<AccountSummary> & { counts?: AccountStats | null }>(`/accounts${qs(params)}`),
  accountFacets: (params: AccountQuery) => request<AccountFacets>(`/accounts/facets${qs(params)}`),
  accountsExportUrl: (params: AccountQuery & { reveal?: boolean }) =>
    `${BASE}/accounts/export.csv${qs(params)}`,
  account: (phone: string) => request<AccountDetail>(`/accounts/${phone}`),
  /** A URL, because the browser fetches the image itself. 404 when there is none. */
  accountPhotoUrl: (phone: string, at: string | null) =>
    `${BASE}/accounts/${phone}/photo${at ? `?v=${encodeURIComponent(at)}` : ""}`,
  /** Both files as the vault holds them, read at the moment you ask. Carries no secret:
   *  `api_hash`, `twoFA` and the proxy password arrive as `{ __secret__, length }`, and the
   *  auth key only as a byte count. Values still come from `revealSecret`, which is audited. */
  accountFiles: (phone: string) => request<AccountFiles>(`/accounts/${phone}/files`),
  /** Asked for by name, one at a time, and audited server-side. Never part of the detail. */
  revealSecret: (phone: string, field: "api_hash" | "twofa_password") =>
    request<{ phone: string; field: string; value: string }>(
      `/accounts/${phone}/reveal/${field}`,
      { method: "POST" },
    ),
  accountStats: () => request<AccountStats>("/accounts/stats"),
  /** The accounts the retry ladder has not reached Telegram for in a week (§260). */
  unreachableProposal: () => request<UnreachableProposal>("/accounts/unreachable:proposal"),
  /** The person's answer to that proposal. Each number is checked again when this is sent. */
  markUnreachableDead: (phones: string[]) =>
    request<{ marked: string[]; skipped: { phone: string; reason: string }[] }>(
      "/accounts/unreachable:mark-dead",
      { method: "POST", body: JSON.stringify({ phones }) },
    ),
  /** The numbers for sale that a buyer already has (D263). Nothing is moved by asking. */
  withABuyerProposal: () => request<{ accounts: WithABuyerAccount[] }>("/accounts/with-a-buyer:proposal"),
  /** The two answers. Each number is checked again when one is sent. */
  setAsideWithABuyer: (phones: string[]) =>
    request<WithABuyerAnswer>("/accounts/with-a-buyer:set-aside", { method: "POST", body: JSON.stringify({ phones }) }),
  keepWithABuyer: (accounts: { phone: string; evidence: string }[]) =>
    request<WithABuyerAnswer>("/accounts/with-a-buyer:keep", { method: "POST", body: JSON.stringify({ accounts }) }),
  verifyAccount: (phone: string) =>
    request<Task>(`/accounts/${phone}/verify`, { method: "POST" }),
  /** Sign every other device out of the account, from its own connection (D57). Queued: it
   *  dials Telegram. The task's result says how many were ended, how many are left, and —
   *  when Telegram refused because our session is under a day old — from when it will allow it. */
  endOtherSessions: (phone: string) =>
    request<Task>(`/accounts/${phone}/sessions/end`, { method: "POST" }),
  /** Ask Telegram to remove the account's cloud password (D59). Seven days; the account waits
   *  and comes back on its own when Telegram says ok. */
  resetCloudPassword: (phone: string) =>
    request<Task>(`/accounts/${phone}/cloud-password/reset`, { method: "POST" }),
  removeCloudPassword: (phone: string) =>
    request<Task>(`/accounts/${phone}/cloud-password/remove`, { method: "POST" }),
  cancelCloudPasswordReset: (phone: string) =>
    request<Task>(`/accounts/${phone}/cloud-password/cancel`, { method: "POST" }),
  previewTwofaRecoveryBatch: (phones: string[]) =>
    request<TwofaRecoveryBatch>("/accounts/recovery/2fa/batches/preview", {
      method: "POST",
      body: JSON.stringify({ phones }),
    }),
  confirmTwofaRecoveryBatch: (batchId: string) =>
    request<TwofaRecoveryBatch>(`/accounts/recovery/2fa/batches/${encodeURIComponent(batchId)}/confirm`, {
      method: "POST",
    }),
  twofaRecoveryBatch: (batchId: string) =>
    request<TwofaRecoveryBatch>(`/accounts/recovery/2fa/batches/${encodeURIComponent(batchId)}`),
  /** Point one account at an exit — a line the operator typed (`host:port` or
   *  `host:port:user:pass`), or one of the saved proxies by id — and queue the verification
   *  that proves it. Every other path picks the exit *for* them: the sidecar's on import, a
   *  fresh session of its own provider on *Try a fresh exit* (then the other connected
   *  provider's, D175), nothing at all when both pools are down in its country. This is
   *  the line a provider handed over five minutes ago, or the one saved on *Connects → Proxy*
   *  for exactly this. */
  setAccountExit: (phone: string, exit: ExitTarget, verify = true) =>
    request<AccountExit>(`/accounts/${phone}/exit`, {
      method: "POST",
      body: JSON.stringify({ ...exit, verify }),
    }),
  /** Stop dialling this account through anything. A real thing to want — an exit that no
   *  longer exists is worse than none — and the account is then reached from this machine's
   *  own address, which is not the address Telegram registered it from. */
  clearAccountExit: (phone: string) =>
    request<AccountExit>(`/accounts/${phone}/exit`, { method: "DELETE" }),
  /** *Clear all data*: strip the account back to what a fresh signup looks like — photos,
   *  last name, bio, username, contacts, drafts, chats, block list, other devices — and keep
   *  it signed in. Destructive **at Telegram**, irreversible there, and never destructive to
   *  the credential: a sale still goes through the hand-sale drawer and settlement's one
   *  door. Queued, because it dials; the task's result names every step. */
  scrubAccount: (phone: string) =>
    request<Task>(`/accounts/${phone}/scrub`, { method: "POST" }),
  /** One action over many accounts. `exit` is read by `set_exit` — the line every selected
   *  account is pointed at and the transport it speaks, or a saved proxy's id — and by
   *  `provider_exit`, as the proxy account each account's own exit is composed from. The
   *  server refuses either with nothing named rather than reading an empty box as *clear them
   *  all*, or guessing a provider. More numbers than a request takes go in parts (`sendInParts`). */
  bulk: (
    action: BulkActionKind,
    phones: string[],
    reason?: string,
    until?: string | null,
    exit?: ExitTarget | ProviderTarget,
  ) =>
    sendInParts(phones, (part) =>
      request<BulkResult>("/accounts/bulk", {
        method: "POST",
        body: JSON.stringify({
          action,
          phones: part,
          reason,
          until: until ?? null,
          ...(exit ?? {}),
        }),
      }),
    ),

  /** *Release* of numbers a buyer may be signed in to, once a person has read the buyer's chat
   *  and answered that the buyer does not have them. The server keeps that word on the trail;
   *  without it the same release comes back skipped (`account.with_a_buyer`). *Waiting* is a
   *  release with a date, and takes the same word. The move has no default: left out, a person's
   *  *Waiting* would be sent as a release. */
  releaseFromABuyer: (phones: string[], move: "release" | "waiting") =>
    sendInParts(phones, (part) =>
      request<BulkResult>("/accounts/bulk", {
        method: "POST",
        body: JSON.stringify({ action: move, phones: part, buyer_does_not_have_it: true }),
      }),
    ),

  /** *Change proxy → From a proxy account*, before it is pressed: every proxy account exits can
   *  be composed from — connected or not, usable or why not — and what moving these accounts
   *  onto each would do. Writes nothing. */
  exitProviders: (phones: string[]) =>
    request<ExitProvidersPreview>("/accounts/exits:providers", {
      method: "POST",
      body: JSON.stringify({ phones }),
    }),

  // --- conversation classification -------------------------------------------
  conversationScan: (phone: string) =>
    request<ConversationScan>(`/accounts/${phone}/conversation-scan`),
  accountConversations: (phone: string, scanId?: number) =>
    request<AccountConversation[]>(
      `/accounts/${phone}/conversations${qs({ scan_id: scanId, limit: 500 })}`,
    ),
  startConversationScan: (phone: string, store_details: boolean) =>
    request<Task>(`/accounts/${phone}/conversation-scan`, {
      method: "POST",
      body: JSON.stringify({ store_details }),
    }),
  rescanConversations: (phone: string, store_details: boolean) =>
    request<Task>(`/accounts/${phone}/conversation-scan/rescan`, {
      method: "POST",
      body: JSON.stringify({ store_details }),
    }),
  cancelConversationScan: (phone: string) =>
    request<{ scan_id: number; task_id: number | null; status: string }>(
      `/accounts/${encodeURIComponent(phone)}/conversation-scan/cancel`,
      { method: "POST" },
    ),

  // --- selling one account by hand -------------------------------------------
  /** Read the login code Telegram sends to the account while a buyer signs in. A task. */
  loginCode: (phone: string, timeout_s?: number, fresh_only?: boolean, hand_sale?: boolean) =>
    request<Task>(`/accounts/${phone}/login-code`, {
      method: "POST",
      // `fresh_only`: only a code that arrives after this — TG Lab listens before the number
      // is typed, so one already in the chat is another sign-in's. `hand_sale`: this read is
      // the sale drawer's own step 2, so the open hand sale advances; any other reader's is
      // not, and must not.
      body: JSON.stringify({
        ...(timeout_s ? { timeout_s } : {}),
        ...(fresh_only ? { fresh_only } : {}),
        ...(hand_sale ? { hand_sale } : {}),
      }),
    }),
  /** Take the held login code — **once**. It is never persisted, so a second call finds nothing
   *  and a leaked database contains no codes. A POST with an audit line, like revealSecret. */
  revealLoginCode: (phone: string) =>
    request<{ phone: string; field: string; value: string }>(
      `/accounts/${phone}/login-code/reveal`,
      { method: "POST" },
    ),
  /** Where an open hand sale has got to — `null` when there is not one. A **read**, so it is
   *  safe to poll: `startManualSale` returns the same shape and is idempotent, but polling a
   *  POST that reserves an account is how a refresh quietly takes a number out of `sellable`. */
  manualSaleState: (phone: string) =>
    request<ManualSaleReservation | null>(`/accounts/${phone}/manual-sale`),
  startManualSale: (phone: string, buyer: string) =>
    request<ManualSaleReservation>(`/accounts/${phone}/manual-sale/start`, {
      method: "POST",
      body: JSON.stringify({ buyer, sign_out: false }),
    }),
  /** The number has gone to the buyer. Starts the watch on that buyer's chat, and starts the
   *  clock — both used to begin when the drawer opened, which is before anything was sent. */
  handedOverManualSale: (phone: string) =>
    request<ManualSaleReservation>(`/accounts/${phone}/manual-sale/handed-over`, {
      method: "POST",
    }),
  /** Closing a hand-sale gives the number back — unless a login code was read for it. Then
   *  the buyer may be signed in: the number is held, or stays where the person put it, and
   *  `detail` is the sentence to show. */
  cancelManualSale: (phone: string) =>
    request<{ cancelled: boolean; availability: string; detail?: string | null }>(
      `/accounts/${phone}/manual-sale/cancel`,
      { method: "POST" },
    ),
  manualSalePreview: (phone: string, buyer: string, sign_out: boolean) =>
    request<ManualSalePreview>(`/accounts/${phone}/manual-sale/preview`, {
      method: "POST",
      body: JSON.stringify({ buyer, sign_out }),
    }),
  manualSale: (
    phone: string,
    body: {
      buyer: string;
      price_cents: number;
      quoted_price_cents?: number | null;
      note?: string | null;
      sign_out: boolean;
      confirm_token?: string | null;
      /** The reservation this sale belongs to — the idempotency key. A second POST naming an
       *  offer that already sold replays the first answer instead of booking a second sale. */
      offer_id?: number | null;
    },
  ) =>
    request<ManualSaleResult>(`/accounts/${phone}/manual-sale`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // --- imports ---------------------------------------------------------------
  /** What an import would do, without copying a byte: begin a pre-scan and be answered at
   *  once (D264). `prescan(id)` says how far it is and carries the answer once `stage` is
   *  `done`. `check_proxies` is the one choice: false makes it purely local, with no dial
   *  out to an exit. Until D264 this page asked `POST /imports/preview`, one request that
   *  lasts as long as the folder is large: twenty minutes of a spinner for 40,000 pairs. That
   *  route stays for a program that waits (`api/callers.py`). Asked for again while the same
   *  folder is being read, this names the pre-scan already under way, which is how a page
   *  that was left finds its own again. */
  startPrescan: (source_path: string, check_proxies = true) =>
    request<Prescan>("/imports/prescans", {
      method: "POST",
      body: JSON.stringify({ source_path, check_proxies }),
    }),
  /** How far a pre-scan is. `404` after a restart: it is kept in memory, and asked for again. */
  prescan: (id: string) => request<Prescan>(`/imports/prescans/${encodeURIComponent(id)}`),
  /** Stop reading: nobody is waiting for the answer. Nothing was written. */
  giveUpPrescan: (id: string) =>
    request<Prescan>(`/imports/prescans/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** Start an import. Every import runs the full pipeline — the proof-of-sign-in, the exit
   *  check and the conversation scan are not choices. The route accepts `verify_after`,
   *  `check_proxies` and `scan_conversations` for request compatibility and **ignores** them,
   *  so they are not offered here: a signature that takes an argument the server discards
   *  invites a caller to believe it can skip the checks that catch a dead exit. */
  startImport: (source_path: string, note?: string) =>
    request<Task>("/imports", {
      method: "POST",
      body: JSON.stringify({ source_path, note }),
    }),
  /** Queue an import of each of several folders, in the order given (D264). Each is its own
   *  import, exactly as if typed alone. A folder that cannot be read is answered in its place
   *  with the reason and does not hold up the others; one already queued or running is named. */
  startImports: (source_paths: string[], note?: string) =>
    request<ImportBatch>("/imports/batch", {
      method: "POST",
      body: JSON.stringify({ source_paths, note }),
    }),
  /** Stage a ZIP or a browser-selected folder for review on the Imports page.
   * Nothing is extracted or imported until the operator accepts the delivery. */
  uploadImportDelivery: (files: File[], note?: string) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file, file.name));
    if (note?.trim()) form.append("note", note.trim());
    return request<IncomingDeliveryUpload>("/imports/upload", {
      method: "POST",
      body: form,
    });
  },
  /** Stage a folder or large ZIP in pieces (D198: `/imports/uploads`) via five single-verb calls. */
  openImportUpload: (body: { kind: "zip" | "files"; note: string | null; filename: string | null }) =>
    request<{ upload_id: string }>("/imports/uploads", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadImportZipChunk: (uploadId: string, offset: number, chunk: Blob) =>
    request<{ received: number }>(`/imports/uploads/${uploadId}/zip?offset=${offset}`, {
      method: "PUT",
      headers: { "Content-Type": "application/octet-stream" },
      body: chunk,
    }),
  uploadImportFileBatch: (uploadId: string, form: FormData) =>
    request<Record<string, never>>(`/imports/uploads/${uploadId}/files`, {
      method: "POST",
      body: form,
    }),
  finishImportUpload: (uploadId: string) =>
    request<IncomingDeliveryUpload>(`/imports/uploads/${uploadId}/finish`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  cancelImportUpload: (uploadId: string) =>
    request<Record<string, string>>(`/imports/uploads/${uploadId}`, {
      method: "DELETE",
    }),
  imports: () => request<ImportSummary[]>("/imports"),
  /** Incoming deliveries received via WiFi or API awaiting operator review */
  incomingDeliveries: (status?: string) =>
    request<IncomingDelivery[]>(`/imports/incoming${qs({ status })}`),
  acceptIncomingDelivery: (id: string) =>
    request<{ ok: boolean; delivery_id: string; task_id: number; status: string; source_path: string }>(
      `/imports/incoming/${id}/accept`,
      { method: "POST" },
    ),
  /** Put an import's parked upload back in line for the hub (a desktop, D235). */
  sendImportToHubAgain: (id: number) =>
    request<HubUpload>(`/imports/${id}/hub/send-again`, { method: "POST" }),
  /** Put a parked delivery back in line for the hub, once what the hub refused is put right. */
  sendIncomingDeliveryAgain: (id: string) =>
    request<{ id: string; status: string; hub_state: string | null }>(`/imports/incoming/${id}/send-again`, {
      method: "POST",
    }),
  deleteIncomingDelivery: (id: string) =>
    request<{ ok: boolean; delivery_id: string; deleted: boolean }>(
      `/imports/incoming/${id}`,
      { method: "DELETE" },
    ),
  /** Unfinished import runs + their live task, for reconnecting after a refresh. */
  activeImports: () => request<ActiveImport[]>("/imports/active"),
  /** The folders beside the deliveries already imported, newest first — to pick, not type. */
  importFolders: () => request<DeliveryFolder[]>("/imports/folders"),
  importReport: (id: number) => request<ImportReport>(`/imports/${id}/report`),
  /** Every row of an import as a spreadsheet: what a report that left rows out points at. */
  importReportCsvUrl: (id: number) => `${BASE}/imports/${id}/report.csv`,
  importScan: (id: number) => request<ImportScan>(`/imports/${id}/scan`),
  accountReadiness: (phone: string) => request<Readiness>(`/accounts/${phone}/readiness`),
  importRescan: (id: number) =>
    request<ImportRescan>(`/imports/${id}/rescan`, {
      method: "POST",
    }),
  /** *Stop importing*: the copy at the next pair, and every dial of the health scan not yet
   *  started. Idempotent — on a run with nothing left running it answers with zeros. */
  stopImport: (id: number) => request<ImportStop>(`/imports/${id}/stop`, { method: "POST" }),
  /** Show a delivery's folder in this machine's file manager.
   *
   *  Only the id travels: the server reads that row's own `source_path`, so there is no path
   *  in this call to get wrong or to abuse. A folder that has been tidied away or lives on an
   *  unplugged drive comes back as `import.folder_missing`, which is an answer rather than a
   *  failure — see the Source cell on the Imports history. */
  openImportFolder: (id: number) =>
    request<{ import_id: number; path: string }>(`/imports/${id}/open-folder`, {
      method: "POST",
    }),
  task: (id: number) => request<Task>(`/tasks/${id}`),
  cancelTask: (id: number) => request<Task>(`/tasks/${id}/cancel`, { method: "POST" }),
  retryTask: (id: number) => request<Task>(`/tasks/${id}/retry`, { method: "POST" }),
  /** Background work that gave up and nobody has looked at — what the bell's *"background work
   *  gave up"* counts. Withdrawn work (*Cancel*, *Stop importing*…) is never on it. */
  deadTasks: () => request<DeadTask[]>("/tasks:dead"),
  /** Accept that a dead task will not succeed. Changes nothing about it but that a person has
   *  seen it; *Retry* still works afterwards. Needs *Change stock*. */
  dismissTask: (id: number) => request<Task>(`/tasks/${id}/dismiss`, { method: "POST" }),
  /** The classified conversations as a spreadsheet. A URL, because the browser downloads it. */
  conversationsExportUrl: (phone: string, scanId?: number) =>
    `${BASE}/accounts/${phone}/conversations/export.csv${qs({ scan_id: scanId })}`,
  quarantine: (includeResolved = false, reason?: string) =>
    request<QuarantineItem[]>(`/quarantine${qs({ include_resolved: includeResolved, reason })}`),
  /** Mark open quarantine items as seen. **Nothing is deleted** — the files stay in
   *  `data/quarantine/` with the verdict Telegram gave, which is what separates quarantine
   *  from a silent skip (**F1**, **F2**). This records only that a person has looked, so a
   *  heap of correctly-refused sessions stops being reported as work owed.
   *
   *  Name `ids`, or name a `reason` to take every open row of one kind. Neither is refused
   *  by the server: "resolve everything" is not something to do by accident. */
  resolveQuarantine: (body: { ids?: number[]; reason?: string }) =>
    request<QuarantineItem[]>("/quarantine/resolve", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // --- buyers, prices, selling ---------------------------------------------
  buyers: (activeOnly = false) => request<BuyerSummary[]>(`/buyers${qs({ active_only: activeOnly })}`),
  buyerTemplates: () => request<BuyerTemplate[]>("/buyers/templates"),
  createBuyer: (body: BuyerCreateInput) =>
    request<BuyerSummary>("/buyers", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteBuyer: (buyer: string) =>
    request<{ ok: boolean; deleted: string }>(`/buyers/${buyer}`, {
      method: "DELETE",
    }),
  checkBuyerHealth: (buyer: string) =>
    request<BuyerHealthCheck>(`/buyers/${buyer}/health`),
  prices: (buyer?: string) => request<PriceRow[]>(`/prices${qs({ buyer })}`),
  /** The alerts a notice stood for, acknowledged when the notice is marked read (§259). One
   *  batch, where there used to be two copies of a single-alert call and no caller for either. */
  acknowledgeAlerts: (ids: number[]) =>
    request<{ acknowledged: number; ids: number[] }>("/prices/alerts:ack", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  /** One country, every buyer, as a step through time — plus the sales made there (D58). */
  priceHistory: (country: string, days: number, seller?: string, buyer?: string) =>
    request<PriceHistory>(`/prices/history${qs({ country, days, seller, buyer })}`),
  /** The last move per buyer × country inside the window, newest first. */
  priceChanges: (hours = 24) => request<PriceChange[]>(`/prices/changes${qs({ hours })}`),
  /** Every move inside the window, newest first, whichever country — the pulse strip (§169). */
  priceMoves: (hours = 168, limit = 400) =>
    request<PriceMove[]>(`/prices/moves${qs({ hours, limit })}`),
  /** Daily closes per `buyer:country`, oldest first, for a line in a cell. */
  priceSparklines: (days = 30) =>
    request<Record<string, number[]>>(`/prices/sparklines${qs({ days })}`),
  /** A list the operator pasted. `manual`, not `command`: the words are the buyer's but the
   *  carrier is a person, and a direct `command` answer outranks the live channel feed for
   *  an hour (`pricing._supersedes`) — which a stale paste must not do. */
  ingestPrices: (buyer: string, text: string, source = "manual") =>
    request<Record<string, unknown>>(`/buyers/${buyer}/prices`, {
      method: "POST",
      body: JSON.stringify({ text, source }),
    }),
  /** Ask one buyer, or every buyer, for its price list right now. The same code the
   *  hourly job runs — the button just skips the wait. */
  refreshPrices: (buyer?: string) =>
    request<PriceSync>(buyer ? `/buyers/${buyer}/prices/refresh` : "/prices/refresh", {
      method: "POST",
    }),
  /** This buyer is not offered this country until you open it again (§242). The price stays
   *  on record and the hourly sync cannot reopen it — only `openCountry` does. */
  closeCountry: (buyer: string, iso: string, note?: string) =>
    request<BuyerCountry>(`/buyers/${buyer}/countries/${iso}/close`, {
      method: "POST",
      body: JSON.stringify({ note: note ?? null }),
    }),
  openCountry: (buyer: string, iso: string) =>
    request<BuyerCountry>(`/buyers/${buyer}/countries/${iso}/open`, { method: "POST" }),

  // --- the operator's own connected Telegram accounts -----------------------
  sellers: () => request<SellerRow[]>("/sellers"),
  seller: (phone: string) => request<SellerRow>(`/sellers/${encodeURIComponent(phone)}`),
  /** Rename, re-role, or pause/resume a connected account. */
  patchSeller: (
    phone: string,
    body: Partial<{ label: string; role: SellerRole; active: boolean; is_default: boolean }>,
  ) =>
    request<SellerRow>(`/sellers/${encodeURIComponent(phone)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** Re-check one account now — a task that dials Telegram. */
  syncSeller: (phone: string) =>
    request<Task>(`/sellers/${encodeURIComponent(phone)}/sync`, { method: "POST" }),
  /** Everything a freshly connected account needs: health, its chats, its buyer history, buyer
   *  prices and its books with each buyer. Returns the tasks' ids so progress can be correlated
   *  rather than guessed. `kinds` runs some steps again: the ones *Try again* names (S7). */
  startFirstSync: (phone: string, kinds?: string[]) =>
    request<FirstSync>(`/sellers/${encodeURIComponent(phone)}/first-sync`, {
      method: "POST",
      body: JSON.stringify(kinds ? { kinds } : {}),
    }),
  firstSyncStatus: (phone: string, taskIds: number[]) =>
    request<FirstSync>(
      `/sellers/${encodeURIComponent(phone)}/first-sync${qs({ tasks: taskIds.join(",") })}`,
    ),
  /** This account's newest first sync, as it stands: what the line that opens it again reads,
   *  once the dialog that started it is closed (S4). Each step is the task last queued for it. */
  latestFirstSync: (phone: string) =>
    request<FirstSync>(`/sellers/${encodeURIComponent(phone)}/first-sync/latest`),
  /** This account's run history. `exclude` drops run kinds: one connected account had 160
   *  runs of which 122 were the price cron, which merely *used* the account, so the health
   *  checks and scans that say whether the account itself is well sat thirteen pages down. */
  sellerSyncRuns: (
    phone: string,
    params: { kind?: string; exclude?: string; page?: number; page_size?: number } = {},
  ) => request<Page<SyncRun>>(`/sellers/${encodeURIComponent(phone)}/sync-runs${qs(params)}`),
  /** The buyer record for one account: its buyer-bot conversations and the posts of the price
   *  channels it follows — how much is on record, from whom, and how far back. */
  sellerHistory: (phone: string) =>
    request<SellerHistory>(`/sellers/${encodeURIComponent(phone)}/history`),
  sellerHistoryMessages: (
    phone: string,
    params: { buyer?: string; q?: string; kind?: string; page?: number; page_size?: number } = {},
  ) =>
    request<Page<BuyerMessageRow>>(
      `/sellers/${encodeURIComponent(phone)}/history/messages${qs(params)}`,
    ),
  sellerHistoryPosts: (
    phone: string,
    params: { buyer?: string; q?: string; page?: number; page_size?: number } = {},
  ) =>
    request<Page<BuyerChannelPostRow>>(
      `/sellers/${encodeURIComponent(phone)}/history/posts${qs(params)}`,
    ),
  /** Read the buyer record now — the configured window (90 days) the first time, only what
   *  is new after. A task, because it dials Telegram. */
  startSellerHistorySync: (phone: string, days?: number) =>
    request<Task>(`/sellers/${encodeURIComponent(phone)}/history-sync`, {
      method: "POST",
      body: JSON.stringify(days ? { days } : {}),
    }),
  /** A URL, because the browser fetches the image itself. 404 when there is none. */
  sellerPhotoUrl: (phone: string, at: string | null) =>
    `${BASE}/sellers/${encodeURIComponent(phone)}/photo${at ? `?v=${encodeURIComponent(at)}` : ""}`,

  sellerConversationScan: (phone: string) =>
    request<ConversationScan>(`/sellers/${encodeURIComponent(phone)}/conversation-scan`),
  startSellerConversationScan: (phone: string, store_details: boolean) =>
    request<Task>(`/sellers/${encodeURIComponent(phone)}/conversation-scan`, {
      method: "POST",
      body: JSON.stringify({ store_details }),
    }),
  rescanSellerConversations: (phone: string, store_details: boolean) =>
    request<Task>(`/sellers/${encodeURIComponent(phone)}/conversation-scan/rescan`, {
      method: "POST",
      body: JSON.stringify({ store_details }),
    }),
  cancelSellerConversationScan: (phone: string) =>
    request<{ scan_id: number; task_id: number | null; status: string }>(
      `/sellers/${encodeURIComponent(phone)}/conversation-scan/cancel`,
      { method: "POST" },
    ),
  sellerConversations: (
    phone: string,
    params: { q?: string; type?: string; scan_id?: number; page?: number; page_size?: number } = {},
  ) =>
    request<Page<AccountConversation>>(
      `/sellers/${encodeURIComponent(phone)}/conversations${qs(params)}`,
    ),
  /** One page of one chat, straight from Telegram. Nothing is stored — not by the server,
   *  and the caller should not cache it either. Newest first; `before` pages older. */
  sellerConversationMessages: (
    phone: string,
    conversationId: number,
    params: { limit?: number; before?: number; q?: string } = {},
  ) =>
    request<ConversationRead>(
      `/sellers/${encodeURIComponent(phone)}/conversations/${conversationId}/messages${qs(params)}`,
    ),
  /** Send a live message, reply, or upload an image/video/document to this Telegram chat. */
  sendSellerConversationMessage: (
    phone: string,
    conversationId: number,
    payload: { text?: string; file?: File | Blob; fileName?: string; reply_to?: number },
  ) => {
    if (payload.file) {
      const form = new FormData();
      if (payload.text) form.append("text", payload.text);
      if (payload.reply_to) form.append("reply_to", String(payload.reply_to));
      form.append(
        "file",
        payload.file,
        payload.fileName || (payload.file instanceof File ? payload.file.name : "attachment"),
      );
      return request<ChatMessage>(
        `/sellers/${encodeURIComponent(phone)}/conversations/${conversationId}/messages`,
        { method: "POST", body: form },
      );
    }
    return request<ChatMessage>(
      `/sellers/${encodeURIComponent(phone)}/conversations/${conversationId}/messages`,
      {
        method: "POST",
        body: JSON.stringify({ text: payload.text, reply_to: payload.reply_to }),
      },
    );
  },
  /** Every conversation of the latest scan as a file — `xlsx` (a workbook, a sheet per kind),
   *  `csv` (UTF-8 with a BOM) or `json` (typed). Metadata only, like the table. A URL: the
   *  browser saves the file itself, with the server's filename. */
  sellerConversationsExportUrl: (phone: string, format: ConversationExportFormat = "xlsx", scanId?: number) =>
    ({
      xlsx: `${BASE}/sellers/${encodeURIComponent(phone)}/conversations/export.xlsx${qs({ scan_id: scanId })}`,
      csv: `${BASE}/sellers/${encodeURIComponent(phone)}/conversations/export.csv${qs({ scan_id: scanId })}`,
      json: `${BASE}/sellers/${encodeURIComponent(phone)}/conversations/export.json${qs({ scan_id: scanId })}`,
    })[format],
  /** One chat's history as a file, read live from Telegram back to `days` ago (the server's
   *  default is 90) — `txt` reads like the drawer, `json` keeps every field. Built on the
   *  server, streamed to the browser, kept nowhere. */
  sellerConversationExportUrl: (
    phone: string,
    conversationId: number,
    format: ChatExportFormat = "txt",
    days?: number,
  ) =>
    ({
      txt: `${BASE}/sellers/${encodeURIComponent(phone)}/conversations/${conversationId}/export.txt${qs({ days })}`,
      json: `${BASE}/sellers/${encodeURIComponent(phone)}/conversations/${conversationId}/export.json${qs({ days })}`,
    })[format],

  sellerStart: (phone: string) =>
    request<SellerLogin>("/sellers/login/start", {
      method: "POST",
      body: JSON.stringify({ phone }),
    }),
  sellerResend: (login_id: string) =>
    request<SellerLogin>("/sellers/login/resend", {
      method: "POST",
      body: JSON.stringify({ login_id }),
    }),
  sellerCode: (login_id: string, code: string) =>
    request<SellerLogin>("/sellers/login/code", {
      method: "POST",
      body: JSON.stringify({ login_id, code }),
    }),
  sellerPassword: (login_id: string, password: string) =>
    request<SellerLogin>("/sellers/login/password", {
      method: "POST",
      body: JSON.stringify({ login_id, password }),
    }),
  /** What the member's connections on center came to on this PC (D259). */
  sellersFromCenter: () => request<FromCenter>("/sellers/from-center"),
  sellersFromCenterNow: () =>
    request<{ task_id: number }>("/sellers/from-center/now", { method: "POST" }),
  sellerQrStart: () =>
    request<SellerLogin>("/sellers/login/qr/start", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  sellerQrStatus: (login_id: string) =>
    request<SellerLogin>(`/sellers/login/qr/${login_id}`),
  sellerCancel: (login_id: string) =>
    request<Record<string, string>>(`/sellers/login/${login_id}/cancel`, { method: "POST" }),
  /** Dials Telegram and enumerates up to 500 conversations — the most flood-wait-prone call
   *  in the app. Only for a connect, where there is no scan yet, or an explicit re-read. */
  sellerDialogs: (phone: string) => request<Dialog[]>(`/sellers/${encodeURIComponent(phone)}/dialogs`),
  /** The same answer, off the latest scan. Nothing is dialled, so a screen may open it. */
  sellerReachable: (phone: string) =>
    request<Dialog[]>(`/sellers/${encodeURIComponent(phone)}/reachable`),
  sellerAttach: (phone: string, body: AttachRequest) =>
    request<AttachResult>(`/sellers/${encodeURIComponent(phone)}/attach`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Forget it locally, keeping the record for a reconnect. Telegram is not signed out. */
  sellerDisconnect: (phone: string) =>
    request<Record<string, string>>(`/sellers/${encodeURIComponent(phone)}/disconnect`, {
      method: "POST",
    }),
  /** Delete it and everything recorded through it. Telegram is not signed out; the session
   *  file is quarantined, not destroyed. 409 while a sale runs through it. */
  sellerDelete: (phone: string) =>
    request<SellerDeleted>(`/sellers/${encodeURIComponent(phone)}`, { method: "DELETE" }),

  sellOverview: (body: { countries?: string[]; phones?: string[] }) =>
    request<SellOverview>("/sell/overview", { method: "POST", body: JSON.stringify(body) }),
  previewRun: (body: {
    buyer: string;
    phones: string[];
    dry_run: boolean;
    limit?: number;
    /** Which connected account does the talking. Omitted means the first able one. */
    seller_phone?: string;
    /** Offer numbers this buyer has already seen (B6's deliberate re-offer). It belongs on
     *  the preview as well as the start: the confirm token is minted over the accounts the
     *  preview names, and a token for the un-retried set refuses the retried run. */
    retry_tried?: boolean;
  }) => request<RunPreview>("/sell/runs/preview", { method: "POST", body: JSON.stringify(body) }),
  startRun: (body: {
    buyer: string;
    phones: string[];
    dry_run: boolean;
    limit?: number;
    confirm_token?: string;
    /** Which connected account does the talking. Omitted means the first able one. */
    seller_phone?: string;
    /** Offer numbers this buyer has already seen (B6). Must match the preview that issued
     *  `confirm_token`, or the run is refused as a different set. */
    retry_tried?: boolean;
    /** Hold every sign-out until the batch has been handed over, then sign out only the
     *  accounts the buyer received. Off: each is signed out on its own receipt (D29). */
    sign_out_at_end?: boolean;
  }) => request<Task>("/sell/runs", { method: "POST", body: JSON.stringify(body) }),
  runs: () => request<RunRow[]>("/sell/runs"),
  /** Every selling workflow as a card: where each one is, and what it is doing this second.
   *  One request for the whole board — `liveRun` per card would re-send every transcript. */
  runsBoard: (limit = 12) => request<RunCard[]>(`/sell/runs/live${qs({ limit })}`),
  /** A run as it happens: each offer's live stage, its separate states and its timeline. */
  liveRun: (id: number) => request<LiveRun>(`/sell/runs/${id}/live`),
  settleOffer: (id: number) => request<Task>(`/offers/${id}/settle`, { method: "POST" }),

  markers: (buyer: string) => request<MarkerRow[]>(`/buyers/${buyer}/markers`),
  testMarker: (buyer: string, body: { kind: string; pattern: string; is_regex: boolean }) =>
    request<MarkerTestResult>(`/buyers/${buyer}/markers:test`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  addMarker: (buyer: string, body: { kind: string; pattern: string; is_regex: boolean }) =>
    request<MarkerRow>(`/buyers/${buyer}/markers`, { method: "POST", body: JSON.stringify(body) }),

  /** Edit what an operator owns about an account: its note, why it is held, what it cost.
   *  `PATCH /accounts/{phone}` has existed since P0 and no screen called it, so none of
   *  the three could be entered and `notes` was not even displayed. */
  patchAccount: (
    phone: string,
    body: Partial<{
      notes: string | null;
      /** The note this one was typed over: what the app has added since is kept. */
      notes_seen: string | null;
      held_reason: string | null;
      cost_cents: number | null;
    }>,
  ) => request<AccountDetail>(`/accounts/${phone}`, { method: "PATCH", body: JSON.stringify(body) }),

  /** Retire a marker. Never deleted — `rules_version` has to stay traceable (**N4**). */
  retireMarker: (buyer: string, id: number) =>
    request<{ retired: number }>(`/buyers/${buyer}/markers/${id}`, { method: "DELETE" }),

  /** Change what the operator may change about a buyer — including `live_runs_enabled`,
   *  which had no setter at all, so an automated live run was unreachable. */
  patchBuyer: (
    buyer: string,
    body: Partial<{
      display_name: string;
      bot_handle: string;
      active: boolean;
      live_runs_enabled: boolean;
      /** The second gate a live run answers to (**D53**). It had no handle anywhere in the
       *  product, so a mini-app buyer seeded manual-settlement could never be switched over. */
      supports_automated_settlement: boolean;
      /** Blank clears it, and a cleared short name falls back to the display name. */
      short_name: string;
      requires_sign_out: boolean;
      requires_2fa_password: boolean;
      verification_seconds: number | null;
      commands: Record<string, string>;
      notes: string;
    }>,
  ) => request<BuyerSummary>(`/buyers/${buyer}`, { method: "PATCH", body: JSON.stringify(body) }),

  /** Re-pin a buyer's peer id. OPERATIONS §3 has a playbook entry for a handle that
   *  resolves somewhere new — "do not re-pin without checking", because a re-registered
   *  handle is credential theft in progress — and no way to do it. */
  pinPeer: (buyer: string, peerId: number) =>
    request<BuyerSummary>(`/buyers/${buyer}/pin-peer`, {
      method: "POST",
      body: JSON.stringify({ peer_id: peerId }),
    }),

  /** Stop a run after the account it is on. OPERATIONS §3's first instruction. */
  stopRun: (id: number) => request<RunRow>(`/sell/runs/${id}/stop`, { method: "POST" }),

  /** Emergency halt: immediately stop the run and cancel remaining offers. */
  emergencyStopRun: (id: number) =>
    request<RunRow>(`/sell/runs/${id}/emergency-stop`, { method: "POST" }),

  /** Mark a reply as read, so the queue can go down as well as up. */
  reviewOffer: (id: number, note?: string) =>
    request<{ offer_id: number; reviewed_at: string }>(`/offers/${id}/review`, {
      method: "POST",
      body: JSON.stringify({ note: note ?? null }),
    }),


  /** Read a buyer's own messages and make our books agree with them.
   *  Both of these have existed since P1 and nothing in the UI called either, so every
   *  runbook step that says "run a reconcile" was CLI-only.
   *
   *  **No `source` is sent**, so the server's own `buyer_history` stands. These two used to
   *  send `source: "paste"`, which reached `sales.source` — a word the sale vocabulary does
   *  not know, so such a sale printed a raw `paste` in the *Buyer said* column and fell into
   *  an unnamed bucket in the by-source counts. A paste is a *transport*, not a provenance:
   *  the words are the buyer's own either way, and it is the operator carrying them rather
   *  than the sync. Three source words is the whole vocabulary — run · by hand · buyer's
   *  chat — and this is the third of them. */
  reconcilePreview: (buyer: string, messages: string[]) =>
    request<ReconcileResult>(`/buyers/${buyer}/reconcile:preview`, {
      method: "POST",
      body: JSON.stringify({ messages }),
    }),
  reconcile: (buyer: string, messages: string[]) =>
    request<Task>(`/buyers/${buyer}/reconcile`, {
      method: "POST",
      body: JSON.stringify({ messages }),
    }),

  /** Correct a sale with a signed adjustment row (**B19**) — never an edit. */
  /** The buyer's own words for one sale, and the price line it was priced from. Text only:
   *  it is drawn as plain text, never as markup. */
  saleReceipt: (id: number) => request<SaleReceipt>(`/sales/${id}/receipt`),
  /** Correct a sale by adding a signed row (**B19**). The sale itself is never edited, so the
   *  ledger keeps both what the buyer said and what turned out to be true. Needs *Adjust sales*. */
  adjustSale: (id: number, body: { delta_cents: number; reason: string }) =>
    request<{ sale_id: number; net_cents: number }>(`/sales/${id}/adjust`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /** Mark that the buyer's credit was seen (**B18**). */
  verifySale: (id: number) =>
    request<{ sale_id: number; verified_at: string }>(`/sales/${id}/verify`, { method: "POST" }),
  /** Put a sale back to pending. The mirror of `verifySale`, for one marked in error — it does
   *  not mean the buyer refused, which is a different fact (`rejected_at`). */
  unverifySale: (id: number) =>
    request<{ sale_id: number; verified_at: null }>(`/sales/${id}/unverify`, { method: "POST" }),
  /** A person marks a sale refused (**D142**) — the buyer would not pay, or handed it back where
   *  this app does not read. Every figure then reads it as a refusal. Needs *Adjust sales*, and a
   *  person: a program's key is refused. */
  refuseSale: (id: number, body: { reason: RefuseReason; note?: string | null }) =>
    request<{ sale_id: number; rejected_at: string; reason: RefuseReason }>(`/sales/${id}/refuse`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Take back a refusal a person marked. The buyer's own refusal is not undone here (409). */
  unrefuseSale: (id: number) =>
    request<{ sale_id: number; rejected_at: null }>(`/sales/${id}/unrefuse`, { method: "POST" }),

  // --- money and ops --------------------------------------------------------
  sales: (params: {
    from_?: string;
    to?: string;
    buyer?: string;
    country?: string;
    /** "here" narrows to accounts this app still holds. Omitted is everything. */
    seller?: string;
    /** verified · pending · blocked · rejected. Omitted is every state. */
    status?: string;
    /** "priced" or "unstated". Omitted is both. */
    priced?: string;
    page?: number;
    page_size?: number;
  }) => request<Page<SaleRow>>(`/sales${qs(params)}`),
  salesSummary: (params: { from_?: string; to?: string; seller?: string }) =>
    request<SalesSummary>(`/sales/summary${qs(params)}`),
  /** A page of the exits in service that the filters match: at most 500, by host when they
   *  all fit and the failing first when they do not (D264). `proxyCounts` says how many. */
  proxies: (params: ProxyQuery = {}) => request<ProxyRow[]>(`/proxies${qs(params)}`),
  /** How many exits are in service, by health, and how many the filters match. */
  proxyCounts: (params: ProxyQuery = {}) => request<ProxyCounts>(`/proxies/counts${qs(params)}`),
  /** Dial every exit now and answer with the rows — or, with more exits than one request can
   *  dial, queue the check and answer how many parts were queued (202). */
  checkProxies: () => request<ProxyRow[] | ProxyCheckQueued>("/proxies/check", { method: "POST" }),
  /** Off the list: retired, not deleted. Refused while an account still dials through it. */
  removeProxy: (id: number) => request<ProxyRow>(`/proxies/${id}`, { method: "DELETE" }),
  /** The proxy account card: where kookeey's identity comes from (connected here, the process environment, or
   *  nowhere), a masked hint of its name, and how the exits it opens are doing. */
  proxyProvider: () => request<ProxyProvider>("/proxy-provider"),
  /** Dial Telegram through the gateway with an identity nobody has connected yet. */
  testProxyProvider: (identity: ProviderInput) =>
    request<ProxyTest>("/proxy-provider/test", { method: "POST", body: JSON.stringify(identity) }),
  /** Test it and keep it, sealed: the very next kookeey dial uses it, ahead of the environment's. */
  connectProxyProvider: (identity: ProviderInput) =>
    request<ProxyProvider>("/proxy-provider", { method: "POST", body: JSON.stringify(identity) }),
  disconnectProxyProvider: () => request<ProxyProvider>("/proxy-provider", { method: "DELETE" }),
  /** NodeMaven provider integration */
  testNodeMavenProvider: (data: NodeMavenInput) =>
    request<ProxyTest>("/proxy-provider/nodemaven/test", { method: "POST", body: JSON.stringify(data) }),
  connectNodeMavenProvider: (data: NodeMavenInput) =>
    request<ProxyProvider>("/proxy-provider/nodemaven", { method: "POST", body: JSON.stringify(data) }),
  disconnectNodeMavenProvider: () =>
    request<ProxyProvider>("/proxy-provider/nodemaven", { method: "DELETE" }),
  /** What each connected proxy account has left — traffic, funds, plan — read from the
   *  provider itself with the sealed credentials, kept two minutes; `refresh` asks again. */
  proxyProviderAccounts: (refresh = false) =>
    request<ProviderAccounts>(`/proxy-provider/accounts${refresh ? "?refresh=true" : ""}`),
  /** One dial of Telegram through a connected provider's gateway. Spends a little traffic. */
  checkProviderGateway: (provider: "kookeey" | "nodemaven") =>
    request<GatewayCheck>(`/proxy-provider/${provider}/check`, { method: "POST" }),
  /** Make a connected proxy account the default — offered first where one is picked; it moves
   *  no account and composes no exit by itself. */
  setDefaultProxyProvider: (provider: "kookeey" | "nodemaven") =>
    request<ProxyProvider>(`/proxy-provider/${provider}/default`, { method: "POST" }),
  /** Verify every account an exit of `provider` left unreachable — the step after connecting
   *  it. A connect asks this by itself (`ProxyProvider.reverified`); this is the button. */
  reverifyProxyProvider: (provider: "kookeey" | "nodemaven" = "kookeey") =>
    request<ProviderReverify>(`/proxy-provider/reverify?provider=${provider}`, { method: "POST" }),
  jobs: () => request<JobRow[]>("/jobs"),
  /** Every lane, what is in it and what is holding it back (**D74**). One request for
   *  the whole panel, the same rule the runs board keeps. */
  lanes: () => request<LanesOut>("/lanes"),
  notifications: () => request<Notice[]>("/notifications"),
  audit: (params: {
    entity?: string;
    action?: string;
    actor?: string;
    q?: string;
    from_?: string;
    to?: string;
    page?: number;
    page_size?: number;
  }) => request<Page<AuditRow>>(`/audit${qs(params)}`),
  auditActions: () => request<string[]>("/audit/actions"),
  /** The operator's own offset from UTC decides where *today* begins (`getTimezoneOffset`
   *  counts the other way, hence the sign flip), and `seller` scopes the money the way the
   *  Sales page scopes it — a phone, `here`, or omitted for every sale on the books. */
  dashboard: (seller?: string) =>
    request<DashboardOut>(
      `/reports/dashboard${qs({ tz_offset: -new Date().getTimezoneOffset(), seller })}`,
    ),
  /** What the last recovery pass found. A read: it changes nothing. */
  recovery: () => request<Recovery>("/sell/recovery"),
  /** Run the recovery pass now — the one the app runs at every start. Refused (409) while a
   *  run is going, because it rewrites every offer in flight. Needs *Sell*. */
  runRecovery: () => request<Recovery>("/sell/recovery", { method: "POST" }),
  /** How fast stock stops signing in, by country, over the last `days`. */
  decayReport: (days = 30) => request<DecayReport>(`/reports/decay${qs({ days })}`),
  /** Where the login code does not arrive, by country. */
  otpReport: () => request<OtpCountry[]>("/reports/otp"),
  /** The clean-up of sold accounts: its past runs, newest first. */
  cleanupJobs: (limit = 20) => request<CleanupJob[]>(`/cleanup/jobs${qs({ limit })}`),
  /** What one clean-up decided, account by account. */
  cleanupLogs: (jobId: number) => request<CleanupLog[]>(`/cleanup/jobs/${jobId}/logs`),
  /** Preview the clean-up (`dry_run`, the default on the server) or run it. A real run removes
   *  working files and needs *Change settings* and this device's delete permission. */
  runCleanup: (body: { dry_run: boolean; cooldown_days?: number }) =>
    request<CleanupRun>("/cleanup/run", { method: "POST", body: JSON.stringify(body) }),
  /** What is kept for ever of one number, after its working files are gone. 404 when none. */
  accountArchive: (phone: string) =>
    request<AccountArchive>(`/archive/${encodeURIComponent(phone)}`),
  /** Put an archived account's folder back on disk. Needs *Change settings*. */
  restoreArchive: (phone: string) =>
    request<Record<string, unknown>>(`/archive/${encodeURIComponent(phone)}/restore`, {
      method: "POST",
    }),
  backup: () => request<Task>("/backup", { method: "POST" }),

  // --- site settings: the values an operator changes, kept in the database (D101: there is
  //     no .env file — this page, and Connects → Proxy, are where a setting is changed) ---
  siteSettings: () => request<SiteSetting[]>("/settings"),
  updateSetting: (key: string, value: boolean | number | string) =>
    request<SiteSetting>(`/settings/${key}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  resetSetting: (key: string) => request<SiteSetting>(`/settings/${key}`, { method: "DELETE" }),

  // --- What a program asked for, and a person's answer (**D108**, **D109**) ---
  /** What is waiting for an answer, then what was last decided. */
  approvals: () => request<Approval[]>("/approvals"),
  /** Say yes. `state` comes back `approved` with the run's `task_id` — or `failed`, with the
   *  reason in `note`, when the stock changed since it was asked. */
  approveRequest: (id: number) => request<Approval>(`/approvals/${id}/approve`, { method: "POST" }),
  refuseRequest: (id: number, reason: string) =>
    request<Approval>(`/approvals/${id}/refuse`, { method: "POST", body: JSON.stringify({ reason }) }),

  // --- API keys: the credential another program on this machine carries (**D75**) ---
  apiKeys: (includeRevoked = false) =>
    request<ApiKeyRow[]>(`/api-keys${qs({ include_revoked: includeRevoked })}`),
  apiKeyScopes: () => request<ScopeRow[]>("/api-keys/scopes"),
  /** The clients a key that delivers may be tied to (D252): the hub's, named as the keys name
   *  them -- or, with a search, every client of sabamobela.com that matches it (D254). */
  apiKeyClients: (q?: string) =>
    request<KeyClients>(`/api-keys/clients${q && q.trim().length >= 2 ? qs({ q: q.trim() }) : ""}`),
  /** One Account ID, confirmed with sabamobela.com before a key is tied to it (D254). */
  apiKeyClient: (accountId: string) =>
    request<KeyClient>(`/api-keys/clients/${encodeURIComponent(accountId.trim())}`),
  /** The one response in this app that carries a secret. It is not stored, so it cannot be
   *  fetched again — the caller must show it before it is dropped. */
  createApiKey: (body: {
    name: string;
    scopes: string[];
    expires_in_days: number | null;
    delivers_for?: DeliversFor | null;
    client?: string | null;
    client_label?: string | null;
  }) =>
    request<ApiKeyMinted>("/api-keys", { method: "POST", body: JSON.stringify(body) }),
  /** Rename a live key, take permissions off it, or bring its end closer (D213). Never more. */
  updateApiKey: (
    id: number,
    body: {
      name?: string;
      scopes?: string[];
      expires_in_days?: number;
      delivers_for?: DeliversFor;
      client?: string;
      client_label?: string;
    },
  ) =>
    request<ApiKeyRow>(`/api-keys/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  /** A new secret for the same key, shown once; the old one stops now or after the grace (D213). */
  rotateApiKey: (id: number, graceMinutes: number) =>
    request<ApiKeyMinted>(`/api-keys/${id}/rotate`, {
      method: "POST",
      body: JSON.stringify({ grace_minutes: graceMinutes }),
    }),
  revokeApiKey: (id: number) => request<ApiKeyRow>(`/api-keys/${id}/revoke`, { method: "POST" }),
  deleteApiKey: (id: number) =>
    request<{ ok: boolean; id: number; deleted: boolean }>(`/api-keys/${id}?purge=true`, {
      method: "DELETE",
    }),

  // --- The hub's pages (H-16, D220): center.sabamobela.com's only, `hub.read` ---------------
  hubStatus: () => request<{ connected: boolean }>("/hub/status"),
  hubOverview: () => request<HubOverview>("/hub/overview"),
  hubInstallations: (query: HubInstallationQuery) =>
    request<HubInstallationPage>(`/hub/installations${qs(query)}`),
  hubEvents: (query: HubEventQuery) => request<HubEventPage>(`/hub/events${qs(query)}`),
  /** The whole chain checked from its first entry: on demand, it reads every entry. */
  hubVerify: () => request<HubChainCheck>("/hub/events/verify"),
  /** The hub's daily anchors as this copy keeps them (H-41). */
  hubAnchors: () => request<{ items: HubAnchor[]; off_server: boolean }>("/hub/anchors"),
  /** Every client's batches, newest first (H-25). */
  hubDeliveries: (query: { state?: string; tenant?: string; limit?: number; offset?: number }) =>
    request<HubDeliveryPage>(`/hub/deliveries${qs(query)}`),
  hubDelivery: (batchId: string) => request<HubDeliveryDetail>(`/hub/deliveries/${batchId}`),
  /** Every client the hub has met, with its limits (H-24). */
  hubClients: () => request<HubClientPage>("/hub/clients"),
  /** A client's own limits; a name left out goes back to the hub's default. `hub.manage`. */
  hubSetLimits: (tenant: string, limits: Partial<HubLimits>) =>
    request<{ tenant_id: string; own_limits: Partial<HubLimits>; limits: HubLimits }>(
      `/hub/clients/${tenant}/limits`,
      { method: "PUT", body: JSON.stringify(limits) },
    ),
  /** The accounts at the hub (H-30, H-34): state, client, holder -- never a file. */
  hubAccounts: (query: HubAccountQuery) => request<HubAccountPage>(`/hub/accounts${qs(query)}`),
  /** Who holds what: the live leases by expiry, or the ended ones. */
  hubLeases: (query: { state?: string; installation?: string; limit?: number }) =>
    request<HubLeasePage>(`/hub/leases${qs(query)}`),
  /** Accounts given to a team computer: the free ones; the rest are skipped. `hub.assign`. */
  hubAssign: (accountIds: string[], installationId: string) =>
    request<{ assigned: number; skipped: number }>("/hub/assignments", {
      method: "POST",
      body: JSON.stringify({ account_ids: accountIds, installation_id: installationId }),
    }),
  /** Assignments taken back, except where a lease is live. `hub.assign`. */
  hubUnassign: (accountIds: string[]) =>
    request<{ unassigned: number; skipped: number }>("/hub/assignments/release", {
      method: "POST",
      body: JSON.stringify({ account_ids: accountIds }),
    }),
  /** An account in review settled: back to available, or gone. `hub.assign`. */
  hubSettleReview: (accountId: string, to: "available" | "gone") =>
    request<{ account_id: string; state: string }>(`/hub/review/${accountId}`, {
      method: "POST",
      body: JSON.stringify({ to }),
    }),
  /** Whether every computer is stopped at the hub (H-33). */
  hubStopState: () => request<HubFleetState>("/hub/stop"),
  /** Named computers stopped for good at the hub. `hub.stop`. */
  hubStopInstallations: (installationIds: string[], reason: string) =>
    request<{ stopped: number }>("/hub/stop/installations", {
      method: "POST",
      body: JSON.stringify({ installation_ids: installationIds, reason }),
    }),
  /** Every computer of one client stopped for good at the hub. `hub.stop`. */
  hubStopClient: (tenant: string, reason: string) =>
    request<{ stopped: number }>(`/hub/stop/clients/${tenant}`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  /** Every computer stopped, or started again. `hub.stop`. */
  hubStopFleet: (on: boolean, reason: string) =>
    request<HubFleetState>("/hub/stop/fleet", { method: "PUT", body: JSON.stringify({ on, reason }) }),
  hubAlerts: (unseen = true) => request<HubAlertPage>(`/hub/alerts${qs({ unseen })}`),
  hubAlertSeen: (alertId: number) =>
    request<{ alert_id: number; seen: boolean }>(`/hub/alerts/${alertId}/seen`, { method: "POST" }),

  // --- AI on center (D221): center.sabamobela.com's only ---------------------------------
  aiStatus: () => request<AiStatus>("/ai/status"),
  aiSettings: () => request<AiSettings>("/ai/settings"),
  /** A key (or only a model) for a provider: kept only once one small call with it works. */
  aiSetProvider: (name: AiProviderName, body: { key?: string; model?: string }) =>
    request<{ provider: AiProviderRow }>(`/ai/providers/${name}`, { method: "PUT", body: JSON.stringify(body) }),
  aiTestProvider: (name: AiProviderName) =>
    request<{ ok: boolean; error: string | null }>(`/ai/providers/${name}/test`, { method: "POST" }),
  aiModels: (name: AiProviderName) => request<{ models: string[] }>(`/ai/providers/${name}/models`),
  aiRemoveProvider: (name: AiProviderName) =>
    request<{ removed: boolean }>(`/ai/providers/${name}`, { method: "DELETE" }),
  aiSetConfig: (body: Partial<AiConfig>) =>
    request<{ config: AiConfig }>("/ai/config", { method: "PUT", body: JSON.stringify(body) }),
  aiAskStream: async (
    body: { question: string; thread?: string; provider?: AiProviderName; mode?: AiMode },
    opts: { onEvent: (ev: AiStreamEvent) => void; signal?: AbortSignal },
  ): Promise<void> => {
    const response = await send("/ai/ask/stream", {
      method: "POST",
      credentials: "same-origin",
      signal: opts.signal,
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "tg-sell",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      let problem: Problem;
      try {
        problem = (await response.json()) as Problem;
      } catch {
        problem = {
          type: "about:blank",
          title: "Network error",
          status: response.status,
          code: "network.error",
          detail: `The server answered ${response.status}.`,
          errors: [],
          correlation_id: "",
        };
      }
      throw new ApiError(problem);
    }
    if (!response.body) {
      throw unreachable();
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    const flushFrame = (frame: string) => {
      const lines = frame.replace(/\r/g, "").split("\n");
      let evName = "message";
      const dataLines: string[] = [];
      for (const line of lines) {
        if (!line || line.startsWith(":")) continue;
        if (line.startsWith("event:")) evName = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      }
      if (!dataLines.length) return;
      try {
        const parsed = JSON.parse(dataLines.join("\n"));
        opts.onEvent({ event: evName, data: parsed } as AiStreamEvent);
      } catch {
        // Ignore malformed SSE payload chunks cleanly.
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let splitAt = buffer.indexOf("\n\n");
      while (splitAt !== -1) {
        const frame = buffer.slice(0, splitAt);
        buffer = buffer.slice(splitAt + 2);
        flushFrame(frame);
        splitAt = buffer.indexOf("\n\n");
      }
    }
    const tail = buffer + decoder.decode();
    if (tail.trim()) flushFrame(tail);
  },
  aiExplain: (phone: string, provider?: AiProviderName) =>
    request<{ answer: AiAnswer }>(`/ai/explain/${encodeURIComponent(phone)}`, {
      method: "POST",
      body: JSON.stringify({ provider: provider ?? null }),
    }),
  aiBrief: () => request<{ brief: AiBrief | null }>("/ai/brief"),
  aiMakeBrief: (provider?: AiProviderName) =>
    request<{ brief: AiBrief }>("/ai/brief", { method: "POST", body: JSON.stringify({ provider: provider ?? null }) }),
  aiThreads: () => request<{ threads: AiThread[] }>("/ai/threads"),
  aiThread: (thread: string) => request<{ turns: AiTurn[] }>(`/ai/threads/${thread}`),
  aiForgetThread: (thread: string) =>
    request<{ forgotten: number }>(`/ai/threads/${thread}`, { method: "DELETE" }),


  // --- Desktop Application Window Controls (Frameless Chromium Mode) -----------
  systemWindowStripFrame: () =>
    request<{ ok: boolean; action?: string }>("/system/window/strip-frame", { method: "POST" }),
  systemStop: () =>
    request<{ ok: boolean; action?: string }>("/system/window/stop", { method: "POST" }),

  // --- Saba Center updating itself (the owner, 2026-11-29) ---------------------
  /** Whether a newer Saba Center is downloaded, checked and ready to install. This PC only. */
  updateState: () => request<UpdateState>("/system/update"),
  /** *Restart to update*: the window installs it, and the installer opens the new version.
   *  409 while a selling run is live, which a restart would end. */
  installUpdate: () => request<UpdateState>("/system/update/install", { method: "POST" }),
  /** The sign-in screen has said what the update brought (2026-12-09): not said again. */
  updateInstalledSeen: () =>
    request<UpdateState>("/system/update/installed/seen", { method: "POST" }),


  // --- Device Permissions & System Capabilities (First-Run Permission Setup) ---
  getDevicePermissions: () =>
    request<DevicePermissionsResponse>("/system/permissions"),
  saveDevicePermissions: (permissions: string[], all_access?: boolean) =>
    request<DevicePermissionsResponse>("/system/permissions", {
      method: "POST",
      body: JSON.stringify({ permissions, all_access: !!all_access }),
    }),
  elevateDevicePermissions: () =>
    request<{ already_admin?: boolean; launched?: boolean; cancelled?: boolean; rc?: number }>(
      "/system/permissions/elevate",
      { method: "POST" },
    ),
  /** Exercise every granted capability once and return the full view with `last_verification`
   *  filled in. Touches the disk and the network, so it runs only when asked — never on a GET. */
  verifyDevicePermissions: () =>
    request<DevicePermissionsResponse>("/system/permissions/verify", { method: "POST" }),

  // --- Where this app is reached, and where deliveries go (D219) -------------
  networkInfo: () => request<NetworkInfo>("/system/network/info"),
};

// --- types (hand-written; generated from OpenAPI when the surface grows) ---

/** GET /system/update (2026-11-29): a newer Saba Center this PC's server downloaded and checked
 *  against the website's SHA-256, and whether *Restart to update* was pressed. */
/** D259: a member's Telegram and proxy accounts on center, brought to this PC. */
export type FromCenter = {
  awaiting_password: { phone: string; login_id: string; hint: string }[];
  /** Empty until the first pass after the sign-in. Each entry: `connected`,
   *  `password_needed`, `not_yet`, `later`, or `failed: <why>`. */
  last_pass: {
    at?: number;
    sellers?: Record<string, string>;
    proxies?: Record<string, string>;
  };
};

export type UpdateState = {
  ready: boolean;
  version?: string | null;
  path?: string | null;
  sha256?: string | null;
  size?: number | null;
  install?: boolean;
  /** The version running now. */
  current?: string | null;
  /** Set on the first start of an update, until the sign-in screen has said what it brought. */
  installed?: { version: string; previous?: string | null } | null;
};

export type NetworkInfo = {
  lan_ip: string | null;
  port: number | null;
  /** None since D219: no device on a PC's WiFi reaches it. */
  lan_url: string | null;
  /** Where deliveries go: center.sabamobela.com from a PC, the site itself on the server. */
  deliveries_go_to?: string;
  local_url: string;
  tunnel_url?: string | null;
  public_url?: string;
  tunnel_kind?: "cloudflare" | "ngrok" | "custom" | null;
  tunnel_active?: boolean;
  tunnel_source?: string | null;
  /** An ngrok found running on :4040 but not saved. Offered, never trusted. */
  detected_tunnel_url?: string | null;
  hostname: string;
  wifi_connected: boolean;
  upload_endpoint: string;
  push_endpoint: string;
};

export type IncomingDelivery = {
  id: string;
  filename: string;
  note: string;
  sender: string;
  sender_ip: string;
  size_bytes: number;
  file_count: number;
  sessions_count: number;
  json_count: number;
  pairs_count: number;
  preview_items: string[];
  received_at: string;
  status: "pending" | "accepted" | "rejected" | "sent_to_hub";
  task_id: number | null;
  accepted_at: string | null;
  accepted_by: string | null;
  zip_path: string;
  /** A client's delivery (D234): it goes to the hub and is never accepted here. Where it has
   *  got to, and how the hub's check came out. */
  hub?: {
    tenant: string;
    key: string;
    state: "waiting" | "sent" | "done" | "parked";
    attempts: number;
    next_try_at: string | null;
    error: string | null;
    accounts?: { accepted: number; duplicate: number; rejected: number; quarantined: number };
    /** How many files the hub's worker refused: this delivery's files are kept on center. */
    kept?: number | null;
  } | null;
  /** Set when an import of this delivery did not finish — stopped, cancelled or given up
   *  (review I4). The delivery is pending again: accepting it imports the rest. */
  stopped_at?: string | null;
};

export type IncomingDeliveryUpload = {
  ok: boolean;
  status: "pending_acceptance";
  delivery_id: string;
  filename: string;
  note: string;
  file_count: number;
  pairs_count: number;
  preview_items: string[];
  message: string;
};

export type DeviceInfo = {
  os: string;
  os_version: string;
  machine: string;
  username: string;
  platform: string;
  architecture: string;
  is_admin: boolean;
  python_version: string;
  screen_resolution?: string;
  status: string;
};

/** Per-capability real state on this device: granted by the operator, and whether the OS can
 *  actually back it right now (admin in effect, network up, …). `in_effect = granted && available`. */
export type CapabilityState = {
  available: boolean;
  granted: boolean;
  in_effect: boolean;
  detail: string;
};

/** What one capability's on-demand verification found. `state` is the single value the UI shows:
 *  `verified` (granted and the real exercise worked) · `needs_elevation` (granted, failed, and a
 *  restart as Administrator would plausibly fix it) · `unavailable` (granted, exercised, and this
 *  machine cannot back it yet — `detail` says why) · `not_granted` (never exercised). */
export type CapabilityVerification = {
  state: "verified" | "needs_elevation" | "unavailable" | "not_granted";
  granted: boolean;
  ok: boolean;
  detail: string;
  needs_elevation: boolean;
  checked_at: string;
};

/** One whole run of POST /system/permissions/verify, keyed by capability name in `results`. */
export type DeviceVerification = {
  checked_at: string;
  granted_count: number;
  verified_ok: number;
  /** Granted, exercised, and this machine cannot back it yet. */
  unavailable: string[];
  /** Granted and failing, but a restart as Administrator would plausibly fix it. */
  needs_elevation: string[];
  all_verified: boolean;
  /** Elevation at the time of the check — an elevated restart since makes this result stale. */
  is_admin: boolean;
  results: Record<string, CapabilityVerification>;
};

export type DevicePermissionsResponse = {
  completed: boolean;
  all_access: boolean;
  granted_permissions: string[];
  total_count: number;
  granted_count: number;
  sensitive_count: number;
  completed_at: string | null;
  device_info: DeviceInfo;
  /** Keyed by capability name. Present from the backend; the UI shows the true state. */
  availability?: Record<string, CapabilityState>;
  in_effect_count?: number;
  not_available_count?: number;
  /** Capabilities that need real Administrator rights (granted or not). */
  admin_capabilities?: string[];
  /** Admin capabilities granted but not in effect — a "Restart as Administrator" would activate them. */
  needs_elevation?: string[];
  /** Whether relaunching as Administrator is possible and would change anything (Windows, not already admin). */
  can_elevate?: boolean;
  /** The last on-demand verification, when one has been stored. `null` until a check has run —
   *  and always `null` on a machine with no saved grant, where nothing is persisted. */
  last_verification?: DeviceVerification | null;
};

/** One of TG Lab's tools as `tools_setup` sees it: in `tools\`, elsewhere on the machine, or
 *  still to fetch. */
export type WorkstationTool = {
  key: string;
  label: string;
  approx_mb: number;
  present: boolean;
  where: "tools" | "machine" | null;
  state: "present" | "missing";
};

/** `GET /system/permissions/workstation`: what the launchers have already put on this machine. */
export type Workstation = {
  checked_at: string;
  app: { version: string; data_dir: string; python: string; executable: string };
  device: DeviceInfo;
  interface: { state: "missing" | "stale" | "fresh"; built_at: string | null };
  node: { present: boolean; version: string | null; source: "portable" | "path" | null; path: string | null };
  browser: { path: string | null; name: string | null; kind: "portable" | "installed" | null };
  tools: WorkstationTool[];
};

/** A sign-in this window was asked to keep (D208), as its holder is told of it. */
export type KeptSignIn = {
  /** the full name, or the part of the address before the `@` */
  name: string;
  email: string;
  /** they come back with their PIN; false for somebody who never chose one — the password */
  pin_set: boolean;
  /** when it ends, whatever is done with it: the form after that */
  until: string;
};

export type Session = {
  initialised: boolean;
  /** the process holds the data key */
  unlocked: boolean;
  /** this browser holds a live session and may act */
  authenticated: boolean;
  role: string;
  sessions: number;
  /** in the answer to a sign-in sent with no code, and no other (D207): the code is next */
  code_required?: boolean;
  /** with `code_required`: the sign-in server said the password is right — false only from a
   *  sign-in server too old to say, which checks the password with the code */
  password_checked?: boolean;
  /** this window holds no session but was asked to keep a sign-in (D208): whose it is */
  kept_sign_in?: KeptSignIn | null;
  /** this PC can sign in through the system browser (D210): the gate opens on that button */
  browser_sign_in_ready?: boolean;
  /** the website's own page for a forgotten password; the password is reset there, never here */
  password_reset_url?: string | null;
  /** this PC checks its own sign-ins while the sign-in server is closed (D261): the sign-in
   *  screen says so, asks for no code, and has the first person type their password twice */
  local_mode?: boolean;
  /** a second factor is set up; a fresh unlock will require a code */
  twofa_enrolled: boolean;
  /** the vault is open but this browser has not passed the code step yet */
  twofa_required: boolean;
  /** the sign-in waiting for its code, sent back with the code */
  twofa_pending_id: string | null;
  /** the password was right and the vault is shut: the passphrase screen is what is next */
  vault_required: boolean;
  /** the sign-in waiting for its passphrase, sent back with it to /auth/vault */
  vault_pending_id: string | null;
  /** for a sign-in stopped at the vault step only: the names of the people whose own sign-in
   *  opens the vault, so the step can say whom to ask. Never an address. */
  vault_openers?: string[];
  /** with `vault_required`: until when the step waits for its answer — thirty minutes from the
   *  password — after which the sign-in starts again from the form (the vault review's A8) */
  vault_pending_until?: string | null;
  /** a server's only (D128): the browser can be sent to the sign-in server to be vouched
   *  for, so somebody signed in at the website is not asked to sign in again here */
  handoff_offered?: boolean;
  /** false only for a signed-in person who came in from the website and has never signed in
   *  on the form here (D128): this app has not seen their password, so the PIN step cannot
   *  ask for it and says to sign in here once instead */
  password_known?: boolean;
  /** the copy on a server (D125): the screens leave the Windows-only parts out (V2b) */
  on_a_server?: boolean;
  /** the installed Windows app (D237): its own shell made the window, with Windows' frame and
   *  its own Exit, and there is no start.bat, so the screens leave start.bat's parts out */
  installed_app?: boolean;
  /** on a PC, center.sabamobela.com's My account, where this person's details are changed:
   *  the desktop app shows them read-only (2026-11-25). Null on the server. */
  account_url?: string | null;
  /** on a PC, center.sabamobela.com's API reference (D219), which Help opens there directly:
   *  the installed app hands it to the person's browser (2026-11-25). Null on the server,
   *  whose reference is its own `/api/docs`. */
  api_reference_url?: string | null;
  /** the website's own address (D254): the key dialog links to a client's Admin Portal page */
  website_url?: string | null;
  /** this session's screen is covered; only its PIN takes it back (D80) */
  screen_locked: boolean;
  /** this person has a screen-lock PIN, so the rail's lock button can actually lock */
  screen_pin_set: boolean;
  /** somebody has claimed this installation; until then the passphrase alone signs in */
  users_exist: boolean;
  /** people exist and this browser holds no session: the sign-in form, not the passphrase */
  login_required: boolean;
  /** no people yet: the passphrase session is invited to become the owner */
  claim_required: boolean;
  /** who this session belongs to; null for a passphrase-only session */
  user: User | null;
  /** the vault's recovery key: in the answer to the setup that made it and no other (D112) */
  recovery_key?: string | null;
  /** when that key was made, beside it: what its screen sends back to say it is saved, and
   *  what its file and printout say */
  recovery_key_made_at?: string | null;
  /** for an owner, when the vault's newest recovery key was made while nobody has said it is
   *  saved (D244): the window that showed it closed first. The gate asks about it. */
  recovery_key_unsaved?: string | null;
  /** Signed in without Saba Center: it could not be reached, and this person had signed in
   *  here through it within the last seven days (D115). */
  signed_in_offline: boolean;
  /** When those seven days end for this person. */
  offline_until: string | null;
  /** real facts about this connection — "Local" for loopback, never invented geo */
  client_ip: string;
  client_label: string;
  device: string;
};

export type ScreenLock = {
  pin_set: boolean;
  pin_set_at: string | null;
  locked: boolean;
};

// --- people ---------------------------------------------------------------------------

export type UserRole = "owner" | "admin" | "member";

/** One person, as every response carries them. No secret of any kind. */
export type User = {
  id: number;
  username: string;
  email: string;
  phone: string;
  full_name: string;
  role: UserRole;
  /** the resolved set — role plus grants. What the browser draws from; never what decides */
  permissions: string[];
  extra_permissions: string[];
  active: boolean;
  must_change_password: boolean;
  twofa_enrolled: boolean;
  avatar_at: string | null;
  login_count: number;
  failed_login_count: number;
  first_login_at: string | null;
  last_login_at: string | null;
  last_login_ip: string | null;
  last_failed_at: string | null;
  locked_until: string | null;
  password_changed_at: string | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  /** A label and nothing more — no permission, no scope (D60). Empty when unset. */
  team: string;
  /** The person's Saba MoBeLa account id, as the website last said it (D254); shown on My
   *  account. Null until the website has sent it. */
  website_account_id?: string | null;
};

export type ProfilePatch = {
  username?: string;
  email?: string;
  phone?: string;
  full_name?: string;
};

export type UserPatch = ProfilePatch & {
  team?: string;
  role?: UserRole;
  extra_permissions?: string[];
  active?: boolean;
};

export type UserQuery = {
  q?: string;
  role?: string;
  status?: string;
  team?: string;
  page?: number;
  page_size?: number;
};


export type PermissionInfo = {
  key: string;
  label: string;
  description: string;
  owner_only: boolean;
  roles: string[];
};

export type SessionInfo = {
  session_id: string;
  created_at: string;
  expires_at: string;
  ip: string;
  device: string;
  current: boolean;
};

export type LoginStatus = "success" | "failed" | "locked";

export type LoginEvent = {
  id: number;
  user_id: number | null;
  identifier: string;
  username: string;
  email: string;
  at: string;
  status: LoginStatus;
  reason: string | null;
  ip: string;
  user_agent: string;
  browser: string;
  os: string;
  device: string;
  session_id: string | null;
  logout_at: string | null;
  logout_reason: string | null;
};

export type RecentDevice = {
  browser: string;
  os: string;
  device: string;
  ip: string;
  first_seen: string;
  last_seen: string;
  count: number;
};

/** One calendar day (UTC) of a person's attempts. Every day in the window is present. */
export type DailyLogin = { day: string; success: number; failed: number; locked: number };

export type LoginStats = {
  user_id: number;
  username: string;
  total_success: number;
  total_failed: number;
  total_locked: number;
  failed_last_24h: number;
  success_last_7d: number;
  last_success_at: string | null;
  last_success_ip: string | null;
  last_success_device: string;
  last_failed_at: string | null;
  last_failed_reason: string | null;
  first_login_at: string | null;
  account_created_at: string;
  locked_until: string | null;
  recent_devices: RecentDevice[];
  /** the last thirty days, oldest first, zero days included */
  daily: DailyLogin[];
};

export type LoginActivity = { stats: LoginStats; recent: LoginEvent[]; sessions: SessionInfo[] };

/**
 * One operator-changeable setting.
 *
 * `source` is the honest field: `environment` means the code's default is still deciding this
 * one, `database` means it was changed here. There is no `.env` between the two (D101).
 */
export type SiteSetting = {
  key: string;
  /** `path` is a folder on the server's machine: `value` is the folder in use, as text, and
   *  the server proves it can be written before it accepts one. */
  kind: "bool" | "int" | "float" | "path";
  section: "safety" | "selling" | "prices" | "security" | "backup" | "workers";
  label: string;
  description: string;
  env_var: string;
  unit: string;
  minimum: number | null;
  maximum: number | null;
  /** Turning this one off removes a protection, so the UI confirms first. */
  danger_off: boolean;
  /** The change is acted on at the next start — by `start.bat`, for the Administrator switch. */
  restart_required: boolean;
  /** Only the owner may change it at all: the backup folder. The server refuses anyone else. */
  owner_only: boolean;
  value: boolean | number | string;
  default: boolean | number | string;
  source: "database" | "environment";
  updated_at: string | null;
  updated_by: string | null;
};

export type Health = {
  /** `ok` or `degraded` (review W6). It was always `ok`. The route answers 200 either way. */
  status: string;
  /** What is wrong, one sentence each, when `status` is `degraded`. */
  problems?: string[];
  version: string;
  safe_mode: boolean;
  vault_unlocked: boolean;
  data_dir: string;
  /** Where backup sets are written: data/backups, or another disk (TGSELL_BACKUPS_DIR). */
  backups_dir: string;
  /** Where the log is: `app.jsonl`, and in the installed app its service's console (D239). */
  logs_dir: string;
  accounts: number;
  /** Live stock right now — what the rail badges Inventory with. */
  sellable: number;
  open_quarantine: number;
  pending_tasks: number;
  worker_running: boolean;
  /** Why `worker_running` is false while the process is up: its claim has been failing
   *  continuously (§231). Empty when it is taking work. */
  worker_stall_reason?: string;
  /** Only true in a development instance routed at the in-memory Telegram. */
  telegram_fake: boolean;
  /** The scheduler's last tick (D61) — the fact; `worker_running` is this process's own task. */
  worker_heartbeat_at: string | null;
  schema_revision: string | null;
  db_size_bytes: number;
  disk_free_bytes: number;
  backups_count: number;
  last_backup_at: string | null;
};

/** `POST /system/logs/open-folder`: the folder Explorer was asked to show. One it could not
 *  show is the refusal `logs.folder_not_shown`, whose detail says why and where it is. */
export type LogFolder = {
  path: string;
};

/** One file of a backup set: the two encrypted artefacts (`database`, `vault`) and the `key`
 *  file that opens them without this machine's database. Names and sizes; never contents. */
export type BackupFile = { name: string; kind: string; bytes: number; at: string };

export type OnboardingStep = {
  key: "seller" | "proxy" | "import" | "verify" | "prices" | "live";
  done: boolean;
  count: number;
  pending?: number;
  age_seconds?: number | null;
  live_buyers?: number;
  /** The proxy step's: the proxy accounts connected, in the card's order. Either one finishes
   *  the step. */
  providers?: ("kookeey" | "nodemaven")[];
  /** The proxy step's: where kookeey's identity comes from — connected here or the process
   *  environment — and "app" for NodeMaven alone, which is only ever connected here; null with
   *  neither. */
  source?: "app" | "env" | null;
  to: string;
};

export type Onboarding = {
  steps: OnboardingStep[];
  complete: boolean;
  telegram_fake: boolean;
  /** When a Telegram account and a proxy account were first connected together here: the end of
   *  the guided setup, kept whatever is connected later (D243). */
  setup_done_at?: string | null;
};

export type Page<T> = { items: T[]; page: number; page_size: number; total: number };

/** The four fates set an account aside with a recorded disposition; the standing three move
 *  availability; `release` reverses either. Named so the drawer and the row menu agree. */

export type SidecarFile = {
  present: boolean;
  path: string | null;
  size: number | null;
  sha256: string | null;
  modified_at: string | null;
  error: string | null;
  keys: number;
  /** Keys the importer read into a column. */
  mapped: Record<string, unknown>;
  /** Keys the file carries that the app has never looked at. */
  extra: Record<string, unknown>;
  /** The subset of `extra` describing unfinished business — a 2FA timer, an SMS recovery. */
  pending: Record<string, unknown>;
};

export type SessionFile = {
  present: boolean;
  path: string | null;
  size: number | null;
  sha256: string | null;
  modified_at: string | null;
  error: string | null;
  dc_id: number | null;
  server_address: string | null;
  port: number | null;
  /** 256 means the credential is whole (**V2**). The bytes themselves never leave the server. */
  auth_key_bytes: number | null;
  schema_version: number | null;
  tables: Record<string, number>;
};

export type AccountFiles = {
  phone: string;
  directory: string;
  sidecar: SidecarFile;
  session: SessionFile;
};

export type AccountFate =
  | "frozen"
  | "banned"
  | "dead"
  | "deleted"
  /** Not gone, not yet: a 2FA reset timer or an SMS recovery still running. The one fate
   *  that is expected to end — the reason carries the date and Release puts it back. */
  | "waiting"
  /** The same account twice, or a number imported by mistake. */
  | "duplicate";
/** `refresh_exit`: give an unreachable account a fresh exit (a new IP in its own country, from
 *  its own provider — or, when that has none that carries Telegram there, from the other
 *  connected provider, D175) and re-verify it — a proved sign-in promotes it to sellable on
 *  its own.
 *
 *  `provider_exit`: give each account its *own* exit from a connected proxy account (NodeMaven,
 *  Kookeey) in its own country — tested before it is used, verified through after, queued one
 *  task per account. `set_exit` is the one-exit-for-all form.
 *
 *  `set_exit`, `end_sessions` and `scrub` are three of the registrator console's four
 *  per-account buttons over a whole selection: point them all at one typed exit line and
 *  prove it, sign every *other* device out of each, clear each back to what a fresh signup
 *  looks like. The console's fourth, *Sign out*, has no bulk form — here a sign-out **is**
 *  the sale and settlement is its one door. */
export type BulkActionKind =
  | "hold"
  | "release"
  | "quarantine"
  | "verify"
  | "refresh_exit"
  | "set_exit"
  | "provider_exit"
  | "end_sessions"
  | "scrub"
  | "reset_2fa"
  | "recover_frozen"
  | AccountFate;

export type AccountQuery = {
  availability?: string[];
  liveness?: string[];
  /** The fate a set-aside account carries — `frozen` · `banned` · `dead` · `deleted`. */
  disposition?: string[];
  /** Narrow to accounts with no disposition — the generic *Set aside* bucket. */
  undispositioned?: boolean;
  /** The **2FA Waiting** tab: `locked_2fa` **or** a `waiting` fate, the two halves of the
   *  cloud-password mechanism (**D59**). A server-side `or` — the two fields above are
   *  ANDed, so no combination of them can express it. */
  twofa_waiting?: boolean;
  /** Only the cloud-password-wall sessions — never signed in, unrecoverable (§240). Lets the
   *  operator isolate them from the genuinely-revoked numbers they sit beside in Dead. */
  twofa_wall?: boolean;
  /** Multi-select 2FA state: `none` · `stored` · `gap` · `wall`. */
  twofa?: string[];
  country?: string[];
  q?: string;
  stale?: boolean;
  has_2fa?: boolean;
  import_id?: number;
  /** Multi-select delivery batch ids. */
  import_ids?: number[];
  country_ambiguous?: boolean;
  /** Multi-select exit proxy health: `ok` · `degraded` · `dead` · `unknown` · `none`. */
  proxy_health?: string[];
  /** Multi-select exit proxy provider: `nodemaven` · `kookeey` · `other` · `none`. */
  proxy_provider?: string[];
  /** Multi-select registration outcome: `registered` · `adopted` · `2fa` · `2fa_workable` · `unknown`. */
  reg_outcome?: string[];
  /** `true` = has non-empty note; `false` = empty note. */
  has_notes?: boolean;
  /** Multi-select readiness status/blockers (`ready` or blocker key). */
  blocker?: string[];
  /** Multi-select buyer keys (Sold tab). */
  sold_to?: string[];
  /** Multi-select connected seller account names (Sold tab). */
  sold_by?: string[];
  /** Multi-select sale status (`verified` · `waiting` · `refused` · `blocked` · `unsigned_out`). */
  sale_status?: string[];
  /** Multi-select worth: a price tier (`tier_high` …) or the key of the buyer that pays it. */
  worth?: string[];
  /** Multi-select quote, paid price and buyer window (Sold tab), by the menu's own values. */
  sold_quoted?: string[];
  sold_price?: string[];
  sold_window?: string[];
  imported_from?: string;
  imported_to?: string;
  registered_from?: string;
  registered_to?: string;
  sold_from?: string;
  sold_until?: string;
  /** Only accounts that can be sold right now (true) or only those that cannot (false). */
  ready?: boolean;
  page?: number;
  page_size?: number;
  sort?: string;
};

export type FacetOption = {
  value: string;
  label: string;
  count: number;
};

export type AccountFacets = {
  total: number;
  countries: FacetOption[];
  availabilities: FacetOption[];
  dispositions: FacetOption[];
  liveness: FacetOption[];
  twofa: FacetOption[];
  proxy_health: FacetOption[];
  proxy_providers: FacetOption[];
  reg_outcomes: FacetOption[];
  imports: FacetOption[];
  blockers: FacetOption[];
  sold_to: FacetOption[];
  sold_by: FacetOption[];
  sale_status: FacetOption[];
  sold_quoted: FacetOption[];
  sold_price: FacetOption[];
  sold_window: FacetOption[];
  worth: FacetOption[];
  /** Of the whole list under these filters, not of one page of it. */
  ready_count: number;
  worth_cents: number;
  worth_stale_count: number;
  quoted_cents: number;
  paid_cents: number;
  fresh_count: number;
  stale_count: number;
  with_notes_count: number;
  without_notes_count: number;
};

export type AccountSummary = {
  phone: string;
  phone_masked: string;
  username: string;
  first_name: string;
  last_name: string;
  liveness: string;
  availability: string;
  country_iso: string | null;
  country_name: string | null;
  country_source: string;
  dial_code: string | null;
  twofa_present: boolean;
  twofa_password_stored: boolean;
  /** The registrator saved this session at the cloud-password wall and never signed in
   *  (§240). A password stands and **no reset can be asked for**, so the screen that offers
   *  one reads this first. */
  twofa_wall: boolean;
  proxy_id: number | null;
  proxy_health: string | null;
  proxy_host?: string | null;
  proxy_provider?: string | null;
  import_id: number | null;
  imported_at: string;
  register_time: string | null;
  /** How the number became an account, in the registrator's own word — `registered` (signed
   *  up fresh) · `adopted` (an account that already existed, taken over) · `2fa` ·
   *  `2fa_workable` · null where the delivery never said. Present on exactly the rows that
   *  carry a `register_time`. */
  reg_outcome: string | null;
  last_verified_at: string | null;
  verify_result: string | null;
  held_reason: string | null;
  /** Why a set-aside account was set aside — `frozen` · `banned` · `dead` · `deleted` — or
   *  null. Only ever set while `availability` is `quarantined`. */
  disposition: string | null;
  /** A Telegram client can be built for it — the sidecar carried an api_id and api_hash. False
   *  is a row nothing can dial, and the screens stop offering the acts that dial it (§258). */
  dialable: boolean;
  /** Why the server would refuse this number a new exit, in its own words; `null` when it would
   *  give one. *Try a fresh exit* and *Change proxy* are offered by it (`refuse_dial`). */
  new_exit_refused: string | null;
  is_stale: boolean;
  /** Server-derived: the seven readiness checks. sellable = in the pool; ready = sellable now. */
  ready: boolean;
  blocker: string | null;
  /** Authorizations besides ours at the last verification — what a buyer refuses to pay for.
   *  `null` is "nobody has looked", which is not the same as `0`. */
  other_sessions: number | null;
  /** When Telegram will let this account's own session sign the other devices out — a day after
   *  ours was created. `null` is "now, as far as we know" (D57). */
  sessions_endable_at: string | null;
  /** When our own session on this account was created, as Telegram lists it. */
  session_created_at: string | null;
  /** When a Waiting fate ends and the hourly sweep puts the account back. */
  waiting_until: string | null;
  /** What it waits for: `sessions` · `twofa_reset` · null for a date the operator typed. */
  waiting_kind: string | null;
  /** Telegram's own wait on this account (review T3): nothing that only dials it goes out before
   *  this, and its exit is not changed. Kept after it has passed, until Telegram answers the
   *  account again, so compare it with the clock before saying *waiting*. */
  flood_until: string | null;
  /** When the app asks Telegram about a stuck account again, by itself (D175): the end of its
   *  wait on the unreachable ladder; the hourly pass follows within the hour. Null when nothing
   *  asks by itself — not in a streak, its fourteen days over, not one the app dials, or *Fix
   *  stuck accounts automatically* switched off. `features/inventory/stuckWords.ts` reads it. */
  retry_at: string | null;
  /** The hand-sale holding this account, if one is open. An `offered` account is normally a run
   *  mid-conversation; this distinguishes a sale the operator started and has not finished, so
   *  the row can offer the way back into it. */
  hand_sale_offer_id: number | null;
  /** A *Clear all data* pass still open on this account — `queued` until the worker
   *  reaches it, `running` while it is on it, null otherwise. Minutes per number, two at a
   *  time; the Status cell says so and the note says what went afterwards (§237). */
  clearing: "queued" | "running" | null;
  /** The operator's own short note. Editable straight from the table. */
  notes: string | null;

  /* The sale that ended this account, when there is one. Absent on everything not sold.
     The row carried nothing about it, so `?availability=sold` showed twenty-six numbers under
     columns built for stock and not one fact about who bought them. */
  sold_at: string | null;
  /** The buyer's key. */
  sold_to: string | null;
  sold_price_cents: number | null;
  /** What the buyer advertised at the time — the other half of the money (D66). */
  sold_quoted_cents: number | null;
  /** The end of the window the buyer named; the Sold view counts it down like Sales does. */
  sold_deadline_at: string | null;
  /** The buyer confirmed without naming a figure. A zero that means *unknown*, not *nothing*. */
  sold_unpriced: boolean;
  /** `app` (a run), `manual` (by hand), `buyer_history` (read back from the buyer's chat). */
  sold_source: string | null;
  /** **What the buyer actually said about this number**, verbatim — its confirmation
   *  (`🎉 Congrats +14734059404 Add 0.60$`) or, once there is one, its refusal. The Source
   *  column draws a short form of it with the whole sentence on the hover. `null` where
   *  nothing was recorded; never a guess. */
  sold_said: string | null;
  sold_verified_at: string | null;
  sold_rejected_at: string | null;
  /** The buyer will not verify while our session is live — TG GET's "wait 24 hours". */
  sold_blocked_at: string | null;
  /** The offer behind the sale, so a row can act on it. `null` on a sale reconstructed from
   *  the buyer's own chat, which has no offer of ours. */
  sold_offer_id: number | null;
  /** Has the credential actually gone? A sold account still signed in is unfinished business:
   *  TG GET will not confirm the money while our session is live, which is what the Sold tab
   *  calls *blocked*. Defaults true, so a row with no offer never invites an action it cannot
   *  take. */
  sold_signed_out: boolean;
  /** For a **held** number: the open offer whose buyer sent its receipt and whose sign-out is
   *  still owed — an end-of-batch sign-out an emergency stop halted, or one that failed. It has
   *  no sale yet (the sign-out writes it), so without this the row could not be signed out
   *  (F1). `null` for a number the buyer never acknowledged. */
  owed_sign_out_offer_id?: number | null;
  /** The buyer's key, beside `owed_sign_out_offer_id`. */
  owed_sign_out_to?: string | null;
  /** Which of the operator's own connected accounts sold it — the accounts on `/profile`.
   *  The Sold view has no account picker, so the row is the only place this can be read.
   *  `null` where the offer names no seller: a sale reconstructed from a deleted account's
   *  chat, or one made by hand with nobody observed. Never filled in by guessing. */
  sold_by: string | null;
  /** That account's number, masked — so two accounts labelled the same stay apart. */
  sold_by_masked: string | null;
};

export type AccountEvent = {
  at: string;
  kind: string;
  from_state: string | null;
  to_state: string | null;
  actor: string;
  detail: Record<string, unknown> | null;
};

/** The chat-list snapshot the latest scan wrote. `unread` is the sum of every chat's own
 *  unread count and `unread_chats` is how many chats hold anything — the second is the one a
 *  person can act on, because the first is dominated by whatever supergroup someone was
 *  added to and never read (§198). */
export type DialogCounts = {
  private?: number;
  bots?: number;
  groups?: number;
  channels?: number;
  archived?: number;
  /** Every chat's unread count, added together. */
  unread?: number;
  /** How many chats hold anything unread — the one a person can act on. */
  unread_chats?: number;
  total?: number;
};

/** One other device signed in to an account. No secret in it. */
export type OtherDevice = {
  device: string;
  app: string;
  ip: string;
  country?: string;
  created_at?: string | null;
  active_at?: string | null;
};

/** One account the retry ladder has not reached Telegram for, with the evidence (§260). */
export type UnreachableAccount = {
  phone: string;
  phone_masked: string;
  country_iso: string | null;
  country_name: string | null;
  availability: string;
  /** The first dial of the streak — when Telegram last had a chance to answer and did not. */
  since: string;
  /** Dials through an exit that got no answer. A fresh exit that found none is not counted. */
  attempts: number;
  last_at: string | null;
  /** `host:port`, never the credential. */
  exit: string | null;
  exit_health: string | null;
};

export type WithABuyerAccount = {
  phone: string;
  phone_masked: string;
  country_iso: string | null;
  country_name: string | null;
  buyer: string;
  /** When the buyer got it: the sale, the receipt, or its own message. */
  at: string | null;
  why: string;
  /** What the row was read from. *Keep for sale* sends it back: the answer is about this alone. */
  evidence: string;
};

export type WithABuyerAnswer = { changed: string[]; skipped: { phone: string; reason: string }[] };

export type UnreachableProposal = {
  days: number;
  min_attempts: number;
  accounts: UnreachableAccount[];
};

export type AccountDetail = AccountSummary & {
  telegram_user_id: number | null;
  api_id: number | null;
  api_hash_present: boolean;
  device_fingerprint: Record<string, unknown>;
  has_photo: boolean;
  /** Null means nobody has looked yet, which is not the same as having no photo. */
  photo_at: string | null;
  dialogs: DialogCounts;
  dialogs_at: string | null;
  /** When this account was last cleared back to what a fresh signup looks like. An empty
   *  username on a cleared account is a fact about the clear, not a gap in the sidecar. */
  scrubbed_at: string | null;
  reg_outcome: string | null;
  reg_provider: string | null;
  sidecar_country: string | null;
  cost_cents: number | null;
  notes: string | null;
  vault_path: string;
  proxy: { id: number; kind: string; host: string; port: number; has_credentials: boolean; health: string; provider?: string } | null;
  /** The other devices at the last check, as the account's own Devices screen would list them. */
  other_sessions_detail: OtherDevice[];
  events: AccountEvent[];
};

/** The transports this app can dial an exit over. Telethon speaks all three. */
export type ExitKind = "socks5" | "socks4" | "http";

/** Where *Change proxy* points an account: a line typed in, or one of the saved proxies. */
export type ExitTarget = { line: string; kind: ExitKind } | { proxy_id: number };

/** The proxy accounts an exit can be composed from, one per account (`provider_exit`). */
export type ExitProviderKey = "nodemaven" | "kookeey";

/** `provider_exit`'s target: the connected proxy account each account's own exit comes from. */
export type ProviderTarget = { provider: ExitProviderKey };

/** One proxy account as *Change proxy → From a proxy account* offers it, and what moving the
 *  selection onto it would do. `usable: false` carries its `reason` in words — not connected,
 *  a locked vault, credentials missing — and is shown but cannot be chosen. */
export type ExitProvider = {
  key: ExitProviderKey;
  name: string;
  connected: boolean;
  usable: boolean;
  reason: string | null;
  /** `http://gate.nodemaven.com:8080` — where its exits dial. */
  gateway: string;
  /** Accounts in inventory dialling through it now. */
  accounts: number;
  /** Of the accounts asked about: how many would move onto it… */
  movable: number;
  /** …and why the rest would not, counted (`already on it` · `sold` · `no country` · …). */
  skipped: Record<string, number>;
  /** The operator's default proxy account — what the dialog opens on when two are usable. */
  is_default?: boolean;
};

export type ExitProvidersPreview = {
  providers: ExitProvider[];
  /** The accounts asked about, by the provider they dial through now (`none` for no exit). */
  on: Record<string, number>;
};

/** What the account dials through after the operator typed a line, and what was queued to
 *  prove it. `proxy: null` is an account with no exit at all — reached from this machine. */
export type AccountExit = {
  phone: string;
  proxy: { id: number; kind: string; host: string; port: number; has_credentials: boolean; health: string } | null;
  verify_task_id: number | null;
  detail: string;
};

export type AccountStats = {
  total: number;
  by_availability: Record<string, number>;
  /** The other axis — `alive` · `unknown` · `dead` · `banned`. Never mix it with
   *  `by_availability`: a liveness value read from that map is always zero. */
  by_liveness: Record<string, number>;
  /** The fate of set-aside stock — `frozen` · `banned` · `dead` · `deleted`. A breakdown
   *  within `quarantined`; the generic *Set aside* count is `quarantined` minus their sum. */
  by_disposition: Record<string, number>;
  /** Sellable *and* unblocked today. `sellable` is stored state; this is what can be sold. */
  ready: number;
  by_country: Record<string, number>;
  twofa_gap: number;
  /** Cloud-password-wall sessions: saved at the wall, never signed in (§240). Land in 2FA Waiting
   *  (todo.md §3), not Dead; no reset is possible from inside the app, so unrecoverable here. The
   *  *never signed in* pill and filter use this. */
  twofa_wall: number;
  stale: number;
  country_ambiguous: number;
  /** Accounts whose last dial never reached Telegram, across the whole inventory — not the
   *  page in view. The header's *Fresh exit* acts on all of them. */
  unreachable: number;
  /** Connected Telegram accounts that could carry an offer right now. Zero means every
   *  `ready` account above is ready for nobody. */
  sellers_ready: number;
  open_quarantine: number;
  imports: number;
};

/** What a bulk click did. A skip names its number and why; one refused by rule carries the
 *  refusal's `code` — `account.in_a_sale`, `account.with_a_buyer`, … — and a release a person
 *  has to answer carries who may have the number and the offer that says so (2026-11-18). */
export type BulkResult = {
  action: string;
  changed: number;
  skipped: { phone: string; reason: string; code?: string; buyer?: string; offer_id?: number }[];
};

/** Live per-item import progress, written by the worker into `Task.result.progress`
 *  while the import runs, then replaced by the final result on completion. */
/** What *Stop importing* stopped (`POST /imports/{id}/stop`). */
export type ImportStop = {
  import_id: number;
  /** A live copy was cancelled: it stops after the pair it is on, and no scan follows it. */
  copy_stopped: boolean;
  /** Dials withdrawn before they ran. */
  stopped: number;
  /** Dials already in flight, which finish and record their verdict. */
  finishing: number;
  /** Exit checks queued by this import and withdrawn. */
  exit_checks: number;
  /** Whose files the import was reading (review I4): `folder` — the operator's own, left
   *  untouched · `delivery` — an archive sent to the app, kept and put back on its card to be
   *  accepted again · `archive` — a `.zip` of the operator's that the app unpacked. */
  source: "folder" | "delivery" | "archive";
};

export type ImportProgress = {
  status: string;
  /** The run row this task writes — so a stopped copy can offer to scan what it took in. */
  import_id?: number | null;
  total: number;
  processed: number;
  imported: number;
  duplicate: number;
  quarantined: number;
  failed: number;
  percentage: number;
  /** The number of the pair just finished, masked. Empty before the first one lands. */
  current: string;
  /** What happened to it: imported · duplicate · quarantined · resolved. */
  current_outcome: string;
};

export type Task = {
  id: number;
  kind: string;
  state: string;
  attempts: number;
  last_error: string | null;
  /** Never carries a login code. The reader reports `code_available`; the code itself is held in
   *  memory server-side and fetched once via `revealLoginCode` — a task result is written to the
   *  database and served by GET, which is no place for one. */
  result: ({ import_id?: number; progress?: ImportProgress; code_available?: boolean; source?: string; waited_s?: number; detail?: string } & Record<string, unknown>) | null;
  created_at: string;
  updated_at: string;
  /** When the try in hand, or the last one, began (review W6). Null until first claimed. */
  started_at?: string | null;
  /** When that try ended. Null while it runs, and for a try lost with the app. */
  finished_at?: string | null;
  /** Set when a person accepted that a dead task will not run — by *Dismiss*, or by withdrawing
   *  it on purpose. The state stays `dead`. */
  acknowledged_at?: string | null;
};

/** One row of `GET /tasks:dead`. */
export type DeadTask = {
  id: number;
  kind: string;
  /** The number it was about, where it was about one. */
  phone: string | null;
  /** The number, or an import's folder. */
  about: string | null;
  last_error: string | null;
  attempts: number;
  gave_up_at: string;
  /** Whether `retryTask` will queue it again (an import or a chat scan). */
  retryable: boolean;
};

export type TwofaRecoveryBatchItem = {
  account_id: number | null;
  phone_masked: string;
  status: string;
  reason: string | null;
  task_id: number | null;
  task_state: string | null;
  waiting_until: string | null;
};

export type TwofaRecoveryBatch = {
  batch_id: string;
  state: string;
  created_by: string;
  created_at: string;
  expires_at: string;
  confirmed_at: string | null;
  total: number;
  eligible_count: number;
  already_active_count: number;
  blocked_count: number;
  queued_count: number;
  running_count: number;
  waiting_count: number;
  completed_count: number;
  failed_count: number;
  restricted_count: number;
  skipped_count: number;
  items: TwofaRecoveryBatchItem[];
};

/** A hand-sale held on the server rather than in a browser tab: the account is `offered` for
 *  as long as the drawer is open, so a run cannot take it and a reload resumes the same sale. */
export type ManualSaleReservation = {
  offer_id: number;
  phone: string;
  buyer: string | null;
  stage: string | null;
  /** When the sale reached that stage. For `submitting_number` this is the hand-over — the
   *  moment the number was copied — which is what the watch's clock runs from. */
  stage_at: string | null;
  started_at: string | null;
  availability: string;
  /** D57 — whether the account is ours alone, and what is being done about it. */
  other_sessions: number | null;
  sessions_endable_at: string | null;
  possession_task_id: number | null;
  possession_task_state: string | null;
  possession: {
    ended?: number;
    others_after?: number;
    alone?: boolean;
    too_young_until?: string | null;
    /** The task ran after the number had gone to a buyer and ended nothing (`detail` says
     *  who has it): after a hand-over the buyer's own sign-in is one of the other devices. */
    left_alone?: boolean;
    detail?: string;
  } | null;
};

export type ManualSalePreview = {
  buyer: string;
  display_name: string;
  buyer_handle: string;
  entry_hint: string;
  /** Could this be sold right now? Not a blocker — recording never dials — but the ritual
   *  hands the number to a buyer before it touches Telegram, so it belongs before step 1. */
  ready: boolean;
  readiness_blocker: string | null;
  readiness_checks: ReadinessCheck[];
  phone: string;
  phone_masked: string;
  country_iso: string | null;
  country_name: string | null;
  suggested_price_cents: number | null;
  price_age_seconds: number | null;
  requires_sign_out: boolean;
  verification_seconds: number | null;
  can_sign_out_now: boolean;
  sign_out_blockers: string[];
  twofa_present: boolean;
  twofa_password_stored: boolean;
  other_sessions: number | null;
  sessions_endable_at: string | null;
  sole_possession_policy: boolean;
  shared_allowed: boolean;
  warnings: string[];
  blockers: string[];
  confirm_token: string | null;
  confirmation_phrase: string | null;
  confirm_expires_at: string | null;
};

export type ManualSaleResult = {
  offer_id: number;
  sale_id: number;
  availability: string;
  sign_out_task_id: number | null;
  /** This POST named an offer that had already sold: nothing was written, and what came back
   *  is the original sale. */
  replayed: boolean;
};

/** What an exit answered when the preview dialled Telegram through it. `tcp_only` is the
 *  sweep's alone: the vault was locked, so only reachability could be tested. */
export type ProxyCode =
  | "ok"
  | "reachable"
  // The exit opens a connection, and Telegram does not answer through it.
  | "no_telegram"
  | "auth_failed"
  | "refused"
  | "unreachable"
  | "dns_failed"
  | "no_proxy"
  | "unsupported"
  | "tcp_only"
  // The password is a provider's placeholder and no account for it is connected here: not
  // dialled (bugs.md, 2026-11-18).
  | "not_connected"
  | "quota_exhausted"
  // The NodeMaven probe's own words (services/proxy_provider.try_nodemaven).
  | "no_key"
  // The API key is good; the gateway itself did not answer the test dial.
  | "api_only"
  | "http_error"
  | "connection_failed";

export type ImportPreviewItem = {
  stem: string;
  phone_masked: string;
  status:
    | "new"
    | "duplicate"
    | "reimport"
    | "resolves_orphan"
    | "orphan"
    | "two_numbers"
    | "unreadable"
    | "incomplete"
    | "legacy";
  detail: string;
  country_iso: string | null;
  country_name: string | null;
  existing_availability: string | null;
  /** Sidecar fields without which the pair could never be dialled. Non-empty ⇒ `incomplete`. */
  missing_required: string[];
  /** Survivable gaps — no proxy, no user id, no fingerprint. Shown, never blocking. */
  missing_recommended: string[];
  /** `host:port` only. The credentials are never sent to the browser. */
  proxy_label: string | null;
  proxy_code: ProxyCode | null;
  proxy_detail: string | null;
  proxy_provider?: string | null;
  /** The registrator's own date, ISO-8601: when its reset completes (`timer`), else when it
   *  expects to claim the number again. */
  twofa_reset_at: string | null;
  /** The sidecar's word on a cloud password: `held` (it carries the password — verified and
   *  sellable as it is), `protected` (a password stands and was not handed over), `wall`
   *  (the registrator saved the session at the password wall and never signed in, §240),
   *  `timer` (that wall with the registrator's own reset running from it — parked the same
   *  way, with the registrator's date) — protected, wall and timer go straight to 2FA Waiting
   *  at import, without being dialled (todo.md §3) — `reregister` (the registrator's reset is
   *  complete: the number is free to register again and this session is deauthorised; it
   *  dials dead and the fresh pair re-imports over it) — or null. Never the password itself. */
  twofa_state: "held" | "protected" | "wall" | "timer" | "reregister" | null;
};

/** What *Scan again* queued. An account still waiting for its check is not asked twice. */
export type ImportRescan = {
  verify_queued: number;
  already_queued: number;
  proxy_check: number;
};

export type ImportPreview = {
  source_path: string;
  found: number;
  new: number;
  duplicates: number;
  resolves_orphans: number;
  orphans: number;
  unreadable: number;
  /** Readable sidecars too thin to dial — they would be quarantined, not imported. */
  incomplete: number;
  /** Pairs whose file name says one number and whose `.json` another — held aside. */
  two_numbers: number;
  /** Pairs whose exit did not answer, or rejected our credentials, when probed. */
  proxy_failing: number;
  /** New pairs that arrive with their cloud password. */
  twofa_held: number;
  /** New pairs marked password-protected without the password — each spends about a week in
   *  2FA Waiting after verification, on its own (D84). */
  twofa_protected: number;
  /** New pairs the registrator saved at the cloud-password wall — never signed in. They import
   *  for the record, Telegram refuses them, and the Dead row says why (§240). */
  twofa_wall: number;
  /** New pairs the registrator started Telegram's reset on from the wall: parked in 2FA
   *  Waiting undialled like the wall, with the registrator's date — its to re-register then. */
  twofa_timer: number;
  /** New pairs whose reset the registrator has completed: the number is free to register
   *  again and the session is deauthorised — it dials dead; the fresh pair re-imports. */
  twofa_reregister: number;
  legacy: number;
  /** How many distinct exits the folder's pairs dial through, and how many of them the
   *  pre-scan dialled: all of them up to 48, a sample spread across the folder beyond that
   *  (D264). Every exit is checked by the health scan after the import. */
  exits?: number;
  exits_tried?: number;
  by_country: Record<string, number>;
  warnings: string[];
  /** At most 1,000 rows, those that need a person first (D264). The counts above are of the
   *  whole folder; `items_left_out` says how many rows are not here. */
  items: ImportPreviewItem[];
  items_left_out?: number;
};

/** A pre-scan that was asked for (D264): how far it is, and its answer once it has one. */
export type Prescan = {
  id: string;
  source_path: string;
  /** `waiting` (another folder is being read) · `reading` · `exits` (the pairs are read, the
   *  exits are being tried) · `done` · `failed` (also one that was given up). */
  stage: "waiting" | "reading" | "exits" | "done" | "failed";
  /** Pairs read, and pairs in the folder. `total` is 0 until the folder is listed. */
  done: number;
  total: number;
  error: string | null;
  preview: ImportPreview | null;
};

/** What `startImports` answers: one line a folder, in the order given. */
export type ImportBatch = {
  queued: number;
  refused: number;
  items: {
    /** As it was typed. */
    source_path: string;
    /** The import queued for it — or the one already queued or running for the same folder. */
    task: Task | null;
    already_queued: boolean;
    /** Why this folder was not queued, in words. */
    error: string | null;
  }[];
};

/** Whether an account could be sold right now, and if not, the first thing to fix. */
export type ReadinessCheck = { key: string; label: string; ok: boolean; detail: string };

export type Readiness = {
  phone_masked: string;
  ready: boolean;
  /** Key of the *first* failed check — later ones are often consequences of it. */
  blocker: string | null;
  best_buyer: string | null;
  best_price_cents: number | null;
  checks: ReadinessCheck[];
};

export type ReadinessSummary = {
  total: number;
  ready: number;
  /** Offered or sold — not ready, and not a problem either. */
  in_flight: number;
  /** Set aside under a fate — dead, banned, frozen, deleted, duplicate, waiting. Not a blocker:
   *  nothing to fix (§243). */
  set_aside: number;
  /** Accounts per *first* blocker. Counting every failure would hide that one fix clears many. */
  blockers: Record<string, number>;
  revenue_cents: number;
};

export type ImportExit = {
  id: number;
  host: string;
  port: number;
  kind: string;
  health: string;
  last_check_at: string | null;
  accounts: number;
  /** How many exits this row stands for: all those at this endpoint with the same health and
   *  the same reason (D264). Absent in an answer from before the rows were grouped, where a
   *  row was one exit. */
  credentials?: number;
  /** ISO codes of the accounts dialling through this exit — the only thing that tells two
   *  rows apart when a provider hides the country inside the credential. */
  countries: string[];
  code: string | null;
  detail: string;
};

export type ImportScan = {
  import_id: number;
  /** Accounts taken into custody, including any Telegram has since refused (D41). */
  total: number;
  checked: number;
  pending: number;
  /** Being re-dialled through a fresh exit right now (D43). Their last verdict was
   *  `unreachable` — a network fact — and it is being superseded, not reported. Counted
   *  inside `pending`, so the scan is not "done" while one is running. */
  retrying: number;
  /** Still inventory. */
  admitted: number;
  /** Refused by Telegram, so not sellable stock (D41) — and since **D69** still rows: set
   *  aside as dead or banned, with Telegram's own sentence on them and the pair in the vault. */
  rejected: number;
  sellable: number;
  outcomes: Record<string, number>;
  proxies: ImportExit[];
  duplicates: number;
  quarantined: number;
  /** Pairs the registrator saved at the cloud-password wall — never signed in (§240). Inside
   *  `rejected` once Telegram has answered; named so the verdict can say so. */
  twofa_wall: number;
  /** Accounts another device is signed in to as well, by their last check. */
  shared: number;
  /** Dials withdrawn by *Stop importing* before they ran — neither checked nor waiting. */
  stopped: number;
  /** Where the imported accounts ended up — the verdict, not the raw verify outcomes. */
  availability: Record<string, number>;
  /** In Inventory's *2FA Waiting* tab, by that tab's own rule. */
  twofa_waiting: number;
  /** Of those, the ones whose seven-day reset is running or will be asked for. */
  twofa_reset: number;
  readiness: ReadinessSummary | null;
  /** True when the operator imported with verify_after=false — nothing was queued. */
  verification_skipped: boolean;
  done: boolean;
};

export type ConversationScan = {
  id: number;
  account_id: number;
  /** Set instead of `account_id` when the chats are a connected (selling) account's. */
  seller_account_id?: number | null;
  status: string;
  total_conversations: number;
  person_count: number;
  bot_count: number;
  group_count: number;
  supergroup_count: number;
  channel_count: number;
  unknown_count: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type AccountConversation = {
  id: number;
  account_id: number;
  /** Set instead of `account_id` when the chats are a connected (selling) account's. */
  seller_account_id?: number | null;
  scan_id: number;
  external_conversation_id: number | null;
  conversation_type: string;
  title: string;
  username: string;
  is_archived: boolean;
  is_pinned: boolean;
  last_activity_at: string | null;
  /** Groups and channels; null for people and bots. */
  member_count: number | null;
  /** At scan time. */
  unread_count: number | null;
  /** The rest of what the scan read — names, standing flags, shape, presence, the dialog's
   *  own state — keyed like the server's `DialogDetails` plus `verified`. Null for rows
   *  stored before the scan kept it. Never message content. */
  details: ConversationDetails | null;
};

export type ConversationDetails = {
  first_name?: string;
  last_name?: string;
  phone?: string;
  is_contact?: boolean;
  is_mutual_contact?: boolean;
  is_premium?: boolean;
  is_deleted?: boolean;
  is_support?: boolean;
  /** `online` · `recently` · `within_week` · `within_month` · an ISO moment · "" */
  last_seen?: string;
  scam?: boolean;
  fake?: boolean;
  restricted?: boolean;
  restriction_reason?: string;
  has_photo?: boolean;
  /** `basic` · `supergroup` · `forum` · `gigagroup` · `broadcast`; "" for a person or bot. */
  chat_kind?: string;
  is_creator?: boolean;
  is_admin?: boolean;
  has_left?: boolean;
  joined_at?: string | null;
  has_linked_chat?: boolean;
  protected_content?: boolean;
  slow_mode?: boolean;
  is_deactivated?: boolean;
  mute_until?: string | null;
  unread_mentions?: number | null;
  unread_reactions?: number | null;
  last_message_id?: number | null;
  last_message_outgoing?: boolean | null;
  has_draft?: boolean;
  verified?: boolean;
};

/** The file shapes `sellerConversationsExportUrl` serves. */
export type ConversationExportFormat = "xlsx" | "csv" | "json";

/** The file shapes `sellerConversationExportUrl` — one chat's history — serves. */
export type ChatExportFormat = "txt" | "json";

/** One message, read live from Telegram. Never stored — see `sellerConversationMessages`. */
export type ChatMessage = {
  id: number;
  at: string;
  outgoing: boolean;
  sender: string;
  text: string;
  media: "" | "photo" | "video" | "video_note" | "voice" | "audio" | "sticker" | "file" | "contact" | "location" | "poll" | "other";
  media_label: string;
  service: boolean;
  reply_to: number | null;
  edited: boolean;
};

export type ConversationRead = {
  conversation_id: number;
  title: string;
  /** Newest first. */
  items: ChatMessage[];
  has_more: boolean;
};

export type ActiveImport = {
  /** The run row, or null for an import still queued: the row is created when the worker
   *  starts the task, so a task waiting behind other work, for the vault, or with the worker
   *  down has none yet. `task_id` is what to poll in that case. */
  import_id: number | null;
  source_path: string;
  /** When the run started — or, for a queued task, when it was queued. */
  started_at: string;
  /** running · queued · starting — the last two for a task with no run row yet. */
  status: string;
  task_id: number | null;
  task_state: string | null;
  /** How far the copy is, where a task is running it: pairs counted, and pairs in the folder.
   *  The queue of several folders is drawn from this one answer (D264). */
  processed?: number | null;
  total?: number | null;
};

/** A folder the operator can pick instead of typing its path (§237). Found beside the
 *  deliveries already imported; `imported_as` marks one already taken in rather than hiding
 *  it, because re-importing after files were added is the normal way to work. */
export type DeliveryFolder = {
  path: string;
  name: string;
  parent: string;
  modified_at: string;
  /** `.session` files at the folder's top level. */
  pairs: number;
  imported_as: number | null;
  imported_at: string | null;
};

export type ImportSummary = {
  id: number;
  /** The ID a person reads (D270); `components/batchId.ts` makes the same one where only the row's number is known. */
  batch_id: number;
  source_path: string;
  started_at: string;
  finished_at: string | null;
  found_pairs: number;
  imported: number;
  duplicates_skipped: number;
  quarantined: number;
  orphans_resolved: number;
  operator_note: string | null;
  /** running · completed · failed · cancelled — the import's own lifecycle. */
  status: string;
  /** Why it is not `completed`, sanitized to one line. A cancelled run reads "cancelled by
   *  operator" the moment the button is pressed and "cancelled by the operator after N of M
   *  pairs" once the importer has stopped at the next pair; `cancelledAfter` in the imports
   *  vocabulary reads the numbers out. Null on a run that finished. */
  error: string | null;
  /** Accounts Telegram accepted and that are still in inventory, counted now. `imported` is
   *  what the import did; this is what it was allowed to keep, and they can differ entirely. */
  admitted: number;
  /** Distinct numbers from this import sitting in quarantine now — unreadable when copied, or
   *  refused by Telegram afterwards. `quarantined` only ever knew about the first kind. */
  refused: number;
  /** Of `refused`, the sessions the registrator had saved at the cloud-password wall — never
   *  signed in (§240). A fault the delivery arrived with, not one Telegram found. */
  twofa_wall: number;
  /** Where the accounts this import added are on their way to the hub (D235). Null when it
   *  has nothing to send: it added none, they came from the hub, or sending is off. */
  hub?: HubUpload | null;
};

/** An import's upload to the hub, from a team member's desktop (D235). */
export type HubUpload = {
  state: "waiting" | "sent" | "done" | "parked";
  attempts: number;
  next_try_at: string | null;
  error: string | null;
  to_send: number;
  accounts: { accepted: number; duplicate: number; rejected: number; quarantined: number } | null;
  sent_at: string | null;
};

export type ImportReport = {
  import_id: number;
  /** The ID a person reads (D270). */
  batch_id: number;
  source_path: string;
  found: number;
  imported: number;
  duplicates_skipped: number;
  quarantined: number;
  orphans_resolved: number;
  duration_ms: number;
  by_country: Record<string, number>;
  warnings: string[];
  /** At most a thousand rows (D264), those that need a person first. */
  items: { phone_masked: string; outcome: string; detail: string | null; country_iso: string | null }[];
  /** Rows of the import that `items` does not carry; the spreadsheet has every one. */
  items_left_out?: number;
  reconciles: boolean;
  /** running · completed · failed — drives the report modal's headline. */
  status: string;
  /** Sanitized fatal-failure message, when status is "failed". */
  error: string | null;
};

export type QuarantineItem = {
  id: number;
  reason: string;
  phone_masked: string | null;
  filename: string;
  note: string | null;
  created_at: string;
  resolved_at: string | null;
  import_id: number | null;
};

// --- P2-P4 types -------------------------------------------------------------

export type BuyerTemplate = {
  key: string;
  name: string;
  description: string;
  transport: string;
  commands: Record<string, string>;
  requires_sign_out: boolean;
  verification_seconds: number | null;
};

export type BuyerCreateInput = {
  key: string;
  display_name: string;
  bot_handle: string;
  short_name?: string | null;
  transport?: "bot_chat" | "mini_app";
  template_key?: string | null;
  commands?: Record<string, string>;
  dialogue?: Array<Record<string, unknown>> | null;
  requires_sign_out?: boolean;
  requires_2fa_password?: boolean;
  verification_seconds?: number | null;
  notes?: string;
  channel?: string;
  channel_title?: string;
  channel_peer_id?: number | null;
  channel_handle?: string;
  active?: boolean;
};

export type BuyerHealthCheck = {
  key: string;
  display_name: string;
  bot_handle: string;
  peer_id: number | null;
  peer_pinned: boolean;
  peer_pinned_at: string | null;
  connected: boolean;
  reachable_accounts_count: number;
  reachable_accounts: string[];
  last_message_at: string | null;
  last_price_update_at: string | null;
  status: "healthy" | "unpinned" | "unreachable";
  message: string;
};

export type BuyerSummary = {
  key: string;
  display_name: string;
  /** The buyer where there is no room for `display_name` — Inventory's *Best buyer* cell sits
   *  under a price in a hundred-pixel column. `null` means there is no short form; draw the
   *  display name. */
  short_name: string | null;
  bot_handle: string;
  peer_id: number | null;
  peer_pinned_at: string | null;
  transport: string;
  commands: Record<string, string>;
  active: boolean;
  live_runs_enabled: boolean;
  requires_sign_out: boolean;
  requires_2fa_password: boolean;
  supports_automated_settlement: boolean;
  verification_seconds: number | null;
  notes: string | null;
  /** Every sale ever recorded with this buyer, through any connected account — including
   *  ones since deleted, whose sales stay on the books by design. */
  sales_count: number;
  revenue_cents: number;
  revenue_display: string;
  offers_count: number;
  /** Only what was earned through an account this app still holds. */
  sales_count_here: number;
  revenue_cents_here: number;
  revenue_display_here: string;
  offers_count_here: number;
  their_balance_cents: number | null;
  their_account_id: number | null;
  their_sold_count: number | null;
  their_unverified_count: number | null;
  their_rank: string | null;
  their_balance_at: string | null;
  /** The buyer's books per connected account — one per account that has read it. The `their_*`
   *  fields above are the newest across all accounts (the "every account" view). */
  their_books: BuyerBook[];
  /** our sales and offers with this buyer, per account they went through (`phone: null` = none) */
  sales_by_account: BuyerSalesByAccount[];
  /** Connected accounts proven to reach this buyer. Empty means no scan has proved a route. */
  sources: BuyerSource[];
  /** Sales this buyer refused after the hand-over — counted in `sales_count`, void in money
   *  terms (D62). */
  refused_count: number;
  refused_cents: number;
  /** The last twenty-four hours of this buyer's bot, from the record (D63). */
  lately_messages: number;
  lately_received: number;
  lately_sold: number;
  lately_refused: number;
  last_message_at: string | null;
  price_countries: number;
  best_price_cents: number | null;
  prices_observed_at: string | null;
  /** The buyer's price feeds. A followed channel that is already here is shown as attached
   *  by the picker rather than offered again. */
  channels: BuyerChannel[];
};

/** The buyer's own books for one connected account. A buyer keeps a separate account per
 *  operator Telegram, so id and balance differ by which account asked. */
export type BuyerSalesByAccount = {
  phone: string | null;
  phone_masked: string | null;
  label: string;
  authorized: boolean;
  is_default: boolean;
  sales: number;
  revenue_cents: number;
  revenue_display: string;
  offers: number;
};

export type BuyerBook = {
  seller_phone: string | null;
  seller_label: string | null;
  account_id: number | null;
  balance_cents: number | null;
  sold_count: number | null;
  unverified_count: number | null;
  rank: string | null;
  fetched_at: string | null;
};

/** One connected Telegram account that can reach a buyer — derived from a real scan. */
export type BuyerSource = {
  phone: string;
  phone_masked: string;
  label: string;
  username: string | null;
  has_photo: boolean;
  photo_at: string | null;
  authorized: boolean;
  active: boolean;
  seen_at: string | null;
};

/** One of a buyer's price feeds — a channel pinned by id, never by link. */
export type BuyerChannel = {
  id: number;
  peer_id: number | null;
  title: string;
  username: string | null;
  active: boolean;
  last_post_at: string | null;
  /** Posts on record for this channel. */
  posts: number;
};

export type TaskState = {
  id: number;
  kind: string;
  state: string;
  error: string | null;
  /** What an ended task did, from its own report; `null` while it waits or runs. A task that
   *  ended *done* may have declined, or met a problem with every buyer it asked (S2). */
  outcome: "ok" | "partial" | "skipped" | "failed" | null;
  /** Why it was skipped or failed, its first problem, or what an `ok` one found. */
  note: string | null;
  problems: number;
  /** While it runs: how far a pass that asks each buyer has got, and which it is on (S5). */
  progress: { done: number; total: number; current: string } | null;
  /** While it runs: how long this try has run, in seconds, by the server's clock. */
  running_s: number | null;
};
export type FirstSync = {
  tasks: TaskState[];
  /** When it was last asked for, the start or a *Try again*; only `latestFirstSync` says it. */
  requested_at: string | null;
};

export type PriceRow = {
  buyer: string;
  country_iso: string;
  country_name: string | null;
  dial_code: string | null;
  price_cents: number;
  capacity: string;
  source: string;
  observed_at: string;
  raw_line: string | null;
  /** How many the buyer still wants, when the list says so. `null` is "not published",
   *  which is not the same as none wanted. */
  qty_wanted: number | null;
  /** `"operator"` when you shut this country for this buyer (§242): the price stays on record,
   *  no run offers it, and the hourly sync cannot reopen it. `null` otherwise. */
  closed_by: string | null;
  /** When the buyer stopped publishing this country. Sent only with `include_delisted`; a row
   *  carrying it is not a price a run can route to. */
  delisted_at?: string | null;
};

/** One buyer × country the operator has shut, or just reopened. */
export type BuyerCountry = {
  buyer: string;
  country_iso: string;
  closed_by: string | null;
  note: string | null;
  since: string | null;
};

export type PricePoint = { at: string; price_cents: number; source: string };

/** One buyer's price for one country as change points; the last point is the present. */
export type PriceSeries = {
  buyer: string;
  display_name: string;
  current_cents: number | null;
  first_cents: number | null;
  change_cents: number | null;
  changed_at: string | null;
  points: PricePoint[];
};

export type SalePoint = {
  at: string;
  buyer: string;
  price_cents: number;
  quoted_price_cents: number | null;
  verified: boolean;
};

export type PriceHistory = {
  country_iso: string;
  country_name: string | null;
  days: number;
  since: string;
  series: PriceSeries[];
  /** What we were actually paid there in the window — dots on the same axis. */
  sales: SalePoint[];
};

/** One beat of the pulse strip: a buyer moved a country's price (§169). */
export type PriceMove = {
  buyer: string;
  display_name: string;
  country_iso: string;
  country_name: string | null;
  from_cents: number;
  to_cents: number;
  at: string;
  direction: "up" | "down";
  source: string;
};

export type PriceChange = {
  buyer: string;
  country_iso: string;
  from_cents: number;
  to_cents: number;
  at: string;
  direction: "up" | "down";
};

export type PriceSync = {
  asked: string[];
  listened: string[];
  parsed: number;
  updated: number;
  unreadable: number;
  skipped: string[];
  errors: string[];
};

/** The synchronisation state of a connected account, derived server-side from four facts. */
export type SellerState = "connected" | "paused" | "needs_reconnect" | "cooldown" | "error";
export type SellerHealth = "healthy" | "paused" | "failing" | "never";
export type SellerRole = "prices" | "offers" | "both";

/** One of the operator's own Telegram accounts — the ones the app sells *from*. */
export type SellerRow = {
  phone: string;
  phone_masked: string;
  label: string;
  username: string;
  telegram_user_id: number | null;
  authorized: boolean;
  active: boolean;
  role: SellerRole;
  /**
   * The account the app speaks through when nothing else is named — prices, buyer books, and
   * any run started without picking one. Ordering, not permission: a paused default is
   * skipped like any other and the rest follow it as failover.
   */
  is_default: boolean;
  /** The one word the card's pill shows. */
  state: SellerState;
  state_detail: string;
  last_check_at: string | null;
  next_sync_at: string | null;
  sync_health: SellerHealth;
  last_error: string | null;
  cooldown_until: string | null;
  has_photo: boolean;
  photo_at: string | null;
  dialogs: DialogCounts;
  conversations: number;
  bots: number;
  groups: number;
  channels: number;
  created_at: string;
  /** The buyers this account has an observed route to — its scan saw the buyer's bot. */
  buyers_reached: SellerReach[];
  /** Buyer-bot messages on record for this account. */
  history_messages: number;
  /** Price-channel posts on record from the channels this account follows. */
  history_posts: number;
  history_synced_at: string | null;
  /** Mirrored live balance with buyer bots credited to this connected account */
  total_balance_cents?: number;
  buyer_balances?: {
    buyer_key: string;
    buyer_name: string;
    balance_cents: number;
    account_id?: number | null;
    fetched_at?: string | null;
  }[];
};

/** What deleting a connected account removed, and where its session file went. */
export type SellerDeleted = {
  deleted: string;
  /** `conversations` · `scans` · `buyer_messages` · `buyer_books` · `sync_runs` · `tasks` */
  removed: Record<string, number>;
  session_file: "quarantined" | "absent" | "left_in_place";
};

/** A buyer one connected account can reach, and how many of its price feeds it follows. */
export type SellerReach = {
  key: string;
  display_name: string;
  bot_handle: string;
  active: boolean;
  price_feeds: number;
};

/** One message between a connected account and a buyer's bot, on record. */
export type BuyerMessageRow = {
  id: number;
  buyer_key: string;
  buyer_name: string;
  peer_id: number;
  message_id: number;
  sent_at: string;
  outgoing: boolean;
  text: string;
  /** What the message was read as: sold · received · rejected · frozen · blocked · full ·
   *  secret_required · code_requested · balance — or null. */
  event_kind: string | null;
  event_phone: string | null;
  price_cents: number | null;
};

/** One post of a buyer's price channel, with the prices it carried. */
export type BuyerChannelPostRow = {
  id: number;
  channel_id: number;
  buyer_key: string;
  buyer_name: string;
  channel_title: string;
  message_id: number;
  posted_at: string;
  text: string;
  quotes: {
    country_iso: string;
    dial_code: string | null;
    price_cents: number;
    capacity: string;
    qty_wanted: number | null;
  }[];
  quote_count: number;
};

/** What is on record for one connected account: how much, from whom, how far back. */
export type SellerHistory = {
  phone: string;
  days: number;
  /** How often the record is topped up — the `buyer_history_seconds` setting (D63). */
  every_seconds: number;
  synced_at: string | null;
  messages: number;
  posts: number;
  buyers: {
    key: string;
    display_name: string;
    messages: number;
    sold: number;
    received: number;
    rejected: number;
    oldest_at: string | null;
    newest_at: string | null;
  }[];
  channels: {
    id: number;
    buyer_key: string;
    buyer_name: string;
    title: string;
    posts: number;
    prices: number;
    oldest_at: string | null;
    newest_at: string | null;
  }[];
};

/** One background synchronisation pass — health check, price pull or conversation scan. */
export type SyncRun = {
  id: number;
  kind: string;
  target_type: string;
  target_id: string | null;
  status: "running" | "completed" | "failed";
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  discovered: number;
  processed: number;
  updated: number;
  skipped: number;
  failed: number;
  error: string | null;
  next_run_at: string | null;
};

export type Dialog = {
  peer_id: number;
  kind: "bot" | "channel" | "group";
  title: string;
  username: string | null;
  participants: number | null;
  verified: boolean;
};

export type SellerLogin = {
  /** code_sent · password_needed · connected · already_authorized · qr_pending · qr_expired */
  status: string;
  login_id: string | null;
  phone: string | null;
  username: string | null;
  name: string | null;
  telegram_user_id: number | null;
  hint: string | null;
  expires_in_s: number | null;
  code_via: string | null;
  code_length: number | null;
  resend_after_s: number | null;
  next_code_via: string | null;
  delivery_detail: string | null;
  qr_url: string | null;
  dialogs: Dialog[];
};

export type AttachRequest = {
  peer_id: number;
  kind: "bot" | "channel" | "group";
  title?: string;
  username?: string | null;
  buyer_key?: string | null;
  prices_command?: string | null;
};

export type AttachResult = {
  status: string;
  buyer?: string;
  channel?: number;
  peer_id?: number;
};

export type SellOverview = {
  countries: {
    country: string;
    count: number;
    best_buyer: string | null;
    price_cents: number | null;
    /** What the buyers would pay for this country: each up to what it says it wants. */
    expected_cents: number;
    reason: string;
    /** Who would take how many, best first — each buyer up to its published `qty_wanted`, the
     *  rest to the next. Sums to `expected_cents`. */
    allocation?: { buyer: string; count: number; price_cents: number }[];
    /** How many of the country no buyer wants right now; they earn nothing in the estimate. */
    unplaced?: number;
    per_buyer: {
      buyer: string;
      price_cents: number | null;
      capacity: string;
      /** `"operator"` when the operator shut this country for this buyer on the Prices page
       *  (§242) — a `full` that no price refresh lifts. Null is the buyer's own Full. */
      closed_by: string | null;
      price_age_seconds: number | null;
      active: boolean;
      /** How many the buyer still wants, when it publishes that; null is *not said*. */
      qty_wanted?: number | null;
    }[];
  }[];
  expected_total_cents: number;
  price_age_seconds: number | null;
  unpriced_countries: string[];
  sellable_total: number;
};

/** A connected account a run could speak through, and whether it can right now. */
export type SellerChoice = {
  phone: string;
  phone_masked: string;
  label: string | null;
  username: string | null;
  eligible: boolean;
  /** Why not, when `eligible` is false — a cooldown, a role, a lost authorisation. */
  reason: string | null;
  /** The operator's chosen account. The list already leads with it; this says why. */
  is_default: boolean;
};

export type RunPreview = {
  buyer: string;
  display_name: string;
  dry_run: boolean;
  /** The account this run would actually talk through — named even when the operator did not
   *  choose one, because "whichever the server picks" is not something a screen may leave
   *  unsaid before an irreversible action. */
  seller_phone: string | null;
  seller_label: string | null;
  /** Every connected account, eligible or not, so the choice shows its reasons rather than
   *  silently omitting the ones that cannot sell. */
  sellers: SellerChoice[];
  candidates: string[];
  count: number;
  per_country: Record<string, number>;
  expected_revenue_cents: number;
  rules_version: string | null;
  warnings: string[];
  /** What stops any run, dry or live. */
  blockers: string[];
  /** What stops a live run only — a dry run is still the next step while these stand. */
  live_blockers: string[];
  /** Ticked but not going, each with its reason — the set the token does *not* cover. */
  skipped: SkippedAccount[];
  /** Raw unmasked phone numbers of eligible candidates for 1-click prune. */
  eligible_phones?: string[];
  confirm_token: string | null;
  confirm_expires_at: string | null;
  confirmation_phrase: string | null;
};

export type SkippedAccount = {
  phone_masked: string;
  /** The whole number (2026-11-18); empty from a server before it. */
  phone?: string;
  reason: string;
  /** The same reason as a stable word, for a screen that has to branch on it:
   *  `unknown_phone` · `not_sellable` · `twofa_gap` · `no_script` · `already_sold` ·
   *  `sold_before` (another buyer has it, D140) · `already_offered` · `rehearsing` ·
   *  `country_full` · `country_closed` · `prefix` · `never_verified` · `stale` ·
   *  `awaiting_clear` · `shared` · `flood_wait` · `no_exit` · `dead_exit` · `unreachable` —
   *  the run's own pre-flight check, asked of the whole selection (D143) — and, on a queued
   *  run's console only, `not_confirmed`: the preview left it out, so it is not offered even
   *  if it could go by the time the run starts (D143, amended 2026-11-18).
   *  A `retry_tried` recovers exactly the `already_offered` ones — never `already_sold`, a
   *  number this buyer has paid for; `country_closed` is the operator's own close on the
   *  Prices page and only they lift it (§242). */
  kind: string;
};

export type TimelineEntry = { direction: string; text: string; at: string };

export type LiveSale = {
  id: number;
  price_cents: number;
  verification_deadline_at: string | null;
  verified_at: string | null;
  blocked_at: string | null;
  /** The buyer handed the account back after the receipt (D62): the money is not coming. */
  rejected_at: string | null;
};

/** One account's live position in a run, in its separate dimensions — never one status field.
 *  `stage` is where the buyer's sequence has got to, `state` the ledger's lifecycle, `verdict`
 *  the buyer's answer, `handover_ack`/`signed_out` what happened to the credential, and `sale`
 *  the money. The single word the table shows is derived from these. */
export type LiveOffer = {
  offer_id: number;
  phone_masked: string;
  /** The whole number (2026-11-18); empty from a server before it. */
  phone?: string;
  country_iso: string | null;
  country_name: string | null;
  buyer: string;
  stage: string | null;
  stage_at: string | null;
  state: string;
  verdict: string | null;
  quoted_price_cents: number | null;
  price_cents: number | null;
  otp_received: boolean;
  /** The buyer named this number back to us — it is holding the account (**D29**), and the
   *  reply that said so is a receipt rather than something nobody could read. */
  handover_ack: boolean;
  /** Whether somebody has already said they read this one (`offers.reviewed_at`). */
  reviewed: boolean;
  sign_out_required: boolean;
  signed_out: boolean;
  /** Whether a message ever reached the buyer about this account. */
  contacted: boolean;
  detail: string | null;
  dry_run: boolean;
  sale: LiveSale | null;
  /** The transcript so far. The login code is never in it — it reads `«login code»`. */
  timeline: TimelineEntry[];
};

export type LiveRun = {
  id: number;
  buyer: string;
  display_name: string | null;
  state: string;
  dry_run: boolean;
  candidate_count: number;
  offered: number;
  sold: number;
  duplicate: number;
  failed: number;
  unknown: number;
  earned_cents: number;
  /** Accounts this run handed over with a sale booked. Not `sold` — see `RunRow.booked`. */
  booked: number;
  booked_cents: number;
  stop_reason: string | null;
  started_at: string | null;
  ended_at: string | null;
  offers: LiveOffer[];
  /** Ticked accounts the run never took, with the reason. */
  skipped: SkippedAccount[];
  /** Why a `failed` run failed, in one line. */
  error: string | null;
  /** Which connected account this run speaks through — the fact that tells two open
   *  consoles apart now that runs overlap one per account. */
  seller_phone: string | null;
  seller_label: string | null;
  /** Started with *Sign out at the end of the batch*: a received account stays held, still
   *  signed in, until the last account is offered — and an emergency stop leaves it so, for a
   *  sign-out by hand from Inventory (F1). The stop's words depend on it. */
  sign_out_at_end?: boolean;
};

export type RunRow = {
  id: number;
  buyer: string;
  state: string;
  dry_run: boolean;
  candidate_count: number;
  offered: number;
  sold: number;
  duplicate: number;
  failed: number;
  unknown: number;
  earned_cents: number;
  /**
   * What the run actually handed over and booked. `sold` counts a **sold verdict** — the
   * buyer saying it has paid — and TG-Lion says that eighteen hours after the receipt, so a
   * run that sold and signed out sixteen accounts scored `sold = 0`. Use this to report what
   * a run did; use `sold` to report confirmed money.
   */
  booked: number;
  booked_cents: number;
  stop_reason: string | null;
  started_at: string;
  ended_at: string | null;
  /** Which connected account this run speaks through. Two live runs may differ in nothing else
   *  an operator can see — same buyer, same minute — so a list without this cannot tell them
   *  apart. */
  seller_phone: string | null;
  seller_label: string | null;
  /** Started with *Sign out at the end of the batch*: a received account stays held, still
   *  signed in, until the last account is offered — and an emergency stop leaves it so, for a
   *  sign-out by hand from Inventory (F1). The stop's words depend on it. */
  sign_out_at_end?: boolean;
};

/** The one account a run is talking about right now — the same offer the console highlights. */
export type RunCurrent = {
  offer_id: number;
  phone_masked: string;
  country_iso: string | null;
  country_name: string | null;
  /** An `OfferStage` value. The card prints the buyer's own step, never a stand-in (D44). */
  stage: string | null;
  /** When it reached that stage. A run stuck nine minutes at "waiting for the buyer to ask"
   *  and one that arrived a second ago are the same card without this. */
  stage_at: string | null;
};

/** One selling workflow on the board: `RunRow`, plus where it has got to and what it is on. */
export type RunCard = RunRow & {
  /** The buyer in the operator's words. `buyer` is the key, and a card headed by a key makes
   *  the reader translate. */
  display_name: string | null;
  /** Offers that have finished. `offered` counts what was *sent*, which on a live run runs
   *  ahead of what has come back. */
  done: number;
  current: RunCurrent | null;
};

export type MarkerRow = {
  id: number;
  kind: string;
  pattern: string;
  is_regex: boolean;
  enabled: boolean;
  source: string;
  created_at: string;
  retired_at: string | null;
};

export type MarkerTestResult = {
  total_checked: number;
  newly_destructive: number;
  is_dangerous: boolean;
  changed: Record<string, unknown>[];
};

export type SaleRow = {
  id: number;
  /** The number itself, so the row can reveal and copy it the way Inventory does. */
  phone: string;
  phone_masked: string;
  country_iso: string | null;
  country_name: string | null;
  /** So the country cell reads `Portugal +351`, as Inventory's does. */
  dial_code: string | null;
  buyer: string;
  price_cents: number;
  price_display: string;
  quoted_price_cents: number | null;
  price_source: string;
  sold_at: string;
  verification_deadline_at: string | null;
  verified_at: string | null;
  /** When the buyer refused to verify while our session was still live (TG GET's active-session
   *  "wait 24 hours"). A blocked, unverified sale is pending on our sign-out, not the clock. */
  blocked_at: string | null;
  /** When the buyer refused this sale outright — "Number verification expired .. Nothing was
   *  added to your balance". Distinct from `blocked_at`: blocked can still pay once we sign
   *  out, refused never will. Without it a refused sale read *pending* for ever. */
  rejected_at: string | null;
  source: string;
  /** **What the buyer actually said about this number**, verbatim — its confirmation
   *  (`🎉 Congrats +14734059404 Add 0.60$`) or, once there is one, its refusal. The Source
   *  column draws a short form of it with the whole sentence on the hover. `null` where
   *  nothing was recorded; never a guess. */
  said: string | null;
  /** Which of the operator's own connected accounts sold it. The picker above the table says
   *  this for the whole page; the column says it per row, which is the only reading that works
   *  with *All accounts* chosen. `null` is the picker's own third choice — not traceable to an
   *  account — and is never guessed at. */
  seller_label: string | null;
  /** That account's number, masked, as the picker prints it beside the name. */
  seller_phone_masked: string | null;
  /** Signed total of this sale's corrections. The sale itself is never edited (B19). */
  adjustment_cents: number;
  /** `price_cents + adjustment_cents` — what the sale actually earned. */
  net_cents: number;
};

export type ReconcileResult = {
  buyer_key: string;
  messages_read: number;
  events_parsed: number;
  sales_recorded: number;
  revenue_cents: number;
  accounts_marked_sold: string[];
  sales_verified: string[];
  unknown_to_us: string[];
  unreadable: string[];
};

/** How much of a sales window went through one connected account, or through none. */
export type SalesByAccount = {
  phone: string | null;
  phone_masked: string | null;
  label: string;
  /** still signed in — a signed-out account keeps its rows and must not read as current */
  authorized: boolean;
  is_default: boolean;
  count: number;
  gross_cents: number;
};

export type SalesSummary = {
  from_: string;
  to: string;
  count: number;
  gross_cents: number;
  quoted_cents: number;
  quoted_count: number;
  quoted_paid_cents: number;
  adjustments_cents: number;
  net_cents: number;
  net_display: string;
  /** Sales in the window whose buyer never stated an amount. A zero total is only
   *  meaningful next to this. */
  unpriced_count: number;
  /** …of which the buyer has confirmed. An unpriced sale still settles, so "verified" and
   *  "carries money" are two different questions. */
  unpriced_verified_count: number;

  /* Money by what has actually happened to it. `gross_cents` is all of it added together,
     which answers *what was agreed* and reads as *what came in*; these do not. */
  /** Confirmed by the buyer — the money that is actually received. */
  verified_cents: number;
  verified_count: number;
  /** Agreed, still inside its verification window, and still refusable. */
  pending_cents: number;
  pending_count: number;
  /** On sales a run could not finish — a frozen account, a refused hand-over. */
  blocked_cents: number;
  blocked_count: number;
  /** On sales the buyer refused outright. */
  rejected_cents: number;
  rejected_count: number;
  /** Sales in the window not traceable to an account this app still holds. */
  elsewhere_count: number;
  /** The window split by the account it went through — unfiltered, every choice the account
   *  picker offers with its count, including *not traceable to an account* (`phone: null`). */
  by_account: SalesByAccount[];
  /**
   * How each sale in the window got onto the books: `app` (a run made it), `manual` (the
   * operator recorded it), `buyer_history` (reconciliation reconstructed it from a buyer's
   * own chat). `elsewhere_count` says how many name no account still held; this says why.
   */
  by_source: Record<string, number>;
  /** What each buyer and each country earned: refused sales left out, and `net_cents` net of
   *  every correction — the bars beside the tiles count the same money the tiles do. */
  per_buyer: { buyer: string; sales: number; gross_cents: number; net_cents: number; unpriced: number }[];
  per_country: { country: string; sales: number; gross_cents: number; net_cents: number; unpriced: number }[];
  /** Sales that carried a quote and were paid less than it, and by how much in total. */
  shortfall_count: number;
  shortfall_cents: number;
  /** Pending sales whose verification deadline has passed. */
  overdue_count: number;
  /** Blocked sales — the buyer would not verify while a session was live — whose deadline has
   *  passed too. Stuck all the same, so the overdue count names them (**D142**). */
  overdue_blocked_count?: number;
  /** One point per calendar day with a sale, oldest first, net of adjustments. */
  daily: { day: string; net_cents: number; count: number }[];
};

/** What `GET /proxies` and `GET /proxies/counts` can be asked (D264). */
export type ProxyQuery = {
  health?: "ok" | "failing" | "untested";
  saved?: boolean;
  kind?: "socks5" | "http";
  provider?: "kookeey" | "nodemaven";
  usage?: "in_use" | "idle";
  q?: string;
  limit?: number;
};

/** Every exit in service, counted by health; `matching` is how many the filters match. */
export type ProxyCounts = {
  total: number;
  ok: number;
  degraded: number;
  dead: number;
  unknown: number;
  saved: number;
  matching: number;
};

/** *Check exits* with more exits than one request can dial: queued in parts instead. */
export type ProxyCheckQueued = { queued: number; exits: number; already_queued: boolean };

export type ProxyRow = {
  id: number;
  kind: string;
  host: string;
  port: number;
  has_credentials: boolean;
  health: string;
  /** Why, not just whether — an expired subscription and a vanished host differ. */
  last_code: ProxyCode | null;
  last_detail: string | null;
  fail_count: number;
  last_check_at: string | null;
  accounts: number;
  /** Saved on *Connects → Proxy*: offered in *Change proxy*, never retired for carrying no
   *  account. */
  saved: boolean;
};

/** What the far side of the exit answered when Telegram was dialled through it. */
export type ProxyTest = { ok: boolean; code: ProxyCode; detail: string; ms: number };

/** One gateway dial with a connected provider's credentials (`POST /proxy-provider/{p}/check`). */
export type GatewayCheck = {
  provider: "kookeey" | "nodemaven";
  ok: boolean;
  /** reachable · auth_failed · unreachable · locked · not_connected · no_credentials · … */
  code: string;
  detail: string;
  ms: number;
  checked_at: string;
};

/** What one connected proxy account has left, as its provider says (`services/provider_accounts`). */
export type ProviderAccount = {
  provider: "kookeey" | "nodemaven";
  connected: boolean;
  /** The read worked. False with `error` when the provider refused or could not be reached. */
  ok: boolean;
  checked_at?: string;
  /** Bytes, decimal (1 GB = 10⁹ B). NodeMaven's may be negative: overdrawn. */
  traffic?: { left_bytes: number | null; total_bytes: number | null; updated_at: string | null } | null;
  /** Money on the account, in hundredths of `currency` (kookeey: CNY, fen). */
  funds?: { cents: number; currency: string; unbilled_cents: number | null } | null;
  plan?: { name: string | null; status: string | null; valid_until: string | null } | null;
  /** Whether the provider will carry traffic right now; null when it did not say. */
  can_dial?: boolean | null;
  reason?: string | null;
  error?: string;
  warning?: string;
  /** `developer_token` — kookeey reads nothing without it. */
  needs?: string;
  gateway_check: GatewayCheck | null;
};

export type ProviderAccounts = { providers: { kookeey: ProviderAccount; nodemaven: ProviderAccount } };

/** kookeey's security identity as typed into *Connect the proxy account*. Both halves are
 *  secret; they are sent once and never come back. */
export type ProviderInput = {
  security_name: string;
  security_pass: string;
  /** Not a secret: the number every kookeey proxy username starts with. */
  developer_id: string | null;
  /** Secret: Kookeey Developer Token for API authentication. */
  developer_token?: string | null;
};

export type NodeMavenInput = {
  api_key: string;
  proxy_username?: string | null;
  proxy_password?: string | null;
  gateway_host?: string;
  ip_type?: string;
  filter?: string;
};

/** What one NodeMaven gateway door answered when last dialled (SOCKS5 1080, HTTP 8080). */
export type GatewayDoor = {
  port: number;
  ok: boolean;
  code?: string | null;
  ms?: number | null;
  checked_at?: string | null;
};

export type ProviderSummaryItem = {
  id: string;
  name: string;
  provider: string;
  connected: boolean;
  /** The operator's default proxy account (Connects → Proxy). */
  is_default?: boolean;
  source: "app" | "env" | "pool" | null;
  locked: boolean;
  gateway: string;
  security_name_hint?: string | null;
  developer_id?: string | null;
  developer_token_hint?: string | null;
  api_key_hint?: string | null;
  proxy_username_hint?: string | null;
  connected_at?: string | null;
  connected_by?: string | null;
  balance_cents?: number | null;
  traffic_bytes?: number | null;
  traffic_gb?: number | null;
  traffic_allowed?: boolean | null;
  traffic_reason?: string | null;
  /** The door in use — the first of SOCKS5 1080 / HTTP 8080 that answered. */
  gateway_scheme?: string | null;
  /** Each door's last answer, keyed by scheme; absent on an account connected before 2026-11-09. */
  gateways?: Record<string, GatewayDoor> | null;
  ip_type?: string | null;
  filter?: string | null;
  exits: { total: number; ok: number; degraded: number; dead: number; unknown: number };
  /** Accounts whose last verdict through one of *this* provider's exits was *unreachable*. */
  unreachable_accounts: number;
};

/** What asking a provider's stranded accounts again queued (`POST /proxy-provider/reverify`). */
export type ProviderReverify = {
  provider: "kookeey" | "nodemaven";
  queued: number;
  skipped: { phone: string; reason: string }[];
};

export type ProxyProvider = {
  provider: string;
  /** Both halves are available to the next dial. */
  connected: boolean;
  /** `app` — connected here; `env` — read from the process environment at startup (there is no `.env` file); null — none at all. */
  source: "app" | "env" | null;
  /** Connected here, but the vault is locked: no dial can open it until it is unlocked. */
  locked: boolean;
  /** Prefix and suffix of the security name, never the middle. */
  security_name_hint: string | null;
  developer_id: string | null;
  developer_token_hint?: string | null;
  gateway: string;
  connected_at: string | null;
  connected_by: string | null;
  /** The process environment carries an identity too — outranked while one is connected here. */
  env_too: boolean;
  exits: { total: number; ok: number; degraded: number; dead: number; unknown: number };
  /** Accounts whose last verdict through a kookeey exit was *unreachable*. */
  unreachable_accounts: number;
  providers?: ProviderSummaryItem[];
  /** The proxy account the operator made the default, while it is connected. */
  default?: "kookeey" | "nodemaven" | null;
  /** On a connect's answer: the accounts that provider's exits had left unreachable, asked again
   *  by the connect itself — null when nothing was asked (a NodeMaven gateway that did not carry a
   *  dial). Absent from every other answer. */
  reverified?: ProviderReverify | null;
};

export type JobRow = {
  kind: string;
  every_seconds: number;
  description: string;
  /** When it was last *queued* — the scheduler's clock, not proof that it worked. */
  last_run: string | null;
  age_seconds: number | null;
  due: boolean;
  /** False when an operator switched this job off from Site Settings. */
  enabled: boolean;
  /** How its newest task stands (review W6): ok · failed · retrying · running · queued. */
  last_outcome?: "ok" | "failed" | "retrying" | "running" | "queued" | null;
  /** When it last finished well. */
  last_ok_at?: string | null;
  /** Why its newest task failed or is being retried. */
  last_error?: string | null;
  /** Its newest task gave up and nobody has dismissed it. */
  failing?: boolean;
};

export type ScopeRow = {
  key: string;
  label: string;
  description: string;
  /** Whether a key with it can do anything from another machine (D254): on a server every
   *  caller is one, so only these are offered there. */
  remote?: boolean;
};

/** Something a program asked for that a person has to say yes to. A key cannot start a live
 *  run itself (D108), so it asks; this is the ask and what became of it. */
export type Approval = {
  id: number;
  /** `run.live` — the one kind of request there is. */
  action: string;
  /** pending · approved · refused · failed · expired. */
  state: string;
  /** The actor that asked, as the audit trail names it: `key:<name>`. */
  requested_by: string;
  /** One sentence to decide on. */
  summary: string;
  buyer: string;
  /** The buyer as a person knows it — typed to approve. */
  buyer_name: string;
  count: number;
  phones_masked: string[];
  sign_out_at_end: boolean;
  created_at: string;
  expires_at: string;
  decided_by: string | null;
  decided_at: string | null;
  /** A refusal's reason, or why an approved request could not be done. */
  note: string | null;
  /** The run that was queued, once approved. */
  task_id: number | null;
};

export type ApiKeyRow = {
  id: number;
  name: string;
  /** The public half — enough to recognise a key in a log, useless on its own. */
  prefix: string;
  scopes: string[];
  /** live · revoked · expired. */
  state: string;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  last_used_ip: string;
  /** How many requests this key has made — the answer to "is anything still using it?", which
   *  is the question that decides whether revoking it is safe. */
  calls: number;
  /** The client whose account files this key sends (D234): their Account ID on sabamobela.com.
   *  Null: the team's own key (`delivers_for` "team"), or tied to nobody. Set once. */
  client: string | null;
  /** What the team calls that client. A note for this list. */
  client_label: string;
  /** Whose accounts it delivers (D254): the team's own stock, one client's, or nobody yet. */
  delivers_for?: DeliversFor | null;
  /** A live key that delivers, tied to nobody, where deliveries go to the hub: /upload refuses
   *  it until it is told whose accounts it sends (D252, D254). */
  needs_client?: boolean;
};

export type ApiKeyMinted = { key: ApiKeyRow; token: string; note: string };

/** Whose accounts a delivery key sends (D254). */
export type DeliversFor = "team" | "client";

/** A client a key may be tied to (D252, D254): found on sabamobela.com, known to the hub, or
 *  named by a key. `label` is what the team called them on a key; `name`/`email` are the
 *  website's. `status` is the hub's: `unknown` when the hub has not met them (yet). */
export type KeyClient = {
  /** Their Account ID on sabamobela.com, which is the hub's tenant. */
  tenant_id: string;
  label: string;
  status: "active" | "suspended" | "unknown" | string;
  accounts: number;
  batches_30d: number;
  last_batch_at: string | null;
  live_keys: number;
  email?: string;
  name?: string;
  /** On sabamobela.com: active · pending · suspended · closed; empty when it was not asked. */
  website_status?: string;
  source?: "website" | "hub" | "key";
};

export type KeyClients = {
  /** This site hands deliveries to the hub: a key that delivers needs a client. */
  connected: boolean;
  /** The person may tie a key to a client (`hub.manage`). */
  may_tie: boolean;
  items: KeyClient[];
  /** Why something could not be read -- the hub's list or the website -- in one sentence. */
  error: string | null;
  /** How asking sabamobela.com went (D254): `off` when nothing was searched for. */
  website?: "ok" | "unreachable" | "forbidden" | "signed_out" | "off";
};

export type LaneRow = {
  name: string;
  label: string;
  description: string;
  /** The Site Settings key carrying this lane's width, so the panel can link to it. */
  setting: string;
  /** This lane drains every other before it runs: the backup and the shredder. */
  exclusive: boolean;
  kinds: string[];
  /** The width the operator asked for. */
  configured: number;
  /** What the lane may use right now — below `configured` when the balancer narrowed it. */
  width: number;
  running: number;
  running_kinds: Record<string, number>;
  /** Due now, waiting for a slot. */
  queued: number;
  /** Not due yet: a deferred retry, or a flood wait being sat out. Counted apart from
   *  `queued`, because a lane with fifty of these is idle correctly. */
  scheduled_later: number;
  done_last_hour: number;
  /** Why the lane is narrower than it was asked to be, in the operator's own words. */
  note: string;
  caps: Record<string, number>;
};

export type LanesOut = {
  lanes: LaneRow[];
  sellers: { connected: number; free: number; busy: number; note: string };
  worker_running: boolean;
};

export type DashboardOut = {
  sold_today: number;
  /** Everything sold in the last 24h, whatever has happened to it since — *what was
   *  agreed*. Beside it, the half the buyer has actually confirmed. */
  earned_today_cents: number;
  verified_today_cents: number;
  verified_week_cents: number;
  sold_week: number;
  earned_week_cents: number;
  unreviewed_unknowns: number;
  needs_attention: number;
  unverified_money_cents: number;
  alive: number;
};

/** `GET /sales/{id}/receipt`. */
export type SaleReceipt = {
  sale_id: number;
  phone_masked: string;
  buyer_id: number;
  price_cents: number;
  quoted_price_cents: number | null;
  /** The line of the buyer's price list this sale was priced from, as the buyer wrote it. */
  raw_price_line: string | null;
  verdict: string | null;
  /** The exchange, oldest first. `out` is what we sent, `in` what the buyer answered. */
  transcript: { direction: string; text: string; at?: string }[];
  sold_at: string;
  source: string;
  /** The refusal on this sale is a person's (`/refuse`), which can be taken back; the buyer's
   *  own cannot be (**D142**). */
  refused_by_hand?: boolean;
};

/** Why a person marks a sale refused (**D142**). `other` needs a note. */
export type RefuseReason = "refused" | "unpaid" | "mistaken" | "other";

/** What a recovery pass found, as offer ids. Nothing is ever sent again automatically. */
export type Recovery = {
  /** The sale is on record and our own session is still signed in: settling can be finished. */
  resumable: number[];
  /** Ended by the pass, and the account handed back. */
  aborted: number[];
  /** The number may be with the buyer: held, and waiting for a person. */
  needs_attention: number[];
  /** When the pass ran. `null` until the first one has. */
  at: string | null;
};

export type DecayCountry = {
  country: string;
  checks: number;
  deaths: number;
  death_rate: number | null;
};

/** `GET /reports/decay`. */
export type DecayReport = {
  window_days: number;
  checks: number;
  deaths: number;
  death_rate: number | null;
  by_country: DecayCountry[];
  /** The server's own caveat about how much this can be trusted yet. */
  note: string;
};

/** One row of `GET /reports/otp`. */
export type OtpCountry = {
  country: string;
  offers: number;
  received: number;
  rate: number | null;
};

/** One run of the clean-up of sold accounts. */
export type CleanupJob = {
  id: number;
  job_type: string;
  dry_run: boolean;
  started_at: string;
  finished_at: string | null;
  accounts_scanned: number;
  accounts_eligible: number;
  accounts_cleaned: number;
  accounts_skipped: number;
  accounts_failed: number;
  reclaimed_bytes: number;
  error_summary: string | null;
};

/** What `POST /cleanup/run` answers with: the run it just made. */
export type CleanupRun = {
  job_id: number;
  job_type: string;
  dry_run: boolean;
  started_at: string;
  finished_at: string | null;
  accounts_scanned: number;
  accounts_eligible: number;
  accounts_cleaned: number;
  accounts_skipped: number;
  accounts_failed: number;
  reclaimed_bytes: number;
};

/** One account's line in a clean-up run. */
export type CleanupLog = {
  id: number;
  job_id: number;
  phone: string;
  decision: string;
  reason: string;
  sale_id: number | null;
  sold_at: string | null;
  payment_verified_at: string | null;
  archive_verified: boolean;
  files_removed: string[];
  created_at: string;
};

export type ArchiveFile = {
  id: number;
  filename: string;
  file_size_bytes: number;
  sha256_checksum: string;
  is_encrypted: boolean;
  archived_at: string;
};

/** Everything kept of one number, for ever (`GET /archive/{phone}`). */
export type AccountArchive = {
  id: number;
  phone: string;
  telegram_user_id: number | null;
  country_iso: string | null;
  dial_code: string | null;
  country_source: string | null;
  first_name: string;
  last_name: string;
  username: string;
  reg_provider: string | null;
  reg_outcome: string | null;
  register_time: string | null;
  device_fingerprint: Record<string, unknown>;
  sidecar_metadata: Record<string, unknown>;
  cost_cents: number | null;
  currency: string;
  import_id: number | null;
  import_source_path: string | null;
  imported_at: string | null;
  import_history: Record<string, unknown>[];
  lifecycle_history: Record<string, unknown>[];
  diagnostics: Record<string, unknown>;
  sale_id: number | null;
  buyer_id: number | null;
  buyer_name: string | null;
  price_cents: number | null;
  quoted_price_cents: number | null;
  price_source: string | null;
  raw_price_line: string | null;
  sold_at: string | null;
  payment_verified_at: string | null;
  sale_adjustments_cents: number;
  net_proceeds_cents: number | null;
  offers_summary: Record<string, unknown>[];
  cleanup_status: string;
  folder_cleaned_at: string | null;
  cleanup_job_id: number | null;
  created_at: string;
  updated_at: string;
  files: ArchiveFile[];
};

/** One thing currently asking for a person, from `services/notifications.py`. */
export type Notice = {
  key: string;
  severity: "critical" | "warning" | "info";
  title: string;
  detail: string;
  /** The screen that can act on it. */
  to: string;
  at: string | null;
  count: number;
  /** The numbers a notice about accounts is about; also written into `detail`. */
  phones: string[];
  /** `state` — standing until fixed, the page's to fix; `event` — news with a time (D65). */
  kind: "state" | "event";
  /** The price alerts this notice stands for; marking it read acknowledges them (§259).
   *  Optional because a server older than the page sends none. */
  alert_ids?: number[];
};

/** One append-only record of a change. */
export type AuditRow = {
  id: number;
  at: string;
  actor: string;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  run_id: number | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  note: string | null;
};

/* ---------------------------------------------------------------- the hub (H-16, D220) */

export type HubOverview = {
  installations: {
    total: number;
    clients: number;
    team: number;
    online: number;
    revoked: number;
    new_7d: number;
  };
  tenants: number;
  events: {
    today: number;
    last_7_days: number;
    all: number;
    last_at: string | null;
    types_today: { type: string; count: number }[];
    by_day: { day: string; count: number }[];
  };
  online_within_seconds: number;
  /** H-25: what clients sent and what the worker kept; absent from a hub that does not say. */
  accounts?: {
    today: number;
    last_7_days: number;
    last_30_days: number;
    available: number;
    quarantined: number;
    total: number;
    by_country: { country: string; count: number }[];
  } | null;
  deliveries?: { waiting: number; open: number; failed_7d: number } | null;
};

export type HubDelivery = {
  batch_id: string;
  tenant_id: string;
  /** The computer that sent it; null for a batch center handed over (D234), which names the
   *  key it came by in `sender`. */
  installation_id: string | null;
  source?: "client" | "center" | "team";
  sender?: string | null;
  state: "open" | "received" | "processing" | "done" | "failed";
  note: string | null;
  file_count: number;
  total_bytes: number;
  created_at: string | null;
  committed_at: string | null;
  finished_at: string | null;
  accepted: number;
  duplicate: number;
  rejected: number;
  quarantined: number;
  error: string | null;
};

export type HubDeliveryPage = { total: number; items: HubDelivery[] };

export type HubDeliveryDetail = HubDelivery & {
  files: { pending: number; received: number; accepted: number; duplicate: number; rejected: number; quarantined: number };
  problems: { position: number; name: string; state: string; reason: string | null }[];
};

export type HubInstallation = {
  installation_id: string;
  tenant_id: string | null;
  kind: "client" | "team";
  version: string | null;
  first_seen_at: string;
  last_seen_at: string;
  last_address: string | null;
  state: "active" | "revoked";
  revoked_at: string | null;
  revoke_reason: string | null;
  online: boolean;
};

export type HubInstallationQuery = {
  kind?: "client" | "team";
  state?: "active" | "revoked" | "online";
  q?: string;
  limit?: number;
  offset?: number;
};

export type HubInstallationPage = { total: number; items: HubInstallation[] };

export type HubAccountQuery = {
  state?: string;
  tenant?: string;
  installation?: string;
  country?: string;
  limit?: number;
  offset?: number;
};

export type HubAccount = {
  account_id: string;
  tenant_id: string;
  country: string | null;
  phone_tail: string;
  state: string;
  review_reason: string | null;
  assigned_installation: string | null;
  assigned_at: string | null;
  assigned_by: string | null;
  created_at: string | null;
  batch_id: string;
  lease: { lease_id: string; fencing: number; installation_id: string; expires_at: string | null } | null;
};

export type HubAccountPage = { total: number; by_state: Record<string, number>; items: HubAccount[] };

export type HubLease = {
  lease_id: string;
  account_id: string;
  tenant_id: string;
  installation_id: string;
  member_id: string;
  fencing: number;
  state: string;
  granted_at: string | null;
  expires_at: string | null;
  renewed_at: string | null;
  ended_at: string | null;
  end_reason: string | null;
  outcome: string | null;
  country: string | null;
  phone_tail: string;
};

export type HubLeasePage = { live: number; in_review: number; items: HubLease[] };

export type HubFleetState = { stopped: boolean; reason: string | null; set_by: string | null; set_at: string | null };

export type HubEvent = {
  chain_seq: number;
  recorded_at: string;
  occurred_at: string;
  tenant_id: string | null;
  installation_id: string;
  account_id: string;
  sequence: number;
  type: string;
  subject: string | null;
  data: Record<string, unknown>;
};

export type HubEventQuery = {
  type?: string;
  installation?: string;
  tenant?: string;
  before?: number;
  limit?: number;
};

export type HubEventPage = { items: HubEvent[]; before: number | null };

export type HubChainCheck = {
  ok: boolean;
  broken_at: number | null;
  entries: number;
  /** H-41: the daily anchors checked against the log, and the first day one no longer holds. */
  anchors?: number;
  anchor_broken?: string | null;
};

export type HubAnchor = {
  day: string;
  chain_seq: number;
  chain_hash: string;
  copied_at: string | null;
  sent_at: string | null;
  changed_hash: string | null;
  changed_seq: number | null;
};

/* ---------------------------------------------------------------- AI (D221) */

export type AiProviderName = "claude" | "gemini";
export type AiMode = "fast" | "deep";

export type AiStatus = {
  ready: boolean;
  default: AiProviderName;
  providers: { name: AiProviderName; label: string; set: boolean; model: string }[];
  per_day: number;
};

export type AiProviderRow = {
  name: AiProviderName;
  label: string;
  key_page: string;
  set: boolean;
  model: string;
  last4?: string;
  set_by?: string | null;
  set_at?: string | null;
  tested_at?: string | null;
  test_ok?: boolean;
  error?: string | null;
};

export type AiConfig = {
  default: AiProviderName;
  per_day: number;
  lookups: number;
  brief_at: string | null;
};

export type AiSettings = {
  providers: AiProviderRow[];
  config: AiConfig;
  this_month: { provider: AiProviderName; model: string; calls: number; input_tokens: number; output_tokens: number }[];
};

export type AiToolRun = { name: string; ok: boolean; ms: number };

export type AiAnswer = {
  text: string;
  provider: AiProviderName;
  provider_label: string;
  model: string;
  tools: AiToolRun[];
  input_tokens: number;
  output_tokens: number;
  stopped: string | null;
  elapsed_ms?: number | null;
};

export type AiStreamEvent =
  | { event: "meta"; data: { thread: string; mode: AiMode } }
  | { event: "tool_start"; data: { name: string } }
  | { event: "tool_done"; data: { name: string; ok: boolean; ms: number } }
  | { event: "delta"; data: { text: string } }
  | { event: "done"; data: { thread: string; answer: AiAnswer; elapsed_ms?: number } }
  | { event: "error"; data: { message: string; code?: string } };

export type AiAsked = { thread: string; answer: AiAnswer };

export type AiThread = { thread: string; title: string; updated_at: string; turns: number };

export type AiTurn = {
  id: number;
  role: "user" | "assistant";
  text: string;
  tools: AiToolRun[];
  provider: AiProviderName | null;
  model: string | null;
  created_at: string;
};

export type AiBrief = {
  day: string;
  text: string;
  provider: AiProviderName;
  model: string;
  made_at: string;
  made_by: string;
  stopped: string | null;
};

export type HubLimits = {
  files_per_batch: number;
  bytes_per_batch: number;
  batches_per_day: number;
  batches_per_day_per_computer: number;
  open_batches_per_computer: number;
};

export type HubClient = {
  tenant_id: string;
  status: string;
  /** `house` for the team's own tenant (D235): what the desktops import. No client, and no
   *  account on the website. */
  kind?: "client" | "house";
  created_at: string | null;
  computers: number;
  batches_30d: number;
  accounts: number;
  last_batch_at: string | null;
  own_limits: Partial<HubLimits>;
  limits: HubLimits;
};

export type HubClientPage = { total: number; defaults: HubLimits; items: HubClient[] };

export type HubAlert = {
  alert_id: number;
  kind: string;
  tenant_id: string | null;
  installation_id: string | null;
  message: string;
  created_at: string | null;
  seen_at: string | null;
  seen_by: string | null;
};

export type HubAlertPage = { unseen: number; items: HubAlert[] };

