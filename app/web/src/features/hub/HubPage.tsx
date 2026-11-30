/**
 * The hub, on center.sabamobela.com (H-16, D220): the fleet of desktops and the one event log.
 *
 * Three tabs: *Overview* (who is online, the log in numbers, two charts), *Installations* (every
 * desktop the hub has met, online first) and *Event log* (newest first, a page at a time, the
 * chain checked on demand). Read through this site's server, which signs for the person asking;
 * the site's alone (`onAServer.ts`), and only for `hub.read`.
 *
 * *Accounts* and *Assignments* (H-30, H-34): the inventory at the hub, and who holds what; a
 * person with `hub.assign` gives free accounts to a team computer, takes them back, and settles
 * the ones in review. *Revoke* is the website's (it owns installations, HB-14): each row links
 * there.
 */

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api } from "../../api/client";
import type {
  HubAccount,
  HubChainCheck,
  HubClient,
  HubEvent,
  HubInstallation,
  HubInstallationQuery,
  HubLimits,
} from "../../api/client";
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
  ACCOUNT_STATES,
  HUB_TABS,
  LIMIT_FIELDS,
  type AccountState,
  type HubTab,
  accountState,
  alertWords,
  batchState,
  bytes,
  dataLine,
  familyOf,
  lastFourteenDays,
  leaseEnd,
  manageUrl,
  phoneTail,
  shortId,
  tabOf,
  timeLeft,
  typeFilter,
} from "./hubView";

const TAB_ICONS: Record<HubTab, typeof Icon.Hub> = {
  overview: Icon.Dashboard,
  deliveries: Icon.Inbox,
  accounts: Icon.Inventory,
  assignments: Icon.Link,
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
      <PageFill flush className="scroll-area flex min-h-0 flex-1 flex-col gap-3 p-3 sm:gap-4 sm:p-4">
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
        ) : tab === "accounts" ? (
          <Accounts />
        ) : tab === "assignments" ? (
          <Assignments />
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
      <FleetSwitch />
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
          <span className="font-mono text-xs">
            {data.installation_id ? shortId(data.installation_id) : `center (${data.sender ?? "a key"})`}
          </span>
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
  const [stopping, setStopping] = useState<string | null>(null);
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
                    {row.kind === "house" ? (
                      // D235: the team's own tenant, which holds what the desktops import. It
                      // is nobody's account on the website, so there is no page to open.
                      <Tooltip tip={`The team's own accounts: what the desktops import. ${row.tenant_id}`}>
                        <span className="inline-flex items-center gap-1.5">
                          <Pill kind="plain" size="sm" tone="accent" value="Team" />
                          {shortId(row.tenant_id, 8)}
                        </span>
                      </Tooltip>
                    ) : (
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
                    )}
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
                    {can("hub.stop") && row.kind !== "house" && (
                      <Tooltip tip="Stop every computer of this client" describes={false}>
                        <IconButton label="Stop every computer of this client" onClick={() => setStopping(row.tenant_id)}>
                          <Icon.Stop size={14} {...ICON} />
                        </IconButton>
                      </Tooltip>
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
      {stopping && (
        <StopDialog
          title="Stop this client's computers"
          subtitle={shortId(stopping, 8)}
          warning="Every computer of this client is refused from its next call and told to sign out and wipe; nothing more is taken from it. This is for good at the hub."
          onClose={() => setStopping(null)}
          run={(reason) => api.hubStopClient(stopping, reason)}
          done="The client's computers stopped"
        />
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

/* ---------------------------------------------------------------- accounts (H-30, H-34) */

type AccountFilter = "all" | AccountState;

const PAGE = 100;

function Accounts() {
  const { can } = useCan();
  const mayAssign = can("hub.assign");
  const queryClient = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = useState<AccountFilter>("all");
  const [page, setPage] = useState(0);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [assigning, setAssigning] = useState(false);
  const list = useQuery({
    queryKey: ["hub", "accounts", filter, page],
    queryFn: () => api.hubAccounts({ state: filter === "all" ? undefined : filter, limit: PAGE, offset: page * PAGE }),
    refetchInterval: 30_000,
    placeholderData: (previous) => previous,
  });
  const unassign = useMutation({
    mutationFn: () => api.hubUnassign([...picked]),
    onSuccess: (done) => {
      queryClient.invalidateQueries({ queryKey: ["hub", "accounts"] });
      setPicked(new Set());
      toast.success(
        `${plural(done.unassigned, "account")} taken back`,
        done.skipped ? `${plural(done.skipped, "account")} kept: a lease is live, or none was assigned.` : undefined,
      );
    },
    onError: (error) => toast.error("Not taken back", problemOf(error)?.detail),
  });
  const counts = list.data?.by_state;
  const options: { value: AccountFilter; label: string; count?: number | null }[] = [
    { value: "all", label: "All", count: counts ? Object.values(counts).reduce((sum, value) => sum + value, 0) : null },
    ...ACCOUNT_STATES.map((state) => ({
      value: state as AccountFilter,
      label: accountState(state).label,
      count: counts ? (counts[state] ?? 0) : null,
    })),
  ];
  const rows = list.data?.items ?? [];
  const allPicked = rows.length > 0 && rows.every((row) => picked.has(row.account_id));
  const toggle = (id: string) =>
    setPicked((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / PAGE)) : 1;
  return (
    <Panel
      fill
      title="Accounts"
      meta={list.data ? plural(list.data.total, "account") : undefined}
      icon={<Icon.Inventory size={14} {...ICON} />}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {mayAssign && picked.size > 0 && (
            <>
              <Button size="sm" variant="primary" onClick={() => setAssigning(true)}>
                <Icon.Team {...ICON} />
                Assign {picked.size}
              </Button>
              <Tooltip tip="Take the picked accounts back from their computer">
                <IconButton label="Take back" onClick={() => unassign.mutate()} disabled={unassign.isPending}>
                  <Icon.Reset size={14} {...ICON} />
                </IconButton>
              </Tooltip>
            </>
          )}
          <Segmented
            size="sm"
            ariaLabel="Which accounts"
            options={options}
            value={filter}
            onChange={(next) => {
              setFilter(next);
              setPage(0);
              setPicked(new Set());
            }}
          />
        </div>
      }
    >
      {list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : !list.data ? (
        <SkeletonRows rows={8} cols={7} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<Icon.Inventory size={22} {...ICON} />}
          title={filter === "all" ? "No account at the hub yet" : "Nothing here"}
          hint={filter === "all" ? "Accounts arrive as the worker accepts clients' deliveries." : undefined}
        />
      ) : (
        <>
          <div className="scroll-area min-h-0 overflow-auto">
            <table className="w-full border-collapse text-sm" style={{ minWidth: 760 }}>
              <thead className="thead sticky top-0">
                <tr>
                  {mayAssign && (
                    <th className="w-8 border-b border-line bg-surface px-3 py-2">
                      <input
                        type="checkbox"
                        aria-label="Pick every account on this page"
                        checked={allPicked}
                        onChange={() => setPicked(allPicked ? new Set() : new Set(rows.map((row) => row.account_id)))}
                      />
                    </th>
                  )}
                  {["Number", "Country", "Client", "State", "Assigned to", "Lease", "Arrived"].map((head) => (
                    <th key={head} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                      {head}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <AccountRow
                    key={row.account_id}
                    row={row}
                    mayAssign={mayAssign}
                    picked={picked.has(row.account_id)}
                    onPick={toggle}
                  />
                ))}
              </tbody>
            </table>
          </div>
          {pages > 1 && (
            <div className="flex items-center justify-end gap-2 border-t border-line px-3 py-2 text-sm text-muted">
              <span className="tabular-nums">
                Page {page + 1} of {pages}
              </span>
              <Button size="sm" variant="ghost" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>
                Previous
              </Button>
              <Button size="sm" variant="ghost" disabled={page + 1 >= pages} onClick={() => setPage((value) => value + 1)}>
                Next
              </Button>
            </div>
          )}
        </>
      )}
      {assigning && (
        <AssignDialog
          accountIds={[...picked]}
          onClose={() => setAssigning(false)}
          onDone={() => {
            setAssigning(false);
            setPicked(new Set());
          }}
        />
      )}
    </Panel>
  );
}

function AccountRow({
  row,
  mayAssign,
  picked,
  onPick,
}: {
  row: HubAccount;
  mayAssign: boolean;
  picked: boolean;
  onPick: (id: string) => void;
}) {
  const state = accountState(row.state);
  const pill = <Pill kind="plain" size="sm" tone={state.tone} value={state.label} dot />;
  return (
    <tr className={cx("border-b border-line hover:bg-sunken", picked && "bg-accent-soft")}>
      {mayAssign && (
        <td className="px-3 py-2">
          <input
            type="checkbox"
            aria-label={`Pick ${phoneTail(row.phone_tail)}`}
            checked={picked}
            onChange={() => onPick(row.account_id)}
          />
        </td>
      )}
      <td className="px-3 py-2 font-mono text-xs">{phoneTail(row.phone_tail)}</td>
      <td className="px-3 py-2">{row.country ?? <span className="text-faint">-</span>}</td>
      <td className="px-3 py-2 font-mono text-xs">
        <Tooltip tip={row.tenant_id}>
          <span>{shortId(row.tenant_id, 6)}</span>
        </Tooltip>
      </td>
      <td className="px-3 py-2">
        {row.review_reason ? (
          <Tooltip tip={row.review_reason}>
            <span>{pill}</span>
          </Tooltip>
        ) : (
          pill
        )}
      </td>
      <td className="px-3 py-2 font-mono text-xs">
        {row.assigned_installation ? shortId(row.assigned_installation, 6) : <span className="text-faint">-</span>}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-xs">
        {row.lease ? (
          <span className="inline-flex items-center gap-1 tabular-nums">
            <Icon.Clock size={12} {...ICON} />
            {timeLeft(row.lease.expires_at)} · #{row.lease.fencing}
          </span>
        ) : (
          <span className="text-faint">-</span>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2">
        <RelativeTime value={row.created_at} />
      </td>
    </tr>
  );
}

function AssignDialog({ accountIds, onClose, onDone }: { accountIds: string[]; onClose: () => void; onDone: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [chosen, setChosen] = useState<string | null>(null);
  const team = useQuery({
    queryKey: ["hub", "installations", "team-for-assign"],
    queryFn: () => api.hubInstallations({ kind: "team", state: "active", limit: 200 }),
  });
  const save = useMutation({
    mutationFn: () => api.hubAssign(accountIds, chosen ?? ""),
    onSuccess: (done) => {
      queryClient.invalidateQueries({ queryKey: ["hub", "accounts"] });
      toast.success(
        `${plural(done.assigned, "account")} assigned`,
        done.skipped ? `${plural(done.skipped, "account")} skipped: only free accounts can be assigned.` : undefined,
      );
      onDone();
    },
    onError: (error) => toast.error("Not assigned", problemOf(error)?.detail),
  });
  return (
    <Modal
      title={`Assign ${plural(accountIds.length, "account")}`}
      subtitle="To one of the team's computers. Only free accounts move."
      onClose={onClose}
      width="sm"
      icon={<Icon.Team size={14} {...ICON} />}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!chosen} loading={save.isPending} onClick={() => save.mutate()}>
            <Icon.Check {...ICON} />
            Assign
          </Button>
        </div>
      }
    >
      {team.isError ? (
        <ErrorState error={team.error} onRetry={() => team.refetch()} />
      ) : !team.data ? (
        <SkeletonRows rows={4} cols={2} />
      ) : team.data.items.length === 0 ? (
        <EmptyState icon={<Icon.Devices size={22} {...ICON} />} title="No team computer has connected yet" />
      ) : (
        <ul className="flex flex-col gap-1" role="radiogroup" aria-label="Team computers">
          {team.data.items.map((item: HubInstallation) => (
            <li key={item.installation_id}>
              <label
                className={cx(
                  "flex cursor-pointer items-center gap-3 rounded-md border border-line px-3 py-2 text-sm hover:bg-sunken",
                  chosen === item.installation_id && "border-accent bg-accent-soft",
                )}
              >
                <input
                  type="radio"
                  name="team-computer"
                  checked={chosen === item.installation_id}
                  onChange={() => setChosen(item.installation_id)}
                />
                <span className="font-mono text-xs">{shortId(item.installation_id, 8)}</span>
                <span className="ml-auto inline-flex items-center gap-1 text-xs text-muted">
                  {item.online ? <Icon.Online size={12} {...ICON} /> : null}
                  <RelativeTime value={item.last_seen_at} />
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}

/* ---------------------------------------------------------------- assignments (H-30, H-34) */

function Assignments() {
  const { can } = useCan();
  const mayAssign = can("hub.assign");
  const queryClient = useQueryClient();
  const toast = useToast();
  const live = useQuery({
    queryKey: ["hub", "leases", "active"],
    queryFn: () => api.hubLeases({ state: "active", limit: 200 }),
    refetchInterval: 15_000,
  });
  const review = useQuery({
    queryKey: ["hub", "accounts", "review", 0],
    queryFn: () => api.hubAccounts({ state: "review", limit: 200 }),
    refetchInterval: 30_000,
  });
  const ended = useQuery({
    queryKey: ["hub", "leases", "expired"],
    queryFn: () => api.hubLeases({ state: "expired", limit: 20 }),
    refetchInterval: 60_000,
  });
  const settle = useMutation({
    mutationFn: ({ id, to }: { id: string; to: "available" | "gone" }) => api.hubSettleReview(id, to),
    onSuccess: (done) => {
      queryClient.invalidateQueries({ queryKey: ["hub", "accounts"] });
      toast.success(done.state === "gone" ? "Marked gone" : "Back to free", undefined);
    },
    onError: (error) => toast.error("Not settled", problemOf(error)?.detail),
  });
  const lastEnded = ended.data?.items[0];
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Being worked" value={live.data ? live.data.live : "..."} icon={<Icon.Link size={14} {...ICON} />} />
        <Stat
          label="In review"
          value={live.data ? live.data.in_review : "..."}
          icon={<Icon.Alert size={14} {...ICON} />}
          tone={live.data && live.data.in_review > 0 ? "warn" : undefined}
        />
        <Stat
          label="Ran out lately"
          value={ended.data ? ended.data.items.length : "..."}
          icon={<Icon.Clock size={14} {...ICON} />}
        />
      </div>
      <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-2">
        <Panel
          fill
          title="Held now"
          meta={live.data ? plural(live.data.live, "lease") : undefined}
          icon={<Icon.Link size={14} {...ICON} />}
        >
          {live.isError ? (
            <ErrorState error={live.error} onRetry={() => live.refetch()} />
          ) : !live.data ? (
            <SkeletonRows rows={5} cols={4} />
          ) : live.data.items.length === 0 ? (
            <EmptyState icon={<Icon.Link size={22} {...ICON} />} title="Nobody is working an account now" />
          ) : (
            <div className="scroll-area min-h-0 overflow-auto">
              <table className="w-full border-collapse text-sm">
                <thead className="thead sticky top-0">
                  <tr>
                    {["Number", "Computer", "Lease", "Left"].map((head) => (
                      <th key={head} className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">
                        {head}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {live.data.items.map((row) => (
                    <tr key={row.lease_id} className="border-b border-line hover:bg-sunken">
                      <td className="px-3 py-2 font-mono text-xs">
                        {phoneTail(row.phone_tail)} {row.country && <span className="text-faint">{row.country}</span>}
                      </td>
                      <td className="px-3 py-2 font-mono text-xs">{shortId(row.installation_id, 6)}</td>
                      <td className="px-3 py-2 tabular-nums text-muted">#{row.fencing}</td>
                      <td className="whitespace-nowrap px-3 py-2 tabular-nums">{timeLeft(row.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel
          fill
          title="In review"
          meta={review.data ? plural(review.data.total, "account") : undefined}
          icon={<Icon.Alert size={14} {...ICON} />}
        >
          {review.isError ? (
            <ErrorState error={review.error} onRetry={() => review.refetch()} />
          ) : !review.data ? (
            <SkeletonRows rows={5} cols={3} />
          ) : review.data.items.length === 0 ? (
            <EmptyState icon={<Icon.Ok size={22} {...ICON} />} title="Nothing waits for review" />
          ) : (
            <ul className="scroll-area flex min-h-0 flex-col overflow-auto">
              {review.data.items.map((row) => (
                <li key={row.account_id} className="flex items-start gap-3 border-b border-line px-3 py-2 text-sm">
                  <span className="font-mono text-xs">{phoneTail(row.phone_tail)}</span>
                  <span className="min-w-0 flex-1 text-muted">{row.review_reason ?? "In review."}</span>
                  {mayAssign && (
                    <span className="flex shrink-0 gap-1">
                      <Tooltip tip="It is fine: free again, for the computer it is assigned to">
                        <IconButton
                          label="Back to free"
                          disabled={settle.isPending}
                          onClick={() => settle.mutate({ id: row.account_id, to: "available" })}
                        >
                          <Icon.Ok size={14} {...ICON} />
                        </IconButton>
                      </Tooltip>
                      <Tooltip tip="It cannot be worked again: gone">
                        <IconButton
                          label="Mark gone"
                          disabled={settle.isPending}
                          onClick={() => settle.mutate({ id: row.account_id, to: "gone" })}
                        >
                          <Icon.Fail size={14} {...ICON} />
                        </IconButton>
                      </Tooltip>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {lastEnded && (
            <div className="border-t border-line px-3 py-2 text-xs text-muted">
              Last ended: {leaseEnd(lastEnded.end_reason, lastEnded.outcome)} ·{" "}
              <RelativeTime value={lastEnded.ended_at} />
            </div>
          )}
        </Panel>
      </div>
    </div>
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
  const { can } = useCan();
  const [stopping, setStopping] = useState(false);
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
      <td className="whitespace-nowrap px-3 py-2 text-right">
        {can("hub.stop") && row.state !== "revoked" && (
          <Tooltip tip="Stop this computer at the hub" describes={false}>
            <IconButton label="Stop this computer at the hub" onClick={() => setStopping(true)}>
              <Icon.Stop size={14} {...ICON} />
            </IconButton>
          </Tooltip>
        )}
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
        {stopping && (
          <StopDialog
            title="Stop this computer"
            subtitle={shortId(row.installation_id, 8)}
            warning="It is refused from its next call and told to sign out and wipe what it was given; its leases end and their accounts go to review. This is for good at the hub."
            onClose={() => setStopping(false)}
            run={(reason) => api.hubStopInstallations([row.installation_id], reason)}
            done="Computer stopped"
          />
        )}
      </td>
    </tr>
  );
}

/* ---------------------------------------------------------------- the kill switch (H-33) */

function StopDialog({
  title,
  subtitle,
  warning,
  onClose,
  run,
  done,
  danger = true,
}: {
  title: string;
  subtitle?: string;
  warning: string;
  onClose: () => void;
  run: (reason: string) => Promise<unknown>;
  done: string;
  danger?: boolean;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => run(reason.trim()),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["hub"] });
      toast.success(done, undefined);
      onClose();
    },
    onError: (error) => toast.error("Not done", problemOf(error)?.detail),
  });
  return (
    <Modal
      title={title}
      subtitle={subtitle}
      onClose={onClose}
      width="sm"
      icon={<Icon.Stop size={14} {...ICON} />}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant={danger ? "danger" : "primary"}
            disabled={reason.trim().length < 3}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            <Icon.Check {...ICON} />
            {title}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3 text-left">
        <Callout tone={danger ? "bad" : "info"}>{warning}</Callout>
        <Field label="Why (kept with it)">
          <input
            className={inputClass}
            value={reason}
            maxLength={300}
            onChange={(event) => setReason(event.target.value)}
            placeholder="A stolen laptop, a client's request..."
          />
        </Field>
      </div>
    </Modal>
  );
}

function FleetSwitch() {
  const { can } = useCan();
  const [asking, setAsking] = useState(false);
  const state = useQuery({ queryKey: ["hub", "stop"], queryFn: api.hubStopState, refetchInterval: 30_000 });
  if (!state.data) return null;
  const stopped = state.data.stopped;
  if (!stopped && !can("hub.stop")) return null;
  return (
    <div
      className={cx(
        "flex flex-wrap items-center gap-3 rounded-lg border px-3 py-2 text-sm",
        stopped ? "border-bad bg-bad-soft" : "border-line",
      )}
    >
      <Icon.Stop size={16} {...ICON} className={stopped ? "text-bad" : "text-muted"} />
      <span className="min-w-0 flex-1">
        {stopped ? (
          <>
            <strong>Every computer is stopped at the hub.</strong>{" "}
            <span className="text-muted">
              {state.data.reason}
              {state.data.set_by ? ` - ${state.data.set_by}` : ""}
            </span>
          </>
        ) : (
          <span className="text-muted">The kill switch: stop every computer at once, until it is started again.</span>
        )}
      </span>
      {can("hub.stop") && (
        <Button size="sm" variant={stopped ? "primary" : "danger"} onClick={() => setAsking(true)}>
          {stopped ? "Start again" : "Stop every computer"}
        </Button>
      )}
      {asking && (
        <StopDialog
          title={stopped ? "Start every computer again" : "Stop every computer"}
          warning={
            stopped
              ? "Every computer is served again from its next call."
              : "Every program -- clients' and the team's -- is refused until this is turned off. Nothing is revoked; leases that cannot be renewed run out to review."
          }
          danger={!stopped}
          onClose={() => setAsking(false)}
          run={(reason) => api.hubStopFleet(!stopped, reason)}
          done={stopped ? "Computers started again" : "Every computer stopped"}
        />
      )}
    </div>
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
      <Anchors />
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
  if (check.anchor_broken) {
    return (
      <Callout compact tone="bad" icon={<Icon.Insecure size={14} {...ICON} />} className="m-2">
        The log no longer ends where it was anchored on {check.anchor_broken}: entries up to that day were changed.
      </Callout>
    );
  }
  return check.ok ? (
    <Callout compact tone="good" icon={<Icon.Secure size={14} {...ICON} />} className="m-2">
      Every one of {check.entries.toLocaleString()} entries holds: nothing was changed or removed
      {check.anchors ? `, and every one of ${check.anchors} daily anchors agrees` : ""}.
    </Callout>
  ) : (
    <Callout compact tone="bad" icon={<Icon.Insecure size={14} {...ICON} />} className="m-2">
      {check.broken_at
        ? `The chain breaks at entry ${check.broken_at}: it, or the one before it, was changed or removed.`
        : "The chain's head does not match its last entry: entries at its end were changed or removed."}
    </Callout>
  );
}

/** The hub's daily anchors as this copy keeps them (H-41): a row a day, newest first. */
function Anchors() {
  const [open, setOpen] = useState(false);
  const anchors = useQuery({ queryKey: ["hub", "anchors"], queryFn: api.hubAnchors, enabled: open });
  const changed = anchors.data?.items.filter((item) => item.changed_hash) ?? [];
  return (
    <div className="mx-2 mb-2 rounded-lg border border-line text-sm">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-muted hover:text-ink"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        <Icon.Secure size={14} {...ICON} />
        <span className="flex-1">Daily anchors, kept on this site{anchors.data?.off_server ? " and sent off the server" : ""}</span>
        <Icon.Down size={14} {...ICON} className={open ? "rotate-180" : undefined} />
      </button>
      {open && (
        <div className="border-t border-line">
          {anchors.isError ? (
            <ErrorState error={anchors.error} onRetry={() => anchors.refetch()} />
          ) : !anchors.data ? (
            <SkeletonRows rows={3} cols={3} />
          ) : anchors.data.items.length === 0 ? (
            <p className="px-3 py-2 text-muted">None yet: the first is written after the hub's first full day.</p>
          ) : (
            <>
              {changed.length > 0 && (
                <Callout compact tone="bad" className="m-2">
                  The hub now says something else for {changed.map((item) => item.day).join(", ")} than it said then.
                </Callout>
              )}
              <ul className="max-h-60 overflow-auto">
                {anchors.data.items.map((item) => (
                  <li key={item.day} className="flex items-center gap-3 border-b border-line px-3 py-1.5 last:border-b-0">
                    <span className="tabular-nums">{item.day}</span>
                    <span className="tabular-nums text-muted">#{item.chain_seq}</span>
                    <Tooltip tip={item.chain_hash}>
                      <span className="min-w-0 flex-1 truncate font-mono text-xs">{item.chain_hash}</span>
                    </Tooltip>
                    {item.sent_at ? (
                      <Tooltip tip="Sent off the server">
                        <span>
                          <Icon.Ok size={14} {...ICON} className="text-good" />
                        </span>
                      </Tooltip>
                    ) : null}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}
