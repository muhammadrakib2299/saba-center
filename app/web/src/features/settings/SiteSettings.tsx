/**
 * Site Settings — safety, security and backup on one page.
 *
 * These were three tabs. Separating them was a filing decision, not a usability one: the
 * three questions an operator actually arrives with — *is the guard on*, *is the door
 * locked*, *is there a copy* — are one question about whether this machine is in a state
 * worth trusting, and answering it meant visiting three screens and remembering what the
 * other two said. Now it is one column of cards, and the answer is legible without a click.
 *
 * The other half of the change is that the settings are *settings* now. Everything here used
 * to be read once at startup from `.env`, so changing safe mode meant editing a file on the
 * machine and restarting the app — which is exactly why, as `docs/env.md` puts it, "the
 * machine that sold something last week is still unguarded today". Each control below writes
 * through `PUT /settings/{key}` into the `settings` table, and `.env` becomes what it should
 * always have been: the initial value, not the running one.
 *
 * Two rules the UI keeps because the backend cannot keep them alone:
 *
 * * **Nothing secret is here.** The server only defines non-secret keys, so the kookeey pair
 *   and the passphrase cannot appear even by accident. This page shows the *name* of the
 *   environment variable behind each setting, never a value it did not receive.
 * * **A switch that lies is worse than no switch.** Every control is saved before it settles:
 *   the toggle moves, says "Saving", and either says "Saved" or moves back and explains why.
 *   There is no state here that exists only in the browser.
 */

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { SiteSetting, TwoFactorSetup } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  ErrorState,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonText,
  Toggle,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";

/* ============================================================== the page shell */

export function SiteSettingsTab({
  onBackup,
  backupPending,
}: {
  onBackup: () => void;
  backupPending: boolean;
}) {
  const settings = useQuery({ queryKey: ["site-settings"], queryFn: api.siteSettings });
  const rows = settings.data ?? [];
  const find = (key: string) => rows.find((row) => row.key === key);

  if (settings.error) {
    return <ErrorState error={settings.error} onRetry={() => settings.refetch()} />;
  }

  return (
    <div className="space-y-3">
      <SafetySection
        setting={find("safe_mode")}
        delay={find("otp_submit_delay_seconds")}
        stale={find("verification_stale_days")}
        loading={settings.isLoading}
      />
      <SecuritySection ttl={find("session_ttl_minutes")} loading={settings.isLoading} />
      <BackupSection
        daily={find("backup_daily_enabled")}
        keep={find("backup_keep")}
        retention={find("retention_days")}
        loading={settings.isLoading}
        onBackup={onBackup}
        backupPending={backupPending}
      />
    </div>
  );
}

/** A section heading with its own rule, so three cards read as three subjects. */
function SectionTitle({
  icon,
  title,
  hint,
}: {
  icon: React.ReactNode;
  title: string;
  hint: string;
}) {
  return (
    <div className="mb-2.5 flex items-baseline gap-2">
      <span className="translate-y-[2px] text-muted">{icon}</span>
      <h2 className="text-[13px] font-semibold tracking-tight text-ink">{title}</h2>
      <span className="min-w-0 flex-1 truncate text-[11.5px] text-faint">{hint}</span>
    </div>
  );
}

/* ==================================================================== saving */

/**
 * One mutation for every control on the page, with the optimistic update and the rollback.
 *
 * Optimistic because a switch that waits for a round-trip before it moves feels broken; the
 * rollback because a switch that moved and did *not* save is a lie. `flash` is what turns
 * "Saving" into "Saved" for a moment and then back to nothing.
 */
function useSaveSetting() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [flash, setFlash] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const mutation = useMutation({
    mutationFn: ({ key, value }: { key: string; value: boolean | number }) =>
      api.updateSetting(key, value),
    onMutate: async ({ key, value }) => {
      await queryClient.cancelQueries({ queryKey: ["site-settings"] });
      const previous = queryClient.getQueryData<SiteSetting[]>(["site-settings"]);
      queryClient.setQueryData<SiteSetting[]>(["site-settings"], (old) =>
        old?.map((row) => (row.key === key ? { ...row, value, source: "database" } : row)),
      );
      return { previous };
    },
    onError: (error, _variables, context) => {
      // Put the old value back. The control is driven from this cache, so this is the whole
      // rollback: the switch moves back on its own.
      if (context?.previous) queryClient.setQueryData(["site-settings"], context.previous);
      toast.error("That did not save", problemOf(error)?.detail);
    },
    onSuccess: (row) => {
      setFlash(row.key);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setFlash(null), 1800);
      // Everything that reads one of these values afresh.
      queryClient.invalidateQueries({ queryKey: ["site-settings"] });
      queryClient.invalidateQueries({ queryKey: ["health"] });
      queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });

  return { mutation, flash };
}

/** "Saving" / "Saved" / where this value came from — one line under every control. */
function SaveState({
  setting,
  saving,
  saved,
}: {
  setting: SiteSetting;
  saving: boolean;
  saved: boolean;
}) {
  if (saving) {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] text-muted">
        <Icon.Spinner size={10} {...ICON} className="animate-spin" />
        Saving…
      </span>
    );
  }
  if (saved) {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] text-good">
        <Icon.Check size={10} strokeWidth={3} />
        Saved
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-faint">
      <code className="rounded bg-sunken px-1 font-mono text-[10.5px]">{setting.env_var}</code>
      {setting.source === "database" ? (
        <>
          <span aria-hidden="true">·</span>
          <span>
            set here{setting.updated_at ? " " : ""}
            {setting.updated_at && <RelativeTime value={setting.updated_at} />}
          </span>
        </>
      ) : (
        <>
          <span aria-hidden="true">·</span>
          <span>from the environment</span>
        </>
      )}
    </span>
  );
}

/* ================================================================== controls */

/** A switch setting: label, why it exists, and the switch. Confirms before removing a guard. */
function SettingSwitch({
  setting,
  loading,
  emphasis,
}: {
  setting: SiteSetting | undefined;
  loading?: boolean;
  /** The safety guard gets the banner treatment; everything else is a quiet row. */
  emphasis?: boolean;
}) {
  const { mutation, flash } = useSaveSetting();
  const [confirming, setConfirming] = useState(false);

  if (loading || !setting) return <SkeletonText lines={2} />;

  const on = setting.value === true;
  const saving = mutation.isPending && mutation.variables?.key === setting.key;
  const apply = (next: boolean) => {
    if (!next && setting.danger_off) setConfirming(true);
    else mutation.mutate({ key: setting.key, value: next });
  };

  const control = (
    <Toggle
      checked={on}
      onChange={apply}
      pending={saving}
      label={setting.label}
      size={emphasis ? "md" : "sm"}
    />
  );

  return (
    <>
      {emphasis ? (
        <div
          className={cx(
            "flex items-start gap-3 rounded-[7px] px-3.5 py-3 transition-colors",
            on ? "bg-good-soft" : "bg-bad-soft",
          )}
        >
          <span className={cx("mt-px shrink-0", on ? "text-good" : "text-bad")}>
            {on ? <Icon.Secure size={17} {...ICON} /> : <Icon.Insecure size={17} {...ICON} />}
          </span>
          <div className="min-w-0 flex-1">
            <p
              className={cx(
                "flex items-center gap-2 text-[13px] font-semibold",
                on ? "text-good" : "text-bad",
              )}
            >
              {setting.label} is {on ? "ON" : "OFF"}
              <Pill kind="plain" tone={on ? "good" : "bad"} value={on ? "Active" : "Inactive"} />
            </p>
            <p
              className={cx(
                "mt-1 text-[11.5px] leading-relaxed",
                on ? "text-good" : "text-bad",
              )}
            >
              {on
                ? setting.description
                : "The guard is off for everything, and every sale is irreversible. Turn it back on unless a run needs it down right now."}
            </p>
            <div className="mt-2">
              <SaveState setting={setting} saving={saving} saved={flash === setting.key} />
            </div>
          </div>
          <div className="shrink-0 pt-0.5">{control}</div>
        </div>
      ) : (
        <div className="flex items-start gap-3 py-2.5">
          <div className="min-w-0 flex-1">
            <p className="text-[12.5px] font-medium text-ink">{setting.label}</p>
            <p className="mt-0.5 text-[11.5px] leading-relaxed text-muted">
              {setting.description}
            </p>
            <div className="mt-1.5">
              <SaveState setting={setting} saving={saving} saved={flash === setting.key} />
            </div>
          </div>
          <div className="shrink-0 pt-0.5">{control}</div>
        </div>
      )}

      {confirming && (
        <ConfirmDialog
          title={`Turn ${setting.label.toLowerCase()} off?`}
          tone="danger"
          icon={<Icon.Insecure size={16} {...ICON} />}
          body={
            <>
              {setting.key === "safe_mode" ? (
                <>
                  Nothing will stand between a mistake and an account being signed out. Selling
                  does <strong>not</strong> need this off — a sale you confirm already opens the
                  door for its own accounts, one at a time.
                  <span className="mt-2 block text-muted">
                    This is recorded in the audit log, and it stays off until you turn it back
                    on here.
                  </span>
                </>
              ) : (
                <>
                  {setting.description}
                  <span className="mt-2 block text-muted">
                    This is recorded in the audit log.
                  </span>
                </>
              )}
            </>
          }
          confirmLabel={`Turn it off`}
          cancelLabel="Keep it on"
          loading={saving}
          onConfirm={() => {
            mutation.mutate(
              { key: setting.key, value: false },
              { onSettled: () => setConfirming(false) },
            );
          }}
          onCancel={() => setConfirming(false)}
        />
      )}
    </>
  );
}

/**
 * A number setting. Typed, then saved — deliberately not on every keystroke.
 *
 * The bounds come from the server's own definition rather than being repeated here, so the
 * field cannot drift from what the API will accept. It still validates on the server; this
 * only saves the operator a round-trip to be told 0 is not a number of backups.
 */
function SettingNumber({ setting, loading }: { setting: SiteSetting | undefined; loading?: boolean }) {
  const { mutation, flash } = useSaveSetting();
  const [draft, setDraft] = useState<string | null>(null);

  if (loading || !setting) return <SkeletonText lines={2} />;

  const saving = mutation.isPending && mutation.variables?.key === setting.key;
  const shown = draft ?? String(setting.value);
  const parsed = Number(shown);
  const bad =
    shown.trim() === "" ||
    Number.isNaN(parsed) ||
    (setting.minimum !== null && parsed < setting.minimum) ||
    (setting.maximum !== null && parsed > setting.maximum);
  const dirty = draft !== null && parsed !== Number(setting.value);

  const commit = () => {
    if (bad || !dirty) return;
    mutation.mutate(
      { key: setting.key, value: parsed },
      { onSuccess: () => setDraft(null) },
    );
  };

  return (
    <div className="flex items-start gap-3 py-2.5">
      <div className="min-w-0 flex-1">
        <p className="text-[12.5px] font-medium text-ink">{setting.label}</p>
        <p className="mt-0.5 text-[11.5px] leading-relaxed text-muted">{setting.description}</p>
        <div className="mt-1.5">
          <SaveState setting={setting} saving={saving} saved={flash === setting.key} />
        </div>
      </div>

      <form
        className="flex shrink-0 items-center gap-1.5"
        onSubmit={(event) => {
          event.preventDefault();
          commit();
        }}
      >
        <input
          type="number"
          inputMode="decimal"
          aria-label={setting.label}
          aria-invalid={bad || undefined}
          step={setting.kind === "float" ? "0.5" : "1"}
          min={setting.minimum ?? undefined}
          max={setting.maximum ?? undefined}
          disabled={saving}
          value={shown}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => {
            if (!dirty) setDraft(null);
          }}
          className={cx(
            inputClass,
            "w-[74px] text-right font-mono tabular-nums",
            bad && "border-bad text-bad",
          )}
        />
        {setting.unit && (
          <span className="w-[52px] shrink-0 text-[11px] leading-tight text-faint">
            {setting.unit}
          </span>
        )}
        <Button
          type="submit"
          size="sm"
          variant={dirty && !bad ? "primary" : "ghost"}
          disabled={!dirty || bad}
          loading={saving}
        >
          Save
        </Button>
      </form>
    </div>
  );
}

/** Hairline between stacked setting rows. */
function Divider() {
  return <div className="border-t border-line" />;
}

/* ==================================================================== safety */

function SafetySection({
  setting,
  delay,
  stale,
  loading,
}: {
  setting: SiteSetting | undefined;
  delay: SiteSetting | undefined;
  stale: SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Secure size={13} {...ICON} />}
        title="Safety"
        hint="what stands between a mistake and an account that cannot be got back"
      />
      <Panel rise={1} tourId="settings-safety">
        <SettingSwitch setting={setting} loading={loading} emphasis />
        <div className="mt-1">
          <Divider />
          <SettingNumber setting={delay} loading={loading} />
          <Divider />
          <SettingNumber setting={stale} loading={loading} />
        </div>
      </Panel>
    </section>
  );
}

/* ================================================================== security */

function SecuritySection({ ttl, loading }: { ttl: SiteSetting | undefined; loading: boolean }) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Lock size={13} {...ICON} />}
        title="Security"
        hint="who can open this app, and for how long"
      />
      <div className="grid gap-3 lg:grid-cols-2">
        <TwoFactorCard />
        <Panel title="Session" icon={<Icon.Clock size={13} {...ICON} />} rise={2}>
          <SettingNumber setting={ttl} loading={loading} />
          <Divider />
          <p className="mt-2.5 flex items-start gap-1.5 text-[11.5px] leading-relaxed text-muted">
            <Icon.Info size={12} {...ICON} className="mt-px shrink-0" />
            The passphrase and the kookeey credentials are not settings and never appear on
            this page. They live in <code className="rounded bg-sunken px-1 font-mono">.env</code>{" "}
            and in this machine's keyring, where the app can read them and the browser cannot.
          </p>
        </Panel>
      </div>
    </section>
  );
}

/**
 * Two-factor authentication. Unchanged behaviour, moved here from its own tab.
 *
 * It was already dynamic — enrolment has always lived in the `settings` table — which is why
 * nothing about the flow needed rewriting to fit a page of settings that now all behave the
 * same way.
 */
function TwoFactorCard() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["twofa"], queryFn: api.twofaStatus });
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null);
  const [code, setCode] = useState("");
  const [confirmDisable, setConfirmDisable] = useState(false);

  const begin = useMutation({
    mutationFn: () => api.twofaSetup(),
    onSuccess: (result) => {
      setCode("");
      setSetup(result);
    },
    onError: (error) => toast.error("Could not start setup", problemOf(error)?.detail),
  });
  const confirm = useMutation({
    mutationFn: () => api.twofaConfirm(setup!.pending_id, code.trim()),
    onSuccess: () => {
      toast.success("Two-factor is on", "You will be asked for a code the next time you unlock.");
      setSetup(null);
      setCode("");
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (error) => toast.error("That code did not match", problemOf(error)?.detail),
  });
  const disable = useMutation({
    mutationFn: () => api.twofaDisable(),
    onSuccess: () => {
      toast.success("Two-factor is off", "Unlock is back to the passphrase alone.");
      setConfirmDisable(false);
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (error) => toast.error("Could not turn it off", problemOf(error)?.detail),
  });

  const enrolled = status.data?.enrolled;

  return (
    <Panel title="Two-factor authentication" icon={<Icon.Lock size={13} {...ICON} />} rise={1}>
      <p className="text-[12px] leading-relaxed text-muted">
        A second step after your passphrase: a 6-digit code from an authenticator app (Google
        Authenticator, Authy, 1Password). Someone who learns your passphrase still cannot open
        the app without your phone.
      </p>

      {status.isLoading ? (
        <SkeletonText lines={3} />
      ) : enrolled && !setup ? (
        <div className="mt-3 flex items-center gap-2.5 rounded-[7px] bg-good-soft px-3.5 py-3">
          <Icon.Check size={16} {...ICON} className="shrink-0 text-good" />
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[13px] font-semibold text-good">
              On <Pill kind="plain" tone="good" value="Active" />
            </p>
            <p className="text-[11.5px] text-muted">
              {status.data?.recovery_codes_left ?? "—"} recovery code
              {status.data?.recovery_codes_left === 1 ? "" : "s"} left.
            </p>
          </div>
          <Button variant="ghost" onClick={() => setConfirmDisable(true)}>
            Turn off
          </Button>
        </div>
      ) : setup ? (
        <Enrolling
          setup={setup}
          code={code}
          onCode={setCode}
          confirming={confirm.isPending}
          onConfirm={() => confirm.mutate()}
          onCancel={() => setSetup(null)}
        />
      ) : (
        <div className="mt-3 flex items-center gap-2.5 rounded-[7px] bg-warn-soft px-3.5 py-3">
          <Icon.Alert size={16} {...ICON} className="shrink-0 text-warn" />
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[13px] font-semibold text-warn">
              Off <Pill kind="plain" tone="warn" value="Inactive" />
            </p>
            <p className="text-[11.5px] text-muted">The passphrase alone opens this app.</p>
          </div>
          <Button variant="primary" loading={begin.isPending} onClick={() => begin.mutate()}>
            <Icon.Lock size={12} {...ICON} />
            Set up
          </Button>
        </div>
      )}

      {confirmDisable && (
        <ConfirmDialog
          title="Turn off two-factor?"
          tone="danger"
          icon={<Icon.Lock size={16} {...ICON} />}
          body="Unlocking will go back to the passphrase alone. You can set it up again at any time."
          confirmLabel="Turn off"
          cancelLabel="Keep it on"
          loading={disable.isPending}
          onConfirm={() => disable.mutate()}
          onCancel={() => setConfirmDisable(false)}
        />
      )}
    </Panel>
  );
}

/* ==================================================================== backup */

function BackupSection({
  daily,
  keep,
  retention,
  loading,
  onBackup,
  backupPending,
}: {
  daily: SiteSetting | undefined;
  keep: SiteSetting | undefined;
  retention: SiteSetting | undefined;
  loading: boolean;
  onBackup: () => void;
  backupPending: boolean;
}) {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const backupJob = (jobs.data ?? []).find((job) => job.kind === "backup");

  return (
    <section>
      <SectionTitle
        icon={<Icon.Download size={13} {...ICON} />}
        title="Backup"
        hint="the copy that exists when this machine does not"
      />
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel rise={1}>
          <SettingSwitch setting={daily} loading={loading} />
          <Divider />
          <SettingNumber setting={keep} loading={loading} />
          <Divider />
          <SettingNumber setting={retention} loading={loading} />
        </Panel>

        <Panel title="Run one now" icon={<Icon.Download size={13} {...ICON} />} rise={2}>
          <Row label="Last backup">
            {backupJob?.last_run ? (
              <RelativeTime value={backupJob.last_run} />
            ) : (
              <span className="text-warn">never on this machine</span>
            )}
          </Row>
          <Row label="Scheduled">
            {daily?.value === false ? (
              <span className="text-warn">switched off</span>
            ) : (
              <span className="text-muted">daily</span>
            )}
          </Row>
          <p className="mt-2.5 text-[11.5px] leading-relaxed text-muted">
            Writes an encrypted database snapshot and vault archive into{" "}
            <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[11px]">
              data/backups
            </code>
            . It needs the vault unlocked — a backup taken while locked would be plaintext, so it
            is skipped and reported instead.
          </p>
          <p className="mt-2 flex items-start gap-1.5 rounded-[6px] bg-warn-soft px-2.5 py-2 text-[11.5px] leading-relaxed text-warn">
            <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
            The result is a full copy of every credential you hold. Encrypt it, or move it off
            this machine.
          </p>
          <Button variant="primary" className="mt-3" loading={backupPending} onClick={onBackup}>
            <Icon.Download size={12} {...ICON} />
            Back up now
          </Button>
        </Panel>
      </div>
    </section>
  );
}

/* ========================================================== 2FA enrolment ui */

function Enrolling({
  setup,
  code,
  onCode,
  confirming,
  onConfirm,
  onCancel,
}: {
  setup: TwoFactorSetup;
  code: string;
  onCode: (next: string) => void;
  confirming: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const [savedCodes, setSavedCodes] = useState(false);
  return (
    <div className="mt-4 space-y-4">
      <ol className="space-y-4">
        <li>
          <p className="text-[12.5px] font-semibold text-ink">
            1 &middot; Scan this in your authenticator app
          </p>
          <div className="mt-2 flex flex-wrap items-start gap-4">
            <div
              className="shrink-0 rounded-[8px] border border-line bg-white p-2"
              // The QR is a self-contained SVG string from the server — no external fetch.
              dangerouslySetInnerHTML={{ __html: setup.qr_svg }}
            />
            <div className="min-w-0 flex-1">
              <p className="text-[11.5px] text-muted">Can't scan? Enter this key by hand:</p>
              <code className="mt-1 block break-all rounded bg-sunken px-2 py-1.5 font-mono text-[12px] text-ink">
                {setup.secret}
              </code>
            </div>
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">2 &middot; Save your recovery codes</p>
          <p className="text-[11.5px] text-muted">
            Use one of these to get in if you lose your phone. Each works once. This is the only
            time they are shown.
          </p>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 rounded-[7px] border border-line bg-sunken px-3 py-2.5 font-mono text-[12.5px] text-ink">
            {setup.recovery_codes.map((rc: string) => (
              <span key={rc} className="font-mono tabular-nums">
                {rc}
              </span>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                void navigator.clipboard
                  ?.writeText(setup.recovery_codes.join("\n"))
                  .catch(() => undefined)
              }
            >
              <Icon.Copy size={11} {...ICON} />
              Copy
            </Button>
            <Checkbox
              checked={savedCodes}
              onChange={setSavedCodes}
              label="I have saved these codes"
            />
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">3 &middot; Enter the code to confirm</p>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (savedCodes && code.trim().length >= 6) onConfirm();
            }}
          >
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="123456"
              className={cx(
                inputClass,
                "h-[38px] w-[140px] text-center font-mono text-[15px] tracking-[0.3em]",
              )}
              value={code}
              onChange={(event) => onCode(event.target.value)}
            />
            <Button
              variant="primary"
              type="submit"
              loading={confirming}
              disabled={!savedCodes || code.trim().length < 6}
            >
              Turn on
            </Button>
            <Button variant="ghost" type="button" onClick={onCancel}>
              Cancel
            </Button>
          </form>
          {!savedCodes && (
            <p className="mt-1.5 text-[11px] text-warn">Save your recovery codes first.</p>
          )}
        </li>
      </ol>
    </div>
  );
}
