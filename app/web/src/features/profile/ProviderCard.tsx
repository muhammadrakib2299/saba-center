import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import { CardChip, ChipRow, ConnectionCard, StatusLine } from "../../components/connectionCard";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ErrorState,
  IconButton,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  problemOf,
} from "../../components/ui";
import {
  VENDOR_NAME,
  accountNotice,
  balanceFigure,
  canDisconnect,
  dialChip,
  doorsLabel,
  funds,
  gatewayLine,
  planLine,
  providerState,
  type ProviderView,
} from "./providerCardState";

export type { ProviderView } from "./providerCardState";

/**
 * One proxy account, drawn like a Telegram account on the same page (the shared
 * `ConnectionCard`): its name and state, **what it has left** on the right — traffic in GB or MB,
 * or money — the exits it has in the pool, its plan and whether it may carry traffic, the last
 * gateway dial, and its actions along the foot. The balance is read from the provider itself
 * (`GET /proxy-provider/accounts`, two minutes fresh); *Check gateway* dials once through it.
 */
export function ProviderCard({
  vendor,
  provider,
  tourId,
  loading,
  error,
  onRetry,
  onConnect,
  onDisconnect,
  several = false,
}: {
  vendor: "kookeey" | "nodemaven";
  provider: ProviderView;
  tourId?: string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  onConnect: () => void;
  onDisconnect: () => void;
  /** Both proxy accounts are connected, so one of them can be the default (D56's rule: with
   *  one there is nothing to order, and nothing is drawn). */
  several?: boolean;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const accounts = useQuery({
    queryKey: ["proxy-provider-accounts"],
    queryFn: () => api.proxyProviderAccounts(),
    enabled: provider.connected,
    staleTime: 60_000,
    refetchInterval: 120_000,
  });
  const account = accounts.data?.providers?.[vendor];

  const refresh = useMutation({
    mutationFn: () => api.proxyProviderAccounts(true),
    onSuccess: (data) => queryClient.setQueryData(["proxy-provider-accounts"], data),
    onError: (err) => toast.error("Could not read the balance", problemOf(err)?.detail),
  });
  const check = useMutation({
    mutationFn: () => api.checkProviderGateway(vendor),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["proxy-provider-accounts"] });
      if (result.ok) toast.success(`${VENDOR_NAME[vendor]} gateway verified`, `${result.ms} ms`);
      else toast.error(`${VENDOR_NAME[vendor]} gateway failed`, result.detail);
    },
    onError: (err) => toast.error("Could not check the gateway", problemOf(err)?.detail),
  });
  const makeDefault = useMutation({
    mutationFn: () => api.setDefaultProxyProvider(vendor),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      // *Change proxy* opens on the default; its preview is stale the moment it moves.
      queryClient.invalidateQueries({ queryKey: ["exit-providers"] });
      toast.success("Default proxy account", VENDOR_NAME[vendor]);
    },
    onError: (err) => toast.error("Could not set the default", problemOf(err)?.detail),
  });

  if (loading) {
    return (
      <section className="panel p-3">
        <SkeletonText lines={4} />
      </section>
    );
  }
  if (error) {
    return (
      <section className="panel p-3">
        <ErrorState error={error} onRetry={onRetry} />
      </section>
    );
  }

  const look = providerState(provider);
  const figure = provider.connected ? balanceFigure(account) : null;
  const failing = provider.exits.dead + provider.exits.degraded;
  const plan = planLine(account);
  const dial = dialChip(account);
  const gateway = gatewayLine(account?.gateway_check);
  const busy = refresh.isPending || accounts.isFetching;

  return (
    <ConnectionCard
      tourId={tourId}
      avatar={<VendorMark vendor={vendor} on={provider.connected} />}
      title={VENDOR_NAME[vendor]}
      badges={
        <>
          <Pill size="sm" kind="plain" dot tone={look.tone} value={look.word} />
          {several && provider.is_default && (
            <Pill size="sm" kind="plain" tone="good" value="default" title="Offered first when an exit is changed" />
          )}
        </>
      }
      meta={metaLine(vendor, provider)}
      figure={
        figure && {
          value: busy && !account ? "…" : figure.value,
          tone: figure.tone,
          caption: figure.caption,
          tip: figure.tip,
          meter: figure.meter,
        }
      }
      stats={[
        { label: "In pool", value: provider.exits.total },
        { label: "Answering", value: provider.exits.ok, tone: provider.exits.ok ? "good" : "neutral" },
        { label: "Failing", value: failing, tone: failing ? "bad" : "neutral" },
        { label: "Untested", value: provider.exits.unknown },
      ]}
      status={
        provider.connected ? (
          <StatusLine tone={gateway.tone}>
            {gateway.text}
            {account?.gateway_check && (
              <>
                {" · "}
                <RelativeTime value={account.gateway_check.checked_at} />
              </>
            )}
          </StatusLine>
        ) : (
          <StatusLine tone="neutral">Connect it to put its exits to work</StatusLine>
        )
      }
      notice={accountNotice(account)}
      actions={
        provider.connected ? (
          <>
            <IconButton label="Check gateway" onClick={() => check.mutate()} disabled={check.isPending} size="sm">
              {check.isPending ? <Icon.Spinner {...ICON} className="animate-spin" /> : <Icon.Verify {...ICON} />}
            </IconButton>
            <IconButton label="Refresh balance" onClick={() => refresh.mutate()} disabled={busy} size="sm">
              <Icon.Refresh {...ICON} className={cx(busy && "animate-spin")} />
            </IconButton>
            <IconButton label="Edit" onClick={onConnect} size="sm">
              <Icon.Settings {...ICON} />
            </IconButton>
            {several && !provider.is_default && (
              <IconButton label="Make default" onClick={() => makeDefault.mutate()} disabled={makeDefault.isPending} size="sm">
                <Icon.Check {...ICON} />
              </IconButton>
            )}
            {canDisconnect(vendor, provider) && (
              <span className="ml-auto">
                <IconButton label="Disconnect" tone="bad" onClick={onDisconnect} size="sm">
                  <Icon.Delete {...ICON} />
                </IconButton>
              </span>
            )}
          </>
        ) : (
          <Button size="sm" variant="primary" onClick={onConnect}>
            <Icon.Plus {...ICON} />
            Connect
          </Button>
        )
      }
    >
      {provider.connected && (plan || dial || account?.funds) && (
        <ChipRow>
          {plan && <CardChip tone="accent" tip="The provider's plan">{plan}</CardChip>}
          {dial && <CardChip tone={dial.tone} tip={account?.reason ?? undefined}>{dial.text}</CardChip>}
          {account?.funds && account.traffic?.left_bytes != null && (
            <CardChip tone={account.funds.cents > 0 ? "good" : "bad"} tip="Money on the account">
              Funds {funds(account.funds.cents, account.funds.currency)}
            </CardChip>
          )}
        </ChipRow>
      )}
    </ConnectionCard>
  );
}

/** The provider's mark: its initial on a tile, tinted when connected. */
function VendorMark({ vendor, on }: { vendor: "kookeey" | "nodemaven"; on: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "flex h-9 w-9 shrink-0 items-center justify-center rounded-control font-mono text-base font-semibold",
        on ? "bg-accent-soft text-accent" : "bg-sunken text-faint",
      )}
    >
      {VENDOR_NAME[vendor].charAt(0)}
    </span>
  );
}

/** One line under the name: where it dials and as whom — never a secret, only hints. */
function metaLine(vendor: "kookeey" | "nodemaven", provider: ProviderView): string {
  const parts: string[] = [provider.gateway ?? ""];
  if (vendor === "nodemaven") {
    parts.push(doorsLabel(provider), provider.ip_type ?? "residential");
    if (provider.proxy_username_hint) parts.push(`user ${provider.proxy_username_hint}`);
  } else {
    if (provider.developer_id) parts.push(`developer ${provider.developer_id}`);
    if (provider.security_name_hint) parts.push(`user ${provider.security_name_hint}`);
  }
  return parts.filter(Boolean).join(" · ");
}
