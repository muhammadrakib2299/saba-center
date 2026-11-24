/**
 * The hub, on center.sabamobela.com (H-16, D220): the fleet of desktops and the one event log.
 *
 * Three tabs: *Overview* (who is online, the log in numbers, two charts), *Installations* (every
 * desktop the hub has met, online first) and *Event log* (newest first, a page at a time, the
 * chain checked on demand). Read through this site's server, which signs for the person asking;
 * the site's alone (`onAServer.ts`), and only for `hub.read`.
 *
 * Nothing here changes anything. *Revoke* is the website's (it owns installations, HB-14): each
 * row links there.
 */

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api } from "../../api/client";
import type { HubChainCheck, HubClient, HubEvent, HubInstallation, HubInstallationQuery, HubLimits } from "../../api/client";
import { Bars, HBars } from "../../components/charts";
import { cx } from "../../components/cx";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  problemOf,
  inputClass,
  Modal,
  IconButton,
  Field,
  Callout,
  EmptyState,
  ErrorState,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SearchInput,
  Segmented,
  SkeletonRows,
  SkeletonTiles,
  Stat,
  Tabs,
  plural,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { useToast } from "../../components/toast";
import { useCan } from "../account/session";
import {
  HUB_TABS,
  LIMIT_FIELDS,
  type HubTab,
  alertWords,
  batchState,
  bytes,
  dataLine,
  familyOf,
  lastFourteenDays,
  manageUrl,
  shortId,
  tabOf,
  typeFilter,
} from "./hubView";

const TAB_ICONS: Record<HubTab, typeof Icon.Hub> = {
  overview: Icon.Dashboard,
  deliveries: Icon.Inbox,
  clients: Icon.Users,
  installations: Icon.Devices,
  log: Icon.ActivityLog,
  alerts: Icon.Alert,
};

export function HubPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const tab = tabOf(location.pathname);
  const status = useQuery({ queryKey: ["hub", "status"], queryFn: api.hubStatus, staleTime: 60_000 });

  return (
    <Page>
      <PageHeader title="Hub" />
      <Tabs
        label="The hub"
        value={tab}
        onChange={(next) => navigate(HUB_TABS.find((item) => item.value === next)?.path ?? "/hub")}
        tabs={HUB_TABS.map((item) => {
          const TabIcon = TAB_ICONS[item.value];
          return { value: item.value, label: item.label, icon: <TabIcon size={14} {...ICON} /> };
        })}
      />
      <PageFill flush className="scroll-area flex min-h-0 flex-1 flex-col gap-3 p-3">
        {status.isError ? (
          <ErrorState error={status.error} onRetry={() => status.refetch()} />
        ) : status.data && !status.data.connected ? (
          <EmptyState
            icon={<Icon.Hub size={22} {...ICON} />}
            title="The hub is not connected to this site yet"
            hint="It connects with the next deploy, which makes this site's key for it."
          />
        ) : tab === "overview" ? (
          <Overview />
        ) : tab === "deliveries" ? (
          <Deliveries />
        ) : tab === "clients" ? (
          <Clients />
        ) : tab === "alerts" ? (
          <Alerts />
        ) : tab === "installations" ? (
          <Installations />
        ) : (
          <EventLog />
        )}
      </PageFill>
    </Page>
  );
}

/* ---------------------------------------------------------------- overview */

function Overview() {
  const navigate = useNavigate();
  const overview = useQuery({ queryKey: ["hub", "overview"], queryFn: api.hubOverview, refetchInterval: 30_000 });
  if (overview.isError) return <ErrorState error={overview.error} onRetry={() => overview.refetch()} />;
  if (!overview.data) return <SkeletonTiles count={4} />;
  const { installations, events, tenants, accounts, deliveries } = overview.data;
  const days = lastFourteenDays(events.by_day);
  return (
    <>
      {accounts && deliveries && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat
            label="Accounts today"
            icon={<Icon.Inventory size={14} {...ICON} />}
            tone={accounts.today > 0 ? "good" : "neutral"}
            value={accounts.today}
            breakdown={[
              { label: "7 days", value: accounts.last_7_days },
              { label: "30 days", value: accounts.last_30_days },
            ]}
          />
          <Stat
            label="In the hub"
            icon={<Icon.Layers size={14} {...ICON} />}
            value={accounts.available}
            breakdown={accounts.quarantined ? [{ label: "Quarantined", value: accounts.quarantined, tone: "warn" as const }] : []}
          />
          <Stat
            label="Deliveries waiting"
            icon={<Icon.Inbox size={14} {...ICON} />}
            tone={deliveries.waiting > 0 ? "accent" : "neutral"}
            value={deliveries.waiting}
            sub={deliveries.open ? `${plural(deliveries.open, "batch", "batches")} still arriving` : "none arriving"}
            onClick={() => navigate("/hub/deliveries")}
            hint="See the deliveries"
          />
          <Stat
            label="Failed this week"
            icon={<Icon.Alert size={14} {...ICON} />}
            tone={deliveries.failed_7d > 0 ? "bad" : "neutral"}
            value={deliveries.failed_7d}
            onClick={() => navigate("/hub/deliveries?state=failed")}
            hint="See the failed deliveries"
          />
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Online now"
          icon={<Icon.Online size={14} {...ICON} />}
          tone={installations.online > 0 ? "good" : "neutral"}
          value={installations.online}
          sub={`of ${plural(installations.total - installations.revoked, "active installation")}`}
          onClick={() => navigate("/hub/installations?state=online")}
          hint="See who is online"
        />
        <Stat
          label="Installations"
          icon={<Icon.Devices size={14} {...ICON} />}
          value={installations.total}
          breakdown={[
            { label: "Clients", value: installations.clients },
            { label: "Team", value: installations.team },
            ...(installations.revoked ? [{ label: "Revoked", value: installations.revoked, tone: "bad" as const }] : []),
          ]}
          onClick={() => navigate("/hub/installations")}
          hint="See every installation"
        />
        <Stat
          label="Events today"
          icon={<Icon.ActivityLog size={14} {...ICON} />}
          tone="accent"
          value={events.today}
          sub={events.last_at ? <>last <RelativeTime value={events.last_at} /></> : "none yet"}
          onClick={() => navigate("/hub/log")}
          hint="Open the event log"
        />
        <Stat
          label="Clients sending"
          icon={<Icon.Users size={14} {...ICON} />}
          value={tenants}
          sub={`${events.all.toLocaleString()} events kept in all`}
        />
      </div>
      <div className="grid gap-3 lg:grid-cols-[2fr_1fr]">
        <Panel title="The log, day by day" meta="14 days, UTC" icon={<Icon.Calendar size={14} {...ICON} />}>
          <div className="p-3">
            <Bars data={days} height={160} emptyLabel="Nothing logged yet" />
          </div>
        </Panel>
        {accounts && accounts.by_country.length > 0 && (
          <Panel title="In the hub, by country" meta={plural(accounts.available, "account")} icon={<Icon.Globe size={14} {...ICON} />}>
            <div className="p-3">
              <HBars data={accounts.by_country.map((row) => ({ label: row.country, value: row.count }))} labelWidth={60} />
            </div>
          </Panel>
        )}
        <Panel title="Today, by type" meta={plural(events.today, "event")} icon={<Icon.Layers size={14} {...ICON} />}>
          <div className="p-3">
            {events.types_today.length ? (
              <HBars
                data={events.types_today.map((row) => ({ label: row.type, value: row.count }))}
                labelWidth={130}
                onBar={(point) => navigate(`/hub/log?type=${encodeURIComponent(point.label)}`)}
              />
            ) : (
              <EmptyState compact title="Nothing logged today" />
            )}
          </div>
        </Panel>
      </div>
    </>
  );
}

/* ---------------------------------------------------------------- deliveries (H-25) */

type DeliveryFilter = "all" | "received" | "done" | "failed" | "open";

const DELIVERY_FILTERS: { value: DeliveryFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "received", label: "Waiting" },
  { value: "open", label: "Arriving" },
  { value: "done", label: "Done" },
  { value: "failed", label: "Failed" },
];

function Deliveries() {
  const location = useLocation();
  const asked = new URLSearchParams(location.search).get("state");
  const [filter, setFilter] = useState<DeliveryFilter>(
    DELIVERY_FILTERS.some((item) => item.value === asked) ? (asked as DeliveryFilter) : "all",
  );
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["hub", "deliveries", filter],
    queryFn: () => api.hubDeliveries({ state: filter === "all" ? undefined : filter, limit: 100 }),
    refetchInterval: 15_000,
    placeholderData: (previous) => previous,
  });
  return (
    <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[3fr_2fr]">
      <Panel
        fill
        title="Deliveries"
        meta={list.data ? plural(list.data.total, "batch", "batches") : undefined}
        icon={<Icon.Inbox size={14} {...ICON} />}
        actions={<Segmented size="sm" ariaLabel="Which deliveries" options={DELIVERY_FILTERS} value={filter} onChange={setFilter} />}
      >
        {list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        ) : !list.data ? (
          <SkeletonRows rows={6} cols={5} />
        ) : list.data.items.length === 0 ? (
          <EmptyState
            icon={<Icon.Inbox size={22} {...ICON} />}
            title={filter === "all" ? "No client has sent files yet" : "Nothing here"}
            hint={filter === "all" ? "A batch appears here as a client's app sends it." : undefined}
          />
        ) : (
          <div className="scroll-area min-h-0 overflow-auto">
            <table className="w-full border-collapse text-sm" style={{ minWidth: 640 }}>
              <thead className="thead sticky top-0">
                <tr>
                  {["When", "State", "Files", "Accepted", "Duplicate", "Rejected", "Size"].map((head) => (
                    <th key={head} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                      {head}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((row) => {
                  const state = batchState(row.state);
                  return (
                    <tr
                      key={row.batch_id}
                      className={cx("cursor-pointer border-b border-line hover:bg-sunken", open === row.batch_id && "bg-accent-soft")}
                      onClick={() => setOpen(row.batch_id)}
                    >
                      <td className="whitespace-nowrap px-3 py-2">
                        <RelativeTime value={row.created_at} />
                      </td>
                      <td className="px-3 py-2">
                        <Pill kind="plain" size="sm" tone={state.tone} value={state.label} dot />
                      </td>
                      <td className="px-3 py-2 tabular-nums">{row.file_count}</td>
                      <td className="px-3 py-2 tabular-nums text-good">{row.accepted}</td>
                      <td className="px-3 py-2 tabular-nums">{row.duplicate}</td>
                      <td className="px-3 py-2 tabular-nums">{row.rejected + row.quarantined}</td>
                      <td className="px-3 py-2 tabular-nums text-muted">{bytes(row.total_bytes)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <DeliveryDetail batchId={open} />
    </div>
  );
}

function DeliveryDetail({ batchId }: { batchId: string | null }) {
  const detail = useQuery({
    queryKey: ["hub", "delivery", batchId],
    queryFn: () => api.hubDelivery(batchId as string),
    enabled: batchId !== null,
  });
  if (batchId === null) {
    return (
      <Panel title="A delivery" icon={<Icon.Inbox size={14} {...ICON} />}>
        <EmptyState compact title="Choose a delivery to see its files" />
      </Panel>
    );
  }
  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  if (!detail.data) return <SkeletonRows rows={5} cols={2} />;
  const data = detail.data;
  const state = batchState(data.state);
  return (
    <Panel
      title="A delivery"
      icon={<Icon.Inbox size={14} {...ICON} />}
      meta={<Pill kind="plain" size="sm" tone={state.tone} value={state.label} dot />}
      actions={
        <Tooltip tip="The client, on sabamobela.com" describes={false}>
          <a
            href={manageUrl({ kind: "client", tenant_id: data.tenant_id })}
            target="_blank"
            rel="noreferrer"
            aria-label="The client, on sabamobela.com"
            className="inline-flex size-7 items-center justify-center rounded-control text-muted hover:bg-sunken hover:text-ink"
          >
            <Icon.OpenExternal size={14} {...ICON} />
          </a>
        </Tooltip>
      }
    >
      <div className="flex flex-col gap-3 p-3 text-sm">
        <div className="grid grid-cols-3 gap-2">
          {(
            [
              ["Accepted", data.files.accepted, "text-good"],
              ["Duplicate", data.files.duplicate, "text-muted"],
              ["Rejected", data.files.rejected, "text-bad"],
              ["Quarantined", data.files.quarantined, "text-warn"],
              ["Waiting", data.files.received, "text-accent"],
              ["Arriving", data.files.pending, "text-muted"],
            ] as const
          ).map(([label, value, tone]) => (
            <div key={label} className="rounded-control bg-sunken px-2 py-1.5">
              <div className="text-xs text-muted">{label}</div>
              <div className={cx("font-display text-md font-extrabold tabular-nums", tone)}>{value}</div>
            </div>
          ))}
        </div>
        <p className="text-muted">
          {plural(data.file_count, "file")} · {bytes(data.total_bytes)} · from{" "}
          <span className="font-mono text-xs">{shortId(data.installation_id)}</span>
          {data.note && <> · “{data.note}”</>}
        </p>
        {data.error && <Callout compact tone="bad">{data.error}</Callout>}
        {data.problems.length > 0 && (
          <ul className="divide-y divide-line rounded-control border border-line">
            {data.problems.map((problem) => (
              <li key={problem.position} className="flex items-start gap-2 px-2 py-1.5">
                <Pill kind="plain" size="sm" tone={batchState(problem.state).tone === "bad" ? "bad" : "warn"} value={problem.state} />
                <span className="min-w-0 flex-1 text-muted">{problem.reason ?? "—"}</span>
                <span className="font-mono text-xs text-faint">#{problem.position}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

/* ---------------------------------------------------------------- clients and limits (H-24) */

function Clients() {
  const { can } = useCan();
  const [editing, setEditing] = useState<HubClient | null>(null);
  const list = useQuery({ queryKey: ["hub", "clients"], queryFn: api.hubClients, refetchInterval: 60_000 });
  return (
    <Panel
      fill
      title="Clients"
      meta={list.data ? plural(list.data.total, "client") : undefined}
      icon={<Icon.Users size={14} {...ICON} />}
    >
      {list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : !list.data ? (
        <SkeletonRows rows={6} cols={6} />
      ) : list.data.items.length === 0 ? (
        <EmptyState icon={<Icon.Users size={22} {...ICON} />} title="No client has connected a computer yet" />
      ) : (
        <div className="scroll-area min-h-0 overflow-auto">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 720 }}>
            <thead className="thead sticky top-0">
              <tr>
                {["Client", "Computers", "Batches (30 d)", "Accounts", "Last batch", "Limits", ""].map((head, index) => (
                  <th key={index} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((row) => (
                <tr key={row.tenant_id} className="border-b border-line hover:bg-sunken">
                  <td className="px-3 py-2 font-mono text-xs">
                    <Tooltip tip={row.tenant_id}>
                      <a
                        href={manageUrl({ kind: "client", tenant_id: row.tenant_id })}
                        target="_blank"
                        rel="noreferrer"
                        className="hover:underline"
                      >
                        {shortId(row.tenant_id, 8)}
                      </a>
                    </Tooltip>
                  </td>
                  <td className="px-3 py-2 tabular-nums">{row.computers}</td>
                  <td className="px-3 py-2 tabular-nums">{row.batches_30d}</td>
                  <td className="px-3 py-2 tabular-nums">{row.accounts}</td>
                  <td className="px-3 py-2">
                    <RelativeTime value={row.last_batch_at} />
                  </td>
                  <td className="px-3 py-2">
                    {Object.keys(row.own_limits).length ? (
                      <Pill kind="plain" size="sm" tone="accent" value={`${Object.keys(row.own_limits).length} changed`} />
                    ) : (
                      <span className="text-faint">the hub's</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {can("hub.manage") && (
                      <IconButton label="Change this client's limits" onClick={() => setEditing(row)}>
                        <Icon.SlidersHorizontal size={14} {...ICON} />
                      </IconButton>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && list.data && (
        <LimitsDialog client={editing} defaults={list.data.defaults} onClose={() => setEditing(null)} />
      )}
    </Panel>
  );
}

function LimitsDialog({ client, defaults, onClose }: { client: HubClient; defaults: HubLimits; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      LIMIT_FIELDS.map((field) => {
        const own = client.own_limits[field.key];
        if (own === undefined) return [field.key, ""];
        return [field.key, field.unit === "bytes" ? String(Math.round(own / 1024 ** 2)) : String(own)];
      }),
    ),
  );
  const save = useMutation({
    mutationFn: () => {
      const limits: Partial<HubLimits> = {};
      for (const field of LIMIT_FIELDS) {
        const raw = values[field.key].trim();
        if (!raw) continue;
        const number = Math.round(Number(raw));
        limits[field.key] = field.unit === "bytes" ? number * 1024 ** 2 : number;
      }
      return api.hubSetLimits(client.tenant_id, limits);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["hub", "clients"] });
      toast.success("Limits saved", "The client works under them from its next batch.");
      onClose();
    },
    onError: (error) => toast.error("Not saved", problemOf(error)?.detail),
  });
  return (
    <Modal
      title="This client's limits"
      subtitle={shortId(client.tenant_id, 8)}
      onClose={onClose}
      width="sm"
      icon={<Icon.SlidersHorizontal size={14} {...ICON} />}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
            <Icon.Check {...ICON} />
            Save
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="text-sm text-muted">Empty is the hub's own limit, shown in grey.</p>
        {LIMIT_FIELDS.map((field) => (
          <Field key={field.key} label={field.unit === "bytes" ? `${field.label} (MiB)` : field.label}>
            <input
              className={inputClass}
              inputMode="numeric"
              value={values[field.key]}
              placeholder={field.unit === "bytes" ? String(Math.round(defaults[field.key] / 1024 ** 2)) : String(defaults[field.key])}
              onChange={(event) => setValues((current) => ({ ...current, [field.key]: event.target.value }))}
            />
          </Field>
        ))}
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- alerts (H-24, H-34) */

function Alerts() {
  const queryClient = useQueryClient();
  const [all, setAll] = useState(false);
  const list = useQuery({ queryKey: ["hub", "alerts", all], queryFn: () => api.hubAlerts(!all), refetchInterval: 30_000 });
  const seen = useMutation({
    mutationFn: (alertId: number) => api.hubAlertSeen(alertId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["hub", "alerts"] }),
  });
  return (
    <Panel
      fill
      title="Alerts"
      meta={list.data ? `${list.data.unseen} unseen` : undefined}
      icon={<Icon.Alert size={14} {...ICON} />}
      actions={
        <Segmented
          size="sm"
          ariaLabel="Which alerts"
          value={all ? "all" : "unseen"}
          onChange={(next) => setAll(next === "all")}
          options={[
            { value: "unseen", label: "Unseen" },
            { value: "all", label: "All" },
          ]}
        />
      }
    >
      {list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : !list.data ? (
        <SkeletonRows rows={5} cols={3} />
      ) : list.data.items.length === 0 ? (
        <EmptyState icon={<Icon.Ok size={22} {...ICON} />} title={all ? "No alerts yet" : "Nothing new"} />
      ) : (
        <ul className="scroll-area min-h-0 divide-y divide-line overflow-auto">
          {list.data.items.map((alert) => (
            <li key={alert.alert_id} className="flex items-start gap-3 px-3 py-2">
              <span className={cx("mt-1.5 inline-block size-2 shrink-0 rounded-full", alert.seen_at ? "bg-line-strong" : "bg-warn")} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-ink">{alertWords(alert.kind)}</p>
                <p className="text-sm text-muted">{alert.message}</p>
                <p className="text-xs text-faint">
                  <RelativeTime value={alert.created_at} />
                  {alert.tenant_id && <> · client {shortId(alert.tenant_id, 8)}</>}
                  {alert.seen_by && <> · seen by {alert.seen_by}</>}
                </p>
              </div>
              {!alert.seen_at && (
                <IconButton label="Mark seen" onClick={() => seen.mutate(alert.alert_id)}>
                  <Icon.Check size={14} {...ICON} />
                </IconButton>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/* ---------------------------------------------------------------- installations */

type InstallationFilter = "all" | "online" | "client" | "team" | "revoked";

const INSTALLATION_FILTERS: { value: InstallationFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "online", label: "Online" },
  { value: "client", label: "Clients" },
  { value: "team", label: "Team" },
  { value: "revoked", label: "Revoked" },
];

function queryFor(filter: InstallationFilter, q: string): HubInstallationQuery {
  const base: HubInstallationQuery = { q: q.trim() || undefined, limit: 100 };
  if (filter === "online" || filter === "revoked") return { ...base, state: filter };
  if (filter === "client" || filter === "team") return { ...base, kind: filter };
  return base;
}

function Installations() {
  const location = useLocation();
  const asked = new URLSearchParams(location.search).get("state");
  const [filter, setFilter] = useState<InstallationFilter>(asked === "online" ? "online" : "all");
  const [search, setSearch] = useState("");
  const query = queryFor(filter, search);
  const list = useQuery({
    queryKey: ["hub", "installations", query],
    queryFn: () => api.hubInstallations(query),
    refetchInterval: 30_000,
    placeholderData: (previous) => previous,
  });
  return (
    <Panel
      fill
      title="Installations"
      meta={list.data ? plural(list.data.total, "installation") : undefined}
      icon={<Icon.Devices size={14} {...ICON} />}
      actions={
        <div className="flex flex-wrap items-center gap-1.5">
          <Segmented size="sm" ariaLabel="Which installations" options={INSTALLATION_FILTERS} value={filter} onChange={setFilter} />
          <SearchInput value={search} onChange={setSearch} placeholder="Id, client or address" className="w-48" />
        </div>
      }
    >
      {list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : !list.data ? (
        <SkeletonRows rows={6} cols={6} />
      ) : list.data.items.length === 0 ? (
        <EmptyState
          icon={<Icon.Devices size={22} {...ICON} />}
          title={filter === "all" && !search ? "No desktop has connected yet" : "Nothing matches"}
          hint={filter === "all" && !search ? "A desktop appears here the first time it signs in and reaches the hub." : undefined}
        />
      ) : (
        <div className="scroll-area min-h-0 overflow-auto">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 760 }}>
            <thead className="thead sticky top-0">
              <tr>
                {["", "Installation", "Kind", "Version", "Last seen", "Address", "First seen", ""].map((head, index) => (
                  <th key={index} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((row) => (
                <InstallationRow key={row.installation_id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function InstallationRow({ row }: { row: HubInstallation }) {
  return (
    <tr className="border-b border-line hover:bg-sunken">
      <td className="w-6 px-3 py-2">
        <Tooltip tip={row.state === "revoked" ? "Revoked" : row.online ? "Online" : "Offline"} describes={false}>
          <span
            role="img"
            aria-label={row.state === "revoked" ? "Revoked" : row.online ? "Online" : "Offline"}
            className={cx(
              "inline-block size-2 rounded-full",
              row.state === "revoked" ? "bg-bad" : row.online ? "bg-good" : "bg-line-strong",
            )}
          />
        </Tooltip>
      </td>
      <td className="px-3 py-2 font-mono text-xs">
        <Tooltip tip={row.installation_id}>
          <span>{shortId(row.installation_id)}</span>
        </Tooltip>
      </td>
      <td className="px-3 py-2">
        <Pill kind="plain" size="sm" tone={row.kind === "client" ? "accent" : "neutral"} value={row.kind === "client" ? "Client" : "Team"} />
        {row.state === "revoked" && <Pill kind="plain" size="sm" tone="bad" value="Revoked" />}
      </td>
      <td className="px-3 py-2 tabular-nums">{row.version ?? <span className="text-faint">—</span>}</td>
      <td className="px-3 py-2">
        <RelativeTime value={row.last_seen_at} />
      </td>
      <td className="px-3 py-2 font-mono text-xs">{row.last_address ?? <span className="text-faint">—</span>}</td>
      <td className="px-3 py-2">
        <RelativeTime value={row.first_seen_at} />
      </td>
      <td className="px-3 py-2 text-right">
        <Tooltip tip="Manage or revoke on sabamobela.com" describes={false}>
          <a
            href={manageUrl(row)}
            target="_blank"
            rel="noreferrer"
            aria-label="Manage or revoke on sabamobela.com"
            className="inline-flex size-7 items-center justify-center rounded-control text-muted hover:bg-sunken hover:text-ink"
          >
            <Icon.OpenExternal size={14} {...ICON} />
          </a>
        </Tooltip>
      </td>
    </tr>
  );
}

/* ---------------------------------------------------------------- the event log */

function EventLog() {
  const location = useLocation();
  const [typed, setTyped] = useState(() => new URLSearchParams(location.search).get("type") ?? "");
  const [installation, setInstallation] = useState("");
  const type = typeFilter(typed);
  const log = useInfiniteQuery({
    queryKey: ["hub", "events", type, installation.trim()],
    queryFn: ({ pageParam }) =>
      api.hubEvents({ type, installation: installation.trim() || undefined, before: pageParam, limit: 50 }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => last.before ?? undefined,
    refetchInterval: 30_000,
  });
  const verify = useMutation({ mutationFn: api.hubVerify });
  const items: HubEvent[] = log.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Panel
      fill
      title="Event log"
      meta={log.data ? `${items.length}${log.hasNextPage ? "+" : ""}` : undefined}
      icon={<Icon.ActivityLog size={14} {...ICON} />}
      actions={
        <div className="flex flex-wrap items-center gap-1.5">
          <SearchInput value={typed} onChange={setTyped} placeholder="Type: sale, intake…" className="w-40" />
          <SearchInput value={installation} onChange={setInstallation} placeholder="Installation id" className="w-40" />
          <Button size="sm" onClick={() => verify.mutate()} loading={verify.isPending} title="Check every link of the chain">
            <Icon.Secure {...ICON} />
            Verify
          </Button>
        </div>
      }
    >
      {verify.data && <ChainResult check={verify.data} />}
      {verify.isError && <ErrorState error={verify.error} />}
      {log.isError ? (
        <ErrorState error={log.error} onRetry={() => log.refetch()} />
      ) : !log.data ? (
        <SkeletonRows rows={8} cols={5} />
      ) : items.length === 0 ? (
        <EmptyState icon={<Icon.ActivityLog size={22} {...ICON} />} title={type || installation ? "Nothing matches" : "Nothing logged yet"} />
      ) : (
        <div className="scroll-area min-h-0 overflow-auto">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 760 }}>
            <thead className="thead sticky top-0">
              <tr>
                {["When", "Type", "Subject", "Details", "Installation", "#"].map((head) => (
                  <th key={head} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((event) => (
                <tr key={event.chain_seq} className="border-b border-line align-top hover:bg-sunken">
                  <td className="whitespace-nowrap px-3 py-2">
                    <RelativeTime value={event.recorded_at} />
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Tooltip tip={`Only ${familyOf(event.type)} events`}>
                      <button
                        type="button"
                        className="press font-mono text-xs text-accent hover:underline"
                        onClick={() => setTyped(familyOf(event.type))}
                      >
                        {event.type}
                      </button>
                    </Tooltip>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{event.subject ?? <span className="text-faint">—</span>}</td>
                  <td className="max-w-[340px] px-3 py-2 text-muted">
                    <Tooltip tip={JSON.stringify(event.data)} whenClipped>
                      <span className="block truncate">{dataLine(event.data)}</span>
                    </Tooltip>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">
                    <Tooltip tip="Only this installation">
                      <button
                        type="button"
                        className="press hover:underline"
                        onClick={() => setInstallation(event.installation_id)}
                      >
                        {shortId(event.installation_id)}
                      </button>
                    </Tooltip>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-faint">{event.chain_seq}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {log.hasNextPage && (
            <div className="flex justify-center p-3">
              <Button size="sm" onClick={() => log.fetchNextPage()} loading={log.isFetchingNextPage}>
                <Icon.ArrowDown {...ICON} />
                Older
              </Button>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

function ChainResult({ check }: { check: HubChainCheck }) {
  return check.ok ? (
    <Callout compact tone="good" icon={<Icon.Secure size={14} {...ICON} />} className="m-2">
      Every one of {check.entries.toLocaleString()} entries holds: nothing was changed or removed.
    </Callout>
  ) : (
    <Callout compact tone="bad" icon={<Icon.Insecure size={14} {...ICON} />} className="m-2">
      {check.broken_at
        ? `The chain breaks at entry ${check.broken_at}: it, or the one before it, was changed or removed.`
        : "The chain's head does not match its last entry: entries at its end were changed or removed."}
    </Callout>
  );
}
