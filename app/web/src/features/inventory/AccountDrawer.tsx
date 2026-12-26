/**
 * One account, in detail: face, identity, chats, provenance, fingerprint, exit, history.
 *
 * **Tabs, not thirteen stacked sections** (2026-09-10). It had grown to thirteen, and an
 * operator looking for the exit scrolled past the sale, the readiness list and the fingerprint
 * to find it. The registrator's own console — the tool these accounts arrive from — has always
 * answered the same question in three tabs, *Session · Sidecar · Actions*, and an operator who
 * works in both should not have to learn two shapes for one account. Those three are here in
 * that order and by those names; *Chats* and *Activity* are the two of ours that do not belong
 * inside them, and *Overview* is the one §232 added when *Session* turned out to have become
 * all of them again — see :data:`DrawerTab`.
 *
 * **One fact, one home** (§232). Three things were being drawn twice. *Other devices* had a
 * five-row section under Session and a one-row section with its own button under Actions;
 * the exit was a read-only line under *Health* and a line with Change and Clear beside it
 * under Actions; and the cloud password's *state* sat five sections away from the reveal of
 * its *value*. Each is now in exactly one place — the one that can act on it — and readiness
 * still raises all three (`exit`, `other_sessions`, `twofa` are its own blocker keys), so
 * nothing stopped being visible on the tab you land on.
 *
 * The **Actions** tab is the four things that console does per account — change the exit, sign
 * the other devices out, clear all data, sign out — with one difference that is not cosmetic:
 * *Sign out* there is a bare ``log_out`` that files the pair under `sold`, and here it opens the
 * hand-sale, because in this app a credential is only ever destroyed by settlement, for an
 * account named in a confirmation token, after the sale is written (**B7**, **I3**). The button
 * is in the same place; what it starts is a sale rather than a deletion.
 *
 * A secret is never *sent* with the account. What the detail carries is the fact that one
 * exists, which is what the operator needs to see — an account with 2FA set and no stored
 * password cannot be sold to a buyer that checks (**R2**). Revealing the value is a
 * separate, deliberate request the server audits, so a secret nobody asked for never
 * crosses the wire and never sits in a response the browser cached.
 */

import { ExplainAccount } from "../ai/ExplainAccount";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  ApiError,
  type AccountConversation,
  type AccountDetail,
  type AccountSummary,
  type ConversationScan,
} from "../../api/client";
import { batchId } from "../../components/batchId";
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
  IconButton,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  dayLabel,
  downloadFile,
  money,
  pcTime,
  problemOf,
  textareaClass,
  timeLabel,
} from "../../components/ui";
import { momentLabel } from "../../components/format";
import { ActionRow, DevicesRow, ExitRow } from "./AccountActions";
import { accountEventWords } from "./accountEvents";
import { useLoginCode } from "./useLoginCode";
import { cursorAtTheEnd, notSaved, showNote, useNoteDraft } from "./useNoteDraft";
import { FROZEN_STATUS } from "./frozenCopy";
import { sessionWords } from "./accountWords";
import { verifyWords } from "./verifyWords";
import { useBuyerName } from "../../api/useBuyerName";
import { SourceCell, VerifiedPill, WhenCell, Window, type SaleLike } from "../../components/sale";
import { Tooltip } from "../../components/tooltip";
import { shownHere } from "../account/onAServer";
import { useOnAServer } from "../account/session";

/** Six tabs. *Session · Sidecar · Actions* are the registrator console's own, by its own
 *  names, because an operator who works in both tools should not learn two shapes for one
 *  account; *Chats* and *Activity* are ours and do not fit inside them.
 *
 *  **Overview is the sixth, and it exists because *Session* had become all of them** (§232).
 *  Ten of the drawer's fourteen sections were under that one tab — readiness, the login code,
 *  the sale, the account, its health, the fingerprint and both files — while three of the
 *  other tabs held one section each. The tab named after the credential was answering every
 *  question the drawer is opened with, which is the same fault as a column called *Ready* that
 *  draws a dash: the label had stopped describing the contents.
 *
 *  Now each one answers one question. **Overview**: can this be sold today, and what happened
 *  to it? **Session**: the credential — what we present to Telegram and what the two files
 *  say. **Sidecar**: the registrator's own file and where the number came from. **Actions**:
 *  the four things you can do to it. */
type DrawerTab = "overview" | "session" | "chats" | "activity" | "notes";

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
  const navigate = useNavigate();
  // TG Lab opens this drawer too (its *Account Inspector*); there the button would lead nowhere.
  const inTgLab = useLocation().pathname.startsWith("/tglab");
  // Account Lab is the site's page since 2026-11-25; the desktop app does not offer it.
  const accountLab = shownHere("/tglab", useOnAServer());
  const account = useQuery({ queryKey: ["account", phone], queryFn: () => api.account(phone) });
  const data = account.data;

  const scanQuery = useQuery({
    queryKey: ["conversation-scan", phone],
    queryFn: async (): Promise<ConversationScan | null> => {
      try {
        return await api.conversationScan(phone);
      } catch (error) {
        if (error instanceof ApiError && error.problem.status === 404) return null;
        throw error;
      }
    },
    staleTime: 10000,
  });

  const chatsCount =
    (scanQuery.data?.status === "completed" ? scanQuery.data.total_conversations : undefined) ??
    data?.dialogs?.total ??
    0;

  /* One tab at a time, held here rather than in the URL: the drawer opens on Overview. */
  const [activeTab, setActiveTab] = useState<DrawerTab>("overview");
  /* One reader for the action row's button and the panel under it (§238). Nothing dials
     until `request` is pressed, so holding it here for every tab costs nothing. */
  const reader = useLoginCode(phone);

  const verify = useMutation({
    mutationFn: () => api.verifyAccount(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account", phone] });
      queryClient.invalidateQueries({ queryKey: ["account-readiness", phone] });
      toast.success("Verification queued");
    },
    onError: (error) => toast.error("Couldn't queue verification", problemOf(error)?.detail),
  });

  const endSessions = useMutation({
    mutationFn: () => api.endOtherSessions(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account", phone] });
      queryClient.invalidateQueries({ queryKey: ["account-readiness", phone] });
      toast.success("Signing the other devices out", "The list is re-read when it is done.");
    },
    onError: (error) => toast.error("Couldn't queue it", problemOf(error)?.detail),
  });

  const invalidateAccount = () => {
    queryClient.invalidateQueries({ queryKey: ["accounts"] });
    queryClient.invalidateQueries({ queryKey: ["account", phone] });
    queryClient.invalidateQueries({ queryKey: ["account-readiness", phone] });
    queryClient.invalidateQueries({ queryKey: ["account-stats"] });
  };
  const resetPassword = useMutation({
    mutationFn: () => api.resetCloudPassword(phone),
    onSuccess: () => {
      invalidateAccount();
      toast.success("2FA reset requested", "Telegram waits seven days; the hourly sweep finishes it.");
    },
    onError: (error) => toast.error("Couldn't request reset", problemOf(error)?.detail),
  });
  const removePassword = useMutation({
    mutationFn: () => api.removeCloudPassword(phone),
    onSuccess: () => {
      invalidateAccount();
      toast.success("Removing cloud password", "Removing with the stored password, then re-verifying.");
    },
    onError: (error) => toast.error("Couldn't remove password", problemOf(error)?.detail),
  });
  const cancelReset = useMutation({
    mutationFn: () => api.cancelCloudPasswordReset(phone),
    onSuccess: () => {
      invalidateAccount();
      toast.success("Reset cancelled", "The password stays; the account goes back to locked.");
    },
    onError: (error) => toast.error("Couldn't cancel it", problemOf(error)?.detail),
  });

  const recoverFrozen = useMutation({
    mutationFn: () => api.bulk("recover_frozen", [phone]),
    onSuccess: (result) => {
      invalidateAccount();
      // A refusal — not frozen, banned, a verify already queued — comes back as 200 with
      // the account in `skipped` and its reason; it used to be announced as queued.
      if (result.changed === 0) {
        toast.error("Not rechecked", result.skipped[0]?.reason ?? "The server skipped it.");
        return;
      }
      toast.success("Recheck queued", "It stays frozen until you release it.");
    },
    onError: (error) => toast.error("Could not recover account", problemOf(error)?.detail),
  });

  const sellable =
    data &&
    !["sold", "quarantined"].includes(data.availability) &&
    (data.availability !== "offered" || !!data.hand_sale_offer_id);

  /* The sale that ended this account, in the Sales page's own words (D66, §171). The drawer
     carried nothing about it: the list joined the sale (§147) and the detail never did, so
     opening a sold row showed a buyer-less, price-less account. A frozen account's drawer
     says its sale was refused, which is what the *frozen* stamp means (D62). */
  const buyers = useQuery({
    queryKey: ["buyers", false],
    queryFn: () => api.buyers(),
    enabled: !!data?.sold_at,
  });
  const soldTo = data?.sold_to
    ? (buyers.data?.find((buyer) => buyer.key === data.sold_to)?.display_name ?? data.sold_to)
    : null;
  const sale: SaleLike | null = data?.sold_at
    ? {
        sold_at: data.sold_at,
        verified_at: data.sold_verified_at,
        rejected_at: data.sold_rejected_at,
        blocked_at: data.sold_blocked_at,
        verification_deadline_at: data.sold_deadline_at,
        price_cents: data.sold_price_cents ?? 0,
        quoted_price_cents: data.sold_quoted_cents,
        unpriced: data.sold_unpriced,
      }
    : null;

  return (
    <Drawer
      width="md"
      title={<span className="font-mono">+{phone}</span>}
      /* The account, once (§238). Who it is — the face, the name, the handle, the id — and
         what it is — the state pills and the country — share the header above the tabs. It
         was a card drawn under the tab strip on every tab, which read as each tab repeating
         the same three lines; the photo's own status is on the avatar's hover now, not a
         third line of its own. */
      subtitle={
        data ? (
          <span className="flex flex-col gap-1">
            <span className="truncate text-sm text-ink">
              <span className="font-medium">{identityName(data) || "No name set"}</span>
              <span className="text-muted">
                {" · "}
                {data.username ? `@${data.username}` : "no username"}
                {data.telegram_user_id ? ` · id ${data.telegram_user_id}` : ""}
              </span>
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <Pill value={data.availability} size="sm" dot />
              <Pill value={data.liveness} kind="liveness" size="sm" />
              <CountryCell iso={data.country_iso} name={data.country_name} dial={data.dial_code} source={data.country_source} compact />
            </span>
          </span>
        ) : undefined
      }
      icon={data ? <Avatar account={data} phone={phone} size={32} /> : <Icon.Phone size={16} {...ICON} />}
      onClose={onClose}
      tabs={
        data
          ? [
              { value: "overview", label: "Overview" },
              { value: "session", label: "Session" },
              { value: "chats", label: "Chats", count: chatsCount },
              { value: "activity", label: "Activity", count: data.events.length },
              { value: "notes", label: "Note" },
            ]
          : undefined
      }
      tab={activeTab}
      onTab={(next) => setActiveTab(next as DrawerTab)}
      header={
        <>
          {!inTgLab && accountLab && (
            <IconButton
              label="Open in Account Lab"
              title="Open in Account Lab — its number, its login code and its 2FA password"
              onClick={() => {
                onClose();
                navigate(`/tglab?phone=${encodeURIComponent(phone)}`);
              }}
            >
              <Icon.Lab size={14} {...ICON} />
            </IconButton>
          )}
          <CopyButton value={`+${phone}`} label="Copy the number" size="md" />
        </>
      }
      footer={
        data && (
          <>
            <Button
              onClick={() => verify.mutate()}
              loading={verify.isPending}
              disabled={data.availability === "sold" || !data.dialable}
              title={
                data.dialable
                  ? undefined
                  : "No API credentials in its sidecar, so nothing can dial it"
              }
            >
              <Icon.Verify size={12} {...ICON} />
              Verify now
            </Button>
            {onSell && (
              <Button
                variant="primary"
                disabled={!sellable}
                onClick={() => onSell(data)}
                title="Copy the number, read the login code, record what the buyer paid"
              >
                <Icon.SellByHand size={12} {...ICON} />
                Sell by hand
              </Button>
            )}
          </>
        )
      }
    >
      {account.isLoading && (
        <div className="p-4">
          <SkeletonText lines={10} />
        </div>
      )}
      {account.isError && (
        <div className="p-4">
          <ErrorState error={account.error} onRetry={() => account.refetch()} />
        </div>
      )}

      {data && (
        <div className="space-y-5 p-4">
          {data.held_reason && (
            <Callout tone="warn" compact>
              Held: {pcTime(data.held_reason)}
            </Callout>
          )}

          <StatusLine
            account={data}
            onCancelReset={() => cancelReset.mutate()}
            cancelling={cancelReset.isPending}
            onRecheck={() => recoverFrozen.mutate()}
            rechecking={recoverFrozen.isPending}
          />

          {activeTab === "overview" && (
            <div className="space-y-5">
              <ReadinessSection phone={phone} />
              {/* What happened to it, written by the AI -- the site's only, `ai.use` (D221). */}
              <ExplainAccount phone={phone} />

              {/* The acts, on the tab the drawer opens to (§238). */}
              <ActionRow
                account={data}
                phone={phone}
                reader={reader}
                onEndSessions={() => endSessions.mutate()}
                endingSessions={endSessions.isPending}
                onResetPassword={() => resetPassword.mutate()}
                resettingPassword={resetPassword.isPending}
                onRemovePassword={() => removePassword.mutate()}
                removingPassword={removePassword.isPending}
                onSaved={invalidateAccount}
              />
              <LoginCodePanel reader={reader} />

              {sale && (
                <Section title="Sale" icon={<Icon.Sales size={13} {...ICON} />}>
                  <Row label="Buyer">{soldTo ?? "—"}</Row>
                  <Row label="Quoted">
                    {data.sold_quoted_cents !== null ? (
                      <span className="font-mono tabular-nums">{money(data.sold_quoted_cents)}</span>
                    ) : (
                      "—"
                    )}
                  </Row>
                  <Row label="Paid">
                    {data.sold_unpriced ? (
                      <Tooltip tip="The buyer confirmed without stating an amount. It is not zero — it is unknown." focusable>
                        <span>
                          not stated
                        </span>
                      </Tooltip>
                    ) : (
                      <span className="font-mono tabular-nums">{money(data.sold_price_cents ?? 0)}</span>
                    )}
                  </Row>
                  <Row label="Verified">
                    <span className="inline-flex flex-wrap items-center gap-2">
                      <VerifiedPill sale={sale} size="sm" />
                      <Window sale={sale} />
                    </span>
                  </Row>
                  <Row label="Source">
                    <SourceCell source={data.sold_source} />
                  </Row>
                  <Row label="Sold">
                    <WhenCell value={data.sold_at as string} />
                  </Row>
                  <Row label="Session">
                    {sessionWords(data.sold_signed_out)}
                  </Row>
                </Section>
              )}

              {/* Facts Section */}
              <Section title="Facts" icon={<Icon.Verify size={13} {...ICON} />}>
                <ExitRow account={data} phone={phone} Row={Row} onSaved={invalidateAccount} />
                <DevicesRow account={data} Row={Row} />
                <Row label="2FA">
                  {data.waiting_kind === "twofa_reset" ? (
                    <span className="text-warn font-medium">
                      Reset requested · 7-day cooldown in progress
                    </span>
                  ) : data.twofa_present ? (
                    data.twofa_password_stored ? (
                      "set · password stored"
                    ) : (
                      <span className="text-warn">set · no password stored</span>
                    )
                  ) : data.twofa_wall ? (
                    <span className="text-warn">
                      saved at cloud-password wall · a reset needs a signed-in session
                    </span>
                  ) : (
                    "not set"
                  )}
                </Row>
                {data.twofa_present && (
                  <SecretRow
                    label="Password"
                    phone={phone}
                    field="twofa_password"
                    present={data.twofa_password_stored}
                  />
                )}
                <Row label="Last proved">
                  <RelativeTime value={data.last_verified_at} />
                  {data.verify_result && (
                    <span className="ml-2 text-muted">{verifyWords(data.verify_result)}</span>
                  )}
                  {data.is_stale && data.last_verified_at && <span className="ml-2 text-warn">stale</span>}
                </Row>
              </Section>
            </div>
          )}

          {activeTab === "chats" && (
            <div className="space-y-5">
              <ConversationScanSection phone={phone} account={data} />
            </div>
          )}

          {activeTab === "session" && (
            <div className="space-y-5">
              <Section title="Device we present" icon={<Icon.Fingerprint size={13} {...ICON} />}>
                <Row label="api_id">{data.api_id ?? "—"}</Row>
                <SecretRow label="api_hash" phone={phone} field="api_hash" present={data.api_hash_present} />
                {[
                  ...FINGERPRINT_ORDER.filter((key) => key in data.device_fingerprint),
                  ...Object.keys(data.device_fingerprint).filter((key) => !FINGERPRINT_ORDER.includes(key)),
                ].map((key) => (
                  <Row key={key} label={key}>
                    <span className="font-mono text-sm">
                      {formatFingerprint(data.device_fingerprint[key])}
                    </span>
                    {FINGERPRINT_GLOSS[key]?.(data.device_fingerprint[key]) && (
                      <span className="ml-2 text-xs text-faint">
                        {FINGERPRINT_GLOSS[key]?.(data.device_fingerprint[key])}
                      </span>
                    )}
                  </Row>
                ))}
                {Object.keys(data.device_fingerprint).length === 0 && (
                  <p className="py-2 text-base text-faint">No fingerprint was recorded with this account.</p>
                )}
              </Section>

              {/* The session file itself: Session database & On disk */}
              <FilesSection phone={phone} only="session" />

              {/* Where it came from: kept after "On disk" and before "Activity" */}
              <div className="space-y-5">
                <Section title="Where it came from" icon={<Icon.Upload size={13} {...ICON} />}>
                  <Row label="Imported">
                    <div className="flex items-center gap-2">
                      <RelativeTime value={data.imported_at} />
                      {data.import_id && (
                        <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 font-mono text-2xs text-muted">
                          Batch {batchId(data.import_id)}
                        </span>
                      )}
                    </div>
                  </Row>
                  <Row label="Registered">
                    <RelativeTime value={data.register_time} />
                  </Row>
                  <Row label="Provider">{data.reg_provider ?? "—"}</Row>
                  <Row label="Outcome">{data.reg_outcome ?? "—"}</Row>
                  <Row label="Country source">
                    <div className="flex items-center gap-2">
                      <span>{data.country_source}</span>
                      {data.sidecar_country && (
                        <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-2xs text-faint">
                          sidecar said “{data.sidecar_country}”
                        </span>
                      )}
                    </div>
                  </Row>
                  <Row label="Cost">{data.cost_cents !== null ? money(data.cost_cents) : "unknown"}</Row>
                </Section>
                <PendingFromSidecar phone={phone} />
                <FilesSection phone={phone} only="sidecar" />
              </div>
            </div>
          )}

          {activeTab === "activity" && (
            <div className="space-y-5">
              <Section title="Activity" icon={<Icon.Clock size={13} {...ICON} />}>
                {data.events.length === 0 ? (
                  <p className="py-2 text-base text-faint">No events yet.</p>
                ) : (
                  <ol className="space-y-0">
                    {data.events.map((event, index) => (
                      <li
                        key={index}
                        className="flex items-baseline gap-3 border-b border-line py-1.5 text-base last:border-0"
                      >
                        <span className="w-[76px] shrink-0 text-xs text-faint">
                          <RelativeTime value={event.at} />
                        </span>
                        <span className="font-medium text-ink">{accountEventWords(event.kind)}</span>
                        <span className="min-w-0 truncate text-muted">
                          {event.from_state ? `${event.from_state} → ` : ""}
                          {event.to_state ?? ""}
                          {typeof event.detail?.reason === "string" && (
                            <span className="ml-1.5 text-faint">— {pcTime(event.detail.reason)}</span>
                          )}
                        </span>
                        <span className="ml-auto shrink-0 text-xs text-faint">{event.actor}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </Section>
            </div>
          )}

          {activeTab === "notes" && (
            <div className="space-y-5">
              {/* One editor to a number: what is typed on one is never saved on another. */}
              <NoteSection key={phone} phone={phone} note={data.notes ?? null} />
            </div>
          )}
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

/** Plain English for the fingerprint keys that do not read as themselves.
 *
 *  Deliberately tiny. Most of these keys *are* their own explanation — `device` is a phone,
 *  `lang_code` is a language — and glossing them all would bury the two that are not. */
const FINGERPRINT_GLOSS: Record<string, (value: unknown) => string | null> = {
  // Telethon's `use_ipv6` client flag. False is not an absence; it is IPv4.
  ipv6: (value) => (typeof value === "boolean" ? (value ? "connects over IPv6" : "connects over IPv4") : null),
  // Telegram's own performance class for the "device", 1–3. Nothing is wrong with a 3.
  perf_cat: (value) =>
    typeof value === "number" ? ["", "low-end device", "mid-range device", "high-end device"][value] ?? null : null,
  // Seconds, and a negative one is a real timezone rather than a bug.
  tz_offset: (value) =>
    typeof value === "number" ? `UTC${value >= 0 ? "+" : "-"}${Math.abs(value) / 3600}` : null,
};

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
function Avatar({
  account,
  phone,
  size = 56,
}: {
  account: AccountDetail;
  phone: string;
  /** 56 for a card, 32 for the drawer's header slot (§238). */
  size?: 56 | 32;
}) {
  const [broken, setBroken] = useState(false);
  const name = identityName(account);
  const box = size === 32 ? "h-8 w-8 rounded-control text-sm" : "h-14 w-14 rounded-full text-lg";
  // What the avatar cannot show is on its hover: whether anybody has looked, and when.
  const status = !account.photo_at
    ? "Never looked inside — verify to fetch the photo and the chat counts"
    : account.has_photo
      ? `Profile photo, taken ${momentLabel(account.photo_at)}`
      : "This account has no profile photo";
  const initials = name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

  if (account.has_photo && !broken) {
    return (
      <Tooltip tip={status}>
        <img
          src={api.accountPhotoUrl(phone, account.photo_at)}
          alt={name ? `Profile photo of ${name}` : "Profile photo"}
          onError={() => setBroken(true)}
          className={cx("shrink-0 border border-line object-cover", box)}
        />
      </Tooltip>
    );
  }

  // Deterministic from the number, so one account is the same colour every time.
  const hue = [...phone].reduce((total, char) => total + char.charCodeAt(0), 0) % 360;
  return (
    <Tooltip tip={status}>
      <div
        className={cx("flex shrink-0 items-center justify-center border border-line font-semibold", box)}
        style={{ backgroundColor: `hsl(${hue} 45% 88%)`, color: `hsl(${hue} 55% 28%)` }}
      >
        {initials || <Icon.Users size={size === 32 ? 14 : 20} {...ICON} />}
      </div>
    </Tooltip>
  );
}

/** The name Telegram answers `get_me` with, for the header. */
function identityName(account: AccountDetail): string {
  return [account.first_name, account.last_name].filter(Boolean).join(" ").trim();
}

/**
 * The classification scan — what an account's conversations are made of.
 *
 * This is a separate, deliberate workflow: it opens the account read-only through the
 * gateway, classifies each dialog into person/bot/group/supergroup/channel/unknown, and
 * stores counts (and optionally one metadata row per conversation). No message content is
 * ever collected or shown.
 */
function ConversationScanSection({
  phone,
  account,
}: {
  phone: string;
  account: AccountDetail;
}) {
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
      toast.success("Scan queued");
      queryClient.invalidateQueries({ queryKey: ["conversation-scan", phone] });
    },
    onError: (error) => toast.error("Couldn't start scan", problemOf(error)?.detail),
  });

  const cancel = useMutation({
    mutationFn: () => api.cancelConversationScan(phone),
    onSuccess: () => {
      toast.success("Scan cancelled");
      queryClient.invalidateQueries({ queryKey: ["conversation-scan", phone] });
    },
    onError: (error) => toast.error("Couldn't cancel scan", problemOf(error)?.detail),
  });

  // A just-finished scan changes the conversations list and the account's dialogs counts.
  useEffect(() => {
    if (!scan.data || !["completed", "failed"].includes(scan.data.status)) return;
    queryClient.invalidateQueries({ queryKey: ["account-conversations", phone] });
    queryClient.invalidateQueries({ queryKey: ["account", phone] });
  }, [scan.data, phone, queryClient]);

  const running = scan.data?.status === "pending" || scan.data?.status === "running";
  const finished = scan.data?.status === "completed";
  //: How many per-conversation rows this scan actually kept. A scan can complete, report 65
  //  conversations, and store none of them — the counts and the rows are written by the same
  //  pass but only the counts are unconditional.
  const rows = conversations.data?.length ?? 0;
  // The scan's classification when it has run, the verification's dialog count otherwise.
  // Both are real; the scan is the finer of the two (it separates supergroups from groups),
  // so when both exist the coarser one would only ever contradict it.
  const dialogs = account.dialogs ?? {};
  const scanned = finished && scan.data;
  const tiles = scanned
    ? [
        { label: "People", value: scan.data?.person_count },
        { label: "Bots", value: scan.data?.bot_count },
        { label: "Groups", value: (scan.data?.group_count ?? 0) + (scan.data?.supergroup_count ?? 0) },
        { label: "Channels", value: scan.data?.channel_count },
      ]
    : [
        { label: "People", value: dialogs.private },
        { label: "Bots", value: dialogs.bots },
        { label: "Groups", value: dialogs.groups },
        { label: "Channels", value: dialogs.channels },
      ];
  const total = scanned ? scan.data?.total_conversations : dialogs.total;
  const countedAt = scanned ? scan.data?.finished_at : account.dialogs_at;

  return (
    <Section title="Conversations" icon={<Icon.MessageSquare size={13} {...ICON} />}>
      {countedAt ? (
        <>
          <div className="grid grid-cols-4 gap-2 py-1.5">
            {tiles.map((tile) => (
              <div key={tile.label} className="rounded-control border border-line px-2 py-1.5">
                <p className="text-xs font-medium text-faint">{tile.label}</p>
                <p className="font-mono text-lg font-medium tabular-nums text-ink">
                  {tile.value ?? 0}
                </p>
              </div>
            ))}
          </div>
          <Row label="Total">
            <span className="font-mono tabular-nums">{total ?? 0}</span>
            {(dialogs.unread ?? 0) > 0 && (
              <span className="ml-2 text-warn">{dialogs.unread} unread</span>
            )}
            {(dialogs.archived ?? 0) > 0 && (
              <span className="ml-2 text-faint">{dialogs.archived} archived</span>
            )}
            <span className="ml-2 text-xs text-faint">
              {scanned ? "classified by the scan" : "counted while verifying"} ·{" "}
              <RelativeTime value={countedAt} />
            </span>
          </Row>
        </>
      ) : (
        <p className="py-2 text-base text-faint">
          Not counted yet; verifying the account counts what is there
        </p>
      )}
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
        {/* Offered only when there is something to download.
            This was gated on `storeDetails` — the checkbox beside it, which is a `useState`
            describing what the *next* scan should do. Using it as a claim about what the
            *last* scan did meant ticking the box made the button appear for a scan that had
            stored nothing, and the file came down empty. On this machine that is not an edge
            case: 36 of 37 scans stored no rows, because the scan an import queues after a
            verification passes `store_details: false`. `rows` is the list this section is
            already drawing, so the button and the sentence below it can no longer disagree. */}
        {finished && rows > 0 && (
          <Button
            size="sm"
            variant="ghost"
            // `downloadFile`, as every other export: `window.open` left an empty tab behind in
            // a browser, and in the installed app, whose window opens nothing it was not
            // meant to, the button did nothing at all.
            onClick={() => downloadFile(api.conversationsExportUrl(phone, scanId ?? undefined))}
          >
            <Icon.Export size={12} {...ICON} />
            Download CSV ({rows})
          </Button>
        )}
        <label className="flex items-center gap-1.5 text-sm text-muted">
          <input
            type="checkbox"
            checked={storeDetails}
            onChange={(event) => setStoreDetails(event.target.checked)}
            className="accent-accent"
          />
          keep the list
        </label>
      </div>

      {scan.isLoading && <SkeletonText lines={2} />}
      {scan.isError && <ErrorState error={scan.error} onRetry={() => scan.refetch()} />}

      {scan.data === null && !scan.isLoading && !scan.isError && (
        <p className="py-1 text-base text-faint">
          Not classified yet. A scan counts what kinds of chats are here — no messages are read.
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
              <span className="text-xs text-faint">
                {running ? "started" : "finished"}{" "}
                <RelativeTime value={running ? scan.data.started_at : (scan.data.finished_at ?? scan.data.started_at)} />
              </span>
            )}
          </div>

          {scan.data.error && <Callout tone="bad" compact>{scan.data.error}</Callout>}

          {/* The six-tile breakdown stood here and is the other half of the duplication:
              the four tiles at the top of this section are already drawn from these same
              numbers when a scan has run. `Supergroups` is folded into `Groups` there, which
              is the one distinction lost — and the one nobody sells on. */}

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
    return (
      <p className="py-1 text-base text-faint">
        Counted, not listed: tick{" "}
        <span className="text-muted">keep the list</span> and rescan for one.
      </p>
    );
  }
  return (
    <div className="py-1">
      <p className="mb-1 text-xs font-medium text-faint">
        {conversations.length} conversations
      </p>
      <ul className="divide-y divide-line border-t border-line">
        {conversations.map((row) => (
          <li key={row.id} className="flex items-center gap-2 py-1.5 text-sm">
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
              <span className="shrink-0 text-xs text-faint">
                {row.is_pinned ? "pinned" : ""}
                {row.is_pinned && row.is_archived ? " · " : ""}
                {row.is_archived ? "archived" : ""}
              </span>
            )}
            {row.last_activity_at && (
              <span className="shrink-0 text-xs text-faint">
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
    onError: (error) => toast.error("Couldn't read secret", problemOf(error)?.detail),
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
          className="inline-flex items-center gap-1 text-sm font-medium text-accent hover:underline disabled:opacity-60"
        >
          <Icon.Eye size={12} {...ICON} />
          {reveal.isPending ? "reading…" : "stored · show"}
        </button>
      ) : (
        <span className="inline-flex items-center gap-1.5">
          <span className="break-all font-mono text-sm">{value}</span>
          <CopyButton value={value} label={`Copy the ${label}`} size="sm" />
          <Tooltip tip="Hide it again">
            <button
              type="button"
              onClick={() => setValue(null)}
              className="text-faint hover:text-ink"
            >
              <Icon.EyeOff size={12} {...ICON} />
            </button>
          </Tooltip>
        </span>
      )}
    </Row>
  );
}

/**
 * The one line under the header that says what is in the way, with its one button: a 2FA reset
 * running (Cancel), a frozen account (Recheck), or a session saved at the password wall (no
 * button — no reset is possible from it). Nothing is drawn when none applies.
 */
function StatusLine({
  account,
  onCancelReset,
  cancelling,
  onRecheck,
  rechecking,
}: {
  account: AccountDetail;
  onCancelReset: () => void;
  cancelling: boolean;
  onRecheck: () => void;
  rechecking: boolean;
}) {
  const line =
    account.waiting_kind === "twofa_reset"
      ? {
          tone: "warn" as const,
          icon: <Icon.Clock {...ICON} />,
          text: `2FA reset running · completes ${
            account.waiting_until ? `${dayLabel(account.waiting_until)} ${timeLabel(account.waiting_until)}` : "in 7 days"
          }`,
          action: (
            <Button size="sm" onClick={onCancelReset} loading={cancelling}>
              Cancel
            </Button>
          ),
        }
      : account.disposition === "frozen"
        ? {
            tone: "info" as const,
            icon: <Icon.Frozen {...ICON} />,
            text: FROZEN_STATUS,
            action: (
              <Button size="sm" onClick={onRecheck} loading={rechecking}>
                Recheck
              </Button>
            ),
          }
        : account.twofa_wall && account.availability !== "sold"
          ? {
              tone: "warn" as const,
              icon: <Icon.Lock {...ICON} />,
              text: "Saved at the password wall · cannot reset",
              action: undefined,
            }
          : null;
  if (!line) return null;
  return (
    <Callout tone={line.tone} icon={line.icon} action={line.action} compact className="items-center">
      {line.text}
    </Callout>
  );
}

/** What the operator wants to remember about this number.
 *
 *  The drawer is where an account is actually studied — seven readiness checks, the exit, the
 *  other devices, where it came from — and it was the one place you could not write down what
 *  you concluded. The column on the table could, and on this machine that column was switched
 *  off in `localStorage`, so there was no way in at all (§198).
 *
 *  Read-only until the pencil or a double click. *Save* or Ctrl+Enter saves it, and so does
 *  leaving it: another tab, the panel closed. Escape or *Cancel* puts the note back.
 */
function NoteSection({ phone, note }: { phone: string; note: string | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // The table's *Note* cell is the other editor of this text; what saves it and what throws it
  // away is one set of rules for the two.
  const editor = useNoteDraft(phone, note, {
    write: (text, seen) => api.patchAccount(phone, { notes: text, notes_seen: seen }),
    saved: (account) => {
      toast.success("Note saved");
      showNote(queryClient, phone, account.notes);
    },
    refused: (error) => toast.error("Couldn't save the note", notSaved(problemOf(error)?.detail)),
  });
  const editing = editor.text !== null;
  const text = editor.text ?? note ?? "";

  // Not `autoFocus`: that acts once, when the box is first drawn, and it is read-only then. The
  // pencil opened it with the cursor nowhere, and what was typed next went nowhere too.
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (editing) cursorAtTheEnd(box.current);
  }, [editing]);

  // Words that could not be saved are in the box when the tab opens. Behind the pencil, the tab
  // showed the old note, and nothing said that the words were still there.
  useEffect(() => {
    if (editor.kept) editor.open();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the tab opens
  }, []);

  return (
    <Section
      title="Note"
      icon={<Icon.Guide size={13} {...ICON} />}
      actions={
        editing ? (
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={editor.discard} disabled={editor.saving}>
              Cancel
            </Button>
            <Button size="sm" variant="primary" onClick={editor.leave} loading={editor.saving}>
              Save
            </Button>
          </div>
        ) : (
          <div className="flex items-center gap-0.5">
            {text.trim() && <CopyButton value={text} label="Copy the note" size="sm" />}
            <IconButton size="sm" label={text.trim() ? "Edit the note" : "Add a note"} onClick={editor.open}>
              <Icon.Pencil {...ICON} />
            </IconButton>
          </div>
        )
      }
    >
      <textarea
        ref={box}
        value={text}
        readOnly={!editing || editor.saving}
        rows={Math.max(4, text.split("\n").length + 1)}
        placeholder={editing ? "What to remember about this number" : "No note yet"}
        aria-label={`Note for ${phone}`}
        onChange={(event) => editor.type(event.target.value)}
        onDoubleClick={editor.open}
        onKeyDown={(event) => {
          if (!editing) return;
          if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            editor.leave();
          }
          if (event.key === "Escape") {
            event.stopPropagation();
            editor.discard();
          }
        }}
        className={cx(textareaClass, "font-mono text-sm", !editing && "bg-sunken", editor.saving && "opacity-60")}
      />
    </Section>
  );
}

/**
 * The login code, on the Session tab.
 *
 * The registrator's console puts *Login code* beside the phone number on its Session tab, with
 * one button that asks and one that copies, and that is the right place for it: an operator
 * selling in a buyer's bot has this drawer open on the row they are selling, and closing it to
 * open the sale drawer for six digits is a step nobody needs.
 *
 * The reader is `useLoginCode` — the same one the hand-sale's step 2 uses, so a code is read,
 * held in the server's memory for five minutes, and handed over exactly once whichever screen
 * asked (§86). What this one cannot know is whether the buyer has started the sign-in: the
 * hand-sale watches that buyer's chat and says so (**D44**), and here it is a plain warning,
 * because Telegram sends a code only once somebody is signing in and an early click spends a
 * rate-limited attempt on silence (§77).
 */
function LoginCodePanel({ reader }: { reader: ReturnType<typeof useLoginCode> }) {
  // Idle is nothing: the button is in the action row above (§238), and a panel saying
  // "press the button" under a button is the sentence twice.
  if (reader.phase === "idle") return null;

  return (
    <div>
      {reader.phase === "found" && reader.code ? (
        <div
          className={cx(
            "rounded-control border px-3 py-2.5",
            reader.codeIsStale ? "border-warn bg-warn-soft" : "border-good bg-good-soft",
          )}
        >
          <div className="flex items-center justify-between gap-3">
            <span
              className={cx(
                "font-mono text-3xl font-semibold tracking-[0.22em]",
                reader.codeIsStale ? "text-warn" : "text-good",
              )}
            >
              {reader.code}
            </span>
            <div className="flex items-center gap-2.5">
              <span
                className={cx(
                  "font-mono tabular-nums text-sm",
                  reader.codeIsStale ? "text-warn" : "text-muted",
                )}
              >
                {reader.codeAgeSeconds}s old
              </span>
              <CopyButton value={reader.code} label="Copy the code" />
            </div>
          </div>
          <p className={cx("mt-1 text-sm", reader.codeIsStale ? "text-warn" : "text-good")}>
            {reader.codeIsStale
              ? "This code may have expired: ask the buyer for another and read it"
              : `${reader.note} Paste it to the buyer now — codes expire in minutes.`}
          </p>
        </div>
      ) : reader.phase === "waiting" ? (
        /* What the read task is doing — its turn not come, put back with a reason, or
           listening — and the clock only while it listens (`readerWords.ts`, the audit's F12). */
        <div
          className={cx(
            "flex items-center gap-2.5 rounded-control border px-3 py-2.5 text-sm",
            reader.words.tone === "warn"
              ? "border-warn bg-warn-soft text-warn"
              : "border-accent-line bg-accent-soft text-accent",
          )}
        >
          <Icon.Spinner size={14} {...ICON} className="animate-spin" />
          <span>
            {reader.words.text}
            {reader.words.clock && (
              <>
                {" "}
                <span className="font-mono tabular-nums">{reader.waitedSeconds}s</span>
              </>
            )}
          </span>
          {reader.words.clock && <span className="ml-auto text-xs">through the account's own exit</span>}
        </div>
      ) : (
        <Callout tone={reader.phase === "failed" ? "bad" : "warn"} compact>
          {reader.note}
        </Callout>
      )}
    </div>
  );
}

function Section({
  title,
  icon,
  hint,
  actions,
  children,
}: {
  title: string;
  icon?: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section>
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <Tooltip tip={hint}>
          <h3 className="flex items-center gap-1.5 text-sm font-medium text-muted [&_svg]:size-3.5">
            {icon}
            {title}
          </h3>
        </Tooltip>
        {actions}
      </div>
      <dl>{children}</dl>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline gap-3 border-b border-line py-1.5 text-base last:border-0">
      <dt className="w-[110px] shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 flex-1 break-words text-ink">{children}</dd>
    </div>
  );
}

/** "Can I sell this one?" — the facts, gathered.
 *
 *  They already existed, each in a place of its own: the verify result, the sidecar's API
 *  credentials, the exit's health, the R2 2FA gap, the country, and whether any buyer is
 *  paying for that country today. Reading them one at a time is how a blocker goes unnoticed.
 *  Nothing is dialled here; every line is a fact an earlier step recorded. */
function ReadinessSection({ phone }: { phone: string }) {
  const readiness = useQuery({
    queryKey: ["account-readiness", phone],
    queryFn: () => api.accountReadiness(phone),
  });
  const buyerName = useBuyerName();
  const data = readiness.data;
  if (!data) return null;

  return (
    <Section title="Ready to sell?" icon={<Icon.Check size={13} {...ICON} />}>
      <div className="mb-1.5 flex flex-wrap items-baseline gap-2 text-base">
        <Pill
          size="sm"
          kind="plain"
          dot
          tone={data.ready ? "good" : data.blocker === "for_sale" ? "neutral" : "warn"}
          value={data.ready ? "ready" : data.blocker === "for_sale" ? "not for sale" : "not yet"}
        />
        {data.ready && data.best_buyer && (
          <span className="text-muted">
            best price {money(data.best_price_cents)} at {buyerName(data.best_buyer)}
          </span>
        )}
      </div>
      <ReadinessChecks checks={data.checks} blocker={data.blocker} />
    </Section>
  );
}

/**
 * The checks, with the passing ones out of the way.
 *
 * Every one was drawn, every time. On a healthy account that is a row of green ticks for each,
 * saying what the `ready` pill directly above them already said, and the one row that
 * matters on an unhealthy one has to be found among them. Failures are listed; passes
 * collapse to a line that can be opened, because the answer to "why is this fine?" is worth
 * having and is not worth a row for each check by default.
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
    <div key={check.key} className="flex items-baseline gap-2 py-[3px] text-sm">
      <span className={cx("shrink-0 inline-flex items-center mt-0.5", check.ok ? "text-good" : "text-bad")}>
        {check.ok ? <Icon.Check size={13} {...ICON} /> : <Icon.Fail size={13} {...ICON} />}
      </span>
      <span className="w-[104px] shrink-0 text-muted">{check.label}</span>
      <span className={cx("min-w-0 flex-1", check.ok ? "text-faint" : "text-ink")}>
        {pcTime(check.detail)}
      </span>
      {/* The first failure is the one to act on — the rest are often downstream of it. Not
          for sale is a state and not a fault: there is nothing to fix about a sold number. */}
      {check.key === blocker && blocker !== "for_sale" && (
        <span className="shrink-0 text-xs font-semibold text-warn">fix this first</span>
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
            className="mt-0.5 flex w-full items-baseline gap-2 py-[3px] text-left text-sm text-faint hover:text-ink"
          >
            <span className="shrink-0 inline-flex items-center text-good mt-0.5"><Icon.Check size={13} {...ICON} /></span>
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


/* ==================================================================== the files */

/** A sidecar key that holds a moment. The **name** is the evidence, not the number.
 *
 *  `register_time`, `last_check_time`, `filed_at` — the registrator names its times, and
 *  nothing else in a sidecar is one. */
const TIME_KEY = /(^|_)(time|at)$/;

/** Epoch seconds this century. Below is 1970-ish nonsense, above is a number that is not a
 *  clock. `1_000_000_000` is 2001-09-09; `4_000_000_000` is 2096. */
const EPOCH_FLOOR = 1_000_000_000;
const EPOCH_CEIL = 4_000_000_000;

/**
 * Unix seconds, when the key says so — and only then.
 *
 * This converted *any* positive number, and the comment beside it claimed "every timestamp
 * in this stock is ten digits" while the code checked nothing of the sort. So a sidecar read
 * `api_id 4  01/01/1970, 06:00:04` and `perf_cat 2  01/01/1970, 06:00:02`: a device tier and
 * an API id printed as moments in 1970. Ten digits would not have saved it either — a
 * Telegram `user_id` is ten digits too, and `8933293811` came out as **31/01/2253**.
 *
 * A number cannot say whether it is a clock. Its key can, and the registrator names every
 * one of them, so the name decides and the range is only a sanity check on top.
 */
function asMoment(key: string, value: unknown): string | null {
  if (typeof value !== "number" || !TIME_KEY.test(key)) return null;
  if (value < EPOCH_FLOOR || value > EPOCH_CEIL) return null;
  const date = new Date(value * 1000);
  return Number.isNaN(date.getTime()) ? null : momentLabel(date);
}

function fileValue(key: string, value: unknown): ReactNode {
  if (value === null || value === undefined || value === "")
    return <span className="text-faint">—</span>;
  if (typeof value === "object" && value !== null && "__secret__" in value) {
    const length = (value as { length?: number }).length ?? 0;
    return (
      <span className="text-muted">
        stored · {length} characters
        <span className="ml-1.5 text-xs text-faint">reveal it under Device</span>
      </span>
    );
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value) || typeof value === "object") {
    return <span className="break-all font-mono text-xs">{JSON.stringify(value)}</span>;
  }
  const moment = asMoment(key, value);
  return (
    <span className="break-all font-mono text-sm">
      {String(value)}
      {moment && <span className="ml-2 font-sans text-xs text-faint">{moment}</span>}
    </span>
  );
}

function bytes(size: number | null): string {
  if (size === null) return "—";
  return size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB`;
}

/**
 * What the registrator left owing on this account, on the tab the drawer opens to.
 *
 * `account_files.PENDING_KEYS` has picked these out of the sidecar's tail since it was
 * written — *"what is still owed on this account … each one is a thing the operator has to
 * wait for or act on, and they were written by hand for exactly that purpose"* — and then put
 * them behind a **collapsed** section on a tab named after somebody else's file. Nothing that
 * describes unfinished business should need two clicks and the right tab.
 *
 * Read across this installation's 964 sidecars, the keys that actually appear: a 2FA flood
 * wait with the timestamp it lifts (**152** accounts), the recovery note that produced it
 * (*"FloodWait during 2FA recovery at 2026-08-14 16:12 (Telegram asked 3452s)"*, 155), a
 * sessions-reset due date (481), and a hand-typed estimate of when the number can be signed
 * into again (26). Every one of them is about the workflows this app runs, and none of them
 * had ever been read by anything.
 *
 * Silent when there is nothing owed, which is the common case — a callout that is always there
 * is furniture, and the operator stops seeing it.
 */
function PendingFromSidecar({ phone }: { phone: string }) {
  const files = useQuery({
    queryKey: ["account-files", phone],
    queryFn: () => api.accountFiles(phone),
  });
  const pending = files.data?.sidecar.pending;
  if (!pending || Object.keys(pending).length === 0) return null;
  return (
    <Callout tone="warn" compact>
      <span className="font-medium">Still owed on this account</span>
      <span className="ml-2 text-xs text-faint">
        written by the registrator, into the sidecar
      </span>
      <dl className="mt-1">
        {Object.entries(pending).map(([key, value]) => (
          <Row key={key} label={key}>
            {fileValue(key, value)}
          </Row>
        ))}
      </dl>
    </Callout>
  );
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
function FilesSection({ phone, only }: { phone: string; only: "sidecar" | "session" }) {
  const [open, setOpen] = useState(false);
  const files = useQuery({
    queryKey: ["account-files", phone],
    queryFn: () => api.accountFiles(phone),
    enabled: open,
  });
  const data = files.data;
  /* One query, three readers now — `PendingFromSidecar` on Overview shares this key, so the
     tab you land on has already paid for the tab you open next. */
  /* One query, two halves. The tabs split what used to be one collapsible block — the sidecar
     keys belong beside the provenance, the session database beside the health — and both halves
     ask the same endpoint, so react-query serves the second from the first's cache. */
  const label = only === "sidecar" ? "The sidecar file itself" : "The session file itself";
  const blurb =
    only === "sidecar"
      ? "Every key the file carries, including the ones the import never read."
      : "Which datacentre this credential belongs to, whether its key is whole, and both files on disk.";

  return (
    <section>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="mb-1.5 flex w-full items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
      >
        <Icon.File size={13} {...ICON} />
        {label}
        <Icon.ChevronDown
          size={12}
          {...ICON}
          className={cx("ml-auto transition-transform", open && "rotate-180")}
        />
      </button>
      {!open && <p className="pb-1 text-sm text-faint">{blurb}</p>}

      {open && files.isLoading && <SkeletonText lines={6} />}
      {open && files.isError && <ErrorState error={files.error} onRetry={() => files.refetch()} />}

      {open && data && (
        <div className="space-y-4">
          {/* Unfinished business first. These keys were written by hand to say what is still
              owed on the account — a reset timer, an SMS recovery, a sessions reset — and
              they are the reason this section is worth opening at all. */}
          {only === "sidecar" && Object.keys(data.sidecar.pending).length > 0 && (
            <Callout tone="warn" compact>
              <span className="font-medium">Still owed on this account</span>
              <dl className="mt-1">
                {Object.entries(data.sidecar.pending).map(([key, value]) => (
                  <Row key={key} label={key}>
                    {fileValue(key, value)}
                  </Row>
                ))}
              </dl>
            </Callout>
          )}

          {only === "sidecar" && (
          <Section title={`Sidecar · ${data.sidecar.keys} keys`}>
            {!data.sidecar.present ? (
              <p className="py-2 text-base text-faint">
                No sidecar in the vault for this account.
              </p>
            ) : data.sidecar.error ? (
              <p className="py-2 text-base text-bad">{data.sidecar.error}</p>
            ) : (
              <>
                {Object.entries(data.sidecar.mapped).map(([key, value]) => (
                  <Row key={key} label={key}>
                    {fileValue(key, value)}
                  </Row>
                ))}
                {Object.keys(data.sidecar.extra).length > 0 && (
                  <>
                    {/* Named for what it is: the rows above became columns, these never did.
                        Shown because the operator's own notes live down here — not because
                        the app intends to start reading them. */}
                    <p className="mt-2.5 border-t border-line pt-2 text-xs font-medium text-faint">
                      carried, but never read by the app
                    </p>
                    {Object.entries(data.sidecar.extra).map(([key, value]) => (
                      <Row key={key} label={key}>
                        {fileValue(key, value)}
                      </Row>
                    ))}
                  </>
                )}
              </>
            )}
          </Section>

          )}

          {only === "session" && (
            <>
          <Section title="Session database">
            {!data.session.present ? (
              <p className="py-2 text-base text-faint">
                No session file in the vault. A sold account's session is archived beside it at
                settlement, so this is expected once it has been handed over.
              </p>
            ) : data.session.error ? (
              <p className="py-2 text-base text-bad">{data.session.error}</p>
            ) : (
              <>
                <Row label="Datacentre">
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill value={`DC ${data.session.dc_id ?? "—"}`} kind="plain" size="sm" tone="info" />
                    {data.session.server_address && (
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-xs text-ink bg-sunken px-2 py-0.5 rounded border border-line">
                          {data.session.server_address}:{data.session.port}
                        </span>
                        <CopyButton
                          value={`${data.session.server_address}:${data.session.port}`}
                          label="Copy server address"
                          size="sm"
                        />
                      </div>
                    )}
                  </div>
                </Row>
                <Row label="Auth key">
                  {data.session.auth_key_bytes === null ? (
                    "—"
                  ) : (
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-ink">
                        {data.session.auth_key_bytes} bytes
                      </span>
                      <Pill
                        value={
                          data.session.auth_key_bytes === 256
                            ? "whole (valid 256-byte key)"
                            : `invalid (${data.session.auth_key_bytes} bytes, expected 256)`
                        }
                        kind="plain"
                        size="sm"
                        tone={data.session.auth_key_bytes === 256 ? "good" : "bad"}
                      />
                    </div>
                  )}
                </Row>
                <Row label="Telethon schema">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs font-medium text-ink">
                      v{data.session.schema_version ?? "—"}
                    </span>
                    <span className="text-2xs text-faint">
                      (Telethon SQLite schema version {data.session.schema_version ?? "unknown"})
                    </span>
                  </div>
                </Row>
                <Row label="Remembers">
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill value={`${data.session.tables.entities ?? 0} peers`} size="sm" tone="neutral" />
                    {Object.entries(data.session.tables)
                      .filter(([name]) => name !== "entities")
                      .map(([name, count]) => (
                        <span
                          key={name}
                          className="text-2xs font-mono bg-sunken border border-line px-1.5 py-0.5 rounded text-faint"
                        >
                          {name}: <strong className="text-ink font-semibold">{count}</strong>
                        </span>
                      ))}
                  </div>
                </Row>
              </>
            )}
          </Section>

          <Section title="On disk" hint="Physical vault directory and integrity checksums on disk.">
            <Row label="Folder">
              <div className="flex items-center gap-2 max-w-full">
                <span className="break-all font-mono text-xs text-ink select-all bg-sunken border border-line px-2 py-1 rounded">
                  {data.directory}
                </span>
                <CopyButton value={data.directory} label="Copy folder path" size="sm" />
              </div>
            </Row>
            <Row label="sidecar.json">
              {data.sidecar.present ? (
                <div className="flex flex-col gap-1.5 w-full">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <Pill value={bytes(data.sidecar.size)} size="sm" tone="neutral" />
                    <span className="text-2xs text-faint flex items-center gap-1">
                      Modified <RelativeTime value={data.sidecar.modified_at} />
                    </span>
                  </div>
                  {data.sidecar.sha256 && (
                    <div className="flex items-center gap-2 max-w-full">
                      <span className="font-mono text-2xs text-muted select-all break-all bg-sunken border border-line px-2 py-0.5 rounded">
                        SHA-256: {data.sidecar.sha256}
                      </span>
                      <CopyButton value={data.sidecar.sha256} label="Copy full SHA-256" size="sm" />
                    </div>
                  )}
                </div>
              ) : (
                <span className="text-faint">missing</span>
              )}
            </Row>
            <Row label="account.session">
              {data.session.present ? (
                <div className="flex flex-col gap-1.5 w-full">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <Pill value={bytes(data.session.size)} size="sm" tone="neutral" />
                    <span className="text-2xs text-faint flex items-center gap-1">
                      Modified <RelativeTime value={data.session.modified_at} />
                    </span>
                  </div>
                  {data.session.sha256 && (
                    <div className="flex items-center gap-2 max-w-full">
                      <span className="font-mono text-2xs text-muted select-all break-all bg-sunken border border-line px-2 py-0.5 rounded">
                        SHA-256: {data.session.sha256}
                      </span>
                      <CopyButton value={data.session.sha256} label="Copy full SHA-256" size="sm" />
                    </div>
                  )}
                </div>
              ) : (
                <span className="text-faint">missing</span>
              )}
            </Row>
          </Section>
            </>
          )}
        </div>
      )}
    </section>
  );
}
