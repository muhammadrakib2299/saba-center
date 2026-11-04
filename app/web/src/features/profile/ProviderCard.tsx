import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Panel, Pill, money } from "../../components/ui";
import { VENDOR_NAME, canDisconnect, providerState, type ProviderView } from "./providerCardState";

export type { ProviderView } from "./providerCardState";

/**
 * One proxy vendor: its state, gateway and exits, connect or edit, and disconnect. Kookeey and
 * NodeMaven are the same card; the exits table under them checks, reads and retires each exit.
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
}: {
  vendor: "kookeey" | "nodemaven";
  provider: ProviderView;
  tourId?: string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  onConnect: () => void;
  onDisconnect: () => void;
}) {
  const look = providerState(provider);
  const failing = provider.exits.dead + provider.exits.degraded;
  const figures: [string, number, string][] = [
    ["In pool", provider.exits.total, "text-ink"],
    ["Answering", provider.exits.ok, provider.exits.ok ? "text-good" : "text-ink"],
    ["Failing", failing, failing ? "text-bad" : "text-ink"],
    ["Untested", provider.exits.unknown, "text-ink"],
  ];
  return (
    <Panel
      title={VENDOR_NAME[vendor]}
      icon={<Icon.Globe {...ICON} />}
      meta={provider.gateway ? <span className="font-mono">{provider.gateway}</span> : undefined}
      tourId={tourId}
      loading={loading}
      error={error}
      onRetry={onRetry}
      actions={
        <span className="flex items-center gap-2">
          {provider.balance_cents != null && (
            <span className="font-mono text-base text-good">{money(provider.balance_cents)}</span>
          )}
          <Pill value={look.word} kind="plain" dot tone={look.tone} />
        </span>
      }
      footer={
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant={provider.connected ? "secondary" : "primary"} onClick={onConnect}>
            {provider.connected ? "Edit" : "Connect"}
          </Button>
          {canDisconnect(vendor, provider) && (
            <Button size="sm" variant="ghost" className="ml-auto text-bad hover:bg-bad-soft" onClick={onDisconnect}>
              Disconnect
            </Button>
          )}
        </div>
      }
    >
      <dl className="grid grid-cols-4 gap-3">
        {figures.map(([name, value, tone]) => (
          <div key={name}>
            <dt className="text-xs text-muted">{name}</dt>
            <dd className={`font-mono text-lg ${tone}`}>{value}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}
