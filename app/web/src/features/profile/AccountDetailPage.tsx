/**
 * One connected account, in full: who it is, how it is doing, what it holds and what it
 * reaches — and every conversation it can open, readable in place.
 *
 * A route rather than a drawer because it holds a table of its own and a drawer of its own,
 * and because a route is linkable: the health banner on the accounts page deep-links to the
 * account that broke. Keyed by phone, because the whole API already is.
 *
 * Four tabs. Sync history was a tab of its own and read like a log nobody opens; it now sits
 * at the foot of Overview, where "when did this last run" is asked. Buyer history — what the
 * buyers' bots said to this account and what their price channels posted, on record — is a
 * tab because it is a table of its own with its own filters (**D39**).
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, ApiError } from "../../api/client";
import type {
  AccountConversation,
  BuyerChannelPostRow,
  BuyerMessageRow,
  SellerRow,
  SyncRun,
} from "../../api/client";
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
  cx,
  downloadFile,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Pagination } from "../../components/table";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";
import { ConversationDrawer } from "./ConversationDrawer";
import { EditSellerModal, SellerAvatar } from "./ProfilePage";

type Tab = "overview" | "conversations" | "history" | "dialogs";

const STATE_TONE: Record<string, Tone> = {
  connected: "good",
  paused: "neutral",
  cooldown: "warn",
  needs_reconnect: "bad",
  error: "bad",
};

const ROLE_LABEL: Record<string, string> = {
  prices: "Prices only",
  offers: "Offers only",
  both: "Prices & offers",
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
  const [deleting, setDeleting] = useState(false);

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
      toast.success("Checking now", "This account will refresh in a moment.");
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
      toast.success("Disconnected", "The Telegram session was not signed out.");
      navigate("/profile");
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });
  const remove = useMutation({
    mutationFn: () => api.sellerDelete(phone),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Account deleted",
        "It and everything recorded through it are gone from this app. Telegram was not signed out.",
      );
      navigate("/profile");
    },
    onError: (error) => toast.error("Could not delete", problemOf(error)?.detail),
  });
  const importHistory = useMutation({
    mutationFn: () => api.startSellerHistorySync(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller-sync-runs", phone] });
      toast.success(
        "Importing buyer history",
        "Reading what the buyers said to this account — 90 days the first time, only what is new after.",
      );
    },
    onError: (error) => toast.error("Could not import", problemOf(error)?.detail),
  });

  if (seller.isError && seller.error instanceof ApiError && seller.error.problem.status === 404) {
    return (
      <Page>
        <PageHeader title="Account" />
        <PageFill>
          <EmptyState
            title="No such connected account"
            hint="It may have been disconnected."
            icon={<Icon.Phone size={16} {...ICON} />}
            action={
              <Button size="sm" variant="primary" onClick={() => navigate("/profile")}>
                Back to Telegram accounts
              </Button>
            }
          />
        </PageFill>
      </Page>
    );
  }

  const needsReconnect = data?.state === "needs_reconnect";
  const name = data?.label || data?.phone_masked || phone;

  return (
    <Page>
      <PageHeader
        title={name}
        subtitle={
          <button className="press inline-flex items-center gap-1 hover:text-ink" onClick={() => navigate("/profile")}>
            <Icon.ChevronLeft size={11} {...ICON} />
            Telegram accounts
            <span className="mx-1 text-faint">›</span>
            <span className="text-muted">{name}</span>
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
                    <MenuItem
                      icon={<Icon.History size={13} {...ICON} />}
                      disabled={!data.authorized || importHistory.isPending}
                      onClick={() => { close(); importHistory.mutate(); }}
                    >
                      Import buyer history (90 days)
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Copy size={13} {...ICON} />}
                      onClick={() => {
                        close();
                        navigator.clipboard?.writeText(data.phone).catch(() => undefined);
                        toast.success("Copied", "Phone number on the clipboard.");
                      }}
                    >
                      Copy phone number
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem icon={<Icon.Link size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDisconnecting(true); }}>
                      Disconnect (keep its record)
                    </MenuItem>
                    <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDeleting(true); }}>
                      Delete account and its record
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </>
          )
        }
      />

      {/* px-3 to match `PageFill`'s p-3 below it. These were px-2 and p-3, and the tab
          strip sits *outside* the scroll container while the content sits inside it, so
          the two rows started at different x — 6px apart with the old centred wrappers,
          4px apart without them. The tabs label the panels; they line up with them. */}
      <div className="border-b border-line bg-surface px-3">
        <div className="flex items-center gap-0.5 overflow-x-auto scroll-x">
          {([
            { value: "overview", label: "Overview", icon: <Icon.Dashboard size={13} {...ICON} /> },
            { value: "conversations", label: "Conversations", icon: <Icon.MessageSquare size={13} {...ICON} />, count: data?.conversations },
            { value: "history", label: "Buyer history", icon: <Icon.History size={13} {...ICON} />, count: data ? data.history_messages + data.history_posts : undefined },
            { value: "dialogs", label: "Bots & channels", icon: <Icon.Link size={13} {...ICON} /> },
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
        <div className="flex flex-col gap-3">
          {seller.isLoading && <SkeletonText lines={10} />}
          {seller.isError && !(seller.error instanceof ApiError && seller.error.problem.status === 404) && (
            <ErrorState error={seller.error} onRetry={() => seller.refetch()} />
          )}
          {data && tab === "overview" && (
            <OverviewTab
              seller={data}
              onReconnect={() => setReconnecting(true)}
              onSyncNow={() => sync.mutate()}
              syncing={sync.isPending}
              onConversations={() => setTab("conversations")}
              onImportHistory={() => importHistory.mutate()}
              importing={importHistory.isPending}
              onHistory={() => setTab("history")}
            />
          )}
          {data && tab === "conversations" && (
            <ConversationsTab phone={phone} onReconnect={() => setReconnecting(true)} />
          )}
          {data && tab === "history" && (
            <HistoryTab
              phone={phone}
              onImport={() => importHistory.mutate()}
              importing={importHistory.isPending}
            />
          )}
          {data && tab === "dialogs" && (
            <Panel title="Bots, channels and groups this account can reach" icon={<Icon.Link size={13} {...ICON} />} rise={1}>
              <DialogPicker phone={phone} onReconnect={() => setReconnecting(true)} />
            </Panel>
          )}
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
              {name} will no longer read prices or send offers.
              <span className="mt-2 block text-muted">
                The Telegram session is <strong className="font-semibold text-ink">not</strong> signed out.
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
      {deleting && data && (
        <ConfirmDialog
          title="Delete this account?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              {name} will be removed from this app together with everything recorded through it:
              its {data.conversations.toLocaleString()} scanned conversations, the{" "}
              {data.history_messages.toLocaleString()} buyer messages on record, its buyer books and
              its sync history. Sales it took part in stay.
              <span className="mt-2 block text-muted">
                The Telegram account itself is untouched — nothing is signed out. Its local session
                file is moved to <span className="font-mono">data/quarantine</span>, not destroyed.
                You can connect the number again at any time.
              </span>
            </>
          }
          confirmLabel="Delete account"
          cancelLabel="Keep it"
          loading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setDeleting(false)}
        />
      )}
    </Page>
  );
}

/* ================================================================ overview */

function OverviewTab({
  seller,
  onReconnect,
  onSyncNow,
  syncing,
  onConversations,
  onImportHistory,
  importing,
  onHistory,
}: {
  seller: SellerRow;
  onReconnect: () => void;
  onSyncNow: () => void;
  syncing: boolean;
  onConversations: () => void;
  onImportHistory: () => void;
  importing: boolean;
  onHistory: () => void;
}) {
  // Which buyers this account has actually been seen to reach — the same observed join
  // the Buyers page draws, filtered to this one account. Real, or absent.
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const reached = (buyers.data ?? []).filter((buyer) =>
    buyer.sources.some((source) => source.phone === seller.phone),
  );
  const feedsOf = new Map(seller.buyers_reached.map((buyer) => [buyer.key, buyer.price_feeds]));

  return (
    <div className="flex flex-col gap-3">
      <Panel bodyClassName="p-4" rise={1}>
        <div className="flex flex-wrap items-center gap-4">
          <SellerAvatar seller={seller} size={64} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="truncate text-[16px] font-semibold text-ink">{seller.label || seller.phone_masked}</p>
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state] ?? "neutral"} value={seller.state.replace(/_/g, " ")} />
            </div>
            <p className="mt-0.5 text-[12.5px] text-muted">
              {seller.username ? `@${seller.username}` : "no username"}
              <span className="font-mono text-faint"> · {seller.phone_masked}</span>
              {seller.telegram_user_id ? <span className="font-mono text-faint"> · id {seller.telegram_user_id}</span> : null}
            </p>
            <p className="mt-1.5 flex flex-wrap items-center gap-2 text-[11.5px] text-muted">
              <span className="inline-flex items-center gap-1 rounded-full bg-sunken px-2 py-0.5 font-medium ring-1 ring-line">
                <Icon.Prices size={10} {...ICON} />
                {ROLE_LABEL[seller.role] ?? seller.role}
              </span>
              {seller.created_at && (
                <span>
                  Connected <RelativeTime value={seller.created_at} />
                </span>
              )}
            </p>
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
        <Stat label="Chats" value={seller.dialogs.total ?? seller.conversations} icon={<Icon.MessageSquare size={14} {...ICON} />} />
        <Stat label="Bots" value={seller.bots} icon={<Icon.Buyers size={14} {...ICON} />} />
        <Stat label="Groups" value={seller.groups} icon={<Icon.Users size={14} {...ICON} />} />
        <Stat label="Channels" value={seller.channels} icon={<Icon.Megaphone size={14} {...ICON} />} />
      </Grid>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Panel title="Health" icon={<Icon.Verify size={13} {...ICON} />} rise={2}>
          <Row label="Status">
            <span className="flex items-center gap-1.5">
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state] ?? "neutral"} value={seller.state.replace(/_/g, " ")} />
              <span className="text-muted">{seller.state_detail}</span>
            </span>
          </Row>
          <Row label="Last checked">{seller.last_check_at ? <RelativeTime value={seller.last_check_at} /> : "never"}</Row>
          <Row label="Next check">{seller.state === "connected" && seller.next_sync_at ? <RelativeTime value={seller.next_sync_at} /> : "—"}</Row>
          <Row label="Unread">{seller.dialogs.unread ?? "—"}</Row>
          <Row label="Archived">{seller.dialogs.archived ?? "—"}</Row>
          {seller.last_error && (
            <Callout tone={seller.state === "needs_reconnect" ? "warn" : "bad"} compact className="mt-2">
              {seller.last_error}
            </Callout>
          )}
        </Panel>

        <Panel
          title="Buyers it reaches"
          hint={reached.length ? String(reached.length) : undefined}
          icon={<Icon.Buyers size={13} {...ICON} />}
          rise={3}
          busy={buyers.isFetching}
          bodyClassName={reached.length ? "p-0" : undefined}
        >
          {buyers.isLoading ? (
            <SkeletonText lines={3} />
          ) : reached.length === 0 ? (
            <EmptyState
              title="No buyer found in this account's chats yet"
              hint="Scan its conversations and any buyer bot it talks to appears here."
              icon={<Icon.Buyers size={16} {...ICON} />}
              compact
              action={
                <Button size="sm" onClick={onConversations}>
                  <Icon.MessageSquare size={11} {...ICON} />
                  Conversations
                </Button>
              }
            />
          ) : (
            <ul>
              {reached.map((buyer) => (
                <li key={buyer.key} className="flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0">
                  <Icon.Buyers size={14} {...ICON} className="shrink-0 text-faint" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12.5px] font-medium text-ink">{buyer.display_name}</p>
                    <p className="truncate text-[11px] text-faint">{buyer.bot_handle}</p>
                  </div>
                  <span className="text-[11.5px] font-mono tabular-nums text-muted">
                    {buyer.price_countries > 0
                      ? `${buyer.price_countries} ${buyer.price_countries === 1 ? "country" : "countries"}`
                      : "no prices yet"}
                  </span>
                  {(feedsOf.get(buyer.key) ?? 0) > 0 && (
                    <Pill size="sm" kind="plain" tone="info" value="price feed" title="A price channel of this buyer is read through this account" />
                  )}
                  <Pill size="sm" kind="plain" dot tone={buyer.active ? "good" : "neutral"} value={buyer.active ? "active" : "inactive"} />
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <HistorySummaryPanel
        phone={seller.phone}
        onImport={onImportHistory}
        importing={importing}
        onOpen={onHistory}
      />

      <SyncHistoryPanel phone={seller.phone} onSyncNow={onSyncNow} syncing={syncing} />
    </div>
  );
}

/* ============================================================ buyer history */

/** What is on record for this account, per buyer and per channel — and the one button that
 *  brings it up to date. The history itself is a tab of its own. */
function HistorySummaryPanel({
  phone,
  onImport,
  importing,
  onOpen,
}: {
  phone: string;
  onImport: () => void;
  importing: boolean;
  onOpen: () => void;
}) {
  const history = useQuery({
    queryKey: ["seller-history", phone],
    queryFn: () => api.sellerHistory(phone),
    refetchInterval: 15_000,
  });
  const data = history.data;
  const empty = !data || (data.buyers.length === 0 && data.channels.length === 0);

  return (
    <Panel
      title="Buyer history on record"
      hint={
        data && !empty
          ? `${data.messages.toLocaleString()} ${data.messages === 1 ? "message" : "messages"} · ${data.posts.toLocaleString()} ${data.posts === 1 ? "post" : "posts"}`
          : undefined
      }
      icon={<Icon.History size={13} {...ICON} />}
      rise={4}
      busy={history.isFetching}
      bodyClassName={empty ? undefined : "p-0"}
      actions={
        <>
          {!empty && (
            <Button size="sm" variant="ghost" onClick={onOpen}>
              <Icon.OpenExternal size={11} {...ICON} />
              Open
            </Button>
          )}
          <Button size="sm" loading={importing} onClick={onImport}>
            <Icon.Refresh size={11} {...ICON} />
            {empty ? `Import ${data?.days ?? 90} days` : "Update"}
          </Button>
        </>
      }
    >
      {history.isLoading ? (
        <SkeletonText lines={3} />
      ) : history.isError ? (
        <ErrorState error={history.error} onRetry={() => history.refetch()} />
      ) : empty ? (
        <EmptyState
          title="Nothing on record yet"
          hint={`The last ${data?.days ?? 90} days of what each buyer's bot said to this account, and every post in the price channels it follows, are read on connect and kept here.`}
          icon={<Icon.History size={16} {...ICON} />}
          compact
        />
      ) : (
        <ul>
          {data.buyers.map((buyer) => (
            <li key={buyer.key} className="flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0">
              <Icon.Buyers size={14} {...ICON} className="shrink-0 text-faint" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[12.5px] font-medium text-ink">{buyer.display_name}</p>
                <p className="truncate text-[11px] text-faint">
                  {buyer.messages.toLocaleString()} {buyer.messages === 1 ? "message" : "messages"}
                  {buyer.oldest_at && (
                    <>
                      {" · since "}
                      <RelativeTime value={buyer.oldest_at} />
                    </>
                  )}
                </p>
              </div>
              <span className="flex items-center gap-1">
                {buyer.sold > 0 && <Pill size="sm" kind="plain" tone="good" value={`${buyer.sold} sold`} />}
                {buyer.received > 0 && <Pill size="sm" kind="plain" tone="info" value={`${buyer.received} received`} />}
                {buyer.rejected > 0 && <Pill size="sm" kind="plain" tone="bad" value={`${buyer.rejected} refused`} />}
              </span>
            </li>
          ))}
          {data.channels.map((channel) => (
            <li key={channel.id} className="flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0">
              <Icon.Megaphone size={14} {...ICON} className="shrink-0 text-faint" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[12.5px] font-medium text-ink">{channel.title || channel.buyer_name}</p>
                <p className="truncate text-[11px] text-faint">
                  prices for {channel.buyer_name} · {channel.posts.toLocaleString()}{" "}
                  {channel.posts === 1 ? "post" : "posts"}
                  {channel.newest_at && (
                    <>
                      {" · last "}
                      <RelativeTime value={channel.newest_at} />
                    </>
                  )}
                </p>
              </div>
              <span className="text-[11.5px] font-mono tabular-nums text-muted">
                {channel.prices.toLocaleString()} {channel.prices === 1 ? "price" : "prices"}
              </span>
            </li>
          ))}
          <li className="px-3 py-1.5 text-[10.5px] text-faint">
            {data.synced_at ? (
              <>
                Last brought up to date <RelativeTime value={data.synced_at} /> · topped up every{" "}
                {everyWord(data.every_seconds)}
              </>
            ) : (
              "Not brought up to date yet"
            )}
          </li>
        </ul>
      )}
    </Panel>
  );
}

const HISTORY_ROWS = 50;

/** A cadence in the operator's words: "5 min", "6 h", "90 s". */
function everyWord(seconds: number): string {
  if (!seconds) return "—";
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

/** What a message was read as, in the operator's words. The wire names are the parser's
 *  (`rejected`, `code_requested`, `secret_required`); a column that printed those was a column
 *  in a language the operator does not speak. */
const MEANING_LABEL: Record<string, string> = {
  sold: "credited",
  received: "received",
  rejected: "refused",
  frozen: "frozen",
  blocked: "blocked",
  full: "country full",
  duplicate: "duplicate",
  secret_required: "password asked",
  code_requested: "code asked",
  balance: "balance",
};

const KIND_TONE: Record<string, Tone> = {
  sold: "good",
  received: "info",
  rejected: "bad",
  frozen: "bad",
  blocked: "warn",
  full: "warn",
  secret_required: "warn",
  code_requested: "info",
  balance: "neutral",
};

const KIND_OPTIONS = [
  { value: "", label: "Everything" },
  { value: "sold", label: "Credited" },
  { value: "received", label: "Received" },
  { value: "rejected", label: "Refused" },
  { value: "frozen", label: "Frozen" },
  { value: "blocked", label: "Blocked" },
  { value: "code_requested", label: "Code asked" },
  { value: "duplicate", label: "Duplicate" },
  { value: "balance", label: "Balance" },
] as const;

/** The record itself: what the buyers' bots said to this account, and what their price
 *  channels posted — searchable, filterable by buyer, and by what a message meant. */
function HistoryTab({ phone, onImport, importing }: { phone: string; onImport: () => void; importing: boolean }) {
  const [view, setView] = useState<"messages" | "posts">("messages");
  const [buyer, setBuyer] = useState("");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [needle, setNeedle] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    const timer = setTimeout(() => {
      setNeedle(q.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [q]);

  // The live feed invalidates these the moment the record moves (`record.updated`, D63);
  // the minute timer is the fallback for a browser whose stream is down. Before this the tab
  // never refetched on its own: what it showed was whatever was on record when it opened.
  const summary = useQuery({
    queryKey: ["seller-history", phone],
    queryFn: () => api.sellerHistory(phone),
    refetchInterval: 60_000,
  });
  const messages = useQuery({
    queryKey: ["seller-history-messages", phone, buyer, kind, needle, page],
    queryFn: () =>
      api.sellerHistoryMessages(phone, {
        buyer: buyer || undefined,
        kind: kind || undefined,
        q: needle || undefined,
        page,
        page_size: HISTORY_ROWS,
      }),
    enabled: view === "messages",
    refetchInterval: 60_000,
    placeholderData: (previous) => previous,
  });
  const posts = useQuery({
    queryKey: ["seller-history-posts", phone, buyer, needle, page],
    queryFn: () =>
      api.sellerHistoryPosts(phone, { buyer: buyer || undefined, q: needle || undefined, page, page_size: HISTORY_ROWS }),
    enabled: view === "posts",
    refetchInterval: 60_000,
    placeholderData: (previous) => previous,
  });

  const active = view === "messages" ? messages : posts;
  const total = active.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / HISTORY_ROWS));
  const buyerOptions = summary.data
    ? [...new Map([...summary.data.buyers.map((b) => [b.key, b.display_name] as const), ...summary.data.channels.map((c) => [c.buyer_key, c.buyer_name] as const)]).entries()]
    : [];
  const filtered = !!buyer || !!kind || !!needle;

  return (
    <Panel
      title={view === "messages" ? "Buyer conversations" : "Price channel posts"}
      hint={total ? total.toLocaleString() : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      rise={1}
      busy={active.isFetching}
      bodyClassName="p-0"
      actions={
        <Button size="sm" loading={importing} onClick={onImport}>
          <Icon.Refresh size={11} {...ICON} />
          Update
        </Button>
      }
    >
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <Segmented
          value={view}
          onChange={(next) => { setView(next); setPage(1); }}
          options={[
            { value: "messages", label: "Messages" },
            { value: "posts", label: "Channel posts" },
          ]}
          size="sm"
        />
        <select
          className="h-[26px] rounded-[6px] border border-line-strong bg-surface px-2 text-[12px] text-ink"
          value={buyer}
          onChange={(event) => { setBuyer(event.target.value); setPage(1); }}
        >
          <option value="">Every buyer</option>
          {buyerOptions.map(([key, name]) => (
            <option key={key} value={key}>{name}</option>
          ))}
        </select>
        {view === "messages" && (
          <Segmented
            value={kind}
            onChange={(next) => { setKind(next); setPage(1); }}
            options={KIND_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            size="sm"
          />
        )}
        <SearchInput value={q} onChange={setQ} placeholder="Search the text" className="w-48" />
        {summary.data && (
          <span className="ml-auto text-[10.5px] text-faint" title="The record is topped up on this clock, and the moment the server reads it this table follows.">
            {summary.data.synced_at ? (
              <>
                Read <RelativeTime value={summary.data.synced_at} /> · every {everyWord(summary.data.every_seconds)}
              </>
            ) : (
              "Not read yet"
            )}
          </span>
        )}
      </div>

      {active.isLoading ? (
        <SkeletonText lines={6} />
      ) : active.isError ? (
        <ErrorState error={active.error} onRetry={() => active.refetch()} />
      ) : total === 0 ? (
        <EmptyState
          title={filtered ? "Nothing matches" : "Nothing on record yet"}
          hint={filtered ? "Clear the search or filters." : `Import the last ${summary.data?.days ?? 90} days to fill this in.`}
          icon={<Icon.History size={16} {...ICON} />}
          compact
          action={
            !filtered ? (
              <Button size="sm" variant="primary" loading={importing} onClick={onImport}>
                <Icon.Refresh size={11} {...ICON} />
                Import
              </Button>
            ) : undefined
          }
        />
      ) : view === "messages" ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[12.5px]" style={{ minWidth: 720 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Buyer</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Read as</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Message</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Price</th>
              </tr>
            </thead>
            <tbody>
              {(messages.data?.items ?? []).map((row) => (
                <MessageRow key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[12.5px]" style={{ minWidth: 720 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Posted</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Channel</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Prices</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Post</th>
              </tr>
            </thead>
            <tbody>
              {(posts.data?.items ?? []).map((row) => (
                <PostRow key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > HISTORY_ROWS && (
        <div className="border-t border-line px-3 py-2">
          <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={HISTORY_ROWS} unit={view === "messages" ? "message" : "post"} />
        </div>
      )}
    </Panel>
  );
}

function MessageRow({ row }: { row: BuyerMessageRow }) {
  const kind = row.event_kind;
  return (
    <tr className="row-hover border-b border-line align-top">
      <td className="whitespace-nowrap px-3 py-2 text-muted"><RelativeTime value={row.sent_at} /></td>
      <td className="whitespace-nowrap px-3 py-2 text-ink">
        {row.outgoing ? <span className="text-faint">you → </span> : null}
        {row.buyer_name}
      </td>
      <td className="whitespace-nowrap px-3 py-2">
        {kind ? (
          <Pill size="sm" kind="plain" tone={KIND_TONE[kind] ?? "neutral"} value={MEANING_LABEL[kind] ?? kind.replace(/_/g, " ")} />
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2">
        {/* The whole message, not the first two lines of it.
            A buyer's balance reply is a dozen lines of account id, rank, counts and two
            balances, and the clamp cut it at "Account ID" — so the column that exists to
            show what the buyer said showed the part that says nothing. These rows are
            already `align-top`, so a long one grows its own row and leaves the rest alone. */}
        <span className="whitespace-pre-wrap break-words text-ink">{row.text}</span>
        {row.event_phone && (
          // The number a message is about is a row in Inventory; the link opens it there.
          <Link
            to={`/inventory?q=${encodeURIComponent(row.event_phone)}`}
            className="mt-0.5 block font-mono text-[11px] text-faint hover:text-accent"
            title="Open this number in Inventory"
          >
            +{row.event_phone}
          </Link>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-muted">
        {row.price_cents !== null ? money(row.price_cents) : <span className="text-faint">—</span>}
      </td>
    </tr>
  );
}

function PostRow({ row }: { row: BuyerChannelPostRow }) {
  return (
    <tr className="row-hover border-b border-line align-top">
      <td className="whitespace-nowrap px-3 py-2 text-muted"><RelativeTime value={row.posted_at} /></td>
      <td className="px-3 py-2">
        <span className="block truncate text-ink" style={{ maxWidth: 220 }} title={row.channel_title}>{row.channel_title || row.buyer_name}</span>
        <span className="block truncate text-[11px] text-faint">{row.buyer_name}</span>
      </td>
      <td className="px-3 py-2">
        {row.quotes.length ? (
          <span className="flex flex-wrap gap-1">
            {row.quotes.map((quote, index) => (
              <span key={`${quote.country_iso}-${index}`} className="inline-flex items-center gap-1 rounded-full bg-sunken px-1.5 py-0.5 text-[10.5px] font-medium tabular-nums text-ink ring-1 ring-line">
                {quote.country_iso.toUpperCase()} {money(quote.price_cents)}
                {quote.capacity === "full" ? <span className="text-warn">full</span> : null}
              </span>
            ))}
          </span>
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2">
        <span className="line-clamp-2 whitespace-pre-wrap break-words text-muted" title={row.text}>{row.text}</span>
      </td>
    </tr>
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

const PAGE_SIZE = 50;

function ConversationsTab({ phone, onReconnect }: { phone: string; onReconnect: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<AccountConversation | null>(null);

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

  // The moment a scan settles, the table and the tab count are stale.
  useEffect(() => {
    if (running) return;
    queryClient.invalidateQueries({ queryKey: ["seller-conversations", phone] });
    queryClient.invalidateQueries({ queryKey: ["seller", phone] });
  }, [running, phone, queryClient]);

  const conversations = useQuery({
    queryKey: ["seller-conversations", phone, q, type, page],
    queryFn: () => api.sellerConversations(phone, { q: q || undefined, type: type || undefined, page, page_size: PAGE_SIZE }),
  });

  const rescan = useMutation({
    mutationFn: () => (scan.data ? api.rescanSellerConversations(phone, true) : api.startSellerConversationScan(phone, true)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] }),
    onError: (error) => toast.error("Could not scan", problemOf(error)?.detail),
  });

  const rows = conversations.data?.items ?? [];
  const total = conversations.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = !!q || !!type;

  return (
    <>
      <Panel
        title="Conversations"
        hint={total ? total.toLocaleString() : undefined}
        icon={<Icon.MessageSquare size={13} {...ICON} />}
        rise={1}
        busy={conversations.isFetching || running}
        bodyClassName="p-0"
        actions={
          <Button size="sm" loading={rescan.isPending || running} disabled={running} onClick={() => rescan.mutate()}>
            <Icon.Refresh size={11} {...ICON} />
            {running ? "Scanning" : "Rescan"}
          </Button>
        }
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
          <SearchInput
            value={q}
            onChange={(next) => { setQ(next); setPage(1); }}
            placeholder="Find a chat"
            className="w-56"
          />
          <Segmented value={type} onChange={(next) => { setType(next); setPage(1); }} options={TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} size="sm" />
          <span className="ml-auto flex items-center gap-2">
            {scan.data?.finished_at && !running && (
              <span className="text-[10.5px] text-faint" title="The chat list is re-read every hour on its own; Rescan reads it now.">
                Scanned <RelativeTime value={scan.data.finished_at} /> · hourly
              </span>
            )}
            {(rows.length > 0 || (scan.data?.total_conversations ?? 0) > 0) && (
              <ExportMenu phone={phone} total={scan.data?.total_conversations ?? total} />
            )}
          </span>
        </div>

        {scan.data?.error && (
          <Callout tone="bad" compact className="m-3">
            {scan.data.error}
          </Callout>
        )}

        {conversations.isLoading ? (
          <SkeletonText lines={6} />
        ) : conversations.isError ? (
          <ErrorState error={conversations.error} onRetry={() => conversations.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState
            title={filtered ? "No chat matches" : running ? "Reading this account's chats" : "No conversations yet"}
            hint={filtered ? "Clear the search or filter." : running ? undefined : "Rescan to read this account's chats."}
            icon={<Icon.MessageSquare size={16} {...ICON} />}
            compact
            action={
              !filtered && !running ? (
                <Button size="sm" variant="primary" loading={rescan.isPending} onClick={() => rescan.mutate()}>
                  <Icon.Refresh size={11} {...ICON} />
                  Rescan
                </Button>
              ) : undefined
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-[12.5px]" style={{ minWidth: 680 }}>
              <thead className="thead sticky top-0">
                <tr>
                  <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Chat</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Type</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Members</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Unread</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Last message</th>
                  <th className="border-b border-line bg-surface px-2 py-2" aria-label="Flags" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <ConversationRow key={row.id} row={row} onOpen={() => setOpen(row)} />
                ))}
              </tbody>
            </table>
          </div>
        )}

        {total > PAGE_SIZE && (
          <div className="border-t border-line px-3 py-2">
            <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={PAGE_SIZE} unit="conversation" />
          </div>
        )}
      </Panel>

      {open && (
        <ConversationDrawer
          phone={phone}
          conversation={open}
          onClose={() => setOpen(null)}
          onReconnect={() => { setOpen(null); onReconnect(); }}
        />
      )}
    </>
  );
}

/** Every conversation of the latest scan as a file — the whole account, not the page or the
 *  filter on screen. Three shapes because three readers: a workbook for a person in Excel (a
 *  sheet per kind, names in any script, dates as dates, links clickable), CSV for whatever
 *  else eats a spreadsheet, JSON for a program. The browser saves the file itself; nothing
 *  here reads Telegram, and nothing in the file is a message. */
function ExportMenu({ phone, total }: { phone: string; total: number }) {
  return (
    <Dropdown
      width={264}
      trigger={({ toggle }) => (
        <Button size="sm" variant="ghost" onClick={toggle} title="Download every conversation of this account">
          <Icon.Export size={12} {...ICON} />
          Export
          <Icon.ChevronDown size={11} {...ICON} />
        </Button>
      )}
    >
      {(close) => (
        <div className="py-1">
          <p className="px-3 pb-1.5 pt-1 text-[10.5px] leading-snug text-faint">
            All {total.toLocaleString()} conversations of the latest scan — names, ids, usernames,
            flags and counts. Never messages.
          </p>
          <MenuItem
            icon={<Icon.Export size={13} {...ICON} />}
            right={<span className="font-mono text-[10.5px] text-faint">.xlsx</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "xlsx")); }}
          >
            Excel workbook — a sheet per kind
          </MenuItem>
          <MenuItem
            icon={<Icon.Columns size={13} {...ICON} />}
            right={<span className="font-mono text-[10.5px] text-faint">.csv</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "csv")); }}
          >
            CSV — for another spreadsheet
          </MenuItem>
          <MenuItem
            icon={<Icon.Document size={13} {...ICON} />}
            right={<span className="font-mono text-[10.5px] text-faint">.json</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "json")); }}
          >
            JSON — for a program
          </MenuItem>
        </div>
      )}
    </Dropdown>
  );
}

function ConversationRow({ row, onOpen }: { row: AccountConversation; onOpen: () => void }) {
  const icon =
    row.conversation_type === "bot" ? <Icon.Buyers size={14} {...ICON} /> :
    row.conversation_type === "channel" ? <Icon.Megaphone size={14} {...ICON} /> :
    row.conversation_type === "person" ? <Icon.Users size={14} {...ICON} /> :
    <Icon.MessageSquare size={14} {...ICON} />;
  const sized = row.conversation_type !== "person" && row.conversation_type !== "bot";
  return (
    <tr
      className="row-hover cursor-pointer border-b border-line"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen();
        }
      }}
    >
      <td className="px-3 py-2">
        <span className="flex min-w-0 items-center gap-2.5">
          <span className="shrink-0 text-faint">{icon}</span>
          <span className="min-w-0">
            <span className="block truncate font-medium text-ink">
              {row.title || (row.username ? `@${row.username}` : "—")}
            </span>
            {row.username && row.title && (
              <span className="block truncate text-[11px] text-faint">@{row.username}</span>
            )}
          </span>
        </span>
      </td>
      <td className="px-3 py-2">
        <Pill size="sm" kind="plain" value={row.conversation_type} />
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {sized && row.member_count !== null ? row.member_count.toLocaleString() : <span className="text-faint">—</span>}
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums">
        {row.unread_count ? (
          <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-accent px-1.5 text-[10.5px] font-semibold text-accent-ink">
            {row.unread_count > 999 ? "999+" : row.unread_count}
          </span>
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2 text-right text-muted">
        {row.last_activity_at ? <RelativeTime value={row.last_activity_at} /> : <span className="text-faint">—</span>}
      </td>
      <td className="px-2 py-2">
        <span className="flex items-center justify-end gap-1 text-faint">
          {row.is_pinned && <Icon.Pin size={12} {...ICON} aria-label="Pinned" />}
          {row.is_archived && <Icon.Archive size={12} {...ICON} aria-label="Archived" />}
        </span>
      </td>
    </tr>
  );
}

/* ============================================================ sync history */

const HISTORY_PAGE = 10;

function SyncHistoryPanel({ phone, onSyncNow, syncing }: { phone: string; onSyncNow: () => void; syncing: boolean }) {
  const [page, setPage] = useState(1);
  const runs = useQuery({
    queryKey: ["seller-sync-runs", phone, page],
    queryFn: () => api.sellerSyncRuns(phone, page, HISTORY_PAGE),
    // The stream says when a sync finishes (`sync.finished`, D63); the timer is the fallback.
    refetchInterval: 20_000,
  });
  const rows = runs.data?.items ?? [];
  const total = runs.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / HISTORY_PAGE));

  return (
    <Panel
      title="Sync history"
      hint={total ? `${total} ${total === 1 ? "run" : "runs"}` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      rise={4}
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
        <SkeletonText lines={4} />
      ) : runs.isError ? (
        <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState title="No syncs yet" icon={<Icon.History size={16} {...ICON} />} compact />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[12.5px]" style={{ minWidth: 640 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">What</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Took</th>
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
      {total > HISTORY_PAGE && (
        <div className="border-t border-line px-3 py-2">
          <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={HISTORY_PAGE} unit="run" />
        </div>
      )}
    </Panel>
  );
}

const KIND_LABEL: Record<string, string> = {
  seller_health: "Health check",
  price_sync: "Price pull",
  seller_conversations: "Conversation scan",
  buyer_history: "Buyer history",
};

function SyncRunRow({ run }: { run: SyncRun }) {
  const tone: Tone = run.status === "completed" ? "good" : run.status === "failed" ? "bad" : "warn";
  return (
    <tr className="row-hover border-b border-line">
      <td className="px-3 py-2 text-ink">{KIND_LABEL[run.kind] ?? run.kind.replace(/_/g, " ")}</td>
      <td className="px-3 py-2 text-muted"><RelativeTime value={run.started_at} /></td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {run.duration_ms !== null ? <Age seconds={run.duration_ms / 1000} warnAfter={30} badAfter={120} /> : "—"}
      </td>
      <td className="px-3 py-2">
        <span className="flex items-center gap-1.5">
          <Pill size="sm" kind="plain" dot tone={tone} value={run.status} />
          {run.error && <span className="truncate text-[11px] text-bad" title={run.error}>{run.error}</span>}
        </span>
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {run.discovered} / <span className="text-good">{run.updated}</span> /{" "}
        <span className={run.failed ? "text-bad" : ""}>{run.failed}</span>
      </td>
    </tr>
  );
}
