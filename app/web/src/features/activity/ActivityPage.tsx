/**
 * Activity — the append-only record of what happened.
 *
 * Every row was written in the same transaction as the change it describes, so this is the
 * thing that settles an argument: why was that account signed out, which reply caused it,
 * who started the run, when did the price move. Nothing here can be edited, and nothing
 * here is derived after the fact.
 *
 * Server-paged and server-filtered, because filtering one page of fifty is not filtering.
 * The row opens to show the before/after payload verbatim — a summary of an audit record is
 * exactly the thing you cannot trust.
 *
 * **Exits was a second tab here from §219 until 2026-10-07**, when the operator moved the list
 * to *Connects → Proxy*, beside the *Add a proxy* it now has (todo.md §5). A pasted
 * `?tab=exits` — and `/settings?tab=exits`, which used to land here — follows it there.
 */

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { AuditRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, Pagination, type Column } from "../../components/table";
import {
  Button,
  Drawer,
  EmptyState,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  CopyValue,
  Row,
  SearchInput,
  Segmented,
  Tabs,
  selectClass,
  useTicker,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { ExitsPanel } from "../profile/Proxies";
import { AuditReportsTab } from "./AuditReportsTab";

const DEFAULT_PAGE_SIZE = 50;

const RANGES = [
  { value: "1", label: "24h" },
  { value: "7", label: "7d" },
  { value: "30", label: "30d" },
  { value: "0", label: "All" },
] as const;

/* ------------------------------------------------------- the log in plain words */

/**
 * What each recorded action is *called*.
 *
 * The column printed the audit code itself — `ACCOUNT.VERIFY UNREACHABLE`,
 * `ACCOUNT.SESSIONS ENDED`, `RECONCILE.INGEST` — which is the name the database uses and
 * nobody else. Twenty-six letters of shouted constant, and the separator was a dot in some
 * and a space in others, so the column read as a wall rather than as a list of things that
 * happened. These are the same events in the words the rest of the app already uses. The
 * code is never lost: it is the cell's tooltip, the filter's value, and the drawer's title.
 */
const ACTION_WORDS: Record<string, string> = {
  // stock
  "account.verified.alive": "Signs in",
  "account.verified.dead": "Will not sign in",
  "account.verified.banned": "Banned",
  "account.verified.needs_2fa": "Needs its 2FA",
  "account.verify_unreachable": "No answer",
  "account.rejected": "Taken out of stock",
  "account.exit_refreshed": "New exit",
  "account.exit_refresh_failed": "New exit failed",
  "account.sessions_ended": "Other devices signed out",
  "account.sessions_not_ended": "Other devices stayed",
  "account.sessions_end_requested": "Sign other devices out",
  "account.secret_revealed": "Secret shown",
  "account.sold_manually": "Sold by hand",
  "account.sold_before": "Sold before",
  "account.frozen": "Frozen",
  "account.dead": "Dead",
  "account.held": "Held back",
  "account.updated": "Account edited",
  "account.login_code_read": "Login code read",
  "account.login_code_revealed": "Login code shown",
  "account.login_code_missing": "No login code came",
  "accounts.reproxy_unreachable": "Fresh exits for the unreachable",
  // money
  "sale.recorded_manually": "Sale recorded",
  "settlement.signed_out": "Signed out for the sale",
  "settlement.sold_without_a_price": "Sold, no price given",
  "reconcile.ingest": "Buyer chat read",
  // buyers and prices
  "prices.ingested": "Prices read",
  "buyer.seeded": "Buyer added",
  "buyer.live_runs": "Live runs switched",
  "buyer.peer_changed": "Buyer id changed",
  "buyer.refused_after_handover": "Buyer refused after hand-over",
  "buyer.channel_auto_attached": "Price channel attached",
  "buyer_history.synced": "Buyer history brought up to date",
  "books.updated": "Buyer books read",
  // imports
  "import.requested": "Import asked for",
  "import.started": "Import started",
  "import.finished": "Import finished",
  "import.failed": "Import failed",
  "import.done": "Import done",
  "import.scan_scheduled": "Health scan queued",
  "import.item_failed": "One file failed",
  // the accounts you sell from
  "seller.first_sync_requested": "First sync asked for",
  "conversation_scan.requested": "Chat scan asked for",
  "conversation_scan.done": "Chat scan done",
  "conversation_scan.failed": "Chat scan failed",
  // people and the vault
  "auth.login": "Signed in",
  "auth.logout": "Signed out",
  "auth.login_failed": "Wrong password",
  "auth.login_locked": "Locked out",
  "auth.password_changed": "Password changed",
  "user.created": "Person added",
  "user.deleted": "Person removed",
  "user.role_changed": "Role changed",
  "vault.initialised": "Vault set up",
  "vault.unlocked": "Vault unlocked",
  "vault.locked": "Vault locked",
  "vault.unlock_failed": "Wrong vault key",
  // jobs
  "task.retried": "Job retried",
  "task.cancelled": "Job cancelled",
  "task.dismissed": "Job dismissed",
  "backup.done": "Backup made",
};

/** The words for an action, falling back to the code with its punctuation softened. */
function actionWords(action: string): string {
  const code = action.toLowerCase();
  const known = ACTION_WORDS[code] ?? ACTION_WORDS[code.replace(/ /g, "_")];
  if (known) return known;
  const plain = code.replace(/[._]/g, " ").trim();
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

/**
 * Who did it, in a word.
 *
 * Background work is credited to the worker's *lease* — `DESKTOP-IPQ2GLC:16368`, a hostname
 * and a process id — because the same string that stops two workers claiming one task is
 * handed on as the actor. On the operator's own log that filled thirty-five of fifty rows,
 * wrapped onto a second line, and told the reader nothing they could act on. A person's
 * username is left exactly as it is; only the machine gets a name a person would use. The
 * lease is still on the row and still in the drawer, where the argument it settles is *which*
 * worker, and that is a question you ask about twice a year.
 */
function actorWords(actor: string): string {
  if (/^[\w.-]+:\d+$/.test(actor)) return "this app";
  if (actor === "scheduler") return "on a timer";
  if (actor === "system") return "this app";
  return actor;
}

/** `06:19:42`, and the day in front of it when the row is not from today. */
function whenWords(at: string): string {
  const then = new Date(at);
  const clock = then.toLocaleTimeString("en-GB", { hour12: false });
  const today = new Date();
  const sameDay =
    then.getFullYear() === today.getFullYear() &&
    then.getMonth() === today.getMonth() &&
    then.getDate() === today.getDate();
  if (sameDay) return clock;
  return `${then.toLocaleDateString("en-GB", { day: "2-digit", month: "short" })} ${clock}`;
}

/** What a family of actions means, so the log reads as events rather than as strings. */
function toneFor(action: string): { tone: "good" | "warn" | "bad" | "info" | "neutral" | "accent"; icon: typeof Icon.Info } {
  if (action.startsWith("sale") || action.includes("sold")) return { tone: "good", icon: Icon.Money };
  if (action.includes("sign_out") || action.includes("delete") || action.includes("purge"))
    return { tone: "bad", icon: Icon.Delete };
  if (action.includes("fail") || action.includes("quarantine") || action.includes("error"))
    return { tone: "warn", icon: Icon.Alert };
  if (action.startsWith("vault") || action.includes("unlock") || action.includes("lock"))
    return { tone: "accent", icon: Icon.Lock };
  if (action.startsWith("price")) return { tone: "info", icon: Icon.Prices };
  if (action.startsWith("import")) return { tone: "info", icon: Icon.Imports };
  if (action.startsWith("seller") || action.startsWith("buyer"))
    return { tone: "accent", icon: Icon.Buyers };
  return { tone: "neutral", icon: Icon.Info };
}

export function ActivityPage() {
  useTicker(30_000);

  const [search, setSearch] = useSearchParams();
  const tabParam = search.get("tab");
  const tab = tabParam === "reports" ? "reports" : tabParam === "exits" ? "exits" : "audit";

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [q, setQ] = useState("");
  const [days, setDays] = useState<string>("7");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [open, setOpen] = useState<AuditRow | null>(null);

  const from = useMemo(
    () => (days === "0" ? undefined : new Date(Date.now() - Number(days) * 86_400_000).toISOString()),
    [days],
  );

  const params = {
    q: q.trim() || undefined,
    action: filters.action || undefined,
    actor: filters.actor || undefined,
    entity: filters.entity_type || undefined,
    from_: from,
    page,
    page_size: pageSize,
  };

  const events = useQuery({
    queryKey: ["audit", params],
    queryFn: () => api.audit(params),
    placeholderData: (previous) => previous,
  });
  const actions = useQuery({ queryKey: ["audit-actions"], queryFn: api.auditActions });
  /* A buyer is written down by its key. Everywhere else in the app it is called by the name
     the operator gave it, so `tg_get2` in this column is the only place the reader has to
     translate. */
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const buyerName = useMemo(
    () => new Map((buyers.data ?? []).map((buyer) => [buyer.key, buyer.display_name])),
    [buyers.data],
  );

  const rows = events.data?.items ?? [];
  const total = events.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  /* Most work is not part of a run, so on an ordinary page this column is fifty em dashes
     and sixty-two pixels wide. It appears when a row on the page actually belongs to a run,
     which is the only time its answer is worth reading. */
  const anyRun = rows.some((row) => row.run_id);

  const columns: Column<AuditRow>[] = [
    {
      key: "at",
      header: "When",
      width: "104px",
      value: (row) => row.at,
      /* The clock, not "how long ago".
         Every row said `27m ago`, and a burst of work writes twenty-five rows inside one
         minute — so twenty-five rows read the same and none of them could be put in order
         or matched against anything outside this screen. The time to the second does both,
         in less room. "How long ago" is still one hover away, where a rough answer is all
         anybody wants it for. The day only appears when the row is not from today. */
      render: (row) => (
        <Tooltip tip={new Date(row.at).toLocaleString()}>
          <span className="font-mono tabular-nums text-muted">
            {whenWords(row.at)}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "action",
      header: "Action",
      width: "210px",
      filter: "select",
      options: actions.data ?? [],
      value: (row) => row.action,
      render: (row) => {
        const { tone, icon: Glyph } = toneFor(row.action);
        return (
          <Tooltip tip={row.action}>
            <span className="flex items-center gap-1.5">
              <Glyph size={13} {...ICON} className="shrink-0 text-faint" />
              <Pill value={actionWords(row.action)} kind="plain" tone={tone} />
            </span>
          </Tooltip>
        );
      },
    },
    {
      key: "entity_type",
      header: "Entity",
      width: "104px",
      filter: "select",
      value: (row) => row.entity_type ?? "",
      render: (row) =>
        row.entity_type ? (
          <span className="text-muted">{row.entity_type}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "entity_id",
      header: "Subject",
      width: "168px",
      value: (row) => row.entity_id ?? "",
      /* A subject is whatever the entity is named by: a number for an account, a name for a
         buyer, a row id for everything else. A bare `15` under a heading that says *Subject*
         is not a subject, so an id wears its hash. */
      render: (row) => {
        if (!row.entity_id) return <span className="text-faint">—</span>;
        if (row.entity_type === "buyer")
          return (
            <Tooltip tip={row.entity_id}>
              <span className="truncate text-muted">
                {buyerName.get(row.entity_id) ?? row.entity_id}
              </span>
            </Tooltip>
          );
        if (/^\d+$/.test(row.entity_id) && row.entity_id.length < 7)
          return <span className="font-mono tabular-nums text-muted">#{row.entity_id}</span>;
        return <CopyValue value={row.entity_id} />;
      },
    },
    {
      key: "actor",
      header: "Actor",
      width: "110px",
      filter: "select",
      value: (row) => row.actor,
      render: (row) => (
        <Tooltip tip={row.actor}>
          <span className="truncate text-muted">
            {actorWords(row.actor)}
          </span>
        </Tooltip>
      ),
      hideBelow: "md",
    },
    ...(anyRun
      ? [
          {
            key: "run",
            header: "Run",
            width: "62px",
            align: "right" as const,
            value: (row: AuditRow) => row.run_id ?? "",
            render: (row: AuditRow) =>
              row.run_id ? (
                <span className="font-mono tabular-nums text-muted">#{row.run_id}</span>
              ) : (
                <span className="text-faint">—</span>
              ),
            hideBelow: "lg" as const,
          },
        ]
      : []),
    {
      key: "detail",
      header: "Detail",
      // Free text — give it the slack rather than truncating at 200px beside an empty spacer.
      grow: true,
      width: "220px",
      value: (row) => row.note ?? summarise(row),
      render: (row) => (
        <span className="line-clamp-1 text-muted">{row.note ?? summarise(row)}</span>
      ),
    },
  ];

  return (
    <Page>
      <PageHeader
        title={
          tab === "reports"
            ? "Audit Reports & Analytics"
            : tab === "exits"
              ? "Proxy Exits History"
              : "Audits & Logs"
        }
        actions={
          tab === "audit" ? (
            <Button onClick={() => events.refetch()} loading={events.isFetching}>
              <Icon.Refresh size={12} {...ICON} />
              Refresh
            </Button>
          ) : undefined
        }
        tools={
          tab === "audit" ? (
            <>
              <SearchInput
                className="w-full sm:w-56"
                value={q}
                onChange={(value) => {
                  setQ(value);
                  setPage(1);
                }}
                placeholder="Action, subject, actor or note"
              />
              <Segmented
                value={days}
                onChange={(value) => {
                  setDays(value);
                  setPage(1);
                }}
                options={RANGES.map((entry) => ({ value: entry.value, label: entry.label }))}
              />
              {/* Boxed rather than given a width class: `selectClass` already carries
                  `w-full`, and two width utilities on one element is a coin toss. */}
              <div className="w-full sm:w-[136px]">
                <select
                  aria-label="What the events are about"
                  value={filters.entity_type ?? ""}
                  onChange={(event) => {
                    setFilters({ ...filters, entity_type: event.target.value });
                    setPage(1);
                  }}
                  className={selectClass}
                >
                  <option value="">Every entity</option>
                  {/* Every entity_type the backend actually writes. */}
                  {[
                    "account",
                    "buyer",
                    "seller",
                    "vault",
                    "import",
                    "task",
                    "run",
                    "offer",
                    "sale",
                    "proxy",
                  ].map((entity) => (
                    <option key={entity} value={entity}>
                      {entity}
                    </option>
                  ))}
                </select>
              </div>
              {(q || filters.action || filters.actor || filters.entity_type) && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setQ("");
                    setFilters({});
                    setPage(1);
                  }}
                >
                  <Icon.X size={11} {...ICON} />
                  Clear
                </Button>
              )}
              <span className="ml-auto text-xs text-faint">
                Append-only · written with the change it describes
              </span>
            </>
          ) : undefined
        }
      />

      <PageFill>
        <Panel fill bodyClassName="p-0">
          <Tabs
            value={tab}
            onChange={(next) => {
              const nextParams = new URLSearchParams(search);
              if (next === "audit") {
                nextParams.delete("tab");
              } else {
                nextParams.set("tab", next);
              }
              setSearch(nextParams);
            }}
            tabs={[
              {
                value: "audit",
                label: "Audit Log",
                icon: <Icon.ActivityLog size={12} {...ICON} />,
              },
              {
                value: "reports",
                label: "Audit Reports",
                icon: <Icon.Report size={12} {...ICON} />,
              },
              {
                value: "exits",
                label: "Proxy Exits History",
                icon: <Icon.Globe size={12} {...ICON} />,
              },
            ]}
          />

          {tab === "reports" ? (
            <div className="scroll-area min-h-0 flex-1">
              <AuditReportsTab
                actionLabels={ACTION_WORDS}
                onNavigateToAuditLog={(filter) => {
                  const nextParams = new URLSearchParams(search);
                  nextParams.delete("tab");
                  setSearch(nextParams);
                  if (filter?.action) {
                    const action = filter.action;
                    setFilters((prev) => ({ ...prev, action }));
                  }
                  if (filter?.entity) {
                    const entity = filter.entity;
                    setFilters((prev) => ({ ...prev, entity_type: entity }));
                  }
                  setPage(1);
                }}
              />
            </div>
          ) : tab === "exits" ? (
            <div className="scroll-area min-h-0 flex-1 p-3">
              <ExitsPanel />
            </div>
          ) : (
            <DataTable
              id="activity"
              rows={rows}
              columns={columns}
              getKey={(row) => row.id}
              slStart={(page - 1) * pageSize}
              searchable={false}
              loading={events.isLoading}
              error={events.error}
              onRetry={() => events.refetch()}
              onRowClick={setOpen}
              activeKey={open?.id}
              filters={filters}
              onFiltersChange={(next) => {
                setFilters(next);
                setPage(1);
              }}
              dense
              empty={
                <EmptyState
                  title={q ? "Nothing matches that" : "No activity in this window"}
                  hint={
                    q
                      ? "Try a shorter term, or widen the date range."
                      : "Widen the range to see older events."
                  }
                  icon={<Icon.History size={16} {...ICON} />}
                />
              }
              footer={
                <Pagination
                  page={page}
                  pages={pages}
                  total={total}
                  pageSize={pageSize}
                  onPageSize={(next) => {
                    setPageSize(next);
                    setPage(1);
                  }}
                  onPage={setPage}
                  unit="event"
                />
              }
            />
          )}
        </Panel>
      </PageFill>

      {open && <EventDrawer event={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

/** A one-line reading of the payload, for the table. The drawer shows it verbatim. */
/**
 * The payload as a line of English.
 *
 * It printed the database's own keys and every one of them, empty or not — so a verified
 * account read `liveness: alive · availability: sellable · detail:`, ending on a key with
 * nothing after it, and a proxy check read `proxy_id: 54 · probe_ms: 328`. A key with no
 * value says less than no key at all, and an underscore is not a word. Empty entries are
 * dropped, the rest are named the way the operator names them, and anything the app has not
 * met yet still reads as words rather than as a column name.
 */
function summarise(row: AuditRow): string {
  const after = row.after ?? {};
  const parts = Object.entries(after)
    .filter(([, value]) => !isBlank(value))
    .slice(0, 3)
    .map(([key, value]) => `${keyWords(key)} ${format(value)}`);
  return parts.length ? parts.join(" · ") : "—";
}

/** Nothing worth printing: no value, an empty string, an empty list or an empty object. */
function isBlank(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "string") return value.trim() === "";
  if (Array.isArray(value)) return value.length === 0;
  if (typeof value === "object") return Object.keys(value as object).length === 0;
  return false;
}

/** The words for a payload key. Anything unmapped loses its underscores and its colon. */
const KEY_WORDS: Record<string, string> = {
  proxy_id: "exit",
  probe_ms: "answered in",
  new_sales: "new sales",
  price_cents: "price",
  offer_id: "offer",
  source_path: "from",
  entity_id: "id",
  api_hash: "field",
};

function keyWords(key: string): string {
  return `${KEY_WORDS[key] ?? key.replace(/_/g, " ")}:`;
}

function format(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object")
    return Array.isArray(value) ? `${value.length} item${value.length === 1 ? "" : "s"}` : "{…}";
  return String(value);
}

function EventDrawer({ event, onClose }: { event: AuditRow; onClose: () => void }) {
  const { tone, icon: Glyph } = toneFor(event.action);
  return (
    <Drawer
      /* The drawer is where the code belongs. The table says what happened in the operator's
         words; this says it in the database's, because the row that settles an argument has
         to be quotable. */
      title={actionWords(event.action)}
      subtitle={
        <>
          {new Date(event.at).toLocaleString()} · <RelativeTime value={event.at} /> ·{" "}
          <span className="font-mono">{event.action}</span>
        </>
      }
      onClose={onClose}
      width="max-w-lg"
    >
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <Glyph size={15} {...ICON} className="text-faint" />
          <Pill value={event.action} kind="plain" tone={tone} />
          {event.run_id && <Pill value={`run #${event.run_id}`} kind="plain" tone="neutral" />}
        </div>

        <div>
          <Row label="Actor">{event.actor}</Row>
          <Row label="Entity">{event.entity_type ?? "—"}</Row>
          <Row label="Subject">
            {event.entity_id ? <CopyValue value={event.entity_id} /> : "—"}
          </Row>
          <Row label="Record">#{event.id}</Row>
        </div>

        {event.note && (
          <p className="rounded-[6px] bg-sunken px-3 py-2 text-sm leading-relaxed text-ink">
            {event.note}
          </p>
        )}

        <Payload title="Before" value={event.before} />
        <Payload title="After" value={event.after} />

        <p className="flex gap-2 text-xs leading-relaxed text-muted">
          <Icon.Info size={12} {...ICON} className="mt-px shrink-0 text-faint" />
          Written in the same transaction as the change itself. If this row exists, the change
          happened; if it does not, the change did not.
        </p>
      </div>
    </Drawer>
  );
}

function Payload({ title, value }: { title: string; value: Record<string, unknown> | null }) {
  if (!value || Object.keys(value).length === 0) return null;
  return (
    <div>
      <p className="mb-1 text-xs font-semibold uppercase tracking-[0.05em] text-faint">
        {title}
      </p>
      <pre className="scroll-area max-h-52 rounded-[6px] border border-line bg-sunken p-2.5 font-mono text-xs leading-relaxed text-ink">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}
