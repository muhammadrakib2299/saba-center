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
 */

import { useMemo, useState } from "react";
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
  selectClass,
  useTicker,
} from "../../components/ui";

const DEFAULT_PAGE_SIZE = 50;

const RANGES = [
  { value: "1", label: "24h" },
  { value: "7", label: "7d" },
  { value: "30", label: "30d" },
  { value: "0", label: "All" },
] as const;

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

  const rows = events.data?.items ?? [];
  const total = events.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  const columns: Column<AuditRow>[] = [
    {
      key: "at",
      header: "When",
      width: "112px",
      value: (row) => row.at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.at} />
        </span>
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
          <span className="flex items-center gap-1.5">
            <Glyph size={13} {...ICON} className="shrink-0 text-faint" />
            <Pill value={row.action} kind="plain" tone={tone} />
          </span>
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
      render: (row) =>
        row.entity_id ? (
          <CopyValue value={row.entity_id} />
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "actor",
      header: "Actor",
      width: "110px",
      filter: "select",
      value: (row) => row.actor,
      render: (row) => <span className="text-muted">{row.actor}</span>,
      hideBelow: "md",
    },
    {
      key: "run",
      header: "Run",
      width: "62px",
      align: "right",
      value: (row) => row.run_id ?? "",
      render: (row) =>
        row.run_id ? (
          <span className="font-mono tabular-nums text-muted">#{row.run_id}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "lg",
    },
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
        title="Activity log"
        icon={<Icon.ActivityLog size={17} {...ICON} />}
        subtitle={
          events.isLoading
            ? "Reading the record"
            : `${total.toLocaleString()} event${total === 1 ? "" : "s"} in this window`
        }
        actions={
          <Button onClick={() => events.refetch()} loading={events.isFetching}>
            <Icon.Refresh size={12} {...ICON} />
            Refresh
          </Button>
        }
        tools={
          <>
            <SearchInput
              className="w-56"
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
            <div className="w-[136px]">
              <select
                value={filters.entity_type ?? ""}
                onChange={(event) => {
                  setFilters({ ...filters, entity_type: event.target.value });
                  setPage(1);
                }}
                className={selectClass}
              >
                <option value="">Every entity</option>
                {/* Every entity_type the backend actually writes. `task` and `offer` were missing,
                    so those rows could not be filtered to at all. */}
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
                ].map(
                  (entity) => (
                    <option key={entity} value={entity}>
                      {entity}
                    </option>
                  ),
                )}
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
            <span className="ml-auto text-[11px] text-faint">
              Append-only · written with the change it describes
            </span>
          </>
        }
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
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
        </Panel>
      </PageFill>

      {open && <EventDrawer event={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

/** A one-line reading of the payload, for the table. The drawer shows it verbatim. */
function summarise(row: AuditRow): string {
  const after = row.after ?? {};
  const keys = Object.keys(after);
  if (keys.length === 0) return "—";
  return keys
    .slice(0, 3)
    .map((key) => `${key}: ${format(after[key])}`)
    .join(" · ");
}

function format(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return Array.isArray(value) ? `${value.length} item(s)` : "{…}";
  return String(value);
}

function EventDrawer({ event, onClose }: { event: AuditRow; onClose: () => void }) {
  const { tone, icon: Glyph } = toneFor(event.action);
  return (
    <Drawer
      title={event.action}
      subtitle={new Date(event.at).toLocaleString()}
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
          <p className="rounded-[6px] bg-sunken px-3 py-2 text-[12px] leading-relaxed text-ink">
            {event.note}
          </p>
        )}

        <Payload title="Before" value={event.before} />
        <Payload title="After" value={event.after} />

        <p className="flex gap-2 text-[11px] leading-relaxed text-muted">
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
      <p className="mb-1 text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
        {title}
      </p>
      <pre className="scroll-area max-h-52 rounded-[6px] border border-line bg-sunken p-2.5 font-mono text-[11px] leading-relaxed text-ink">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}
