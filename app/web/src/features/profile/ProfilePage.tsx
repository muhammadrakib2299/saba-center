/**
 * Connects — everything the app connects through, in two tabs (todo.md §5, the operator's
 * request of 2026-10-07; the rail called it *Telegram accounts* until then):
 *
 * - **Telegram Accounts**, the Account Management Center for the accounts you sell *from* —
 *   this file, and what the rest of this comment is about;
 * - **Proxy**, the proxy account every imported account's exit is built from, and every exit
 *   in service (`Proxies.tsx`). `?tab=proxy` opens it, so the bell and the old
 *   Activity → Exits and Settings links land there.
 *
 * This is the one screen about *you* rather than about stock. Everything else in the app is
 * inventory: numbers bought to be sold. These are the operator's own accounts, and the app's
 * one precondition — prices are read through a connected account every hour, and every offer
 * is sent from one, so nothing else works until a card here is green.
 *
 * A card grid, not a table: there are realistically fewer than a dozen of these, and each
 * carries heterogeneous state (role, auth, sync health, four counts, an error sentence) that a
 * row cannot hold without becoming unreadable. `Buyers` made the same call for the same reason.
 * Disconnecting forgets an account locally and leaves Telegram alone; signing out is reserved
 * for Inventory, where it completes a sale — the same word for two operations is the confusion
 * this separation exists to prevent.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { SellerHealth, SellerReach, SellerRole, SellerRow, SellerState } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Banner,
  Button,
  Callout,
  ConfirmDialog,
  Dropdown,
  EmptyState,
  Field,
  IconButton,
  MenuDivider,
  MenuItem,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Pill,
  RelativeTime,
  SkeletonTiles,
  Tabs,
  cx,
  inputClass,
  money,
  problemOf,
  selectClass,
  useTicker,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { ConnectAccountModal } from "./ConnectAccount";
import { ProxyTab, useDeadExits, AddManualProxyModal } from "./Proxies";
import { ConnectProviderModal } from "./ProxyModals";
import { Tooltip } from "../../components/tooltip";

const STATE_TONE: Record<SellerState, Tone> = {
  connected: "good",
  paused: "neutral",
  cooldown: "warn",
  needs_reconnect: "bad",
  error: "bad",
};

const STATE_LABEL: Record<SellerState, string> = {
  connected: "connected",
  paused: "paused",
  cooldown: "cooling down",
  needs_reconnect: "reconnect",
  error: "error",
};

const ROLE_LABEL: Record<SellerRole, string> = {
  prices: "prices only",
  offers: "offers only",
  both: "prices & offers",
};

export function ProfilePage() {
  useTicker(30_000);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();

  const [params, setParams] = useSearchParams();
  // In the URL like every other tab in this app, so the bell's exit notices and the two old
  // homes of the exits list (`/activity?tab=exits`, `/settings?tab=exits`) can open it.
  const tab: "accounts" | "proxy" = params.get("tab") === "proxy" ? "proxy" : "accounts";
  const setTab = (next: "accounts" | "proxy") => {
    const search = new URLSearchParams(params);
    if (next === "accounts") search.delete("tab");
    else search.set("tab", next);
    setParams(search, { replace: true });
  };
  const deadExits = useDeadExits();
  // The Proxy tab's connect flow (todo.md §7), a modal like *Connect an account*. `?provider=1`
  // opens it, for the palette and the getting-started checklist.
  const [connectingProvider, setConnectingProvider] = useState<boolean | "kookeey" | "nodemaven">(false);
  const [addingManualProxy, setAddingManualProxy] = useState(false);
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });

  const checkProxiesMutation = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) {
        toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      } else {
        toast.success("All exits verified", `${checked.length} exits answered Telegram cleanly.`);
      }
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });
  useEffect(() => {
    if (params.get("provider") !== "1") return;
    setConnectingProvider(true);
    const search = new URLSearchParams(params);
    search.delete("provider");
    search.set("tab", "proxy");
    setParams(search, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get("provider")]);
  // `?connect=1` opens the connect flow straight away, for the palette, the tour and the
  // dashboard checklist.
  const [connecting, setConnecting] = useState<{ phone?: string } | null>(null);
  useEffect(() => {
    if (params.get("connect") === "1") {
      setConnecting({});
      const search = new URLSearchParams(params);
      search.delete("connect");
      setParams(search, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get("connect")]);

  const [editing, setEditing] = useState<SellerRow | null>(null);
  const [disconnecting, setDisconnecting] = useState<SellerRow | null>(null);
  const [deleting, setDeleting] = useState<SellerRow | null>(null);

  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });

  const rows = sellers.data ?? [];
  const connected = rows.filter((row) => row.authorized).length;

  const disconnect = useMutation({
    mutationFn: (phone: string) => api.sellerDisconnect(phone),
    onSuccess: (_result, phone) => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setDisconnecting(null);
      toast.success("Forgotten locally", `${phone} is no longer used. Telegram was not signed out.`);
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });

  // Delete is the other answer: the account and everything recorded through it leave the
  // app. Telegram is still never signed out — the session file is quarantined, not destroyed.
  const remove = useMutation({
    mutationFn: (phone: string) => api.sellerDelete(phone),
    onSuccess: (_result, phone) => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      setDeleting(null);
      toast.success(
        "Account deleted",
        `${phone} and everything recorded through it are gone from this app. Telegram was not signed out.`,
      );
    },
    onError: (error) => toast.error("Could not delete", problemOf(error)?.detail),
  });

  const syncAll = useMutation({
    mutationFn: () => Promise.all(rows.filter((r) => r.authorized).map((r) => api.syncSeller(r.phone))),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Re-checking every account", "The worker will refresh each one in a moment.");
    },
    onError: (error) => toast.error("Could not sync", problemOf(error)?.detail),
  });

  const worst = rows.find((row) => row.sync_health === "failing");

  return (
    <Page>
      <PageHeader
        title="Connects"
        actions={
          tab === "proxy" ? (
            <div className="flex items-center gap-1.5">
              <Tooltip tip="Check all exits connectivity">
                <IconButton
                  label="Check all exits"
                  disabled={checkProxiesMutation.isPending}
                  onClick={() => checkProxiesMutation.mutate()}
                  className={checkProxiesMutation.isPending ? "animate-spin" : undefined}
                >
                  <Icon.Refresh size={14} {...ICON} />
                </IconButton>
              </Tooltip>
              <Tooltip tip="Add Proxy to pool">
                <IconButton
                  label="Add Proxy"
                  onClick={() => setAddingManualProxy(true)}
                >
                  <Icon.Globe size={15} {...ICON} />
                </IconButton>
              </Tooltip>
              <Tooltip tip="Connect proxy provider (Kookeey, NodeMaven)">
                <Button variant="primary" onClick={() => setConnectingProvider(true)}>
                  <Icon.Plus size={13} {...ICON} />
                  Connect proxy account
                </Button>
              </Tooltip>
            </div>
          ) : (
            <>
              {/* The four figures that were a 75px tile row above the cards. Every one of them
                  either restated something the cards already show — "Connected 2" over two
                  countable cards, "Last checked" over a per-card *Checked* line — or was a sum
                  of them. §1.1 wants density over decoration and §121 put facts where they are
                  used; this is the compact form of both, and it costs no vertical space. */}
              {connected > 0 && (
                <Tooltip tip="Sync all accounts">
                  <IconButton
                    label="Sync all accounts"
                    onClick={() => syncAll.mutate()}
                    disabled={syncAll.isPending}
                    className={syncAll.isPending ? "animate-spin" : undefined}
                  >
                    <Icon.Refresh size={14} {...ICON} />
                  </IconButton>
                </Tooltip>
              )}
              <Tooltip tip="Connect a Telegram account">
                <Button variant="primary" onClick={() => setConnecting({})}>
                  <Icon.Plus size={13} {...ICON} />
                  <span>Connect</span>
                </Button>
              </Tooltip>
            </>
          )
        }
      />

      <PageFill flush className="flex flex-col">
        {/* Pinned Tab Bar - always visible, never scrolls out of view */}
        <div className="shrink-0 border-b border-line bg-surface/80 px-3 sm:px-4 backdrop-blur-xs">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              {
                value: "accounts",
                label: "Telegram Accounts",
                icon: <Icon.Phone size={13} {...ICON} />,
                count: rows.length > 0 ? rows.length : undefined,
              },
              {
                value: "proxy",
                label: "Proxy Gateways & Pools",
                icon: <Icon.Globe size={13} {...ICON} />,
                count: deadExits > 0 ? deadExits : undefined,
              },
            ]}
          />
        </div>

        <div className="scroll-area min-h-0 flex-1 p-3 sm:p-4">
          {tab === "proxy" ? (
            <ProxyTab
              onConnectProvider={(vendor) => setConnectingProvider(vendor ?? true)}
              onAddManualProxy={() => setAddingManualProxy(true)}
            />
          ) : (
              /* No width cap. Buyers — the other card page — has none, and neither do the five
                 table pages; Profile capped at 1200px and the account page it opens at 1100px,
                 so clicking View shifted the content 50px and narrowed it by 100 (§132).
                 `profile-accounts` is the tour's first stop (todo.md §10). */
              <div className="flex flex-col gap-3" data-tour="profile-accounts">
                {worst && (
                  <Banner tone="bad" icon={<Icon.Alert size={13} {...ICON} />}>
                    {worst.label || worst.phone_masked}: {worst.state_detail}
                  </Banner>
                )}

                {sellers.isError ? (
                  <Callout tone="bad" title="Could not load your accounts">
                    {problemOf(sellers.error)?.detail ?? "The server did not answer."}{" "}
                    <button className="font-medium underline" onClick={() => sellers.refetch()}>
                      Try again
                    </button>
                  </Callout>
                ) : sellers.isLoading ? (
                  <SkeletonTiles count={4} />
                ) : rows.length === 0 ? (
                  <div className="panel p-2">
                    <EmptyState
                      title="No account is connected"
                      hint="The app reads live prices and sends offers through your own Telegram account. Connect one to start — nothing else works until you do."
                      icon={<Icon.Phone size={16} {...ICON} />}
                      action={
                        <Button size="sm" variant="primary" onClick={() => setConnecting({})}>
                          <Icon.Plus size={11} {...ICON} />
                          Connect an account
                        </Button>
                      }
                    />
                  </div>
                ) : (
                  <>
                    {/* As many columns as fit at 460px, which is the width this card actually needs:
                        its min-content is 454px, and below that the buyer chips wrap and the history
                        line truncates.

                        Intrinsic, not a breakpoint. `xl:grid-cols-2` measured the *viewport* while
                        the cards live in a box 216px narrower — the rail — so the decision was made
                        on the wrong number, and a plain `2xl:grid-cols-3` put three 420px cards on a
                        1536px screen and squeezed all of them. `auto-fill` asks the container. */}
                    <div className="grid grid-cols-1 sm:grid-cols-[repeat(auto-fill,minmax(min(100%,440px),1fr))] gap-3">
                      {rows.map((seller) => (
                        <AccountCard
                          key={seller.phone}
                          seller={seller}
                          multiple={connected > 1}
                          onView={() => navigate(`/profile/${encodeURIComponent(seller.phone)}`)}
                          onReconnect={() => setConnecting({ phone: seller.phone })}
                          onBrowse={() =>
                            navigate(`/profile/${encodeURIComponent(seller.phone)}/bots-and-channels`)
                          }
                          onEdit={() => setEditing(seller)}
                          onDisconnect={() => setDisconnecting(seller)}
                          onDelete={() => setDeleting(seller)}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
      </PageFill>

      {connecting && (
        <ConnectAccountModal initialPhone={connecting.phone} onClose={() => setConnecting(null)} />
      )}

      {addingManualProxy && (
        <AddManualProxyModal onClose={() => setAddingManualProxy(false)} />
      )}

      {Boolean(connectingProvider) && (
        <ConnectProviderModal
          provider={provider.data}
          initialVendor={typeof connectingProvider === "string" ? connectingProvider : "kookeey"}
          onClose={() => setConnectingProvider(false)}
        />
      )}

      {editing && <EditSellerModal seller={editing} onClose={() => setEditing(null)} />}

      {disconnecting && (
        <ConfirmDialog
          title="Disconnect this account?"
          tone="danger"
          icon={<Icon.Phone size={16} {...ICON} />}
          body={
            <>
              {disconnecting.label || disconnecting.phone_masked} will no longer be used to read
              prices or send offers.
              <span className="mt-2 block text-muted">
                The Telegram session is <strong className="font-semibold text-ink">not</strong>{" "}
                revoked. Signing an account out is what completes a sale, so it never happens by
                accident here.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep it"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate(disconnecting.phone)}
          onCancel={() => setDisconnecting(null)}
        />
      )}

      {deleting && (
        <ConfirmDialog
          title="Delete this account?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              {deleting.label || deleting.phone_masked} will be removed from this app together with
              everything recorded through it: its {deleting.conversations.toLocaleString()} scanned
              conversations, the {deleting.history_messages.toLocaleString()} buyer messages on
              record, its buyer books and its sync history. Sales it took part in stay.
              <span className="mt-2 block text-muted">
                The Telegram account itself is untouched — it stays signed in on your phone, and
                nothing is signed out. Its local session file is moved to{" "}
                <span className="font-mono">data/quarantine</span>, not destroyed. You can connect
                the number again at any time.
              </span>
            </>
          }
          confirmLabel="Delete account"
          cancelLabel="Keep it"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting.phone)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </Page>
  );
}

/* ============================================================ account card */

function AccountCard({
  seller,
  multiple,
  onView,
  onReconnect,
  onBrowse,
  onEdit,
  onDisconnect,
  onDelete,
}: {
  seller: SellerRow;
  /** Whether there is more than one connected account — i.e. whether a default is a choice. */
  multiple: boolean;
  onView: () => void;
  onReconnect: () => void;
  onBrowse: () => void;
  onEdit: () => void;
  onDisconnect: () => void;
  onDelete: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["sellers"] });

  const sync = useMutation({
    mutationFn: () => api.syncSeller(seller.phone),
    onSuccess: () => {
      invalidate();
      toast.success("Re-checking", "The worker will refresh this account in a moment.");
    },
    onError: (error) => toast.error("Could not sync", problemOf(error)?.detail),
  });
  const pause = useMutation({
    mutationFn: (active: boolean) => api.patchSeller(seller.phone, { active }),
    onSuccess: (updated) => {
      invalidate();
      queryClient.invalidateQueries({ queryKey: ["seller", seller.phone] });
      toast.success(updated.active ? "Resumed" : "Paused", updated.state_detail);
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });
  const makeDefault = useMutation({
    mutationFn: () => api.patchSeller(seller.phone, { is_default: true }),
    onSuccess: (updated) => {
      invalidate();
      queryClient.invalidateQueries({ queryKey: ["seller", seller.phone] });
      // The buyer cards read their books through an account, and the sell dialog resolves one;
      // both follow the default, so both are stale the moment it moves.
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Default account",
        `${updated.label || updated.phone_masked} is what the app uses when nothing else is named — prices, buyer books, and a run started without picking one.`,
      );
    },
    onError: (error) => toast.error("Could not set the default", problemOf(error)?.detail),
  });
  const scan = useMutation({
    mutationFn: () => api.startSellerConversationScan(seller.phone, true),
    onSuccess: () => toast.success("Scan queued", "Classifying this account's conversations."),
    onError: (error) => toast.error("Could not scan", problemOf(error)?.detail),
  });
  const history = useMutation({
    mutationFn: () => api.startSellerHistorySync(seller.phone),
    onSuccess: () =>
      toast.success(
        "Importing buyer history",
        "Reading what the buyers said to this account — 90 days the first time, only what is new after.",
      ),
    onError: (error) => toast.error("Could not import", problemOf(error)?.detail),
  });

  const needsReconnect = seller.state === "needs_reconnect";
  const busy = seller.state === "cooldown";
  const onRecord = seller.history_messages + seller.history_posts;

  return (
    <section className="panel flex min-w-0 flex-col overflow-hidden">
      <div className="flex items-start justify-between gap-3 p-3.5">
        <div className="flex items-start gap-3 min-w-0 flex-1">
          <SellerAvatar seller={seller} />

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <p className="truncate text-base font-semibold text-ink">
                {seller.label || seller.phone_masked}
              </p>
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state]} value={STATE_LABEL[seller.state]} />
            </div>
            <p className="mt-0.5 flex items-center gap-1.5 truncate text-sm text-muted">
              {seller.username ? <span>@{seller.username}</span> : <span className="text-faint">no username</span>}
              <span className="text-faint">·</span>
              <span className="font-mono text-faint">{seller.phone_masked}</span>
              {seller.telegram_user_id ? (
                <>
                  <span className="text-faint">·</span>
                  <span className="font-mono text-faint">id {seller.telegram_user_id}</span>
                </>
              ) : null}
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1">
              <span className="inline-flex items-center gap-1 rounded-full bg-sunken px-2 py-0.5 text-xs font-medium text-muted ring-1 ring-line">
                <Icon.Prices size={10} {...ICON} />
                {ROLE_LABEL[seller.role]}
              </span>
              {/* Only worth a badge where there is more than one account: on a single-account
                  machine every run already speaks through it, and the word would be noise. */}
              {multiple && seller.is_default && (
                <Tooltip tip="Prices, buyer books and any run started without picking an account go through this one." focusable>
                  <span
                    className="inline-flex items-center gap-1 rounded-full bg-good-soft px-2 py-0.5 text-xs font-medium text-good ring-1 ring-good/25"
                  >
                    <Icon.Check size={10} {...ICON} />
                    default
                  </span>
                </Tooltip>
              )}
            </div>
          </div>
        </div>

        {/* Current Balance Display */}
        <div className="flex flex-col items-end shrink-0 pl-1">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-faint">Current Balance</span>
          <Tooltip
            tip={
              seller.buyer_balances && seller.buyer_balances.length > 0 ? (
                <div className="space-y-1 p-0.5 text-xs">
                  <p className="font-bold border-b border-white/20 pb-1 mb-1 text-[11px] uppercase tracking-wider text-white/80">
                    Buyer Balances
                  </p>
                  {seller.buyer_balances.map((b) => (
                    <div key={b.buyer_key} className="flex justify-between gap-4 font-mono">
                      <span className="text-white/80">{b.buyer_name}:</span>
                      <span className="font-bold text-good">+{money(b.balance_cents)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                "Live balance credited by buyer bots for this connected Telegram session"
              )
            }
          >
            <div className="mt-0.5 flex items-center gap-1 rounded-md border border-good/25 bg-good/10 px-2.5 py-1 shadow-2xs cursor-help">
              <Icon.Money size={13} {...ICON} className="text-good shrink-0" />
              <span className="font-mono text-sm font-bold text-good">
                {money(seller.total_balance_cents ?? 0)}
              </span>
            </div>
          </Tooltip>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-px border-y border-line bg-line">
        <Figure label="Chats" value={seller.conversations} />
        <Figure label="Bots" value={seller.bots} />
        <Figure label="Groups" value={seller.groups} />
        <Figure label="Channels" value={seller.channels} />
      </div>

      {/* The question this page exists to answer, on the card itself: which buyers this
          account can reach, and whether their price feeds are being read through it. */}
      <div className="flex items-start gap-2 border-b border-line px-3.5 py-2 text-sm">
        <Icon.Buyers size={13} {...ICON} className="mt-0.5 shrink-0 text-faint" />
        {seller.buyers_reached.length ? (
          <div className="flex min-w-0 flex-wrap gap-1">
            {seller.buyers_reached.map((buyer) => (
              <ReachChip key={buyer.key} buyer={buyer} />
            ))}
          </div>
        ) : (
          <span className="text-faint">
            {seller.authorized
              ? "No buyer found in its chats yet — scan its conversations."
              : "Reconnect it to see which buyers it reaches."}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2 border-b border-line px-3.5 py-2 text-sm text-muted">
        <Icon.History size={13} {...ICON} className="shrink-0 text-faint" />
        {onRecord > 0 ? (
          <span className="min-w-0 truncate">
            <span className="font-medium text-ink">{seller.history_messages.toLocaleString()}</span>{" "}
            buyer messages ·{" "}
            <span className="font-medium text-ink">{seller.history_posts.toLocaleString()}</span>{" "}
            channel posts on record
            {seller.history_synced_at && (
              <>
                {" · synced "}
                <RelativeTime value={seller.history_synced_at} />
              </>
            )}
          </span>
        ) : (
          <span className="text-faint">No buyer history on record yet.</span>
        )}
        {seller.authorized && (
          <button
            type="button"
            className="ml-auto shrink-0 font-medium text-accent hover:underline disabled:opacity-50"
            disabled={history.isPending}
            onClick={() => history.mutate()}
          >
            {onRecord > 0 ? "Update" : "Import 90 days"}
          </button>
        )}
      </div>

      <div className="flex items-center gap-1.5 px-3.5 py-2 text-sm text-muted">
        <span className={cx("h-[7px] w-[7px] shrink-0 rounded-full", HEALTH_DOT[seller.sync_health])} />
        {seller.last_check_at ? (
          <>
            Checked <RelativeTime value={seller.last_check_at} />
            {seller.state === "connected" && seller.next_sync_at && (
              <>
                <span className="text-faint">· next</span>{" "}
                <RelativeTime value={seller.next_sync_at} />
              </>
            )}
          </>
        ) : (
          "Not health-checked yet"
        )}
      </div>

      {seller.last_error && (seller.state === "error" || seller.state === "needs_reconnect") && (
        <p className="mx-3.5 mb-2 flex items-start gap-1.5 rounded-[6px] bg-bad-soft px-2.5 py-1.5 text-xs leading-relaxed text-bad">
          <Icon.Alert size={12} className="mt-px shrink-0" />
          <span className="min-w-0">{seller.last_error}</span>
        </p>
      )}

      <div className="mt-auto flex items-center gap-1.5 border-t border-line bg-sunken px-3.5 py-2">
        <Tooltip tip="View account details and conversations">
          <IconButton label="View details" onClick={onView} size="sm">
            <Icon.OpenExternal size={14} {...ICON} />
          </IconButton>
        </Tooltip>

        {needsReconnect ? (
          <Tooltip tip="Reconnect account">
            <IconButton label="Reconnect" tone="bad" onClick={onReconnect} size="sm">
              <Icon.Refresh size={14} {...ICON} />
            </IconButton>
          </Tooltip>
        ) : (
          <Tooltip tip={busy ? "Rate-limited by Telegram" : "Sync account now"}>
            <IconButton
              label="Sync"
              disabled={busy || sync.isPending}
              onClick={() => sync.mutate()}
              size="sm"
              className={sync.isPending ? "animate-spin" : undefined}
            >
              <Icon.Refresh size={14} {...ICON} />
            </IconButton>
          </Tooltip>
        )}

        <Tooltip tip="Bots & channels">
          <IconButton
            label="Bots & channels"
            disabled={!seller.authorized}
            onClick={onBrowse}
            size="sm"
          >
            <Icon.Link size={14} {...ICON} />
          </IconButton>
        </Tooltip>

        <Tooltip tip="Scan conversations">
          <IconButton
            label="Scan conversations"
            disabled={!seller.authorized || scan.isPending}
            onClick={() => scan.mutate()}
            size="sm"
          >
            <Icon.Scan size={14} {...ICON} />
          </IconButton>
        </Tooltip>

        <div className="ml-auto flex items-center gap-1">
          <Tooltip tip="Delete account">
            <IconButton
              label="Delete"
              tone="danger"
              onClick={onDelete}
              size="sm"
            >
              <Icon.Delete size={14} {...ICON} />
            </IconButton>
          </Tooltip>
          <Dropdown
            width={240}
            trigger={({ open, toggle }) => (
              <IconButton label="More actions" active={open} onClick={toggle} size="sm">
                <Icon.More size={15} {...ICON} />
              </IconButton>
            )}
          >
            {(close) => (
              <div className="py-1">
                {/* Only where there is a choice to make. On a one-account machine every run
                    already speaks through that account, and an item that cannot change
                    anything is furniture. */}
                {multiple && (
                  <MenuItem
                    icon={<Icon.Check size={13} {...ICON} />}
                    disabled={seller.is_default || !seller.authorized || makeDefault.isPending}
                    onClick={() => { close(); makeDefault.mutate(); }}
                  >
                    {seller.is_default ? "Already the default" : "Make default"}
                  </MenuItem>
                )}
                <MenuItem icon={<Icon.Guide size={13} {...ICON} />} onClick={() => { close(); onEdit(); }}>
                  Rename or set role
                </MenuItem>
                <MenuItem
                  icon={seller.active ? <Icon.Clock size={13} {...ICON} /> : <Icon.Play size={13} {...ICON} />}
                  disabled={!seller.authorized || pause.isPending}
                  onClick={() => { close(); pause.mutate(!seller.active); }}
                >
                  {seller.active ? "Pause" : "Resume"}
                </MenuItem>
                <MenuItem icon={<Icon.Scan size={13} {...ICON} />} disabled={!seller.authorized} onClick={() => { close(); scan.mutate(); }}>
                  Scan conversations
                </MenuItem>
                <MenuItem
                  icon={<Icon.History size={13} {...ICON} />}
                  disabled={!seller.authorized || history.isPending}
                  onClick={() => { close(); history.mutate(); }}
                >
                  Import buyer history (90 days)
                </MenuItem>
                <MenuItem
                  icon={<Icon.Copy size={13} {...ICON} />}
                  onClick={() => {
                    close();
                    navigator.clipboard?.writeText(seller.phone).catch(() => undefined);
                    toast.success("Copied", "Phone number on the clipboard.");
                  }}
                >
                  Copy phone number
                </MenuItem>
                {seller.telegram_user_id ? (
                  <MenuItem
                    icon={<Icon.Copy size={13} {...ICON} />}
                    onClick={() => {
                      close();
                      navigator.clipboard?.writeText(String(seller.telegram_user_id)).catch(() => undefined);
                      toast.success("Copied", "Telegram id on the clipboard.");
                    }}
                  >
                    Copy Telegram id
                  </MenuItem>
                ) : null}
                <MenuDivider />
                <MenuItem icon={<Icon.Link size={13} {...ICON} />} tone="danger" onClick={() => { close(); onDisconnect(); }}>
                  Disconnect (keep its record)
                </MenuItem>
                <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger" onClick={() => { close(); onDelete(); }}>
                  Delete account and its record
                </MenuItem>
              </div>
            )}
          </Dropdown>
        </div>
      </div>
    </section>
  );
}

// Full literal class strings — Tailwind only emits what it sees written out.
const HEALTH_DOT: Record<SellerHealth, string> = {
  healthy: "bg-good",
  paused: "bg-line-strong",
  failing: "bg-bad",
  never: "bg-line-strong",
};

/** One buyer this account reaches: a dot for whether the buyer is switched on, and whether a
 *  price feed is read through this account. */
function ReachChip({ buyer }: { buyer: SellerReach }) {
  return (
    <Tooltip tip={`${buyer.bot_handle}${buyer.price_feeds ? ` · ${buyer.price_feeds} price feed${buyer.price_feeds === 1 ? "" : "s"}` : ""}`}>
      <span
        className="inline-flex max-w-full items-center gap-1 rounded-full bg-sunken px-2 py-0.5 text-xs font-medium text-ink ring-1 ring-line"
      >
        <span className={cx("h-[6px] w-[6px] shrink-0 rounded-full", buyer.active ? "bg-good" : "bg-line-strong")} />
        <span className="truncate">{buyer.display_name}</span>
        {buyer.price_feeds > 0 && <Icon.Megaphone size={10} {...ICON} className="shrink-0 text-accent" />}
      </span>
    </Tooltip>
  );
}

function Figure({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-surface px-2 py-2 text-center">
      <p className="font-mono text-lg font-medium tabular-nums text-ink">{value}</p>
      <p className="text-2xs uppercase tracking-[0.05em] text-faint">{label}</p>
    </div>
  );
}

/** The account's face, or an honest, stable stand-in derived from the number. */
export function SellerAvatar({ seller, size = 44 }: { seller: SellerRow; size?: number }) {
  const [broken, setBroken] = useState(false);
  const name = seller.label || seller.username || seller.phone_masked;
  const initials = name
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

  if (seller.has_photo && !broken) {
    return (
      <img
        src={api.sellerPhotoUrl(seller.phone, seller.photo_at)}
        alt=""
        onError={() => setBroken(true)}
        className="shrink-0 rounded-full border border-line object-cover"
        style={{ width: size, height: size }}
      />
    );
  }
  const hue = [...seller.phone].reduce((total, char) => total + char.charCodeAt(0), 0) % 360;
  return (
    <div
      className="flex shrink-0 items-center justify-center rounded-full border border-line text-md font-semibold"
      style={{ width: size, height: size, backgroundColor: `hsl(${hue} 45% 88%)`, color: `hsl(${hue} 55% 28%)` }}
    >
      {initials || <Icon.Phone size={18} {...ICON} />}
    </div>
  );
}

/* ============================================================ edit modal */

export function EditSellerModal({ seller, onClose }: { seller: SellerRow; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [label, setLabel] = useState(seller.label);
  const [role, setRole] = useState<SellerRole>(seller.role);

  const save = useMutation({
    mutationFn: () => api.patchSeller(seller.phone, { label, role }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["seller", seller.phone] });
      toast.success("Saved", "The account details are updated.");
      onClose();
    },
    onError: (error) => toast.error("Could not save that", problemOf(error)?.detail),
  });

  const dirty = label !== seller.label || role !== seller.role;

  return (
    <Modal
      title="Edit account"
      subtitle={seller.phone_masked}
      icon={<Icon.Guide size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Label" hint="What this account is called on its card — your name for it.">
          <input autoFocus className={inputClass} value={label} maxLength={80} placeholder={seller.phone_masked} onChange={(event) => setLabel(event.target.value)} />
        </Field>
        <Field label="Role" hint="Prices are pulled through prices-capable accounts; offers are sent through offers-capable ones. A second account earns its keep by taking on work the first cannot.">
          <select className={selectClass} value={role} onChange={(event) => setRole(event.target.value as SellerRole)}>
            <option value="both">Prices &amp; offers</option>
            <option value="prices">Prices only</option>
            <option value="offers">Offers only</option>
          </select>
        </Field>
      </div>
    </Modal>
  );
}
