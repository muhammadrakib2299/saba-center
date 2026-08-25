/**
 * One account, in detail: identity, provenance, fingerprint, exit, history.
 *
 * Secrets are never here — the API physically cannot send them. What *is* here is the fact
 * that a secret exists, which is what the operator needs to see: an account with 2FA set
 * and no stored password cannot be sold to a buyer that checks (**R2**).
 */

import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type AccountSummary } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  CopyButton,
  CountryCell,
  Drawer,
  ErrorState,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  money,
  problemOf,
} from "../../components/ui";

export function AccountDrawer({
  phone,
  onClose,
  onSell,
}: {
  phone: string;
  onClose: () => void;
  onSell?: (account: AccountSummary) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const account = useQuery({ queryKey: ["account", phone], queryFn: () => api.account(phone) });
  const data = account.data;

  const verify = useMutation({
    mutationFn: () => api.verifyAccount(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success("Verification queued", "The worker will dial it in a moment.");
    },
    onError: (error) => toast.error("Could not queue that", problemOf(error)?.detail),
  });

  const sellable = data && !["sold", "quarantined"].includes(data.availability);

  return (
    <Drawer
      title={<span className="font-mono">+{phone}</span>}
      subtitle={
        data ? (
          <span className="flex flex-wrap items-center gap-2">
            <Pill value={data.availability} size="sm" dot />
            <Pill value={data.liveness} kind="liveness" size="sm" />
            <CountryCell iso={data.country_iso} name={data.country_name} dial={data.dial_code} source={data.country_source} compact />
          </span>
        ) : undefined
      }
      icon={<Icon.Phone size={16} {...ICON} />}
      onClose={onClose}
      header={<CopyButton value={`+${phone}`} label="Copy the number" size="md" />}
      footer={
        data && (
          <>
            <Button onClick={() => verify.mutate()} loading={verify.isPending} disabled={data.availability === "sold"}>
              <Icon.Verify size={12} {...ICON} />
              Verify now
            </Button>
            {onSell && (
              <Button variant="primary" disabled={!sellable} onClick={() => onSell(data)}>
                <Icon.SellByHand size={12} {...ICON} />
                Sell by hand
              </Button>
            )}
          </>
        )
      }
    >
      {account.isLoading && <SkeletonText lines={10} />}
      {account.isError && <ErrorState error={account.error} onRetry={() => account.refetch()} />}

      {data && (
        <div className="space-y-5">
          {data.held_reason && (
            <Callout tone="warn" compact>
              Held: {data.held_reason}
            </Callout>
          )}
          {data.twofa_present && !data.twofa_password_stored && (
            <Callout tone="bad">
              Two-step verification is set on this account and no password is stored. A buyer that
              asks for it will refuse, and the sale will fail halfway.
            </Callout>
          )}

          <ReadinessSection phone={phone} />

          <Section title="Identity" icon={<Icon.Users size={13} {...ICON} />}>
            <Row label="Name">{[data.first_name, data.last_name].filter(Boolean).join(" ") || "—"}</Row>
            <Row label="Username">{data.username ? `@${data.username}` : "—"}</Row>
            <Row label="Telegram id">{data.telegram_user_id ?? "—"}</Row>
            <Row label="Country">
              {data.country_name ?? "unknown"}
              {data.dial_code && <span className="ml-2 text-faint">{data.dial_code}</span>}
              {data.country_iso && <span className="ml-1 text-faint">· {data.country_iso.toUpperCase()}</span>}
            </Row>
            <Row label="2FA">
              {data.twofa_present
                ? data.twofa_password_stored
                  ? "set · password stored"
                  : "set · no password stored"
                : "not set"}
            </Row>
          </Section>

          <Section title="Health" icon={<Icon.Verify size={13} {...ICON} />}>
            <Row label="Last proved">
              <RelativeTime value={data.last_verified_at} />
              {data.is_stale && data.last_verified_at && <span className="ml-2 text-warn">stale</span>}
            </Row>
            <Row label="Result">{data.verify_result ?? "—"}</Row>
            <Row label="Exit">
              {data.proxy
                ? `${data.proxy.kind} ${data.proxy.host}:${data.proxy.port}${data.proxy.has_credentials ? " (authenticated)" : ""} · ${data.proxy.health}`
                : "—"}
            </Row>
          </Section>

          <Section title="Provenance" icon={<Icon.Upload size={13} {...ICON} />}>
            <Row label="Imported">
              <RelativeTime value={data.imported_at} />
              {data.import_id && <span className="ml-2 text-faint">#{data.import_id}</span>}
            </Row>
            <Row label="Registered">
              <RelativeTime value={data.register_time} />
            </Row>
            <Row label="Provider">{data.reg_provider ?? "—"}</Row>
            <Row label="Outcome">{data.reg_outcome ?? "—"}</Row>
            <Row label="Country source">
              {data.country_source}
              {data.sidecar_country && <span className="ml-2 text-faint">sidecar said “{data.sidecar_country}”</span>}
            </Row>
            <Row label="Cost">{data.cost_cents !== null ? money(data.cost_cents) : "unknown"}</Row>
          </Section>

          <Section title="Device" icon={<Icon.Fingerprint size={13} {...ICON} />}>
            <Row label="api_id">{data.api_id ?? "—"}</Row>
            <Row label="Device">{String(data.device_fingerprint.device ?? "—")}</Row>
            <Row label="App">{String(data.device_fingerprint.app_version ?? "—")}</Row>
            <Row label="Language">
              {String(data.device_fingerprint.lang_code ?? "—")} / {String(data.device_fingerprint.system_lang_code ?? "—")}
            </Row>
          </Section>

          <Section title="History" icon={<Icon.Clock size={13} {...ICON} />}>
            {data.events.length === 0 ? (
              <p className="py-2 text-[12.5px] text-faint">No events yet.</p>
            ) : (
              <ol className="space-y-0">
                {data.events.map((event, index) => (
                  <li
                    key={index}
                    className="flex items-baseline gap-3 border-b border-line py-1.5 text-[12.5px] last:border-0"
                  >
                    <span className="w-[76px] shrink-0 text-[11px] text-faint">
                      <RelativeTime value={event.at} />
                    </span>
                    <span className="font-medium text-ink">{event.kind.replace(/_/g, " ")}</span>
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

          <p className="break-all font-mono text-[11px] text-faint">{data.vault_path}</p>
        </div>
      )}
    </Drawer>
  );
}

function Section({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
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

/** "Can I sell this one?" — the six facts, gathered.
 *
 *  They already existed, in six different places: the verify result, the sidecar's API
 *  credentials, the exit's health, the R2 2FA gap, the country, and whether any buyer is
 *  paying for that country today. Reading them one at a time is how a blocker goes unnoticed.
 *  Nothing is dialled here; every line is a fact an earlier step recorded. */
function ReadinessSection({ phone }: { phone: string }) {
  const readiness = useQuery({
    queryKey: ["account-readiness", phone],
    queryFn: () => api.accountReadiness(phone),
  });
  const data = readiness.data;
  if (!data) return null;

  return (
    <Section title="Ready to sell?" icon={<Icon.Check size={13} {...ICON} />}>
      <div className="mb-1.5 flex flex-wrap items-baseline gap-2 text-[12.5px]">
        <Pill
          size="sm"
          kind="plain"
          dot
          tone={data.ready ? "good" : "warn"}
          value={data.ready ? "ready" : "not yet"}
        />
        {data.ready && data.best_buyer && (
          <span className="text-muted">
            best price {money(data.best_price_cents)} at {data.best_buyer}
          </span>
        )}
      </div>
      {data.checks.map((check) => (
        <div key={check.key} className="flex items-baseline gap-2 py-[3px] text-[12px]">
          <span className={cx("shrink-0 font-semibold", check.ok ? "text-good" : "text-bad")}>
            {check.ok ? "✓" : "✗"}
          </span>
          <span className="w-[104px] shrink-0 text-muted">{check.label}</span>
          <span className={cx("min-w-0 flex-1", check.ok ? "text-faint" : "text-ink")}>
            {check.detail}
          </span>
          {/* The first failure is the one to act on — the rest are often downstream of it. */}
          {check.key === data.blocker && (
            <span className="shrink-0 text-[11px] font-semibold text-warn">fix this first</span>
          )}
        </div>
      ))}
    </Section>
  );
}
