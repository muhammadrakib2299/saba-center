/**
 * One buyer: can it be sold to, what it has paid, and the one switch that lets a run sell to it.
 */

import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSource, type BuyerSummary } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Tooltip } from "../../components/tooltip";
import {
  Button,
  ConfirmDialog,
  CopyButton,
  Dropdown,
  IconButton,
  MenuDivider,
  MenuItem,
  Panel,
  Pill,
  RelativeTime,
  Toggle,
  cx,
  humanWindow,
  money,
  problemOf,
} from "../../components/ui";
import { cardStatus, sellsLive } from "./buyerWords";
import { invalidateBuyerEcosystem } from "./ecosystem";

export function BuyerCard({
  buyer,
  selectedAccount,
  onMarkers,
  onDetails,
  onHealth,
  onEdit,
  onDelete,
}: {
  buyer: BuyerSummary;
  /** The account whose own trading and balance are shown; empty for all of them. */
  selectedAccount: string;
  onMarkers: () => void;
  onDetails: () => void;
  onHealth: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const setActive = useMutation({
    mutationFn: () => api.patchBuyer(buyer.key, { active: !buyer.active }),
    onSuccess: (updated) => {
      invalidateBuyerEcosystem(queryClient);
      toast.success(updated.active ? "Buyer active" : "Buyer paused", updated.display_name);
    },
    onError: (err) => toast.error("Could not update status", problemOf(err)?.detail),
  });

  const mine = selectedAccount
    ? buyer.sales_by_account.find((row) => row.phone === selectedAccount)
    : { sales: buyer.sales_count, revenue_display: buyer.revenue_display, offers: buyer.offers_count };
  const book = selectedAccount
    ? buyer.their_books.find((row) => row.seller_phone === selectedAccount)
    : { balance_cents: buyer.their_balance_cents, fetched_at: buyer.their_balance_at };

  const status = cardStatus(buyer);
  const sales = mine?.sales ?? 0;
  const rules = [
    buyer.transport === "mini_app" ? "Mini app" : "Bot chat",
    buyer.verification_seconds ? `Pays within ${humanWindow(buyer.verification_seconds)}` : "",
    buyer.requires_sign_out ? "After sign-out" : "",
    buyer.requires_2fa_password ? "Wants the 2FA password" : "",
  ].filter(Boolean);

  return (
    <Panel
      title={buyer.display_name}
      meta={
        <span className="inline-flex items-center gap-1">
          <span className="font-mono">{buyer.bot_handle}</span>
          <CopyButton value={buyer.bot_handle} label="Copy the handle" size="sm" />
        </span>
      }
      icon={<Icon.Buyers {...ICON} />}
      className={cx(!buyer.active && "bg-sunken")}
      actions={<Pill value={status.word} kind="plain" dot tone={status.tone} title={status.why} />}
      footer={
        <div className="flex items-center justify-between gap-3">
          <LiveRunsSwitch buyer={buyer} />
          <span className="flex items-center gap-1">
            <Button size="sm" variant="ghost" onClick={onDetails}>
              Details
            </Button>
            <Button size="sm" variant="ghost" onClick={onEdit}>
              Configure
            </Button>
            <Dropdown
              width={210}
              trigger={({ open, toggle }) => (
                <IconButton
                  size="sm"
                  label={`More for ${buyer.display_name}`}
                  onClick={toggle}
                  aria-expanded={open}
                  aria-haspopup="menu"
                >
                  <Icon.More {...ICON} />
                </IconButton>
              )}
            >
              {(close) => {
                const then = (act: () => void) => () => {
                  close();
                  act();
                };
                return (
                  <>
                    <MenuItem icon={<Icon.Filter {...ICON} />} onClick={then(onMarkers)}>
                      Markers
                    </MenuItem>
                    <MenuItem icon={<Icon.Activity {...ICON} />} onClick={then(onHealth)}>
                      Health check
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem
                      icon={<Icon.Power {...ICON} />}
                      disabled={setActive.isPending}
                      onClick={then(() => setActive.mutate())}
                    >
                      {buyer.active ? "Pause this buyer" : "Turn this buyer back on"}
                    </MenuItem>
                    <MenuItem icon={<Icon.Delete {...ICON} />} tone="danger" onClick={then(onDelete)}>
                      Delete…
                    </MenuItem>
                  </>
                );
              }}
            </Dropdown>
          </span>
        </div>
      }
    >
      <div className="space-y-3">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
          <Figure name="Sales" value={mine?.revenue_display ?? money(0)}>
            {sales} sold{!selectedAccount && buyer.refused_count > 0 && ` · ${buyer.refused_count} refused`}
          </Figure>
          <Figure name="Balance" value={book?.balance_cents != null ? money(book.balance_cents) : "—"}>
            {book?.fetched_at ? <RelativeTime value={book.fetched_at} /> : "not read yet"}
          </Figure>
          <Figure name="Prices" value={buyer.price_countries || "—"}>
            {buyer.best_price_cents !== null ? `countries, to ${money(buyer.best_price_cents)}` : "none read yet"}
          </Figure>
          <Figure name="Offers" value={mine?.offers ?? 0}>
            numbers offered
          </Figure>
        </dl>
        <ul className="flex flex-wrap gap-1.5">
          {rules.map((rule) => (
            <li key={rule} className="rounded-sm bg-sunken px-1.5 py-0.5 text-xs text-muted">
              {rule}
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-between gap-3 text-xs text-muted">
          <Reach sources={buyer.sources} />
          <span className="shrink-0">
            {buyer.last_message_at ? (
              <>
                Last message <RelativeTime value={buyer.last_message_at} />
              </>
            ) : (
              "No messages yet"
            )}
          </span>
        </div>
      </div>
    </Panel>
  );
}

/** One figure with its meaning under it. The meaning was in a tooltip, on four bare numbers. */
function Figure({ name, value, children }: { name: string; value: ReactNode; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{name}</dt>
      <dd>
        <span className="block truncate font-mono text-lg text-ink">{value}</span>
        <span className="block truncate text-xs text-faint">{children}</span>
      </dd>
    </div>
  );
}

/** *Live runs* and *Auto-settle* were two switches, and a run needs both. Now one press gives both,
 *  and the question names both, because the second one deletes a session (D266). */
function LiveRunsSwitch({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);

  const set = useMutation({
    mutationFn: (enabled: boolean) => api.patchBuyer(buyer.key, { live_runs_enabled: enabled }),
    onSuccess: (updated) => {
      invalidateBuyerEcosystem(queryClient);
      toast.success(sellsLive(updated) ? "Live runs on" : "Live runs off", buyer.display_name);
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });

  return (
    <>
      <span className="flex items-center gap-2 text-sm text-ink">
        <Toggle
          size="sm"
          checked={sellsLive(buyer)}
          disabled={!buyer.active}
          pending={set.isPending}
          label={`Live runs to ${buyer.display_name}`}
          onChange={(next) => (next ? setConfirming(true) : set.mutate(false))}
        />
        <Tooltip
          tip={
            buyer.active
              ? "A run sells real accounts to this buyer, writes the sales down and signs the accounts out"
              : "The buyer is paused"
          }
        >
          <span>Live runs</span>
        </Tooltip>
      </span>

      {confirming && (
        <ConfirmDialog
          tone="danger"
          title={`Turn on live runs to ${buyer.display_name}?`}
          confirmLabel="Turn live runs on"
          cancelLabel="Cancel"
          loading={set.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            set.mutate(true);
          }}
          body={
            <p>
              A run you start sends real accounts to this buyer. It writes each sale down and{" "}
              <span className="text-bad">signs the account out by itself, which deletes the session.</span> An account
              that was handed over cannot be called back.
            </p>
          }
        />
      )}
    </>
  );
}

/** Which of the operator's Telegram accounts have a chat with this buyer. */
function Reach({ sources }: { sources: BuyerSource[] }) {
  if (sources.length === 0) {
    return (
      <span className="flex min-w-0 items-center gap-1.5">
        <Icon.Alert size={12} {...ICON} className="shrink-0 text-warn" />
        <span className="truncate">No connected account has a chat with it</span>
      </span>
    );
  }
  const name = (source: BuyerSource) => source.label || source.phone_masked;
  return (
    <Dropdown
      width={260}
      align="left"
      menu={false}
      label="The accounts that have a chat with this buyer"
      trigger={({ open, toggle }) => (
        <button
          type="button"
          onClick={toggle}
          aria-expanded={open}
          className="press flex min-w-0 items-center gap-2 rounded-control text-left hover:text-ink"
        >
          <span className="flex shrink-0 items-center -space-x-1">
            {sources.slice(0, 3).map((source) => (
              <SourceAvatar key={source.phone} source={source} />
            ))}
          </span>
          <span className="truncate">
            {sources.length === 1 ? `Through ${name(sources[0])}` : `Through ${sources.length} accounts`}
          </span>
        </button>
      )}
    >
      {() => (
        <ul className="space-y-1 p-2 text-xs">
          {sources.map((source) => (
            <li key={source.phone} className="flex items-center gap-2 p-1">
              <SourceAvatar source={source} />
              <span className="min-w-0 flex-1 truncate font-medium text-ink">{name(source)}</span>
              <span className="font-mono text-muted">{source.phone_masked}</span>
            </li>
          ))}
        </ul>
      )}
    </Dropdown>
  );
}

function SourceAvatar({ source }: { source: BuyerSource }) {
  const [broken, setBroken] = useState(false);
  if (source.has_photo && !broken) {
    return (
      <img
        src={api.sellerPhotoUrl(source.phone, source.photo_at)}
        alt=""
        onError={() => setBroken(true)}
        className="size-5 shrink-0 rounded-full object-cover ring-1 ring-surface"
      />
    );
  }
  return (
    <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-accent-soft text-2xs font-semibold text-accent ring-1 ring-surface">
      {(source.label || source.phone_masked).trim().charAt(0).toUpperCase()}
    </span>
  );
}
