/**
 * Profile — the Telegram accounts you sell *from*.
 *
 * This is the one screen about *you* rather than about stock. Everything else in the app
 * is inventory: numbers bought to be sold. These are the operator's own accounts, and the
 * distinction is worth a page of its own because the two are destroyed by different
 * gestures. Disconnecting here forgets an account locally and leaves Telegram alone;
 * signing out is reserved for Inventory, where it is what completes a sale.
 *
 * It used to be the first tab of Settings, which put it behind a click and beside exits,
 * schedules and backups — machinery, not identity. Nothing else in the app works until an
 * account is connected: prices are read through it, and so is every offer. A thing that is
 * a precondition for the whole app should not be a tab.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { SellerRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  problemOf,
  useTicker,
} from "../../components/ui";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";

export function ProfilePage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  // `?connect=1` opens the connect flow straight away, so the palette, the tour and the
  // dashboard checklist can all land on a ready dialog rather than on a page with a button.
  const [params, setParams] = useSearchParams();
  const [connecting, setConnecting] = useState(false);
  useEffect(() => {
    if (params.get("connect") === "1") {
      setConnecting(true);
      const search = new URLSearchParams(params);
      search.delete("connect");
      setParams(search, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get("connect")]);

  const [browsing, setBrowsing] = useState<SellerRow | null>(null);
  const [disconnecting, setDisconnecting] = useState<SellerRow | null>(null);

  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });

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

  const rows = sellers.data ?? [];
  const connected = rows.filter((row) => row.authorized).length;

  return (
    <Page>
      <PageHeader
        title="Profile"
        icon={<Icon.Profile size={17} {...ICON} />}
        subtitle={
          sellers.isLoading
            ? "Reading your accounts"
            : rows.length
              ? `${connected} connected of ${rows.length} known`
              : "No Telegram account is connected yet"
        }
        actions={
          <Button variant="primary" onClick={() => setConnecting(true)}>
            <Icon.Plus size={12} {...ICON} />
            Connect an account
          </Button>
        }
      />

      <PageFill className="scroll-area">
        <SellerAccounts
          sellers={rows}
          loading={sellers.isLoading}
          error={sellers.error}
          onRetry={() => sellers.refetch()}
          onConnect={() => setConnecting(true)}
          onBrowse={setBrowsing}
          onDisconnect={setDisconnecting}
        />
      </PageFill>

      {connecting && <ConnectAccountModal onClose={() => setConnecting(false)} />}

      {browsing && (
        <Modal
          title={browsing.label || browsing.phone_masked}
          subtitle="Bots, channels and groups this account can reach. Add a bot as a buyer, or attach a channel as a buyer's price feed."
          icon={<Icon.Link size={16} {...ICON} />}
          width="lg"
          onClose={() => setBrowsing(null)}
          footer={<Button onClick={() => setBrowsing(null)}>Close</Button>}
        >
          <DialogPicker phone={browsing.phone} />
        </Modal>
      )}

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
    </Page>
  );
}

/* ============================================================ your accounts */

function SellerAccounts({
  sellers,
  loading,
  error,
  onRetry,
  onConnect,
  onBrowse,
  onDisconnect,
}: {
  sellers: SellerRow[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  onConnect: () => void;
  onBrowse: (row: SellerRow) => void;
  onDisconnect: (row: SellerRow) => void;
}) {
  const connected = sellers.filter((row) => row.authorized).length;
  return (
    <Panel
      title="Your Telegram accounts"
      tourId="profile-accounts"
      icon={<Icon.Phone size={13} {...ICON} />}
      hint={
        sellers.length
          ? `${connected} connected of ${sellers.length} known`
          : "prices and offers both go through these"
      }
      loading={loading}
      error={error}
      onRetry={onRetry}
      skeleton={<SkeletonText lines={3} />}
      bodyClassName="p-0"
      rise={1}
      actions={
        <Button size="sm" onClick={onConnect}>
          <Icon.Plus size={11} {...ICON} />
          Connect
        </Button>
      }
      footer="Disconnecting forgets the account here. It does not sign it out of Telegram — that is reserved for inventory, where signing out is what completes a sale."
    >
      {sellers.length === 0 ? (
        <EmptyState
          title="No account is connected"
          hint="The app reads live prices and sends offers through your own Telegram account. Connect one to start."
          icon={<Icon.Phone size={16} {...ICON} />}
          action={
            <Button size="sm" variant="primary" onClick={onConnect}>
              <Icon.Plus size={11} {...ICON} />
              Connect an account
            </Button>
          }
        />
      ) : (
        <ul>
          {sellers.map((seller) => (
            <li
              key={seller.phone}
              className="row-hover flex items-center gap-3 border-b border-line px-3 py-2 last:border-0"
            >
              {/* Disconnecting is a decision, not a fault: it gets a neutral mark.
                  The alarm colour is reserved for an account that should be working
                  and is not. */}
              <span
                className={cx(
                  "flex h-7 w-7 shrink-0 items-center justify-center rounded-full",
                  seller.authorized ? "bg-good-soft text-good" : "bg-neutral-soft text-neutral",
                )}
              >
                {seller.authorized ? (
                  <Icon.Check size={13} {...ICON} />
                ) : (
                  <Icon.LogOut size={13} {...ICON} />
                )}
              </span>

              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 truncate text-[12.5px] font-medium text-ink">
                  {seller.label || seller.phone_masked}
                  {seller.username && (
                    <span className="font-normal text-muted">@{seller.username}</span>
                  )}
                  {!seller.authorized ? (
                    <Pill value="disconnected" kind="plain" tone="neutral" />
                  ) : (
                    !seller.active && <Pill value="paused" kind="plain" tone="neutral" />
                  )}
                </p>
                <p className="truncate font-mono text-[10.5px] text-faint">
                  {seller.phone_masked}
                  {seller.telegram_user_id ? ` · id ${seller.telegram_user_id}` : ""}
                </p>
              </div>

              <span className="hidden shrink-0 text-[11px] text-muted sm:block">
                checked <RelativeTime value={seller.last_check_at} />
              </span>

              {seller.authorized ? (
                <Button size="sm" onClick={() => onBrowse(seller)}>
                  <Icon.Link size={11} {...ICON} />
                  Bots &amp; channels
                </Button>
              ) : (
                <Button size="sm" onClick={onConnect}>
                  <Icon.Refresh size={11} {...ICON} />
                  Reconnect
                </Button>
              )}
              <Button
                size="sm"
                variant="ghost"
                className="hover:text-bad"
                onClick={() => onDisconnect(seller)}
                title="Disconnect"
              >
                <Icon.Delete size={12} {...ICON} />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
