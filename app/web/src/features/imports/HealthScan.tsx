/**
 * The second half of an import: every new account is dialled to prove it still signs in.
 *
 * Copying files is not taking delivery. `31 imported` says nothing an operator can act on —
 * Batch07 imported 62 and kept 5 — so this reports where the accounts actually ended up, and
 * what stands between the survivors and a sale.
 *
 * One component, two homes: the wizard's Health step while a run is fresh, and the report
 * modal for any run in the history. They were two copies of the same panel, which is how the
 * blocker labels drifted apart in the first place.
 */

import type { ImportScan } from "../../api/client";
import { MiniStack } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BLOCKER_SENTENCE } from "../../components/readiness";
import { Button, Callout, Progress, cx, money } from "../../components/ui";
import { Exits } from "./Exits";
import { Outcome, VERDICT_COLOR, VERDICT_LABEL, VERDICT_ORDER, VERDICT_TONE } from "./vocabulary";

/** What the scan is doing right now, in one line. */
export function scanCaption(scan: ImportScan | undefined): string {
  if (!scan) return "starting";
  if (scan.verification_skipped) return "Verification skipped";
  if (scan.done) return `${scan.checked} of ${scan.total} checked`;
  if (scan.retrying > 0) {
    return `${scan.checked} of ${scan.total} checked · ${scan.retrying} getting a fresh exit`;
  }
  return `${scan.checked} of ${scan.total} checked · ${scan.pending} waiting`;
}

export function HealthScan({
  scan,
  fallbackTotal,
  onRescan,
  rescanPending,
  onOpenAccounts,
  onOpenTwofaWaiting,
  onOpenWall,
}: {
  scan: ImportScan | undefined;
  /** The import's own count, for the bar before the first scan response lands. */
  fallbackTotal: number;
  onRescan: () => void;
  rescanPending: boolean;
  /** Open Inventory filtered to this import. Absent where there is nowhere to go. */
  onOpenAccounts?: () => void;
  /** Inventory's 2FA Waiting tab, for the numbers the scan found a cloud password on. */
  onOpenTwofaWaiting?: () => void;
  /** Inventory filtered to the cloud-password-wall sessions (`?twofa_wall=true`). */
  onOpenWall?: () => void;
}) {
  const outcomes = scan?.outcomes ?? {};
  /* `verification_skipped` is a CLI state, not a dead one.
     No import started from this page can produce it: `POST /imports` hardcodes
     `verify_after: True`, because the three switches only ever invited someone to skip the
     checks that catch a dead exit or a revoked session. `python -m app.server.cli import`
     still runs with `verify_after=False` — it is the offline path, and it is documented in
     the README as a supported way to work — so a run imported there and opened here lands on
     exactly this branch, with *Scan again* as the way out of it. Read the API and it looks
     unreachable; read the CLI and it is the only thing that would explain an empty scan. */
  const running = !!scan && !scan.done && !scan.verification_skipped;

  return (
    <section className="rounded-[8px] border border-line">
      <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-2">
        <span className="flex min-w-0 items-center gap-2 text-base font-semibold text-ink">
          {scan?.verification_skipped ? (
            <Icon.Verify size={13} {...ICON} className="shrink-0 text-muted" />
          ) : running ? (
            <Icon.Spinner size={13} {...ICON} className="shrink-0 animate-spin text-accent" />
          ) : (
            <Icon.Verify size={13} {...ICON} className="shrink-0 text-good" />
          )}
          Health scan
          <span className="truncate font-normal text-muted">{scanCaption(scan)}</span>
        </span>
        <Button size="sm" variant="ghost" loading={rescanPending} onClick={onRescan}>
          <Icon.Refresh size={11} {...ICON} />
          Scan again
        </Button>
      </div>

      <div className="px-3 py-2.5">
        {scan?.verification_skipped ? (
          <Callout tone="neutral" compact>
            Verification was not requested for this import — nothing was queued, and no account has
            been proved to sign in. Use “Scan again” to run the proof now.
          </Callout>
        ) : (
          <>
            <Progress
              value={scan?.checked ?? 0}
              max={scan?.total ?? fallbackTotal}
              tone={scan?.done ? "good" : "accent"}
            />
            {/* The same numbers twice would be noise, so the bar above counts *progress* and
                the one below is the composition of the answer — which is the thing an
                operator is actually here to read. */}
            {(scan?.checked ?? 0) > 0 && (
              <div className="mt-2">
                <MiniStack
                  parts={VERDICT_ORDER.filter((key) => (outcomes[key] ?? 0) > 0).map((key) => ({
                    label: VERDICT_LABEL[key],
                    value: outcomes[key] ?? 0,
                    color: VERDICT_COLOR[key],
                  }))}
                />
              </div>
            )}
            <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-sm">
              {VERDICT_ORDER.map((key) => (
                <Outcome
                  key={key}
                  label={VERDICT_LABEL[key]}
                  value={outcomes[key] ?? 0}
                  tone={VERDICT_TONE[key]}
                />
              ))}
            </div>
          </>
        )}

        {scan && scan.proxies.length > 0 && (
          <div className="mt-2.5">
            <Exits rows={scan.proxies} />
          </div>
        )}

        {/* An unreachable account is not a verdict and is not left to rot: the import gives it
            a fresh exit and asks again (D43). While that is happening the count sits under
            "getting a fresh exit"; what is left afterwards is a genuinely unresolved network
            case, still retryable, and still not a dead account. */}
        {(scan?.retrying ?? 0) > 0 && (
          <Callout tone="info" compact className="mt-2.5">
            Reprocessing {scan?.retrying} unreachable account
            {(scan?.retrying ?? 0) === 1 ? "" : "s"} — each is given a new exit IP in its own
            country and dialled again. Whatever it answers this time becomes its status.
          </Callout>
        )}
        {(outcomes.unreachable ?? 0) > 0 && (scan?.retrying ?? 0) === 0 && (
          <Callout tone="warn" compact className="mt-2.5">
            Still unreachable after a fresh exit — a network case, not a verdict. These accounts
            were left exactly as they were and can be retried again (<em>Fresh exit</em> on
            Inventory); they are <strong>not</strong> dead.
          </Callout>
        )}

        {/* A cloud password nobody here holds. Until §236 these read *alive · sellable* on
            this very panel — the scan bucketed by the dial's own verdict, and the dial says
            alive — so the number sat in Active Stock with a pill, no reset ever started, and
            a buyer found it mid-sale. The row is parked in 2FA Waiting with the reset queued
            now (D84), and the one fact worth saying here is that nothing needs clicking. */}
        {(outcomes.needs_2fa ?? 0) > 0 && (
          <Callout
            tone="info"
            compact
            className="mt-2.5"
            action={
              onOpenTwofaWaiting && (
                <Button size="sm" variant="ghost" onClick={onOpenTwofaWaiting}>
                  Open 2FA Waiting
                  <Icon.ChevronRight size={12} {...ICON} />
                </Button>
              )
            }
          >
            {outcomes.needs_2fa} {outcomes.needs_2fa === 1 ? "carries" : "carry"} a cloud password
            nobody here holds — in <strong>2FA Waiting</strong>, with the reset queued. Telegram
            removes the password after seven days and the number comes back to Active Stock,
            re-verified, on its own.
          </Callout>
        )}

        {/* Saved at the cloud-password wall, never signed in (§240). Since todo.md §3 these land
            in 2FA Waiting without a dial — not Dead, which is where this text wrongly sent them
            until the 2026-10-08 audit. Unlike the recoverable gap right above, there is no way
            out from inside the app: a reset needs a signed-in session they never had, and
            starting one needs a fresh login code to the number, which the app cannot receive. */}
        {(scan?.twofa_wall ?? 0) > 0 && (
          <Callout
            tone="warn"
            compact
            className="mt-2.5"
            action={
              onOpenWall && (
                <Button size="sm" variant="ghost" onClick={onOpenWall}>
                  See these
                  <Icon.ChevronRight size={12} {...ICON} />
                </Button>
              )
            }
          >
            {scan?.twofa_wall} {scan?.twofa_wall === 1 ? "was" : "were"} saved at the
            cloud-password wall and never signed in — in <strong>2FA Waiting</strong>, marked{" "}
            <em>never signed in</em>, and not dialled. Unlike the recoverable gap above,{" "}
            {scan?.twofa_wall === 1 ? "it has" : "they have"} no way out from inside the app: a
            reset needs a signed-in session, and starting one needs a fresh login code to the
            number that the app cannot receive. Set {scan?.twofa_wall === 1 ? "it" : "them"} aside
            unless you can sign {scan?.twofa_wall === 1 ? "it" : "them"} in yourself. This is not a
            fault of the number.
          </Callout>
        )}

        {scan?.readiness && (
          <AdmissionVerdict scan={scan} onOpenAccounts={onOpenAccounts} />
        )}
      </div>
    </section>
  );
}

/**
 * The answer to "so can I sell any of these?".
 *
 * "31 imported ✅" is not that answer. Seven things have to be true at once before an account
 * can be sold, and each is recorded somewhere different; this counts every account against
 * the *first* one it fails, because counting them all would report the same 31 accounts under
 * four headings and hide that one fix clears them.
 */
function AdmissionVerdict({
  scan,
  onOpenAccounts,
}: {
  scan: ImportScan;
  onOpenAccounts?: () => void;
}) {
  const r = scan.readiness;
  if (!r) return null;
  const blockers = Object.entries(r.blockers).sort((a, b) => b[1] - a[1]);

  return (
    <div className="mt-3 rounded-[7px] border border-line bg-sunken px-3 py-2.5">
      <div className="flex flex-wrap items-baseline gap-x-2 text-base">
        <span className="font-semibold text-ink">
          {r.ready > 0 ? (
            <>
              <span className="font-mono tabular-nums text-good">{r.ready}</span> of {r.total} can be
              sold now
            </>
          ) : (
            <>None of the {r.total} can be sold yet</>
          )}
        </span>
        {r.ready > 0 && r.revenue_cents > 0 && (
          <span className="text-muted">worth {money(r.revenue_cents)} at today&rsquo;s best prices</span>
        )}
        {r.in_flight > 0 && <span className="text-faint">· {r.in_flight} already offered or sold</span>}
        {/* Not a blocker and not on the list below: Telegram refused these, or the operator
            parked them. Said here so *35 not verified yet — fix this first* is never again
            the panel's word for thirty-five numbers Telegram had just verified (§243). */}
        {(r.set_aside ?? 0) > 0 && (
          <span className="text-faint">· {r.set_aside} set aside — dead, banned or parked</span>
        )}
        {onOpenAccounts && (
          <Button size="sm" variant="link" className="ml-auto" onClick={onOpenAccounts}>
            Open these accounts
            <Icon.ChevronRight size={12} {...ICON} />
          </Button>
        )}
      </div>

      {blockers.length > 0 && (
        <div className="mt-2 flex flex-col gap-1">
          {blockers.map(([key, count], index) => (
            <div key={key} className="flex items-baseline gap-2 text-sm">
              <span className="w-[34px] shrink-0 text-right font-mono font-semibold tabular-nums text-warn">
                {count}
              </span>
              {/* Every key `services/readiness.py` can emit has a sentence in
                  `components/readiness.ts`. A missing one falls through to the raw column
                  name, which is how this report once read "3 other_sessions". */}
              <span className={cx("text-muted", !BLOCKER_SENTENCE[key] && "font-mono")}>
                {BLOCKER_SENTENCE[key] ?? key}
              </span>
              {/* Each account is counted once, against the first thing standing in its way — so
                  the top row is the single fix that unblocks the most stock. */}
              {index === 0 && blockers.length > 1 && (
                <span className="text-faint">— fix this first</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
