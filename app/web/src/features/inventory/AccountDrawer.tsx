/**
 * One account, in detail: identity, provenance, fingerprint, proxy, history.
 *
 * Secrets are never here — the API cannot send them. What *is* here is the fact that a
 * secret exists, which is what the operator needs to see (the 2FA gap, R2).
 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { CountryCell, Drawer, ErrorState, Pill, RelativeTime, Skeleton } from "../../components/ui";

export function AccountDrawer({ phone, onClose }: { phone: string; onClose: () => void }) {
  const account = useQuery({ queryKey: ["account", phone], queryFn: () => api.account(phone) });

  return (
    <Drawer title={`+${phone}`} onClose={onClose}>
      {account.isLoading && <Skeleton rows={6} />}
      {account.isError && <ErrorState error={account.error} onRetry={() => account.refetch()} />}
      {account.data && (
        <div className="space-y-6">
          <section className="flex flex-wrap items-center gap-2">
            <Pill value={account.data.availability} />
            <Pill value={account.data.liveness} kind="liveness" />
            <CountryCell iso={account.data.country_iso} source={account.data.country_source} />
            {account.data.held_reason && (
              <span className="text-xs text-amber-700 dark:text-amber-300">held: {account.data.held_reason}</span>
            )}
          </section>

          <Section title="Identity">
            <Row label="Name">{[account.data.first_name, account.data.last_name].filter(Boolean).join(" ") || "—"}</Row>
            <Row label="Username">{account.data.username || "—"}</Row>
            <Row label="Telegram id">{account.data.telegram_user_id ?? "—"}</Row>
            <Row label="2FA">
              {account.data.twofa_present
                ? account.data.twofa_password_stored
                  ? "set, password stored"
                  : "set, no password stored — cannot be sold to a buyer that checks it"
                : "not set"}
            </Row>
          </Section>

          <Section title="Provenance">
            <Row label="Imported"><RelativeTime value={account.data.imported_at} /></Row>
            <Row label="Registered"><RelativeTime value={account.data.register_time} /></Row>
            <Row label="Provider">{account.data.reg_provider ?? "—"}</Row>
            <Row label="Outcome">{account.data.reg_outcome ?? "—"}</Row>
            <Row label="Country source">
              {account.data.country_source}
              {account.data.sidecar_country && (
                <span className="ml-2 text-slate-400">sidecar said “{account.data.sidecar_country}”</span>
              )}
            </Row>
            <Row label="Import">{account.data.import_id ? `#${account.data.import_id}` : "—"}</Row>
            <Row label="Cost">{account.data.cost_cents !== null ? `$${(account.data.cost_cents / 100).toFixed(2)}` : "unknown"}</Row>
          </Section>

          <Section title="Connection">
            <Row label="api_id">{account.data.api_id ?? "—"}</Row>
            <Row label="Proxy">
              {account.data.proxy
                ? `${account.data.proxy.kind} ${account.data.proxy.host}:${account.data.proxy.port}${
                    account.data.proxy.has_credentials ? " (authenticated)" : ""
                  }`
                : "—"}
            </Row>
            <Row label="Device">{String(account.data.device_fingerprint.device ?? "—")}</Row>
            <Row label="App">{String(account.data.device_fingerprint.app_version ?? "—")}</Row>
            <Row label="Language">
              {String(account.data.device_fingerprint.lang_code ?? "—")} /{" "}
              {String(account.data.device_fingerprint.system_lang_code ?? "—")}
            </Row>
          </Section>

          <Section title="History">
            {account.data.events.length === 0 ? (
              <p className="text-sm text-slate-500">No events yet.</p>
            ) : (
              <ol className="space-y-2">
                {account.data.events.map((event, index) => (
                  <li key={index} className="flex items-baseline gap-3 text-sm">
                    <span className="w-24 shrink-0 text-xs text-slate-400">
                      <RelativeTime value={event.at} />
                    </span>
                    <span className="font-medium text-slate-700 dark:text-slate-200">{event.kind}</span>
                    <span className="text-slate-500">
                      {event.from_state ? `${event.from_state} → ` : ""}
                      {event.to_state ?? ""}
                    </span>
                    <span className="ml-auto text-xs text-slate-400">{event.actor}</span>
                  </li>
                ))}
              </ol>
            )}
          </Section>

          <p className="font-mono text-[11px] text-slate-400">{account.data.vault_path}</p>
        </div>
      )}
    </Drawer>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      <dl className="space-y-1">{children}</dl>
    </section>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline gap-3 text-sm">
      <dt className="w-28 shrink-0 text-slate-500">{label}</dt>
      <dd className="text-slate-800 dark:text-slate-200">{children}</dd>
    </div>
  );
}
