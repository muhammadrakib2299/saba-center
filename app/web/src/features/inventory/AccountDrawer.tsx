/**
 * One account, in detail: identity, provenance, fingerprint, exit, history.
 *
 * Secrets are never here — the API physically cannot send them. What *is* here is the fact
 * that a secret exists, which is what the operator needs to see: an account with 2FA set
 * and no stored password cannot be sold to a buyer that checks (**R2**).
 */

import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import {
  CountryCell,
  Drawer,
  ErrorState,
  Pill,
  RelativeTime,
  SkeletonText,
  money,
} from "../../components/ui";

export function AccountDrawer({ phone, onClose }: { phone: string; onClose: () => void }) {
  const account = useQuery({ queryKey: ["account", phone], queryFn: () => api.account(phone) });

  return (
    <Drawer title={`+${phone}`} onClose={onClose}>
      {account.isLoading && <SkeletonText lines={10} />}
      {account.isError && <ErrorState error={account.error} onRetry={() => account.refetch()} />}

      {account.data && (
        <div className="space-y-5">
          <section className="flex flex-wrap items-center gap-2">
            <Pill value={account.data.availability} />
            <Pill value={account.data.liveness} kind="liveness" />
            <CountryCell iso={account.data.country_iso} source={account.data.country_source} />
            {account.data.held_reason && (
              <span className="rounded bg-warn-soft px-1.5 py-0.5 text-[11px] font-medium text-warn">
                held: {account.data.held_reason}
              </span>
            )}
          </section>

          {account.data.twofa_present && !account.data.twofa_password_stored && (
            <p className="flex items-start gap-2 rounded-[8px] bg-bad-soft px-3 py-2.5 text-[12.5px] leading-relaxed text-bad">
              <Icon.Alert size={14} className="mt-0.5 shrink-0" />
              Two-step verification is set on this account and no password is stored. A buyer
              that asks for it will refuse, and the sale will fail halfway.
            </p>
          )}

          <Section title="Identity" icon={<Icon.Users size={13} />}>
            <Row label="Name">
              {[account.data.first_name, account.data.last_name].filter(Boolean).join(" ") || "—"}
            </Row>
            <Row label="Username">{account.data.username || "—"}</Row>
            <Row label="Telegram id">{account.data.telegram_user_id ?? "—"}</Row>
            <Row label="2FA">
              {account.data.twofa_present
                ? account.data.twofa_password_stored
                  ? "set · password stored"
                  : "set · no password stored"
                : "not set"}
            </Row>
          </Section>

          <Section title="Provenance" icon={<Icon.Upload size={13} />}>
            <Row label="Imported">
              <RelativeTime value={account.data.imported_at} />
            </Row>
            <Row label="Registered">
              <RelativeTime value={account.data.register_time} />
            </Row>
            <Row label="Provider">{account.data.reg_provider ?? "—"}</Row>
            <Row label="Outcome">{account.data.reg_outcome ?? "—"}</Row>
            <Row label="Country source">
              {account.data.country_source}
              {account.data.sidecar_country && (
                <span className="ml-2 text-faint">sidecar said “{account.data.sidecar_country}”</span>
              )}
            </Row>
            <Row label="Import">{account.data.import_id ? `#${account.data.import_id}` : "—"}</Row>
            <Row label="Cost">
              {account.data.cost_cents !== null ? money(account.data.cost_cents) : "unknown"}
            </Row>
          </Section>

          <Section title="Connection" icon={<Icon.Globe size={13} />}>
            <Row label="api_id">{account.data.api_id ?? "—"}</Row>
            <Row label="Exit">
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

          <Section title="History" icon={<Icon.Clock size={13} />}>
            {account.data.events.length === 0 ? (
              <p className="py-2 text-[12.5px] text-faint">No events yet.</p>
            ) : (
              <ol className="space-y-0">
                {account.data.events.map((event, index) => (
                  <li
                    key={index}
                    className="flex items-baseline gap-3 border-b border-line py-1.5 text-[12.5px] last:border-0"
                  >
                    <span className="w-[76px] shrink-0 text-[11px] text-faint">
                      <RelativeTime value={event.at} />
                    </span>
                    <span className="font-medium text-ink">{event.kind}</span>
                    <span className="min-w-0 truncate text-muted">
                      {event.from_state ? `${event.from_state} → ` : ""}
                      {event.to_state ?? ""}
                    </span>
                    <span className="ml-auto shrink-0 text-[11px] text-faint">{event.actor}</span>
                  </li>
                ))}
              </ol>
            )}
          </Section>

          <p className="break-all font-mono text-[11px] text-faint">{account.data.vault_path}</p>
        </div>
      )}
    </Drawer>
  );
}

function Section({
  title,
  icon,
  children,
}: {
  title: string;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section>
      <h3 className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
        {icon}
        {title}
      </h3>
      <dl>{children}</dl>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline gap-3 border-b border-line py-1.5 text-[12.5px] last:border-0">
      <dt className="w-[110px] shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 flex-1 break-words text-ink">{children}</dd>
    </div>
  );
}
