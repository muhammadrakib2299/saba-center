/**
 * The first run, as the installer it follows.
 *
 * `start.bat` has just downloaded, checked, installed and started everything; this screen is the
 * first thing the operator sees, and until 2026-11-09 it was one switch on a card. It is a
 * window of its own now — a rail of four steps on the left, the step on the right, Back and
 * Continue at the foot — the shape every Windows installer has taught people to read. Each step
 * is a few widgets, not a page of prose (the operator, 2026-11-09: *"keep them shortly and widget
 * type workflows"*): tiles with one fact each, a progress bar with one line under it, chips that
 * fill in as the work lands. Anything longer is a tooltip.
 *
 *  1. **Workstation** — what this PC already has, read live from
 *     `GET /system/permissions/workstation` every five seconds while it is shown.
 *  2. **Device access** — one switch for everything, a checkbox per group for anyone who wants
 *     less; the capabilities themselves are a hover away, never a list.
 *  3. **Verification** — the grant saved, each granted capability is tried once
 *     (`POST …/verify`). The bar rises while the server works and the chips take the last ten
 *     percent as they are revealed; Administrator-only capabilities offer the restart Windows can give.
 *  4. **Ready** — what was set up, the three things that come next, and the one button in.
 *
 * Everything is a token (D96): no colour, radius or motion of its own. Nothing here downloads or
 * installs; the screen says what the launchers did and will do.
 */

import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type DeviceInfo, type DeviceVerification, type Session, type Workstation } from "../../api/client";
import { BrandMark } from "../../components/brand";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Stepper } from "../../components/stepper";
import { stepState } from "../../components/stepperState";
import { useToast } from "../../components/toast";
import { Tooltip } from "../../components/tooltip";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  ErrorState,
  Pill,
  Progress,
  SkeletonText,
  Toggle,
  cx,
  problemOf,
} from "../../components/ui";
import { CAPABILITY_GROUPS, type CapabilityGroup } from "./permissionsData";
import {
  GROUP_CONSEQUENCE,
  SETUP_STEPS,
  STATE_LABEL,
  accessSummary,
  groupState,
  prevStep,
  progressWhileChecking,
  progressWhileRevealing,
  readinessRows,
  readinessSummary,
  revealedCount,
  stepIndex,
  verificationCounts,
  verificationSummary,
  withAll,
  withGroup,
  type ReadinessRow,
  type SetupStepKey,
  type Tone,
} from "./setupModel";

export interface FirstRunPermissionsScreenProps {
  session?: Session;
  onComplete: () => void;
}

const TITLE: Record<SetupStepKey, string> = {
  workstation: "This workstation",
  access: "Device access",
  verify: "Verifying",
  ready: "Ready",
};

const LEAD: Record<SetupStepKey, string> = {
  workstation: "What this PC already has",
  access: "What TG Sell may use here",
  verify: "Each capability, tried once",
  ready: "The app is yours",
};

const TOTAL = CAPABILITY_GROUPS.reduce((sum, group) => sum + group.items.length, 0);

/** How long the results take to walk onto the screen once they are in. */
const REVEAL_MS = 1400;

export function FirstRunPermissionsScreen({ session, onComplete }: FirstRunPermissionsScreenProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [step, setStep] = useState<SetupStepKey>("workstation");

  const permissions = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    staleTime: 60_000,
  });
  const workstation = useQuery({
    queryKey: ["workstation"],
    queryFn: api.getWorkstation,
    refetchInterval: step === "workstation" ? 5_000 : false,
  });

  /* The grant: whole groups, or everything. It follows what the server holds until it is moved. */
  const [granted, setGranted] = useState<Set<string>>(() => withAll(CAPABILITY_GROUPS, true));
  useEffect(() => {
    if (permissions.data) setGranted(new Set(permissions.data.granted_permissions));
  }, [permissions.data]);
  const access = accessSummary(granted, CAPABILITY_GROUPS);
  const [confirm, setConfirm] = useState<"none" | "partial" | "elevate" | null>(null);

  /* The verification run and its pacing. `now` ticks only while something on screen moves. */
  const [verification, setVerification] = useState<DeviceVerification | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [arrivedAt, setArrivedAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const ticking = step === "verify" && (arrivedAt === null || now - arrivedAt < REVEAL_MS + 200);
  useEffect(() => {
    if (!ticking) return;
    const id = window.setInterval(() => setNow(Date.now()), 80);
    return () => window.clearInterval(id);
  }, [ticking]);

  const verify = useMutation({
    mutationFn: api.verifyDevicePermissions,
    onMutate: () => {
      const at = Date.now();
      setVerification(null);
      setArrivedAt(null);
      setStartedAt(at);
      setNow(at);
      setStep("verify");
    },
    onSuccess: (data) => {
      queryClient.setQueryData(["device-permissions"], data);
      setVerification(data.last_verification ?? null);
      setArrivedAt(Date.now());
    },
    onError: (error) => toast.error("Could not check the capabilities", problemOf(error)?.detail),
  });

  const save = useMutation({
    mutationFn: () => api.saveDevicePermissions([...granted], access.all),
    onSuccess: (data) => {
      queryClient.setQueryData(["device-permissions"], data);
      if (data.granted_count > 0) verify.mutate();
      else {
        setVerification(null);
        setStep("ready");
      }
    },
    onError: (error) => toast.error("Could not save device access", problemOf(error)?.detail),
  });

  const elevate = useMutation({
    mutationFn: api.elevateDevicePermissions,
    onSuccess: (result) => {
      if (result.already_admin) toast.info("Already Administrator", "Verification checks again");
      else if (result.launched) toast.success("Restarting as Administrator");
      else if (result.cancelled || result.rc === 1223) toast.info("Restart cancelled");
      else toast.error("Windows refused the restart", `code ${result.rc ?? "unknown"}`);
    },
    onError: (error) => toast.error("Could not restart as Administrator", problemOf(error)?.detail),
  });

  const total = permissions.data?.total_count ?? TOTAL;
  const counts = verificationCounts(verification, total);
  const busy = save.isPending || verify.isPending;
  const elapsed = startedAt ? now - startedAt : 0;
  const revealed = arrivedAt ? revealedCount(total, now - arrivedAt, REVEAL_MS) : 0;
  const progress = verification
    ? progressWhileRevealing(revealed, total)
    : verify.isError
      ? 0
      : progressWhileChecking(elapsed);
  const revealDone = verification !== null && revealed >= total;
  const rows = workstation.data ? readinessRows(workstation.data) : [];
  const readiness = readinessSummary(rows);

  const statusLine: ReactNode = {
    workstation: workstation.data
      ? `${readiness.ready} of ${readiness.total} ready${readiness.toFetchMb ? ` · ${readiness.toFetchMb} MB to fetch` : ""}`
      : "Reading this PC",
    access: access.text,
    verify: verify.isPending
      ? "Checking"
      : verify.isError
        ? "The check did not finish"
        : revealDone
          ? verificationSummary(counts).text
          : "Reading the results",
    ready: access.none ? "Device access off" : "Device access saved",
  }[step];

  const continueLabel = {
    workstation: "Continue",
    access: access.none ? "Continue without access" : "Save and verify",
    verify: verify.isError ? "Check again" : "Continue",
    ready: "Open TG Sell",
  }[step];

  const continueDisabled =
    (step === "access" && (permissions.isLoading || permissions.isError)) ||
    (step === "verify" && (!revealDone || verify.isPending) && !verify.isError);

  const onContinue = () => {
    if (step === "workstation") setStep("access");
    else if (step === "access") {
      if (access.all) save.mutate();
      else setConfirm(access.none ? "none" : "partial");
    } else if (step === "verify") {
      if (verify.isError) verify.mutate();
      else setStep("ready");
    } else onComplete();
  };

  const onBack = () => {
    if (step === "ready") setStep(verification ? "verify" : "access");
    else if (step === "verify") setStep("access");
    else {
      const previous = prevStep(step);
      if (previous) setStep(previous);
    }
  };

  const needsElevation = verification?.needs_elevation ?? [];
  const canElevate = Boolean(permissions.data?.can_elevate);
  const groupsOff = CAPABILITY_GROUPS.filter((group) => groupState(granted, group) !== "on");

  return (
    <main className="flex h-full w-full items-center justify-center overflow-y-auto bg-app p-4 text-ink sm:p-6">
      <div className="grid w-full max-w-[920px] overflow-hidden rounded-float border border-line bg-surface shadow-pop md:h-[min(720px,calc(100vh-3rem))] md:grid-cols-[248px_1fr]">
        <SetupRail step={step} version={workstation.data?.app.version} device={workstation.data?.device} />

        <section className="flex min-h-[520px] min-w-0 flex-col md:min-h-0" aria-labelledby="setup-title">
          <header className="border-b border-line px-5 py-4 sm:px-6">
            <div className="mb-3 md:hidden">
              <Stepper steps={SETUP_STEPS.map((item) => ({ label: item.label }))} current={stepIndex(step)} size="sm" />
            </div>
            <div className="flex items-end justify-between gap-3">
              <div className="min-w-0">
                <h1 id="setup-title" className="text-xl font-semibold leading-tight text-ink">
                  {TITLE[step]}
                </h1>
                <p className="mt-0.5 text-sm text-muted">{LEAD[step]}</p>
              </div>
              <span className="shrink-0 font-mono text-xs text-faint">
                {stepIndex(step) + 1} / {SETUP_STEPS.length}
              </span>
            </div>
          </header>

          <div className="scroll-area min-h-0 flex-1 px-5 py-4 sm:px-6">
            {step === "workstation" && (
              <WorkstationStep
                workstation={workstation.data}
                rows={rows}
                readiness={readiness}
                loading={workstation.isLoading}
                error={workstation.isError ? workstation.error : null}
                onRetry={() => void workstation.refetch()}
              />
            )}
            {step === "access" && (
              <AccessStep
                granted={granted}
                onChange={setGranted}
                loading={permissions.isLoading}
                error={permissions.isError ? permissions.error : null}
                onRetry={() => void permissions.refetch()}
              />
            )}
            {step === "verify" && (
              <VerifyStep
                checking={verify.isPending}
                error={verify.isError ? verify.error : null}
                onRetry={() => verify.mutate()}
                progress={progress}
                verification={verification}
                revealed={revealed}
                counts={counts}
                total={total}
                needsElevation={needsElevation}
                canElevate={canElevate}
                elevating={elevate.isPending}
                onElevate={() => setConfirm("elevate")}
              />
            )}
            {step === "ready" && (
              <ReadyStep none={access.none} counts={counts} verification={verification} session={session} />
            )}
          </div>

          <footer className="flex items-center justify-between gap-3 border-t border-line bg-sunken px-5 py-3 sm:px-6">
            <span className="min-w-0 truncate text-xs text-muted" aria-live="polite">
              {statusLine}
            </span>
            <div className="flex shrink-0 items-center gap-2">
              {step !== "workstation" && (
                <Button variant="ghost" onClick={onBack} disabled={busy}>
                  Back
                </Button>
              )}
              <Button
                variant="primary"
                size="lg"
                onClick={onContinue}
                loading={busy}
                disabled={continueDisabled}
                title={step === "verify" && !revealDone && !verify.isError ? "Waits for the check to finish" : undefined}
              >
                {step === "ready" && <Icon.Rocket {...ICON} />}
                {continueLabel}
              </Button>
            </div>
          </footer>
        </section>
      </div>

      {(confirm === "none" || confirm === "partial") && (
        <ConfirmDialog
          title={confirm === "none" ? "Continue without device access?" : "Continue with less?"}
          tone="danger"
          body={
            confirm === "none"
              ? "TG Lab, imports, the tunnel and the window controls stop until it is turned on in My account → Device access."
              : `Off: ${groupsOff.map((group) => group.name).join(", ")}. ${groupsOff.map((group) => GROUP_CONSEQUENCE[group.name]).join("; ")} stop.`
          }
          confirmLabel={confirm === "none" ? "Continue without it" : "Continue with less"}
          cancelLabel="Go back"
          loading={save.isPending}
          onConfirm={() => save.mutate(undefined, { onSettled: () => setConfirm(null) })}
          onCancel={() => setConfirm(null)}
        />
      )}
      {confirm === "elevate" && (
        <ConfirmDialog
          title="Restart as Administrator?"
          body="Windows asks once; this window closes when the elevated copy takes over."
          confirmLabel="Restart"
          loading={elevate.isPending}
          onConfirm={() => elevate.mutate(undefined, { onSettled: () => setConfirm(null) })}
          onCancel={() => setConfirm(null)}
        />
      )}
    </main>
  );
}

/* ====================================================================== the rail */

function SetupRail({ step, version, device }: { step: SetupStepKey; version?: string; device?: DeviceInfo }) {
  const current = stepIndex(step);
  return (
    <aside className="hidden flex-col justify-between bg-rail px-5 py-6 text-rail-ink md:flex">
      <div>
        <div className="flex items-center gap-2.5">
          <BrandMark size={28} />
          <div className="min-w-0">
            <p className="truncate text-base font-semibold text-rail-ink">TG Sell Automations</p>
            <p className="text-xs text-rail-muted">Setup{version ? ` · v${version}` : ""}</p>
          </div>
        </div>
        <ol className="mt-8 space-y-1">
          {SETUP_STEPS.map((item, index) => {
            const state = stepState(index, current);
            return (
              <li
                key={item.key}
                aria-current={state === "active" ? "step" : undefined}
                className={cx(
                  "motion-base flex items-start gap-3 rounded-control px-2 py-2",
                  state === "active" && "bg-rail-raised",
                )}
              >
                <span
                  className={cx(
                    "mt-px flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full border font-mono text-xs font-semibold",
                    state === "done" && "border-rail-accent text-rail-accent",
                    state === "active" && "border-rail-ink text-rail-ink",
                    state === "todo" && "border-rail-line text-rail-muted",
                  )}
                >
                  {state === "done" ? <Icon.Check size={12} {...ICON} strokeWidth={2.5} /> : index + 1}
                </span>
                <span className="min-w-0">
                  <span
                    className={cx(
                      "block text-sm",
                      state === "todo" ? "text-rail-muted" : "text-rail-ink",
                      state === "active" && "font-medium",
                    )}
                  >
                    {item.label}
                  </span>
                  <span className="block truncate text-xs text-rail-muted">{item.hint}</span>
                </span>
              </li>
            );
          })}
        </ol>
      </div>
      <p className="truncate font-mono text-2xs text-rail-muted">
        {device ? `${device.machine} · ${device.status}` : " "}
      </p>
    </aside>
  );
}

/* ================================================================== widgets */

/** A count that matters, large. */
function CountTile({ label, value, tone, pending }: { label: string; value: number; tone: Tone; pending: boolean }) {
  const ink = { good: "text-good", warn: "text-warn", bad: "text-bad", neutral: "text-ink", accent: "text-accent" }[tone];
  return (
    <div className="rounded-panel border border-line px-3 py-2">
      <p className="text-xs text-faint">{label}</p>
      <p className={cx("font-mono text-lg font-semibold", pending ? "text-faint" : ink)}>{pending ? "—" : value}</p>
    </div>
  );
}

/** A bar with one line over it: what is happening on the left, the figure on the right. */
function ProgressWidget({ icon, text, figure, value, tone }: { icon: ReactNode; text: string; figure: string; value: number; tone: "accent" | "good" | "warn" }) {
  return (
    <section className="rounded-panel border border-line px-4 py-3" aria-label={text}>
      <div className="flex items-center justify-between gap-3">
        <p className="flex min-w-0 items-center gap-2 text-sm text-ink" aria-live="polite">
          <span className="shrink-0 [&_svg]:size-3.5">{icon}</span>
          <span className="truncate">{text}</span>
        </p>
        <span className="shrink-0 font-mono text-xs text-muted">{figure}</span>
      </div>
      <Progress value={value} max={100} tone={tone} className="mt-2" />
    </section>
  );
}

/** A small chip: an icon for the state, a name, nothing else. The tooltip says the rest. */
function Chip({ icon, label, tip, dim }: { icon: ReactNode; label: string; tip: string; dim?: boolean }) {
  return (
    <Tooltip tip={tip}>
      <span
        className={cx(
          "motion-base flex min-w-0 items-center gap-1.5 rounded-control border border-line px-2 py-1 text-xs",
          dim ? "text-faint" : "text-ink",
        )}
      >
        <span className="shrink-0 [&_svg]:size-3.5">{icon}</span>
        <span className="truncate">{label}</span>
      </span>
    </Tooltip>
  );
}

/* ================================================================== step 1 */

function readinessIcon(state: ReadinessRow["state"]) {
  if (state === "ready") return <Icon.Ok {...ICON} className="text-good" />;
  if (state === "pending") return <Icon.Spinner {...ICON} className="animate-spin text-accent" />;
  if (state === "failed") return <Icon.Fail {...ICON} className="text-bad" />;
  if (state === "missing") return <Icon.Download {...ICON} className="text-warn" />;
  return <Icon.Pending {...ICON} className="text-faint" />;
}

function WorkstationStep({
  workstation,
  rows,
  readiness,
  loading,
  error,
  onRetry,
}: {
  workstation?: Workstation;
  rows: ReadinessRow[];
  readiness: ReturnType<typeof readinessSummary>;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  if (loading) return <SkeletonText lines={6} />;
  if (error || !workstation) return <ErrorState error={error} onRetry={onRetry} />;
  const pct = readiness.total ? Math.round((readiness.ready / readiness.total) * 100) : 100;
  const tone = readiness.pending ? "accent" : readiness.ready === readiness.total ? "good" : "warn";
  return (
    <div className="flex flex-col gap-4">
      <ProgressWidget
        icon={readiness.pending ? <Icon.Spinner {...ICON} className="animate-spin text-accent" /> : <Icon.ListChecks {...ICON} className="text-faint" />}
        text={readiness.pending ? "Setting up" : readiness.ready === readiness.total ? "Everything is in place" : "Still to fetch on the next start"}
        figure={`${readiness.ready} / ${readiness.total} · ${pct}%`}
        value={pct}
        tone={tone}
      />

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {rows.map((row) => (
          <Chip key={row.key} icon={readinessIcon(row.state)} label={`${row.label} · ${row.pill}`} tip={row.detail} dim={row.state === "optional"} />
        ))}
      </div>
    </div>
  );
}

/* ================================================================== step 2 */

const GROUP_ICON: Record<string, ReactNode> = {
  "System & OS": <Icon.Monitor {...ICON} />,
  "Files & Data": <Icon.Archive {...ICON} />,
  "Network & Browser": <Icon.Globe {...ICON} />,
  "Devices & Approval": <Icon.Fingerprint {...ICON} />,
};

function GroupTile({
  group,
  granted,
  onChange,
}: {
  group: CapabilityGroup;
  granted: ReadonlySet<string>;
  onChange: (next: Set<string>) => void;
}) {
  const state = groupState(granted, group);
  const sensitive = group.items.filter((capability) => capability.sensitive).length;
  const names = group.items.map((capability) => capability.name).join(" · ");
  return (
    <Tooltip tip={names}>
      <div
        className={cx(
          "motion-base flex items-center gap-3 rounded-panel border px-3 py-2.5",
          state === "off" ? "border-line bg-sunken" : "border-accent-line bg-surface",
        )}
      >
        <span
          className={cx(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-control [&_svg]:size-4",
            state === "off" ? "bg-surface text-faint" : "bg-accent-soft text-accent",
          )}
        >
          {GROUP_ICON[group.name]}
        </span>
        <div className="min-w-0 flex-1">
          <Checkbox
            checked={state === "on"}
            indeterminate={state === "partial"}
            onChange={(next) => onChange(withGroup(granted, group, next))}
            label={<span className="text-sm font-medium text-ink">{group.name}</span>}
            description={
              <span className="block text-xs text-muted">
                {group.items.length} capabilities · {sensitive} sensitive
              </span>
            }
          />
        </div>
      </div>
    </Tooltip>
  );
}

function AccessStep({
  granted,
  onChange,
  loading,
  error,
  onRetry,
}: {
  granted: Set<string>;
  onChange: (next: Set<string>) => void;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  if (loading) return <SkeletonText lines={5} />;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  const access = accessSummary(granted, CAPABILITY_GROUPS);
  const off = CAPABILITY_GROUPS.filter((group) => groupState(granted, group) !== "on");
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-sunken px-4 py-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent">
            <Icon.ShieldCheck size={18} {...ICON} />
          </span>
          <div className="min-w-0">
            <p className="text-base font-semibold text-ink">Allow all device access</p>
            <Tooltip tip="A local allow-list for this app's own capabilities. It grants no Windows Administrator rights and changes no system setting.">
              <p className="truncate text-xs text-muted">Local allow-list · no Windows rights</p>
            </Tooltip>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          <Pill
            value={access.all ? "All on" : access.none ? "Off" : "Partial"}
            kind="plain"
            size="sm"
            tone={access.all ? "good" : access.none ? "neutral" : "warn"}
            dot
          />
          <Toggle checked={access.all} onChange={(next) => onChange(withAll(CAPABILITY_GROUPS, next))} label="Allow all device access" />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        {CAPABILITY_GROUPS.map((group) => (
          <GroupTile key={group.name} group={group} granted={granted} onChange={onChange} />
        ))}
      </div>

      {!access.all && (
        <Callout tone="warn" compact>
          {access.none ? "Nothing works without it; turn it on later in My account" : `Off: ${off.map((group) => group.name).join(", ")}`}
        </Callout>
      )}
    </div>
  );
}

/* ================================================================== step 3 */

function VerifyStep({
  checking,
  error,
  onRetry,
  progress,
  verification,
  revealed,
  counts,
  total,
  needsElevation,
  canElevate,
  elevating,
  onElevate,
}: {
  checking: boolean;
  error: unknown;
  onRetry: () => void;
  progress: number;
  verification: DeviceVerification | null;
  revealed: number;
  counts: ReturnType<typeof verificationCounts>;
  total: number;
  needsElevation: string[];
  canElevate: boolean;
  elevating: boolean;
  onElevate: () => void;
}) {
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  const done = verification !== null && revealed >= total;
  const summary = verificationSummary(counts);
  const barTone = done ? (summary.tone === "good" ? "good" : "warn") : "accent";
  let index = -1;
  return (
    <div className="flex flex-col gap-4">
      <ProgressWidget
        icon={
          done ? (
            <Icon.Ok {...ICON} className={summary.tone === "good" ? "text-good" : "text-warn"} />
          ) : (
            <Icon.Spinner {...ICON} className="animate-spin text-accent" />
          )
        }
        text={checking ? "Trying each capability" : done ? summary.text : "Reading the results"}
        figure={`${progress}%`}
        value={progress}
        tone={barTone}
      />

      <div className="grid grid-cols-3 gap-3">
        <CountTile label="Verified" value={counts.verified} tone="good" pending={!done} />
        <CountTile label="Needs admin" value={counts.needsAdmin} tone={counts.needsAdmin ? "warn" : "neutral"} pending={!done} />
        <CountTile label="Not available" value={counts.unavailable} tone={counts.unavailable ? "warn" : "neutral"} pending={!done} />
      </div>

      {done && needsElevation.length > 0 && (
        <Callout
          tone="warn"
          compact
          action={
            canElevate ? (
              <Button size="sm" loading={elevating} onClick={onElevate}>
                <Icon.Unlock {...ICON} />
                Restart as Administrator
              </Button>
            ) : undefined
          }
        >
          {needsElevation.length} need{needsElevation.length === 1 ? "s" : ""} Administrator
        </Callout>
      )}

      <div className="flex flex-col gap-3">
        {CAPABILITY_GROUPS.map((group) => (
          <section key={group.name} aria-label={group.name}>
            <p className="mb-1.5 flex items-center gap-1.5 text-xs text-faint">
              <span className="[&_svg]:size-3">{GROUP_ICON[group.name]}</span>
              {group.name}
            </p>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {group.items.map((capability) => {
                index += 1;
                const shown = verification !== null && index < revealed;
                const result = shown ? verification?.results?.[capability.name] : undefined;
                const label = result ? STATE_LABEL[result.state].label : "Checking";
                const icon = !result ? (
                  <Icon.Spinner {...ICON} className="animate-spin text-faint" />
                ) : result.state === "verified" ? (
                  <Icon.Ok {...ICON} className="text-good" />
                ) : result.state === "not_granted" ? (
                  <Icon.Pending {...ICON} className="text-faint" />
                ) : (
                  <Icon.Alert {...ICON} className="text-warn" />
                );
                return (
                  <Chip
                    key={capability.id}
                    icon={icon}
                    label={capability.name}
                    tip={`${label} · ${result?.detail ?? capability.desc}`}
                    dim={!result || result.state === "not_granted"}
                  />
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

/* ================================================================== step 4 */

function ReadyStep({
  none,
  counts,
  verification,
  session,
}: {
  none: boolean;
  counts: ReturnType<typeof verificationCounts>;
  verification: DeviceVerification | null;
  session?: Session;
}) {
  const summary = verificationSummary(counts);
  const firstPerson = !(session?.users_exist ?? false);
  const tone = none ? "neutral" : verification && summary.tone !== "good" ? "warn" : "good";
  const next = [
    { icon: <Icon.Account {...ICON} />, title: firstPerson ? "Create your owner account" : "Sign in" },
    { icon: <Icon.Profile {...ICON} />, title: "Connect a Telegram account" },
    { icon: <Icon.Imports {...ICON} />, title: "Import your first folder" },
  ];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3 rounded-panel border border-line bg-sunken px-4 py-3">
        <span
          className={cx(
            "flex h-10 w-10 shrink-0 items-center justify-center rounded-control [&_svg]:size-5",
            tone === "good" ? "bg-good-soft text-good" : tone === "warn" ? "bg-warn-soft text-warn" : "bg-neutral-soft text-neutral",
          )}
        >
          {tone === "neutral" ? <Icon.Insecure {...ICON} /> : <Icon.ShieldCheck {...ICON} />}
        </span>
        <div className="min-w-0">
          <p className="text-base font-semibold text-ink">{none ? "Device access is off" : "Device access is on"}</p>
          <p className="truncate text-xs text-muted">
            {none ? "Turn it on later in My account → Device access" : verification ? summary.text : "Checked later from My account → Device access"}
          </p>
        </div>
      </div>

      <div>
        <p className="mb-2 text-xs text-faint">Next</p>
        <div className="grid gap-3 sm:grid-cols-3">
          {next.map((item, index) => (
            <div key={item.title} className="flex items-center gap-2.5 rounded-panel border border-line px-3 py-2.5">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-sunken font-mono text-xs font-semibold text-muted">
                {index + 1}
              </span>
              <span className="shrink-0 text-faint [&_svg]:size-4">{item.icon}</span>
              <span className="truncate text-sm text-ink">{item.title}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
