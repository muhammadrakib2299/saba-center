/**
 * One connected account, in full: identity, an Overview, its Conversations, the bots and
 * channels it can reach, and its synchronisation history.
 *
 * A route rather than a drawer because the detail contains two tables of its own, and because
 * a route is linkable — which is what lets the health banner on /profile deep-link to the
 * account that broke. Keyed by phone, because the whole API already is.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";

import { api, ApiError } from "../../api/client";
import type { AccountConversation, SellerRow, SyncRun } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  Callout,
  ConfirmDialog,
  Dropdown,
  EmptyState,
  ErrorState,
  Grid,
  IconButton,
  MenuDivider,
  MenuItem,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SearchInput,
  Segmented,
  SkeletonText,
  Stat,
  Toggle,
  cx,
  problemOf,
  useTicker,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Pagination } from "../../components/table";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";
import { EditSellerModal, SellerAvatar } from "./ProfilePage";

type Tab = "overview" | "conversations" | "dialogs" | "history";

const STATE_TONE: Record<string, Tone> = {
  connected: "good",
  paused: "neutral",
  cooldown: "warn",
  needs_reconnect: "bad",
  error: "bad",
};

export function AccountDetailPage() {
  useTicker(30_000);
  const { phone = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();

  const [tab, setTab] = useState<Tab>("overview");
  const [reconnecting, setReconnecting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  const seller = useQuery({
    queryKey: ["seller", phone],
    queryFn: () => api.seller(phone),
    retry: (count, error) => !(error instanceof ApiError && error.problem.status === 404) && count < 2,
  });
  const data = seller.data;

  const sync = useMutation({
    mutationFn: () => api.syncSeller(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["seller-sync-runs", phone] });
      toast.success("Re-checking", "The worker will refresh this account in a moment.");
    },
    onError: (error) => toast.error("Could not sync", problemOf(error)?.detail),
  });
  const pause = useMutation({
    mutationFn: (active: boolean) => api.patchSeller(phone, { active }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success(updated.active ? "Resumed" : "Paused", updated.state_detail);
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });
  const disconnect = useMutation({
    mutationFn: () => api.sellerDisconnect(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Forgotten locally", "The Telegram session was not signed out.");
      navigate("/profile");
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });

  if (seller.isError && seller.error instanceof ApiError && seller.error.problem.status === 404) {
    return (
      <Page>
        <PageHeader title="Account" icon={<Icon.Profile size={17} {...ICON} />} />
        <PageFill>
          <EmptyState
            title="No such connected account"
            hint="It may have been disconnected. Back to Profile to see what is connected."
            icon={<Icon.Phone size={16} {...ICON} />}
            action={
              <Button size="sm" variant="primary" onClick={() => navigate("/profile")}>
                Back to Profile
              </Button>
            }
          />
        </PageFill>
      </Page>
    );
  }

  const needsReconnect = data?.state === "needs_reconnect";

  return (
    <Page>
      <PageHeader
        title={data?.label || data?.phone_masked || phone}
        icon={<Icon.Profile size={17} {...ICON} />}
        subtitle={
          <button className="press inline-flex items-center gap-1 hover:text-ink" onClick={() => navigate("/profile")}>
            <Icon.ChevronLeft size={11} {...ICON} />
            Profile
            <span className="mx-1 text-faint">›</span>
            <span className="text-muted">{data?.label || data?.phone_masked || phone}</span>
          </button>
        }
        actions={
          data && (
            <>
              {needsReconnect ? (
                <Button variant="primary" onClick={() => setReconnecting(true)}>
                  <Icon.Refresh size={12} {...ICON} />
                  Reconnect
                </Button>
              ) : (
                <Button loading={sync.isPending} disabled={data.state === "cooldown"} onClick={() => sync.mutate()}>
                  <Icon.Refresh size={12} {...ICON} />
                  Sync now
                </Button>
              )}
              <Dropdown
                width={210}
                trigger={({ open, toggle }) => (
                  <IconButton label="More actions" active={open} onClick={toggle}>
                    <Icon.More size={16} {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem icon={<Icon.Guide size={13} {...ICON} />} onClick={() => { close(); setEditing(true); }}>
                      Rename or set role
                    </MenuItem>
                    <MenuItem
                      icon={data.active ? <Icon.Clock size={13} {...ICON} /> : <Icon.Play size={13} {...ICON} />}
                      disabled={!data.authorized || pause.isPending}
                      onClick={() => { close(); pause.mutate(!data.active); }}
                    >
                      {data.active ? "Pause" : "Resume"}
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDisconnecting(true); }}>
                      Disconnect
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </>
          )
        }
      />

      <div className="border-b border-line bg-surface px-2">
        <div className="mx-auto flex max-w-[1100px] items-center gap-0.5 overflow-x-auto scroll-x">
          {([
            { value: "overview", label: "Overview", icon: <Icon.Dashboard size={13} {...ICON} /> },
            { value: "conversations", label: "Conversations", icon: <Icon.MessageSquare size={13} {...ICON} />, count: data?.conversations },
            { value: "dialogs", label: "Bots & channels", icon: <Icon.Link size={13} {...ICON} /> },
            { value: "history", label: "Sync history", icon: <Icon.History size={13} {...ICON} /> },
          ] as const).map((entry) => {
            const active = tab === entry.value;
            return (
              <button
                key={entry.value}
                type="button"
                onClick={() => setTab(entry.value)}
                className={cx(
                  "press relative flex h-[38px] shrink-0 items-center gap-1.5 whitespace-nowrap px-3 text-[12.5px] font-medium",
                  active ? "text-ink" : "text-muted hover:text-ink",
                )}
              >
                <span className={active ? "text-accent" : "text-faint"}>{entry.icon}</span>
                {entry.label}
                {"count" in entry && entry.count ? (
                  <span className={cx("rounded-full px-1.5 text-[10.5px] font-semibold tabular-nums", active ? "bg-accent-soft text-accent" : "bg-neutral-soft text-neutral")}>
                    {entry.count}
                  </span>
                ) : null}
                {active && <span className="absolute inset-x-2 -bottom-px h-[2px] rounded-t bg-accent" />}
              </button>
            );
          })}
        </div>
      </div>

      <PageFill className="scroll-area">
        <div className="mx-auto max-w-[1100px]">
          {seller.isLoading && <SkeletonText lines={10} />}
          {seller.isError && !(seller.error instanceof ApiError && seller.error.problem.status === 404) && (
            <ErrorState error={seller.error} onRetry={() => seller.refetch()} />
          )}
          {data && tab === "overview" && <OverviewTab seller={data} onReconnect={() => setReconnecting(true)} />}
          {data && tab === "conversations" && <ConversationsTab phone={phone} />}
          {data && tab === "dialogs" && (
            <Panel title="Bots, channels and groups this account can reach" icon={<Icon.Link size={13} {...ICON} />} rise={1}>
              <DialogPicker phone={phone} onReconnect={() => setReconnecting(true)} />
            </Panel>
          )}
          {data && tab === "history" && <SyncHistoryTab phone={phone} onSyncNow={() => sync.mutate()} syncing={sync.isPending} />}
        </div>
      </PageFill>

      {reconnecting && <ConnectAccountModal initialPhone={phone} onClose={() => setReconnecting(false)} />}
      {editing && data && <EditSellerModal seller={data} onClose={() => setEditing(false)} />}
      {disconnecting && data && (
        <ConfirmDialog
          title="Disconnect this account?"
          tone="danger"
          icon={<Icon.Phone size={16} {...ICON} />}
          body={
            <>
              {data.label || data.phone_masked} will no longer read prices or send offers.
              <span className="mt-2 block text-muted">
                The Telegram session is <strong className="font-semibold text-ink">not</strong> revoked.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep it"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate()}
          onCancel={() => setDisconnecting(false)}
        />
      )}
    </Page>
  );
}

/* ================================================================ overview */

function OverviewTab({ seller, onReconnect }: { seller: SellerRow; onReconnect: () => void }) {
  const checks: { ok: boolean; label: string; detail: string }[] = [
    { ok: seller.authorized, label: "Signed in", detail: seller.authorized ? "Telegram holds a live authorisation." : "Signed out — reconnect it." },
    { ok: seller.active, label: "Active", detail: seller.active ? "Reading prices and sending offers." : "Paused — resume it to use it." },
    { ok: !seller.last_error, label: "No errors", detail: seller.last_error ?? "The last health check was clean." },
    { ok: !!seller.last_check_at, label: "Health-checked", detail: seller.last_check_at ? "Re-checked every 15 minutes." : "Not checked yet — Sync now." },
  ];

  return (
    <div className="flex flex-col gap-3">
      <Panel bodyClassName="p-4" rise={1}>
        <div className="flex flex-wrap items-center gap-4">
          <SellerAvatar seller={seller} size={64} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <p className="truncate text-[16px] font-semibold text-ink">{seller.label || seller.phone_masked}</p>
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state] ?? "neutral"} value={seller.state.replace(/_/g, " ")} />
            </div>
            <p className="mt-0.5 text-[12.5px] text-muted">
              {seller.username ? `@${seller.username}` : "no username"}
              {seller.telegram_user_id ? <span className="font-mono text-faint"> · id {seller.telegram_user_id}</span> : null}
              <span className="font-mono text-faint"> · {seller.phone_masked}</span>
            </p>
            <p className="mt-1 text-[12px] text-muted">{seller.state_detail}</p>
          </div>
          {seller.state === "needs_reconnect" && (
            <Button variant="primary" onClick={onReconnect}>
              <Icon.Refresh size={12} {...ICON} />
              Reconnect
            </Button>
          )}
        </div>
      </Panel>

      <Grid cols={4}>
        <Stat label="Conversations" value={seller.conversations} icon={<Icon.MessageSquare size={14} {...ICON} />} />
        <Stat label="Bots" value={seller.bots} icon={<Icon.Buyers size={14} {...ICON} />} />
        <Stat label="Groups" value={seller.groups} icon={<Icon.Users size={14} {...ICON} />} />
        <Stat label="Channels" value={seller.channels} icon={<Icon.Megaphone size={14} {...ICON} />} />
      </Grid>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Panel title="Connection health" icon={<Icon.Verify size={13} {...ICON} />} rise={2}>
          {checks.map((check) => (
            <div key={check.label} className="flex items-baseline gap-2 py-[3px] text-[12px]">
              <span className={cx("shrink-0 font-semibold", check.ok ? "text-good" : "text-bad")}>{check.ok ? "✓" : "✗"}</span>
              <span className="w-[104px] shrink-0 text-muted">{check.label}</span>
              <span className={cx("min-w-0 flex-1", check.ok ? "text-faint" : "text-ink")}>{check.detail}</span>
            </div>
          ))}
        </Panel>

        <Panel title="Account" icon={<Icon.Users size={13} {...ICON} />} rise={3}>
          <Row label="Role">{seller.role.replace(/_/g, " ").replace("both", "prices & offers")}</Row>
          <Row label="Last checked">{seller.last_check_at ? <RelativeTime value={seller.last_check_at} /> : "never"}</Row>
          <Row label="Next check">{seller.next_sync_at ? <RelativeTime value={seller.next_sync_at} /> : "—"}</Row>
          <Row label="Connected">{seller.created_at ? <RelativeTime value={seller.created_at} /> : "—"}</Row>
          <Row label="Total chats">{seller.dialogs.total ?? seller.conversations}</Row>
        </Panel>
      </div>

      {seller.last_error && (
        <Callout tone={seller.state === "needs_reconnect" ? "warn" : "bad"} title="The last check reported a problem">
          {seller.last_error}
        </Callout>
      )}
    </div>
  );
}

/* ============================================================ conversations */

const TYPE_OPTIONS = [
  { value: "", label: "All" },
  { value: "person", label: "People" },
  { value: "bot", label: "Bots" },
  { value: "group", label: "Groups" },
  { value: "supergroup", label: "Supergroups" },
  { value: "channel", label: "Channels" },
] as const;

function ConversationsTab({ phone }: { phone: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const [storeDetails, setStoreDetails] = useState(true);

  const scan = useQuery({
    queryKey: ["seller-scan", phone],
    queryFn: async () => {
      try {
        return await api.sellerConversationScan(phone);
      } catch (error) {
        if (error instanceof ApiError && error.problem.status === 404) return null;
        throw error;
      }
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "pending" || status === "running" ? 1500 : false;
    },
  });

  const running = scan.data?.status === "pending" || scan.data?.status === "running";

  const conversations = useQuery({
    queryKey: ["seller-conversations", phone, q, type, page],
    queryFn: () => api.sellerConversations(phone, { q: q || undefined, type: type || undefined, page, page_size: 50 }),
    enabled: !running,
  });

  const start = useMutation({
    mutationFn: () => (scan.data ? api.rescanSellerConversations(phone, storeDetails) : api.startSellerConversationScan(phone, storeDetails)),
    onSuccess: () => {
      toast.success("Scan queued", "The worker will classify this account's conversations.");
      queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] });
    },
    onError: (error) => toast.error("Could not scan", problemOf(error)?.detail),
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelSellerConversationScan(phone),
    onSuccess: () => {
      toast.success("Scan cancelled", "It was closed before it ran.");
      queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] });
    },
    onError: (error) => toast.error("Could not cancel", problemOf(error)?.detail),
  });

  const rows = conversations.data?.items ?? [];
  const total = conversations.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 50));

  return (
    <div className="flex flex-col gap-3">
      <Panel title="Classification scan" icon={<Icon.Scan size={13} {...ICON} />} rise={1}>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" loading={start.isPending} disabled={running} onClick={() => start.mutate()}>
            <Icon.Verify size={12} {...ICON} />
            {scan.data ? "Rescan now" : "Scan conversations"}
          </Button>
          {running && (
            <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              <Icon.Fail size={12} {...ICON} />
              Cancel
            </Button>
          )}
          {scan.data && (
            <span className="flex items-center gap-1.5 text-[11.5px]">
              <Pill size="sm" kind="plain" dot tone={scan.data.status === "completed" ? "good" : running ? "warn" : "bad"} value={scan.data.status} />
              {scan.data.finished_at || scan.data.started_at ? (
                <span className="text-faint">
                  {running ? "started" : "finished"} <RelativeTime value={running ? scan.data.started_at : (scan.data.finished_at ?? scan.data.started_at)} />
                </span>
              ) : null}
            </span>
          )}
          <label className="ml-auto flex items-center gap-2 text-[11.5px] text-muted">
            store one row per conversation
            <Toggle checked={storeDetails} onChange={setStoreDetails} label="store details" />
          </label>
        </div>
        {scan.data?.error && <Callout tone="bad" compact className="mt-2">{scan.data.error}</Callout>}
        {scan.data === null && !scan.isLoading && (
          <p className="mt-2 text-[12px] text-faint">
            Not classified yet. A scan opens the account read-only and counts what kind of
            conversations it holds — no messages are read or stored.
          </p>
        )}
      </Panel>

      <Panel
        title="Conversations"
        hint={total ? `${total.toLocaleString()} stored` : undefined}
        icon={<Icon.MessageSquare size={13} {...ICON} />}
        rise={2}
        busy={conversations.isFetching}
        bodyClassName="p-0"
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
          <SearchInput
            value={q}
            onChange={(next) => { setQ(next); setPage(1); }}
            placeholder="Find a chat by title or @username"
            className="w-64"
          />
          <Segmented value={type} onChange={(next) => { setType(next); setPage(1); }} options={TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} size="sm" />
          {rows.length > 0 && (
            <Button size="sm" variant="ghost" className="ml-auto" onClick={() => window.open(api.sellerConversationsExportUrl(phone), "_blank")}>
              <Icon.Export size={12} {...ICON} />
              CSV
            </Button>
          )}
        </div>

        {conversations.isLoading ? (
          <SkeletonText lines={6} />
        ) : conversations.isError ? (
          <ErrorState error={conversations.error} onRetry={() => conversations.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState
            title={q || type ? "No conversation matches" : scan.data ? "This scan stored no rows" : "Not scanned yet"}
            hint={q || type ? "Clear the search or filter to widen the view." : "Run a scan with “store one row per conversation” on to list them here."}
            icon={<Icon.MessageSquare size={16} {...ICON} />}
            compact
          />
        ) : (
          <ul>
            {rows.map((row) => (
              <ConversationRow key={row.id} row={row} />
            ))}
          </ul>
        )}

        {total > 50 && (
          <div className="border-t border-line px-3 py-2">
            <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={50} unit="conversation" />
          </div>
        )}
      </Panel>
    </div>
  );
}

function ConversationRow({ row }: { row: AccountConversation }) {
  const icon =
    row.conversation_type === "bot" ? <Icon.Buyers size={14} {...ICON} /> :
    row.conversation_type === "channel" ? <Icon.Megaphone size={14} {...ICON} /> :
    row.conversation_type === "person" ? <Icon.Users size={14} {...ICON} /> :
    <Icon.MessageSquare size={14} {...ICON} />;
  return (
    <li className="row-hover flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0">
      <span className="shrink-0 text-faint">{icon}</span>
      <span className="w-[84px] shrink-0">
        <Pill size="sm" kind="plain" value={row.conversation_type} />
      </span>
      <span className="min-w-0 flex-1 truncate text-[12.5px] text-ink">
        {row.title || (row.username ? `@${row.username}` : "—")}
        {row.username && row.title && <span className="ml-1.5 text-faint">@{row.username}</span>}
      </span>
      {(row.is_pinned || row.is_archived) && (
        <span className="shrink-0 text-[10.5px] text-faint">
          {row.is_pinned ? "pinned" : ""}{row.is_pinned && row.is_archived ? " · " : ""}{row.is_archived ? "archived" : ""}
        </span>
      )}
      {row.last_activity_at && (
        <span className="shrink-0 text-[10.5px] text-faint"><RelativeTime value={row.last_activity_at} /></span>
      )}
    </li>
  );
}

/* ============================================================ sync history */

function SyncHistoryTab({ phone, onSyncNow, syncing }: { phone: string; onSyncNow: () => void; syncing: boolean }) {
  const [page, setPage] = useState(1);
  const runs = useQuery({
    queryKey: ["seller-sync-runs", phone, page],
    queryFn: () => api.sellerSyncRuns(phone, page, 25),
    refetchInterval: 5000,
  });
  const rows = runs.data?.items ?? [];
  const total = runs.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 25));

  return (
    <Panel
      title="Synchronisation history"
      hint={total ? `${total} run${total === 1 ? "" : "s"}` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      rise={1}
      busy={runs.isFetching}
      bodyClassName="p-0"
      actions={
        <Button size="sm" loading={syncing} onClick={onSyncNow}>
          <Icon.Refresh size={11} {...ICON} />
          Sync now
        </Button>
      }
    >
      {runs.isLoading ? (
        <SkeletonText lines={6} />
      ) : runs.isError ? (
        <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No syncs yet"
          hint="Health checks, price pulls and scans through this account will appear here."
          icon={<Icon.History size={16} {...ICON} />}
          compact
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[12.5px]" style={{ minWidth: 640 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Kind</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Started</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Duration</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Result</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Found / Updated / Failed</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((run) => (
                <SyncRunRow key={run.id} run={run} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > 25 && (
        <div className="border-t border-line px-3 py-2">
          <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={25} unit="run" />
        </div>
      )}
    </Panel>
  );
}

const KIND_LABEL: Record<string, string> = {
  seller_health: "Health check",
  price_sync: "Price pull",
  seller_conversations: "Conversation scan",
};

function SyncRunRow({ run }: { run: SyncRun }) {
  const tone: Tone = run.status === "completed" ? "good" : run.status === "failed" ? "bad" : "warn";
  return (
    <tr className="row-hover border-b border-line">
      <td className="px-3 py-2 text-ink">{KIND_LABEL[run.kind] ?? run.kind.replace(/_/g, " ")}</td>
      <td className="px-3 py-2 text-muted"><RelativeTime value={run.started_at} /></td>
      <td className="px-3 py-2 text-right tabular-nums text-muted">
        {run.duration_ms !== null ? <Age seconds={run.duration_ms / 1000} warnAfter={30} badAfter={120} /> : "—"}
      </td>
      <td className="px-3 py-2">
        <span className="flex items-center gap-1.5">
          <Pill size="sm" kind="plain" dot tone={tone} value={run.status} />
          {run.error && <span className="truncate text-[11px] text-bad" title={run.error}>{run.error}</span>}
        </span>
      </td>
      <td className="px-3 py-2 text-right tabular-nums text-muted">
        {run.discovered} / <span className="text-good">{run.updated}</span> /{" "}
        <span className={run.failed ? "text-bad" : ""}>{run.failed}</span>
      </td>
    </tr>
  );
}
