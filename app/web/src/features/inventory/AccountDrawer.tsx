/**
 * One account, in detail: face, identity, chats, provenance, fingerprint, exit, history.
 *
 * A secret is never *sent* with the account. What the detail carries is the fact that one
 * exists, which is what the operator needs to see — an account with 2FA set and no stored
 * password cannot be sold to a buyer that checks (**R2**). Revealing the value is a
 * separate, deliberate request the server audits, so a secret nobody asked for never
 * crosses the wire and never sits in a response the browser cached.
 */

import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  ApiError,
  type AccountConversation,
  type AccountDetail,
  type AccountSummary,
  type ConversationScan,
} from "../../api/client";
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
  Field,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  inputClass,
  money,
  problemOf,
  textareaClass,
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
      // The drawer's own two queries as well as the table's.
      //
      // This invalidated `["accounts"]` alone, so the row behind the drawer refreshed and the
      // drawer standing in front of it did not — the panel you pressed the button in kept
      // showing the state from before you pressed it, including the readiness checklist that
      // is the whole reason to press it.
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account", phone] });
      queryClient.invalidateQueries({ queryKey: ["account-readiness", phone] });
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

          <IdentityCard account={data} phone={phone} />

          <ReadinessSection phone={phone} />

          <Section title="Account" icon={<Icon.Users size={13} {...ICON} />}>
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
                ? `${data.proxy.kind} ${data.proxy.host}:${data.proxy.port}${data.proxy.has_credentials ? " (with credentials)" : ""} · ${data.proxy.health}`
                : "—"}
            </Row>
          </Section>

          <Section title="Where it came from" icon={<Icon.Upload size={13} {...ICON} />}>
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

          <OperatorNotes account={data} />

          <ConversationsSection account={data} />

          <ConversationScanSection phone={phone} />

          <Section title="Device" icon={<Icon.Fingerprint size={13} {...ICON} />}>
            <Row label="api_id">{data.api_id ?? "—"}</Row>
            <SecretRow label="api_hash" phone={phone} field="api_hash" present={data.api_hash_present} />
            {data.twofa_present && (
              <SecretRow
                label="2FA password"
                phone={phone}
                field="twofa_password"
                present={data.twofa_password_stored}
              />
            )}
            {/* Every key, not a chosen four. This is what Telegram is told the machine is,
                and a re-dial that differs anywhere looks like a new device — so when a
                sign-in starts failing, the whole fingerprint is what you need to compare. */}
            {[
              ...FINGERPRINT_ORDER.filter((key) => key in data.device_fingerprint),
              ...Object.keys(data.device_fingerprint).filter((key) => !FINGERPRINT_ORDER.includes(key)),
            ].map((key) => (
              <Row key={key} label={key}>
                <span className="font-mono text-[11.5px]">{formatFingerprint(data.device_fingerprint[key])}</span>
              </Row>
            ))}
            {Object.keys(data.device_fingerprint).length === 0 && (
              <p className="py-2 text-[12.5px] text-faint">No fingerprint was recorded with this account.</p>
            )}
          </Section>

          <FilesSection phone={phone} />

          <Section title="Activity" icon={<Icon.Clock size={13} {...ICON} />}>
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
                    {/* The reason has always been recorded here and never drawn, so a
                        fate set from the sell drawer read as a bare `quarantined` with the
                        sentence explaining it one table away. */}
                    <span className="min-w-0 truncate text-muted">
                      {event.from_state ? `${event.from_state} → ` : ""}
                      {event.to_state ?? ""}
                      {typeof event.detail?.reason === "string" && (
                        <span className="ml-1.5 text-faint">— {event.detail.reason}</span>
                      )}
                    </span>
                    <span className="ml-auto shrink-0 text-[11px] text-faint">{event.actor}</span>
                  </li>
                ))}
              </ol>
            )}
          </Section>

        </div>
      )}
    </Drawer>
  );
}

/** The order the fingerprint reads best in; anything unrecognised is listed after it. */
const FINGERPRINT_ORDER = [
  "device",
  "sdk",
  "app_version",
  "lang_code",
  "system_lang_code",
  "lang_pack",
  "tz_offset",
  "perf_cat",
  "ipv6",
];

function formatFingerprint(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

/**
 * The face, when there is one.
 *
 * Telegram publishes no gender, so a "male or female" default would be a coin flip printed
 * as a fact about a real person. Initials on a colour derived from the number are honest,
 * stable, and still tell two accounts apart at a glance.
 */
function Avatar({ account, phone }: { account: AccountDetail; phone: string }) {
  const [broken, setBroken] = useState(false);
  const name = [account.first_name, account.last_name].filter(Boolean).join(" ").trim();
  const initials = name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

  if (account.has_photo && !broken) {
    return (
      <img
        src={api.accountPhotoUrl(phone, account.photo_at)}
        alt={name ? `Profile photo of ${name}` : "Profile photo"}
        onError={() => setBroken(true)}
        className="h-14 w-14 shrink-0 rounded-full border border-line object-cover"
      />
    );
  }

  // Deterministic from the number, so one account is the same colour every time.
  const hue = [...phone].reduce((total, char) => total + char.charCodeAt(0), 0) % 360;
  return (
    <div
      className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-line text-[15px] font-semibold"
      style={{ backgroundColor: `hsl(${hue} 45% 88%)`, color: `hsl(${hue} 55% 28%)` }}
      title={account.photo_at ? "This account has no profile photo" : "Not looked at yet"}
    >
      {initials || <Icon.Users size={20} {...ICON} />}
    </div>
  );
}

function IdentityCard({ account, phone }: { account: AccountDetail; phone: string }) {
  const name = [account.first_name, account.last_name].filter(Boolean).join(" ").trim();
  return (
    <div className="flex items-center gap-3">
      <Avatar account={account} phone={phone} />
      <div className="min-w-0">
        <p className="truncate text-[14px] font-semibold text-ink">{name || "No name set"}</p>
        <p className="truncate text-[12px] text-muted">
          {account.username ? `@${account.username}` : "no username"}
          {account.telegram_user_id ? ` · ${account.telegram_user_id}` : ""}
        </p>
        <p className="text-[11px] text-faint">
          {!account.photo_at ? (
            "never looked inside — verify to fetch the photo and the chat counts"
          ) : account.has_photo ? (
            <>
              photo taken <RelativeTime value={account.photo_at} />
            </>
          ) : (
            "no profile photo"
          )}
        </p>
      </div>
    </div>
  );
}

/**
 * How lived-in the account is.
 *
 * A blank number and one with a year of chats behind it are worth different money and carry
 * different risk, and the count is nearly free while verification already has the client
 * open. No timestamp means nobody has looked, which is why it says so rather than drawing a
 * row of zeroes that would read as "this account is empty".
 */
function ConversationsSection({ account }: { account: AccountDetail }) {
  const counts = account.dialogs ?? {};
  const kinds: { label: string; value: number | undefined; icon: ReactNode }[] = [
    { label: "Private", value: counts.private, icon: <Icon.Users size={12} {...ICON} /> },
    { label: "Bots", value: counts.bots, icon: <Icon.Buyers size={12} {...ICON} /> },
    { label: "Groups", value: counts.groups, icon: <Icon.MessageSquare size={12} {...ICON} /> },
    { label: "Channels", value: counts.channels, icon: <Icon.Megaphone size={12} {...ICON} /> },
  ];

  return (
    <Section title="Chat counts" icon={<Icon.MessageSquare size={13} {...ICON} />}>
      {!account.dialogs_at ? (
        <p className="py-2 text-[12.5px] text-faint">
          Not counted yet. Verifying the account looks inside and counts what is there.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-4 gap-2 py-1.5">
            {kinds.map((kind) => (
              <div key={kind.label} className="rounded-md border border-line px-2 py-1.5">
                <p className="flex items-center gap-1 text-[10.5px] uppercase tracking-[0.04em] text-faint">
                  {kind.icon}
                  {kind.label}
                </p>
                <p className="font-mono text-[16px] font-medium tabular-nums text-ink">{kind.value ?? 0}</p>
              </div>
            ))}
          </div>
          <Row label="Total chats">
            <span className="font-mono tabular-nums">{counts.total ?? 0}</span>
            {(counts.unread ?? 0) > 0 && (
              <span className="ml-2 text-warn">{counts.unread} unread</span>
            )}
            {(counts.archived ?? 0) > 0 && (
              <span className="ml-2 text-faint">{counts.archived} archived</span>
            )}
          </Row>
          <Row label="Counted">
            <RelativeTime value={account.dialogs_at} />
          </Row>
        </>
      )}
    </Section>
  );
}

/**
 * The classification scan — what an account's conversations are made of.
 *
 * This is a separate, deliberate workflow: it opens the account read-only through the
 * gateway, classifies each dialog into person/bot/group/supergroup/channel/unknown, and
 * stores counts (and optionally one metadata row per conversation). No message content is
 * ever collected or shown.
 */
function ConversationScanSection({ phone }: { phone: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [storeDetails, setStoreDetails] = useState(true);

  const scan = useQuery({
    queryKey: ["conversation-scan", phone],
    queryFn: async (): Promise<ConversationScan | null> => {
      try {
        return await api.conversationScan(phone);
      } catch (error) {
        // 404 just means "never scanned" — not an error state for this section.
        if (error instanceof ApiError && error.problem.status === 404) return null;
        throw error;
      }
    },
    // While the worker is at it, follow the scan row until it settles.
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "pending" || status === "running" ? 1500 : false;
    },
  });

  const scanId = scan.data?.id ?? null;
  const conversations = useQuery({
    queryKey: ["account-conversations", phone, scanId],
    queryFn: () => api.accountConversations(phone, scanId ?? undefined),
    enabled: scanId !== null && !["pending", "running"].includes(scan.data?.status ?? ""),
  });

  const start = useMutation({
    mutationFn: () =>
      scan.data
        ? api.rescanConversations(phone, storeDetails)
        : api.startConversationScan(phone, storeDetails),
    onSuccess: () => {
      toast.success("Scan queued", "The worker will classify the account's conversations.");
      queryClient.invalidateQueries({ queryKey: ["conversation-scan", phone] });
    },
    onError: (error) => toast.error("Could not queue that", problemOf(error)?.detail),
  });

  const cancel = useMutation({
    mutationFn: () => api.cancelConversationScan(phone),
    onSuccess: (result) => {
      toast.success("Scan cancelled", `Scan ${result.scan_id} was closed before it ran.`);
      queryClient.invalidateQueries({ queryKey: ["conversation-scan", phone] });
    },
    onError: (error) => toast.error("Could not cancel that scan", problemOf(error)?.detail),
  });

  // A just-finished scan changes the conversations list and the account's dialogs counts.
  useEffect(() => {
    if (!scan.data || !["completed", "failed"].includes(scan.data.status)) return;
    queryClient.invalidateQueries({ queryKey: ["account-conversations", phone] });
    queryClient.invalidateQueries({ queryKey: ["account", phone] });
  }, [scan.data, phone, queryClient]);

  const running = scan.data?.status === "pending" || scan.data?.status === "running";
  const finished = scan.data?.status === "completed";
  const counts: { key: keyof ConversationScan; label: string; icon: ReactNode }[] = [
    { key: "total_conversations", label: "Total", icon: <Icon.MessageSquare size={12} {...ICON} /> },
    { key: "person_count", label: "People", icon: <Icon.Users size={12} {...ICON} /> },
    { key: "bot_count", label: "Bots", icon: <Icon.Buyers size={12} {...ICON} /> },
    { key: "group_count", label: "Groups", icon: <Icon.Users size={12} {...ICON} /> },
    { key: "supergroup_count", label: "Supergroups", icon: <Icon.MessageSquare size={12} {...ICON} /> },
    { key: "channel_count", label: "Channels", icon: <Icon.Megaphone size={12} {...ICON} /> },
  ];

  return (
    <Section title="Conversation scan" icon={<Icon.Megaphone size={13} {...ICON} />}>
      <div className="flex flex-wrap items-center gap-2 py-1">
        <Button
          size="sm"
          loading={start.isPending}
          disabled={running || start.isPending}
          onClick={() => start.mutate()}
        >
          <Icon.Verify size={12} {...ICON} />
          {scan.data ? "Rescan now" : "Scan conversations"}
        </Button>
        {running && (
          <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()}>
            <Icon.Fail size={12} {...ICON} />
            Cancel scan
          </Button>
        )}
        {finished && storeDetails && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              window.open(api.conversationsExportUrl(phone, scanId ?? undefined), "_blank")
            }
          >
            <Icon.Export size={12} {...ICON} />
            Download CSV
          </Button>
        )}
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          <input
            type="checkbox"
            checked={storeDetails}
            onChange={(event) => setStoreDetails(event.target.checked)}
            className="accent-accent"
          />
          store one row per conversation
        </label>
      </div>

      {scan.isLoading && <SkeletonText lines={2} />}
      {scan.isError && <ErrorState error={scan.error} onRetry={() => scan.refetch()} />}

      {scan.data === null && !scan.isLoading && !scan.isError && (
        <p className="py-1 text-[12.5px] text-faint">
          Not classified yet. A scan opens the account read-only and counts what kind of
          conversations it holds — no messages are read or stored.
        </p>
      )}

      {scan.data && (
        <>
          <div className="flex flex-wrap items-center gap-2 py-1">
            <Pill
              size="sm"
              kind="plain"
              dot
              tone={finished ? "good" : running ? "warn" : "bad"}
              value={scan.data.status}
            />
            {scan.data.started_at && (
              <span className="text-[11px] text-faint">
                {running ? "started" : "finished"}{" "}
                <RelativeTime value={running ? scan.data.started_at : (scan.data.finished_at ?? scan.data.started_at)} />
              </span>
            )}
          </div>

          {scan.data.error && <Callout tone="bad" compact>{scan.data.error}</Callout>}

          {finished && (
            <div className="grid grid-cols-3 gap-2 py-1.5">
              {counts.map((item) => (
                <div key={item.key} className="rounded-md border border-line px-2 py-1.5">
                  <p className="flex items-center gap-1 text-[10.5px] uppercase tracking-[0.04em] text-faint">
                    {item.icon}
                    {item.label}
                  </p>
                  <p className="font-mono text-[16px] font-medium tabular-nums text-ink">
                    {scan.data?.[item.key] ?? 0}
                  </p>
                </div>
              ))}
            </div>
          )}

          {scan.data.unknown_count > 0 && (
            <Row label="Unclassified">
              <span className="text-warn">{scan.data.unknown_count} could not be classified</span>
            </Row>
          )}

          {finished && storeDetails && (
            <ConversationRows
              conversations={conversations.data ?? []}
              loading={conversations.isLoading}
              error={conversations.error}
              onRetry={() => conversations.refetch()}
            />
          )}
        </>
      )}
    </Section>
  );
}

function ConversationRows({
  conversations,
  loading,
  error,
  onRetry,
}: {
  conversations: AccountConversation[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  if (loading) return <SkeletonText lines={4} />;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  if (conversations.length === 0) {
    return <p className="py-1 text-[12.5px] text-faint">This scan stored no per-conversation rows.</p>;
  }
  return (
    <div className="py-1">
      <p className="mb-1 text-[11px] uppercase tracking-[0.05em] text-faint">
        {conversations.length} conversations
      </p>
      <ul className="divide-y divide-line border-t border-line">
        {conversations.map((row) => (
          <li key={row.id} className="flex items-center gap-2 py-1.5 text-[12px]">
            <span className="w-[76px] shrink-0">
              <Pill size="sm" kind="plain" value={row.conversation_type} />
            </span>
            <span className="min-w-0 flex-1 truncate text-ink">
              {row.title || (row.username ? `@${row.username}` : "—")}
              {row.username && row.title && (
                <span className="ml-1.5 text-faint">@{row.username}</span>
              )}
            </span>
            {(row.is_pinned || row.is_archived) && (
              <span className="shrink-0 text-[10.5px] text-faint">
                {row.is_pinned ? "pinned" : ""}
                {row.is_pinned && row.is_archived ? " · " : ""}
                {row.is_archived ? "archived" : ""}
              </span>
            )}
            {row.last_activity_at && (
              <span className="shrink-0 text-[10.5px] text-faint">
                <RelativeTime value={row.last_activity_at} />
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * A stored secret: says whether one exists, and hands it over only when asked.
 *
 * These are the operator's own credentials on the operator's own machine, so refusing to
 * show them would be theatre. Sending them unasked with every drawer open would not be.
 */
function SecretRow({
  label,
  phone,
  field,
  present,
}: {
  label: string;
  phone: string;
  field: "api_hash" | "twofa_password";
  present: boolean;
}) {
  const [value, setValue] = useState<string | null>(null);
  const toast = useToast();
  const reveal = useMutation({
    mutationFn: () => api.revealSecret(phone, field),
    onSuccess: (result) => setValue(result.value),
    onError: (error) => toast.error("Could not read that", problemOf(error)?.detail),
  });

  if (!present) {
    return (
      <Row label={label}>
        <span className="text-faint">not stored</span>
      </Row>
    );
  }

  return (
    <Row label={label}>
      {value === null ? (
        <button
          type="button"
          onClick={() => reveal.mutate()}
          disabled={reveal.isPending}
          className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:underline disabled:opacity-60"
        >
          <Icon.Eye size={12} {...ICON} />
          {reveal.isPending ? "reading…" : "stored · show"}
        </button>
      ) : (
        <span className="inline-flex items-center gap-1.5">
          <span className="break-all font-mono text-[11.5px]">{value}</span>
          <CopyButton value={value} label={`Copy the ${label}`} size="sm" />
          <button
            type="button"
            onClick={() => setValue(null)}
            className="text-faint hover:text-ink"
            title="Hide it again"
          >
            <Icon.EyeOff size={12} {...ICON} />
          </button>
        </span>
      )}
    </Row>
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
      <ReadinessChecks checks={data.checks} blocker={data.blocker} />
    </Section>
  );
}

/**
 * The seven checks, with the passing ones out of the way.
 *
 * Every one was drawn, every time. On a healthy account that is seven rows of green ticks
 * saying what the `ready` pill directly above them already said, and the one row that
 * matters on an unhealthy one has to be found among them. Failures are listed; passes
 * collapse to a line that can be opened, because the answer to "why is this fine?" is worth
 * having and is not worth seven rows by default.
 */
function ReadinessChecks({
  checks,
  blocker,
}: {
  checks: { key: string; label: string; ok: boolean; detail: string }[];
  blocker: string | null;
}) {
  const [showPassed, setShowPassed] = useState(false);
  const failed = checks.filter((check) => !check.ok);
  const passed = checks.filter((check) => check.ok);
  const row = (check: { key: string; label: string; ok: boolean; detail: string }) => (
    <div key={check.key} className="flex items-baseline gap-2 py-[3px] text-[12px]">
      <span className={cx("shrink-0 font-semibold", check.ok ? "text-good" : "text-bad")}>
        {check.ok ? "✓" : "✗"}
      </span>
      <span className="w-[104px] shrink-0 text-muted">{check.label}</span>
      <span className={cx("min-w-0 flex-1", check.ok ? "text-faint" : "text-ink")}>
        {check.detail}
      </span>
      {/* The first failure is the one to act on — the rest are often downstream of it. */}
      {check.key === blocker && (
        <span className="shrink-0 text-[11px] font-semibold text-warn">fix this first</span>
      )}
    </div>
  );

  return (
    <>
      {failed.map(row)}
      {passed.length > 0 && (
        <>
          <button
            type="button"
            onClick={() => setShowPassed((value) => !value)}
            className="mt-0.5 flex w-full items-baseline gap-2 py-[3px] text-left text-[11.5px] text-faint hover:text-ink"
          >
            <span className="shrink-0 font-semibold text-good">✓</span>
            <span>
              {passed.length} check{passed.length === 1 ? "" : "s"} passed
              {failed.length === 0 ? " — nothing is in the way" : ""}
            </span>
            <Icon.ChevronDown
              size={11}
              {...ICON}
              className={cx("ml-auto shrink-0 transition-transform", showPassed && "rotate-180")}
            />
          </button>
          {showPassed && passed.map(row)}
        </>
      )}
    </>
  );
}


/**
 * The three fields the operator owns about an account.
 *
 * `PATCH /accounts/{phone}` has taken `notes`, `held_reason` and `cost_cents` since P0 and
 * no screen ever called it — so none of them could be entered, and `notes` was not even
 * displayed anywhere. `cost_cents` is **[Q1]**: the column exists precisely so the answer
 * has somewhere to go the day it is known, and without a way to type it, it never could be.
 */
function OperatorNotes({ account }: { account: AccountDetail }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [notes, setNotes] = useState(account.notes ?? "");
  const [cost, setCost] = useState(
    account.cost_cents !== null && account.cost_cents !== undefined
      ? (account.cost_cents / 100).toFixed(2)
      : "",
  );

  const dirty =
    notes !== (account.notes ?? "") ||
    cost !==
      (account.cost_cents !== null && account.cost_cents !== undefined
        ? (account.cost_cents / 100).toFixed(2)
        : "");

  const save = useMutation({
    mutationFn: () =>
      api.patchAccount(account.phone, {
        notes,
        ...(cost.trim() ? { cost_cents: Math.round(parseFloat(cost) * 100) } : {}),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["account", account.phone] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success("Saved", "Your note is on the account.");
    },
    onError: (error) => toast.error("Could not save that", problemOf(error)?.detail),
  });

  return (
    <Section title="Your notes" icon={<Icon.Guide size={13} {...ICON} />}>
      <div className="space-y-2 px-0.5 py-1">
        <textarea
          className={cx(textareaClass, "min-h-[52px]")}
          value={notes}
          placeholder="Anything worth remembering about this account."
          onChange={(event) => setNotes(event.target.value)}
        />
        <div className="flex items-end gap-2">
          <Field
            label="Cost to produce (USD)"
            hint="Q1 — nothing has ever recorded this, so margin is unknowable."
          >
            <input
              type="number"
              step="0.01"
              min={0}
              className={cx(inputClass, "font-mono")}
              value={cost}
              placeholder="—"
              onChange={(event) => setCost(event.target.value)}
            />
          </Field>
          <Button
            size="sm"
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </div>
      </div>
    </Section>
  );
}
/* ==================================================================== the files */

/** Unix seconds, or a string that is already a date, or neither. Sidecars carry all three:
 *  `register_time` is an int, `filed_at` is `"2026-08-12 13:57:58"`, `time` is
 *  `"13:38:59(12.08.26)"`. Only the first is safely convertible, so only it is converted. */
function asMoment(value: unknown): string | null {
  if (typeof value !== "number" || value <= 0) return null;
  // Seconds, not milliseconds: every timestamp in this stock is ten digits.
  const date = new Date(value * 1000);
  return Number.isNaN(date.getTime()) ? null : date.toLocaleString("en-GB");
}

function fileValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "")
    return <span className="text-faint">—</span>;
  if (typeof value === "object" && value !== null && "__secret__" in value) {
    const length = (value as { length?: number }).length ?? 0;
    return (
      <span className="text-muted">
        stored · {length} characters
        <span className="ml-1.5 text-[10.5px] text-faint">reveal it under Device</span>
      </span>
    );
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value) || typeof value === "object") {
    return <span className="break-all font-mono text-[11px]">{JSON.stringify(value)}</span>;
  }
  const moment = asMoment(value);
  return (
    <span className="break-all font-mono text-[11.5px]">
      {String(value)}
      {moment && <span className="ml-2 font-sans text-[11px] text-faint">{moment}</span>}
    </span>
  );
}

function bytes(size: number | null): string {
  if (size === null) return "—";
  return size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB`;
}

/**
 * What the two files say, as opposed to what the import kept.
 *
 * The importer maps a sidecar onto columns and keeps the file; those are not the same thing.
 * A sidecar in this stock carries 37–46 keys and the row has a home for about half, so the
 * registrator's activation id, the SMS service that produced the number, and the note
 * someone typed saying *"ResetPassword timer ends 2026-08-17 14:50. Must wait."* have been
 * sitting on disk unread since the import. The session half answers what no column records
 * at all: which datacentre this credential belongs to, and whether its key is still whole.
 *
 * Fetched when the section is opened rather than on drawer open — it reads two files and
 * hashes them, and most visits to this drawer are not asking this question.
 */
function FilesSection({ phone }: { phone: string }) {
  const [open, setOpen] = useState(false);
  const files = useQuery({
    queryKey: ["account-files", phone],
    queryFn: () => api.accountFiles(phone),
    enabled: open,
  });
  const data = files.data;

  return (
    <section>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="mb-1.5 flex w-full items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint hover:text-ink"
      >
        <Icon.File size={13} {...ICON} />
        The files themselves
        <Icon.ChevronDown
          size={12}
          {...ICON}
          className={cx("ml-auto transition-transform", open && "rotate-180")}
        />
      </button>
      {!open && (
        <p className="pb-1 text-[12px] text-faint">
          Every key in the sidecar, and what the session database holds — read from the vault.
        </p>
      )}

      {open && files.isLoading && <SkeletonText lines={6} />}
      {open && files.isError && <ErrorState error={files.error} onRetry={() => files.refetch()} />}

      {open && data && (
        <div className="space-y-4">
          {/* Unfinished business first. These keys were written by hand to say what is still
              owed on the account — a reset timer, an SMS recovery, a sessions reset — and
              they are the reason this section is worth opening at all. */}
          {Object.keys(data.sidecar.pending).length > 0 && (
            <Callout tone="warn" compact>
              <span className="font-medium">Still owed on this account</span>
              <dl className="mt-1">
                {Object.entries(data.sidecar.pending).map(([key, value]) => (
                  <Row key={key} label={key}>
                    {fileValue(value)}
                  </Row>
                ))}
              </dl>
            </Callout>
          )}

          <Section title={`Sidecar · ${data.sidecar.keys} keys`}>
            {!data.sidecar.present ? (
              <p className="py-2 text-[12.5px] text-faint">
                No sidecar in the vault for this account.
              </p>
            ) : data.sidecar.error ? (
              <p className="py-2 text-[12.5px] text-bad">{data.sidecar.error}</p>
            ) : (
              <>
                {Object.entries(data.sidecar.mapped).map(([key, value]) => (
                  <Row key={key} label={key}>
                    {fileValue(value)}
                  </Row>
                ))}
                {Object.keys(data.sidecar.extra).length > 0 && (
                  <>
                    {/* Named for what it is: the rows above became columns, these never did.
                        Shown because the operator's own notes live down here — not because
                        the app intends to start reading them. */}
                    <p className="mt-2.5 border-t border-line pt-2 text-[11px] uppercase tracking-[0.05em] text-faint">
                      carried, but never read by the app
                    </p>
                    {Object.entries(data.sidecar.extra).map(([key, value]) => (
                      <Row key={key} label={key}>
                        {fileValue(value)}
                      </Row>
                    ))}
                  </>
                )}
              </>
            )}
          </Section>

          <Section title="Session database">
            {!data.session.present ? (
              <p className="py-2 text-[12.5px] text-faint">
                No session file in the vault. A sold account's session is archived beside it at
                settlement, so this is expected once it has been handed over.
              </p>
            ) : data.session.error ? (
              <p className="py-2 text-[12.5px] text-bad">{data.session.error}</p>
            ) : (
              <>
                <Row label="Datacentre">
                  {data.session.dc_id ?? "—"}
                  {data.session.server_address && (
                    <span className="ml-2 font-mono text-[11.5px] text-muted">
                      {data.session.server_address}:{data.session.port}
                    </span>
                  )}
                </Row>
                <Row label="Auth key">
                  {data.session.auth_key_bytes === null ? (
                    "—"
                  ) : (
                    <span
                      className={data.session.auth_key_bytes === 256 ? "text-good" : "text-bad"}
                    >
                      {data.session.auth_key_bytes} bytes
                      <span className="ml-1.5 text-[11px] text-faint">
                        {data.session.auth_key_bytes === 256 ? "whole" : "expected 256"}
                      </span>
                    </span>
                  )}
                </Row>
                <Row label="Telethon schema">{data.session.schema_version ?? "—"}</Row>
                <Row label="Remembers">
                  {/* `entities` is how many peers this session has already met. A session that
                      has spoken to nobody reads differently from a lived-in one. */}
                  {data.session.tables.entities ?? 0} peers
                  <span className="ml-2 text-[11px] text-faint">
                    {Object.entries(data.session.tables)
                      .filter(([name]) => name !== "entities")
                      .map(([name, count]) => `${name} ${count}`)
                      .join(" · ")}
                  </span>
                </Row>
              </>
            )}
          </Section>

          <Section title="On disk">
            <Row label="Folder">
              <span className="break-all font-mono text-[11px]">{data.directory}</span>
            </Row>
            <Row label="sidecar.json">
              {data.sidecar.present ? (
                <>
                  {bytes(data.sidecar.size)}
                  <span className="ml-2 font-mono text-[11px] text-faint">
                    {(data.sidecar.sha256 ?? "").slice(0, 12)}
                  </span>
                  <span className="ml-2 text-[11px] text-faint">
                    <RelativeTime value={data.sidecar.modified_at} />
                  </span>
                </>
              ) : (
                <span className="text-faint">missing</span>
              )}
            </Row>
            <Row label="account.session">
              {data.session.present ? (
                <>
                  {bytes(data.session.size)}
                  <span className="ml-2 font-mono text-[11px] text-faint">
                    {(data.session.sha256 ?? "").slice(0, 12)}
                  </span>
                  <span className="ml-2 text-[11px] text-faint">
                    <RelativeTime value={data.session.modified_at} />
                  </span>
                </>
              ) : (
                <span className="text-faint">missing</span>
              )}
            </Row>
          </Section>
        </div>
      )}
    </section>
  );
}
