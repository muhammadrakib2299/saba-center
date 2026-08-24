/**
 * The API client.
 *
 * Two rules live here:
 *  - every mutating request carries `X-Requested-With`, which the server requires (T5);
 *  - errors are RFC 9457 problem documents, so the UI switches on `code`, never on text.
 */

export type Problem = {
  type: string;
  title: string;
  status: number;
  code: string;
  detail: string;
  errors: { field?: string; code?: string; message?: string }[];
  correlation_id: string;
};

export class ApiError extends Error {
  constructor(readonly problem: Problem) {
    super(problem.detail || problem.title);
  }
  get code() {
    return this.problem.code;
  }
  get isLocked() {
    return this.problem.code === "auth.locked";
  }
}

const BASE = "/api/v1";

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const mutating = !!init.method && !["GET", "HEAD"].includes(init.method);
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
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

const qs = (params: Record<string, unknown>) => {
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
  unlock: (passphrase: string) =>
    request<Session>("/auth/unlock", { method: "POST", body: JSON.stringify({ passphrase }) }),
  setup: (passphrase: string) =>
    request<Session>("/auth/setup", { method: "POST", body: JSON.stringify({ passphrase }) }),
  lock: () => request<Session>("/auth/lock", { method: "POST" }),

  health: () => request<Health>("/health"),

  accounts: (params: AccountQuery) => request<Page<AccountSummary>>(`/accounts${qs(params)}`),
  account: (phone: string) => request<AccountDetail>(`/accounts/${phone}`),
  accountStats: () => request<AccountStats>("/accounts/stats"),
  bulk: (action: "hold" | "release" | "quarantine", phones: string[], reason?: string) =>
    request<BulkResult>("/accounts/bulk", {
      method: "POST",
      body: JSON.stringify({ action, phones, reason }),
    }),

  startImport: (source_path: string, note?: string) =>
    request<Task>("/imports", { method: "POST", body: JSON.stringify({ source_path, note }) }),
  imports: () => request<ImportSummary[]>("/imports"),
  importReport: (id: number) => request<ImportReport>(`/imports/${id}/report`),
  task: (id: number) => request<Task>(`/tasks/${id}`),
  quarantine: (includeResolved = false) =>
    request<QuarantineItem[]>(`/quarantine${qs({ include_resolved: includeResolved })}`),
};

// --- types (hand-written for P0; generated from OpenAPI when the surface grows) ---

export type Session = {
  initialised: boolean;
  /** the process holds the data key */
  unlocked: boolean;
  /** this browser holds a live session and may act */
  authenticated: boolean;
  role: string;
  sessions: number;
};

export type Health = {
  status: string;
  version: string;
  safe_mode: boolean;
  vault_unlocked: boolean;
  data_dir: string;
  accounts: number;
  open_quarantine: number;
  pending_tasks: number;
  worker_running: boolean;
};

export type Page<T> = { items: T[]; page: number; page_size: number; total: number };

export type AccountQuery = {
  availability?: string[];
  liveness?: string[];
  country?: string[];
  q?: string;
  stale?: boolean;
  has_2fa?: boolean;
  import_id?: number;
  country_ambiguous?: boolean;
  page?: number;
  page_size?: number;
  sort?: string;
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
  country_source: string;
  dial_code: string | null;
  twofa_present: boolean;
  twofa_password_stored: boolean;
  proxy_id: number | null;
  import_id: number | null;
  imported_at: string;
  last_verified_at: string | null;
  verify_result: string | null;
  held_reason: string | null;
  is_stale: boolean;
};

export type AccountEvent = {
  at: string;
  kind: string;
  from_state: string | null;
  to_state: string | null;
  actor: string;
  detail: Record<string, unknown> | null;
};

export type AccountDetail = AccountSummary & {
  telegram_user_id: number | null;
  api_id: number | null;
  device_fingerprint: Record<string, unknown>;
  reg_outcome: string | null;
  reg_provider: string | null;
  sidecar_country: string | null;
  register_time: string | null;
  cost_cents: number | null;
  notes: string | null;
  vault_path: string;
  proxy: { id: number; kind: string; host: string; port: number; has_credentials: boolean; health: string } | null;
  events: AccountEvent[];
};

export type AccountStats = {
  total: number;
  by_availability: Record<string, number>;
  by_country: Record<string, number>;
  twofa_gap: number;
  stale: number;
  country_ambiguous: number;
  open_quarantine: number;
  imports: number;
};

export type BulkResult = { action: string; changed: number; skipped: { phone: string; reason: string }[] };

export type Task = {
  id: number;
  kind: string;
  state: string;
  attempts: number;
  last_error: string | null;
  result: { import_id?: number } & Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
};

export type ImportSummary = {
  id: number;
  source_path: string;
  source_kind: string;
  started_at: string;
  finished_at: string | null;
  found_pairs: number;
  imported: number;
  duplicates_skipped: number;
  quarantined: number;
  orphans_resolved: number;
  operator_note: string | null;
};

export type ImportReport = {
  import_id: number;
  source_path: string;
  found: number;
  imported: number;
  duplicates_skipped: number;
  quarantined: number;
  orphans_resolved: number;
  duration_ms: number;
  by_country: Record<string, number>;
  warnings: string[];
  items: { phone_masked: string; outcome: string; detail: string | null; country_iso: string | null }[];
  reconciles: boolean;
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
