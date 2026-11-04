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
import { ProxyTab, useDeadExits } from "./Proxies";
import { ConnectProviderModal } from "./ProxyModals";
import { Tooltip } from "../../components/tooltip";
import { shortReason } from "../../components/format";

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
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });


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
            <Tooltip tip="Connect residential proxy provider (NodeMaven, Kookeey)">
              <Button variant="primary" onClick={() => setConnectingProvider(true)}>
                <Icon.Plus size={13} {...ICON} />
                Connect Proxy
              </Button>
            </Tooltip>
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
        <div className="shrink-0 border-b border-line bg-surface px-3 sm:px-4">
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
      toast.success("Default account", updated.label || updated.phone_masked);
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
      toast.success("Importing buyer history", "90 days the first time, then only what is new"),
    onError: (error) => toast.error("Could not import", problemOf(error)?.detail),
  });

  const needsReconnect = seller.state === "needs_reconnect";
  const busy = seller.state === "cooldown";
  const balances = (seller.buyer_balances ?? []).map((b) => `${b.buyer_name} ${money(b.balance_cents)}`).join("\n");
  const counts: [string, number][] = [
    ["Chats", seller.conversations],
    ["Bots", seller.bots],
    ["Groups", seller.groups],
    ["Channels", seller.channels],
  ];

  return (
    <section className="panel flex min-w-0 flex-col overflow-hidden">
      <div className="flex items-start gap-3 p-3">
        <SellerAvatar seller={seller} size={36} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <p className="truncate text-base font-semibold text-ink">{seller.label || seller.phone_masked}</p>
            <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state]} value={STATE_LABEL[seller.state]} />
            {multiple && seller.is_default && (
              <Pill size="sm" kind="plain" tone="good" value="default" title="Used when no account is named" />
            )}
          </div>
          <p className="truncate text-sm text-muted">
            {[
              seller.username ? `@${seller.username}` : "no username",
              seller.phone_masked,
              seller.telegram_user_id ? `id ${seller.telegram_user_id}` : "",
              ROLE_LABEL[seller.role],
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <Tooltip tip={balances || "Balance the buyers credited to this account"}>
          <span className="shrink-0 font-mono text-lg text-good">{money(seller.total_balance_cents ?? 0)}</span>
        </Tooltip>
      </div>

      <dl className="grid grid-cols-4 gap-3 border-y border-line px-3 py-2">
        {counts.map(([name, value]) => (
          <div key={name}>
            <dt className="text-xs text-muted">{name}</dt>
            <dd className="font-mono text-lg text-ink">{value}</dd>
          </div>
        ))}
      </dl>

      <div className="flex flex-wrap items-center gap-1 px-3 py-2">
        {seller.buyers_reached.length ? (
          seller.buyers_reached.map((buyer) => <ReachChip key={buyer.key} buyer={buyer} />)
        ) : (
          <span className="text-sm text-faint">{seller.authorized ? "No buyer found yet — scan its chats" : "Reconnect to see its buyers"}</span>
        )}
      </div>

      <p className="flex items-center gap-1.5 px-3 pb-2 text-sm text-muted">
        <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", HEALTH_DOT[seller.sync_health])} />
        {seller.last_check_at ? (
          <>
            checked <RelativeTime value={seller.last_check_at} />
            {seller.state === "connected" && seller.next_sync_at && (
              <>
                {" · next "}
                <RelativeTime value={seller.next_sync_at} />
              </>
            )}
          </>
        ) : (
          "not checked yet"
        )}
      </p>

      {seller.last_error && (seller.state === "error" || seller.state === "needs_reconnect") && (
        <Tooltip tip={seller.last_error}>
          <p className="mx-3 mb-2 truncate rounded-control bg-bad-soft px-2.5 py-1.5 text-xs text-bad">
            {shortReason(seller.last_error)}
          </p>
        </Tooltip>
      )}

      <div className="mt-auto flex items-center gap-0.5 border-t border-line bg-sunken px-2 py-1.5">
        <IconButton label="Open" onClick={onView} size="sm">
          <Icon.OpenExternal {...ICON} />
        </IconButton>
        {needsReconnect ? (
          <IconButton label="Reconnect" tone="bad" onClick={onReconnect} size="sm">
            <Icon.Refresh {...ICON} />
          </IconButton>
        ) : (
          <IconButton
            label={busy ? "Telegram is rate-limiting this account" : "Sync now"}
            disabled={busy || sync.isPending}
            onClick={() => sync.mutate()}
            size="sm"
          >
            <Icon.Refresh {...ICON} />
          </IconButton>
        )}
        <IconButton label="Buyers and channels" disabled={!seller.authorized} onClick={onBrowse} size="sm">
          <Icon.Link {...ICON} />
        </IconButton>
        <IconButton
          label="Scan conversations"
          disabled={!seller.authorized || scan.isPending}
          onClick={() => scan.mutate()}
          size="sm"
        >
          <Icon.Scan {...ICON} />
        </IconButton>
        <span className="ml-auto">
          <Dropdown
            width={240}
            trigger={({ open, toggle }) => (
              <IconButton label="More" active={open} onClick={toggle} size="sm">
                <Icon.More {...ICON} />
              </IconButton>
            )}
          >
            {(close) => (
              <div className="py-1">
                {multiple && (
                  <MenuItem
                    icon={<Icon.Check {...ICON} />}
                    disabled={seller.is_default || !seller.authorized || makeDefault.isPending}
                    onClick={() => {
                      close();
                      makeDefault.mutate();
                    }}
                  >
                    {seller.is_default ? "Already the default" : "Make default"}
                  </MenuItem>
                )}
                <MenuItem
                  icon={<Icon.Guide {...ICON} />}
                  onClick={() => {
                    close();
                    onEdit();
                  }}
                >
                  Rename or set role
                </MenuItem>
                <MenuItem
                  icon={seller.active ? <Icon.Clock {...ICON} /> : <Icon.Play {...ICON} />}
                  disabled={!seller.authorized || pause.isPending}
                  onClick={() => {
                    close();
                    pause.mutate(!seller.active);
                  }}
                >
                  {seller.active ? "Pause" : "Resume"}
                </MenuItem>
                <MenuItem
                  icon={<Icon.History {...ICON} />}
                  disabled={!seller.authorized || history.isPending}
                  onClick={() => {
                    close();
                    history.mutate();
                  }}
                >
                  Import buyer history
                </MenuItem>
                <MenuItem
                  icon={<Icon.Copy {...ICON} />}
                  onClick={() => {
                    close();
                    navigator.clipboard?.writeText(seller.phone).catch(() => undefined);
                    toast.success("Copied the number");
                  }}
                >
                  Copy phone number
                </MenuItem>
                {seller.telegram_user_id ? (
                  <MenuItem
                    icon={<Icon.Copy {...ICON} />}
                    onClick={() => {
                      close();
                      navigator.clipboard?.writeText(String(seller.telegram_user_id)).catch(() => undefined);
                      toast.success("Copied the Telegram id");
                    }}
                  >
                    Copy Telegram id
                  </MenuItem>
                ) : null}
                <MenuDivider />
                <MenuItem
                  icon={<Icon.Link {...ICON} />}
                  tone="danger"
                  onClick={() => {
                    close();
                    onDisconnect();
                  }}
                >
                  Disconnect (keep its record)
                </MenuItem>
                <MenuItem
                  icon={<Icon.Delete {...ICON} />}
                  tone="danger"
                  onClick={() => {
                    close();
                    onDelete();
                  }}
                >
                  Delete account and record
                </MenuItem>
              </div>
            )}
          </Dropdown>
        </span>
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
        className="inline-flex max-w-full items-center gap-1 rounded-full bg-sunken px-2 py-0.5 text-xs font-medium text-ink"
      >
        <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", buyer.active ? "bg-good" : "bg-line-strong")} />
        <span className="truncate">{buyer.display_name}</span>
        {buyer.price_feeds > 0 && <Icon.Megaphone size={10} {...ICON} className="shrink-0 text-accent" />}
      </span>
    </Tooltip>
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
  return (
    <div
      className="flex shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
      style={{ width: size, height: size }}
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
