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
  Pill,
  RelativeTime,
  SkeletonText,
  Tabs,
  cx,
  dayLabel,
  money,
  problemOf,
  timeLabel,
} from "../../components/ui";
import { ActionsTab } from "./AccountActions";
import { useLoginCode } from "./useLoginCode";
import { SourceCell, VerifiedPill, WhenCell, Window, type SaleLike } from "../../components/sale";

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
type DrawerTab = "overview" | "session" | "sidecar" | "actions" | "chats" | "activity";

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
  /* Which tab. Not in the URL: the drawer is a look at one row, and a tab is where you are
     standing inside that look — the filters behind it are the thing worth being able to
     paste to someone else. Overview first, because *can I sell this today* is the question
     the drawer is opened to answer, and readiness is the section that answers it. */
  const [tab, setTab] = useState<DrawerTab>("overview");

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
      toast.success(
        "Reset requested",
        "Telegram takes seven days. The account waits, and comes back on its own.",
      );
    },
    onError: (error) => toast.error("Couldn't request it", problemOf(error)?.detail),
  });
  const cancelReset = useMutation({
    mutationFn: () => api.cancelCloudPasswordReset(phone),
    onSuccess: () => {
      invalidateAccount();
      toast.success("Reset cancelled", "The password stays; the account goes back to locked.");
    },
    onError: (error) => toast.error("Couldn't cancel it", problemOf(error)?.detail),
  });

  const sellable = data && !["sold", "quarantined"].includes(data.availability);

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
      // The tab strip sticks to the top of the body, so the padding moves inside it.
      bodyClassName="p-0"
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
        <>
          {/* The strip sticks to the top of the scrolling body, so switching tabs never means
              scrolling back up to find them. */}
          <div className="sticky top-0 z-10 border-b border-line bg-surface px-2 pt-1">
            <Tabs
              tabs={[
                { value: "overview", label: "Overview", icon: <Icon.Check size={12} {...ICON} /> },
                { value: "session", label: "Session", icon: <Icon.Phone size={12} {...ICON} /> },
                { value: "sidecar", label: "Sidecar", icon: <Icon.File size={12} {...ICON} /> },
                { value: "actions", label: "Actions", icon: <Icon.Settings size={12} {...ICON} /> },
                {
                  value: "chats",
                  label: "Chats",
                  icon: <Icon.MessageSquare size={12} {...ICON} />,
                },
                {
                  value: "activity",
                  label: "Activity",
                  icon: <Icon.Clock size={12} {...ICON} />,
                  count: data.events.length,
                },
              ]}
              value={tab}
              onChange={setTab}
            />
          </div>
        <div className="space-y-5 p-4">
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

          {/* Above the tabs' content, because it is the account rather than one view of it. */}
          <IdentityCard account={data} phone={phone} />

          {tab === "overview" && (
            <>
          <ReadinessSection phone={phone} />
          <PendingFromSidecar phone={phone} />

          {/* The login code, where the operator selling in a buyer's bot with this drawer open
              can reach it. Same reader as the hand-sale's step 2 (`useLoginCode`), same rule:
              Telegram sends one only once the buyer has started the sign-in. */}
          <LoginCodeSection phone={phone} account={data} />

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
                  <span title="The buyer confirmed without stating an amount. It is not zero — it is unknown.">
                    not stated
                  </span>
                ) : (
                  <span className="font-mono tabular-nums">{money(data.sold_price_cents ?? 0)}</span>
                )}
              </Row>
              <Row label="Verified">
                <span className="inline-flex flex-wrap items-center gap-2">
                  <VerifiedPill sale={sale} size="sm" />
                  <Window sale={sale} nowMs={Date.now()} />
                </span>
              </Row>
              <Row label="Source">
                <SourceCell source={data.sold_source} />
              </Row>
              <Row label="Sold">
                <WhenCell value={data.sold_at as string} />
              </Row>
              <Row label="Session">
                {data.sold_signed_out
                  ? "signed out — the session file is gone"
                  : "still signed in — the sale is not finished"}
              </Row>
            </Section>
          )}

          <Section title="Account" icon={<Icon.Users size={13} {...ICON} />}>
            <Row label="Country">
              {data.country_name ?? "unknown"}
              {data.dial_code && <span className="ml-2 text-faint">{data.dial_code}</span>}
              {data.country_iso && <span className="ml-1 text-faint">· {data.country_iso.toUpperCase()}</span>}
            </Row>
            {/* The R2 gap, with its way out. A password we do not hold used to be a dead end
                — the buyer refuses, the account waits, nobody can do anything — and four of
                this machine's six Waiting rows were exactly that. Telegram's own reset is
                seven days from the account's signed-in session (D59). */}
            <Row label="2FA">
              {data.waiting_kind === "twofa_reset" ? (
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-warn">
                    reset requested · completes{" "}
                    {data.waiting_until ? new Date(data.waiting_until).toLocaleString() : "in 7 days"}
                  </span>
                  <Button size="sm" onClick={() => cancelReset.mutate()} loading={cancelReset.isPending}>
                    Cancel the reset
                  </Button>
                </span>
              ) : data.twofa_present ? (
                <span className="flex flex-wrap items-center gap-2">
                  <span>{data.twofa_password_stored ? "set · password stored" : "set · no password stored"}</span>
                  {!data.twofa_password_stored && data.availability !== "sold" && (
                    <Button
                      size="sm"
                      onClick={() => resetPassword.mutate()}
                      loading={resetPassword.isPending}
                      title="Telegram removes the password seven days after it is asked. The account waits as Waiting and comes back sellable on its own."
                    >
                      <Icon.Lock size={12} {...ICON} />
                      Reset the cloud password
                    </Button>
                  )}
                </span>
              ) : (
                "not set"
              )}
            </Row>
            {/* Beside the state it belongs to, rather than under the device fingerprint where
                it sat until §232. One section owns 2FA now: is there one, do we hold it, and
                the button that has Telegram take it away. */}
            {data.twofa_present && (
              <SecretRow
                label="Password"
                phone={phone}
                field="twofa_password"
                present={data.twofa_password_stored}
              />
            )}
          </Section>

          <Section title="Health" icon={<Icon.Verify size={13} {...ICON} />}>
            <Row label="Last proved">
              <RelativeTime value={data.last_verified_at} />
              {data.is_stale && data.last_verified_at && <span className="ml-2 text-warn">stale</span>}
            </Row>
            <Row label="Result">{data.verify_result ?? "—"}</Row>
            {/* *Exit* was here too, drawing the same `kind host:port · health` line that
                **Actions → The exit it dials through** draws above its Change and Clear
                buttons. One fact, two tabs, and only one of them could do anything about it.
                It leaves the tab that can only look: readiness already says *exit not working*
                when it matters, which is the part Health exists to raise. */}
          </Section>

          <NoteSection phone={phone} note={data.notes ?? null} />
            </>
          )}

          {tab === "sidecar" && (
            <>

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

          {/* One section, not three.
              *Your notes* is gone at the operator's request — with it goes the only UI door
              to `PATCH /accounts/{phone}`'s `notes`, `held_reason` and `cost_cents`. The
              endpoint and the columns are untouched on the server; **[Q1]** (cost to produce)
              is once again unanswerable from the app, which is worth writing down rather than
              leaving to be rediscovered.

              *Chat counts* and *Conversation scan* were the same six numbers twice — one
              counted during verification (`account.dialogs`), one classified by the scan — and
              they disagreed by a row, because the scan splits groups from supergroups and the
              dialog count does not. Two panels answering "what is in this account?" with
              different arithmetic is worse than either. Merged, with the scan's own
              classification preferred when it has run. */}
          <FilesSection phone={phone} only="sidecar" />
            </>
          )}

          {tab === "chats" && <ConversationScanSection phone={phone} account={data} />}

          {tab === "actions" && (
            <>
          {/* The devices, not the count. "1 other session" was the whole of what the app could
              say about the thing a buyer refuses to pay for; the list Telegram returns names
              the device, the app, the address and the day it signed in — which is how a
              registrator's leftover is told from a rival buyer. And the button: D57 signs
              them out before a hand-over, and this is the same act on demand. */}
          {/* *Signed in elsewhere*, not *Devices*.
              There were two sections here called **Devices** and **Device**, both under the
              same fingerprint glyph and five sections apart, and they are not two views of
              one thing: this one is *who else is holding this account right now*, which is
              what stops a sale, and the other is the machine we tell Telegram we are. Naming
              them apart costs nothing and ends the hunt (§198). */}
          <Section title="Signed in elsewhere" icon={<Icon.Users size={13} {...ICON} />}>
            <Row label="Other devices">
              {data.other_sessions === null ? (
                <span className="text-faint">not checked — verify to find out</span>
              ) : data.other_sessions === 0 ? (
                <span>none at the last check</span>
              ) : (
                <span className="text-warn">
                  {data.other_sessions} signed in at the last check
                </span>
              )}
            </Row>
            {data.other_sessions_detail.map((device, index) => (
              <Row key={index} label={index === 0 ? "Which" : ""}>
                <span className="font-mono text-[11.5px]">
                  {[device.device, device.app, device.ip, device.country].filter(Boolean).join(" · ")}
                </span>
                {device.created_at && (
                  <span className="ml-2 text-faint">
                    since <RelativeTime value={device.created_at} />
                  </span>
                )}
              </Row>
            ))}
            <Row label="Ours since">
              <RelativeTime value={data.session_created_at ?? null} />
            </Row>
            {/* Only when there is something to sign out.
                This drew "Can sign them out — from 9/8/2026, 6:04:02 AM" on an account whose
                line directly above said *none at the last check*: a deadline for an act that
                has no subject. It is worth reading when a device is actually there and the
                answer is *not yet*; the rest of the time it is a rule, not a fact about this
                account. `dayLabel`/`timeLabel`, so it reads the way every other date in this
                app does — `toLocaleString` gave this one row the machine's own format,
                `9/8/2026`, in a drawer whose next section says `07/09/2026`. */}
            {(data.other_sessions ?? 0) > 0 && (
              <Row label="Can sign them out">
                {data.sessions_endable_at ? (
                  <span>
                    from {dayLabel(data.sessions_endable_at)} {timeLabel(data.sessions_endable_at)}
                    <span className="ml-1 text-faint">— Telegram's one-day rule</span>
                  </span>
                ) : (
                  "now"
                )}
              </Row>
            )}
            {/* And nobody has to remember that date.
                The button below is the operator's *sooner*, not the only way this happens: the
                hourly sweep signs the other devices out of every sellable account the moment
                the one-day rule allows it (**D57**), and the row goes ready on its own
                afterwards. The drawer drew the deadline and a greyed-out button beside it,
                which reads as *come back tomorrow and press this* — so it said the wait out
                loud and kept the part that makes the wait harmless to itself. */}
            {(data.other_sessions ?? 0) > 0 && data.availability !== "sold" && (
              <Row label="On its own">
                <span className="text-muted">
                  {data.sessions_endable_at
                    ? "the hourly sweep signs them out from then, and the account goes ready by itself"
                    : "the hourly sweep signs them out on its next pass — the button below is only sooner"}
                </span>
              </Row>
            )}
            {data.waiting_until && (
              <Row label="Waiting until">
                {dayLabel(data.waiting_until)} {timeLabel(data.waiting_until)}
              </Row>
            )}
            {(data.other_sessions ?? 0) > 0 && data.availability !== "sold" && (
              <div className="mt-2">
                <Button
                  size="sm"
                  onClick={() => endSessions.mutate()}
                  loading={endSessions.isPending}
                  disabled={!!data.sessions_endable_at}
                >
                  <Icon.LogOut size={12} {...ICON} />
                  Sign the other devices out
                </Button>
              </div>
            )}
          </Section>

              <ActionsTab
                account={data}
                phone={phone}
                onSell={onSell}
                Section={Section}
                Row={Row}
              />
            </>
          )}

          {tab === "session" && (
          <Section title="Device we present" icon={<Icon.Fingerprint size={13} {...ICON} />}>
            <Row label="api_id">{data.api_id ?? "—"}</Row>
            <SecretRow label="api_hash" phone={phone} field="api_hash" present={data.api_hash_present} />
            {/* The cloud password used to be revealed here, five sections away from the *2FA*
                row that says whether there is one and carries the button that removes it. It
                is not part of the device we present — it is the account's own secret — so it
                has gone to live beside its own state. */}
            {/* Every key, not a chosen four. This is what Telegram is told the machine is,
                and a re-dial that differs anywhere looks like a new device — so when a
                sign-in starts failing, the whole fingerprint is what you need to compare. */}
            {[
              ...FINGERPRINT_ORDER.filter((key) => key in data.device_fingerprint),
              ...Object.keys(data.device_fingerprint).filter((key) => !FINGERPRINT_ORDER.includes(key)),
            ].map((key) => (
              <Row key={key} label={key}>
                <span className="font-mono text-[11.5px]">
                  {formatFingerprint(data.device_fingerprint[key])}
                </span>
                {/* The raw value stays — this whole section exists so a fingerprint can be
                    compared byte for byte when a sign-in starts failing — but a bare "no"
                    against a key called `ipv6` is a riddle. It is the Telethon client flag for
                    which IP stack to connect over, so `no` means IPv4, and the account is not
                    lacking a network. Said beside the value, never instead of it. */}
                {FINGERPRINT_GLOSS[key]?.(data.device_fingerprint[key]) && (
                  <span className="ml-2 text-[11px] text-faint">
                    {FINGERPRINT_GLOSS[key]?.(data.device_fingerprint[key])}
                  </span>
                )}
              </Row>
            ))}
            {Object.keys(data.device_fingerprint).length === 0 && (
              <p className="py-2 text-[12.5px] text-faint">No fingerprint was recorded with this account.</p>
            )}
          </Section>
          )}

          {tab === "session" && <FilesSection phone={phone} only="session" />}

          {tab === "activity" && (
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
          )}
        </div>
        </>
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
              <div key={tile.label} className="rounded-md border border-line px-2 py-1.5">
                <p className="text-[10.5px] uppercase tracking-[0.04em] text-faint">{tile.label}</p>
                <p className="font-mono text-[16px] font-medium tabular-nums text-ink">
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
            <span className="ml-2 text-[11px] text-faint">
              {scanned ? "classified by the scan" : "counted while verifying"} ·{" "}
              <RelativeTime value={countedAt} />
            </span>
          </Row>
        </>
      ) : (
        <p className="py-2 text-[12.5px] text-faint">
          Not counted yet. Verifying the account looks inside and counts what is there.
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
            onClick={() =>
              window.open(api.conversationsExportUrl(phone, scanId ?? undefined), "_blank")
            }
          >
            <Icon.Export size={12} {...ICON} />
            Download CSV ({rows})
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
      <p className="py-1 text-[12.5px] text-faint">
        This scan counted the conversations but kept none of them — it ran without{" "}
        <span className="text-muted">store one row per conversation</span>, which is how a scan
        queued automatically after an import always runs. Tick it above and rescan to get rows
        worth exporting.
      </p>
    );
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

/** What the operator wants to remember about this number.
 *
 *  The drawer is where an account is actually studied — seven readiness checks, the exit, the
 *  other devices, where it came from — and it was the one place you could not write down what
 *  you concluded. The column on the table could, and on this machine that column was switched
 *  off in `localStorage`, so there was no way in at all (§198).
 *
 *  High up, under the identity, because a note is about the whole account rather than about
 *  any one of the sections below it. Saved on blur or Enter; Escape puts it back.
 */
function NoteSection({ phone, note }: { phone: string; note: string | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState(note ?? "");
  const [editing, setEditing] = useState(false);

  // A note changed elsewhere — the table's own cell, another tab — wins while this is idle.
  useEffect(() => {
    if (!editing) setDraft(note ?? "");
  }, [note, editing]);

  const save = useMutation({
    mutationFn: (text: string) => api.patchAccount(phone, { notes: text || null }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account", phone] });
      toast.success("Note saved");
    },
    onError: (error) => {
      setDraft(note ?? "");
      toast.error("Couldn't save the note", problemOf(error)?.detail);
    },
  });

  const commit = () => {
    setEditing(false);
    if (draft.trim() === (note ?? "")) return;
    save.mutate(draft.trim());
  };

  return (
    <Section title="Note" icon={<Icon.Guide size={13} {...ICON} />}>
      <textarea
        value={draft}
        rows={draft.length > 90 || draft.includes("\n") ? 3 : 1}
        placeholder="What you want to remember about this number"
        aria-label={`Note for ${phone}`}
        onFocus={() => setEditing(true)}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          // Enter saves, Shift+Enter is a new line — the note is usually one line, and the
          // importer's *"Handed over before…"* warning is the reason it is sometimes three.
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            event.currentTarget.blur();
          }
          if (event.key === "Escape") {
            setDraft(note ?? "");
            setEditing(false);
            event.currentTarget.blur();
          }
        }}
        className={cx(
          "w-full resize-y rounded-[6px] border border-line bg-surface px-2 py-1.5 text-[12.5px] text-ink",
          "placeholder:text-faint focus:border-accent-line focus:outline-none",
          save.isPending && "opacity-60",
        )}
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
function LoginCodeSection({ phone, account }: { phone: string; account: AccountDetail }) {
  const reader = useLoginCode(phone);
  const sold = account.availability === "sold";

  return (
    <Section title="Login code" icon={<Icon.Otp size={13} {...ICON} />}>
      {sold ? (
        <p className="py-2 text-[12.5px] text-faint">
          This account is sold — its session is gone, so there is nothing left to read a code
          with.
        </p>
      ) : (
        <div className="py-1.5">
          {reader.phase === "found" && reader.code ? (
            <div
              className={cx(
                "rounded-[7px] border px-3 py-2.5",
                reader.codeIsStale ? "border-warn bg-warn-soft" : "border-good bg-good-soft",
              )}
            >
              <div className="flex items-center justify-between gap-3">
                <span
                  className={cx(
                    "font-mono text-[26px] font-semibold tracking-[0.22em]",
                    reader.codeIsStale ? "text-warn" : "text-good",
                  )}
                >
                  {reader.code}
                </span>
                <div className="flex items-center gap-2.5">
                  <span
                    className={cx(
                      "font-mono tabular-nums text-[11.5px]",
                      reader.codeIsStale ? "text-warn" : "text-muted",
                    )}
                  >
                    {reader.codeAgeSeconds}s old
                  </span>
                  <CopyButton value={reader.code} label="Copy the code" />
                </div>
              </div>
              <p
                className={cx(
                  "mt-1 text-[11.5px]",
                  reader.codeIsStale ? "text-warn" : "text-good",
                )}
              >
                {reader.codeIsStale
                  ? "This code may have expired — Telegram's own last minutes. Ask the buyer to request another and read a new one."
                  : `${reader.note} Paste it to the buyer now — codes expire in minutes.`}
              </p>
              <button
                type="button"
                onClick={reader.request}
                className="mt-1.5 text-[11.5px] text-muted hover:text-ink hover:underline"
              >
                The buyer asked again — read a new code
              </button>
            </div>
          ) : reader.phase === "waiting" ? (
            <div className="flex items-center gap-2.5 rounded-[7px] border border-accent-line bg-accent-soft px-3 py-2.5 text-[12px] text-accent">
              <Icon.Spinner size={14} {...ICON} className="animate-spin" />
              <span>
                Listening for the code…{" "}
                <span className="font-mono tabular-nums">{reader.waitedSeconds}s</span>
              </span>
              <span className="ml-auto text-[11px] opacity-70">
                the account is dialled through its own exit
              </span>
            </div>
          ) : (
            <div className="space-y-2">
              {(reader.phase === "none" || reader.phase === "failed") && (
                <Callout tone={reader.phase === "failed" ? "bad" : "warn"} compact>
                  {reader.note}
                </Callout>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Button size="sm" variant="primary" onClick={reader.request} loading={reader.requesting}>
                  <Icon.Otp size={12} {...ICON} />
                  {reader.phase === "idle" ? "Read the login code" : "Try again"}
                </Button>
                <span className="text-[11.5px] text-faint">
                  Telegram sends one once the buyer starts the sign-in. Reading early finds
                  nothing.
                </span>
              </div>
            </div>
          )}
        </div>
      )}
    </Section>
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
  return Number.isNaN(date.getTime()) ? null : date.toLocaleString("en-GB");
}

function fileValue(key: string, value: unknown): ReactNode {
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
  const moment = asMoment(key, value);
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
      <span className="ml-2 text-[11px] text-faint">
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
        className="mb-1.5 flex w-full items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint hover:text-ink"
      >
        <Icon.File size={13} {...ICON} />
        {label}
        <Icon.ChevronDown
          size={12}
          {...ICON}
          className={cx("ml-auto transition-transform", open && "rotate-180")}
        />
      </button>
      {!open && <p className="pb-1 text-[12px] text-faint">{blurb}</p>}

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
              <p className="py-2 text-[12.5px] text-faint">
                No sidecar in the vault for this account.
              </p>
            ) : data.sidecar.error ? (
              <p className="py-2 text-[12.5px] text-bad">{data.sidecar.error}</p>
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
                    <p className="mt-2.5 border-t border-line pt-2 text-[11px] uppercase tracking-[0.05em] text-faint">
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
            </>
          )}
        </div>
      )}
    </section>
  );
}
