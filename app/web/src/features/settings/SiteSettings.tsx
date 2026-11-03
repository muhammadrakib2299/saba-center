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
 * Two-factor authentication left this page on 2026-09-05: it is per person now, on
 * `features/account/AccountPage.tsx`.
 *
 * Two rules the UI keeps because the backend cannot keep them alone:
 *
 * * **Nothing secret is here.** The server only defines non-secret keys, so the kookeey pair
 *   and the vault key cannot appear even by accident. This page shows the *name* of the
 *   environment variable behind each setting, never a value it did not receive.
 * * **A switch that lies is worse than no switch.** Every control is saved before it settles:
 *   the toggle moves, says "Saving", and either says "Saved" or moves back and explains why.
 *   There is no state here that exists only in the browser.
 */

import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { SiteSetting } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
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
  // The Lanes tab links here as `#lane_sell_width`; a client-side navigation does not scroll
  // to an anchor that is drawn after the data lands, so this does it once the rows are in.
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash || settings.isLoading) return;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: "center" });
  }, [hash, settings.isLoading]);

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
      <SellingSection
        possession={find("sole_possession_before_handover")}
        shared={find("offer_shared_accounts")}
        signOutDuringRuns={find("sign_out_other_devices_during_runs")}
        loading={settings.isLoading}
      />
      <WorkersSection
        keys={[
          "lane_interactive_width",
          "lane_sell_width",
          "lane_import_width",
          "verify_concurrency",
          "lane_sync_width",
          "lane_maintenance_width",
          "verify_per_exit",
          "retry_unreachable_accounts",
        ]}
        find={find}
        loading={settings.isLoading}
      />
      <ImportRecoverySection
        clearCloudPasswords={find("clear_cloud_passwords_automatically")}
        clearNewStock={find("clear_new_stock_automatically")}
        loading={settings.isLoading}
      />
      <PricesSection
        channels={find("price_channel_seconds")}
        bots={find("price_refresh_seconds")}
        drop={find("price_drop_alert_percent")}
        record={find("buyer_history_seconds")}
        loading={settings.isLoading}
      />
      <SecuritySection
        ttl={find("session_ttl_minutes")}
        lockAfter={find("login_max_failures")}
        lockFor={find("login_lockout_minutes")}
        historyDays={find("login_history_days")}
        loading={settings.isLoading}
      />
      <BackupSection
        daily={find("backup_daily_enabled")}
        interval={find("backup_interval_seconds")}
        keep={find("backup_keep")}
        retention={find("retention_days")}
        loading={settings.isLoading}
        onBackup={onBackup}
        backupPending={backupPending}
      />
      <DiagnosticsSection />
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
      <h2 className="text-base font-semibold tracking-tight text-ink">{title}</h2>
      <span className="min-w-0 flex-1 truncate text-sm text-faint">{hint}</span>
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
      <span className="inline-flex items-center gap-1 text-xs text-muted">
        <Icon.Spinner size={10} {...ICON} className="animate-spin" />
        Saving…
      </span>
    );
  }
  if (saved) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-good">
        <Icon.Check size={10} strokeWidth={3} />
        Saved
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-faint">
      <code className="rounded bg-sunken px-1 font-mono text-xs">{setting.env_var}</code>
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
                "flex items-center gap-2 text-base font-semibold",
                on ? "text-good" : "text-bad",
              )}
            >
              {setting.label} is {on ? "ON" : "OFF"}
              <Pill kind="plain" tone={on ? "good" : "bad"} value={on ? "Active" : "Inactive"} />
            </p>
            <p
              className={cx(
                "mt-1 text-sm leading-relaxed",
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
            <p className="text-base font-medium text-ink">{setting.label}</p>
            <p className="mt-0.5 text-sm leading-relaxed text-muted">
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
    <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2 sm:gap-3 py-2.5">
      <div className="min-w-0 flex-1">
        <p className="text-base font-medium text-ink">{setting.label}</p>
        <p className="mt-0.5 text-sm leading-relaxed text-muted">{setting.description}</p>
        <div className="mt-1.5">
          <SaveState setting={setting} saving={saving} saved={flash === setting.key} />
        </div>
      </div>

      <form
        className="flex shrink-0 items-center gap-1.5 self-end sm:self-auto"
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
          <span className="w-[52px] shrink-0 text-xs leading-tight text-faint">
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
      <Panel tourId="settings-safety">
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

/* =================================================================== selling */
function SellingSection({
  possession,
  shared,
  signOutDuringRuns,
  loading,
}: {
  possession: SiteSetting | undefined;
  shared: SiteSetting | undefined;
  signOutDuringRuns: SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.SellByHand size={13} {...ICON} />}
        title="Selling"
        hint="what happens to an account in the seconds before its number goes to a buyer"
      />
      <Panel>
        <SettingSwitch setting={possession} loading={loading} />
        <div className="mt-1">
          <Divider />
          <SettingSwitch setting={shared} loading={loading} />
        </div>
        <div className="mt-1">
          <Divider />
          <SettingSwitch setting={signOutDuringRuns} loading={loading} />
        </div>
      </Panel>
    </section>
  );
}

/* ==================================================================== workers */
/** The lanes' widths and the retry ladder (D74, D88). These were defined on the server, and
 *  linked to from the Lanes tab, and drawn nowhere — a lane "narrowed to 1 of 4" pointed at a
 *  page with no control for it. Each is wrapped in an element carrying its key, which is
 *  what those links name. */
function WorkersSection({
  keys,
  find,
  loading,
}: {
  keys: string[];
  find: (key: string) => SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Verify size={13} {...ICON} />}
        title="Workers"
        hint="how many of each kind of work run at once — a ceiling, not a plan (Settings → Lanes shows what each is doing)"
      />
      <Panel>
        {keys.map((key, index) => {
          const setting = find(key);
          return (
            <div key={key} id={key} className={index > 0 ? "mt-1" : undefined}>
              {index > 0 && <Divider />}
              {setting?.kind === "bool" ? (
                <SettingSwitch setting={setting} loading={loading} />
              ) : (
                <SettingNumber setting={setting} loading={loading} />
              )}
            </div>
          );
        })}
        <p className="mt-2.5 flex items-start gap-1.5 text-sm leading-relaxed text-muted">
          <Icon.Info size={12} {...ICON} className="mt-px shrink-0" />
          A width takes effect on the next claim; the thread pool is sized from these at
          start-up, so a much wider lane is a restart. A Telegram flood wait halves the lane it
          was met in and widens it back a slot at a time.
        </p>
      </Panel>
    </section>
  );
}

/* ========================================================== import & recovery */
function ImportRecoverySection({
  clearCloudPasswords,
  clearNewStock,
  loading,
}: {
  clearCloudPasswords: SiteSetting | undefined;
  clearNewStock: SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Imports size={13} {...ICON} />}
        title="Import & recovery"
        hint="what happens after a delivery is admitted — and what the worker can recover unattended"
      />
      <Panel>
        <SettingSwitch setting={clearCloudPasswords} loading={loading} />
        <Divider />
        <SettingSwitch setting={clearNewStock} loading={loading} />
        <p className="mt-2.5 flex items-start gap-1.5 rounded-[6px] bg-sunken px-2.5 py-2 text-sm leading-relaxed text-muted">
          <Icon.Info size={12} {...ICON} className="mt-px shrink-0" />
          Every import from the Imports page still runs the complete server workflow: preview,
          copy, verification, proxy checks, conversation classification, and a final report.
          These settings only control the follow-up actions after an account is admitted.
        </p>
      </Panel>
    </section>
  );
}

/* ==================================================================== prices */
function PricesSection({
  channels,
  bots,
  drop,
  record,
  loading,
}: {
  channels: SiteSetting | undefined;
  bots: SiteSetting | undefined;
  drop: SiteSetting | undefined;
  record: SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Prices size={13} {...ICON} />}
        title="Prices and the buyers"
        hint="how often the buyers are read, and how far a price may fall before you hear of it"
      />
      <Panel>
        <SettingNumber setting={channels} loading={loading} />
        <Divider />
        <SettingNumber setting={bots} loading={loading} />
        <Divider />
        <SettingNumber setting={record} loading={loading} />
        <Divider />
        <SettingNumber setting={drop} loading={loading} />
        <p className="mt-2.5 flex items-start gap-1.5 text-sm leading-relaxed text-muted">
          <Icon.Info size={12} {...ICON} className="mt-px shrink-0" />
          A channel post is live and a bot answer is the buyer's whole list, so the two paces
          are different on purpose; the buyers' chats are the record that verifies a sale or
          hands an account back. The live feed tells the browser the moment a read finds a
          change; these set how often a read happens.
        </p>
      </Panel>
    </section>
  );
}

/* =============================================================== diagnostics */
function bytes(value: number): string {
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(1)} GB`;
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  if (value >= 1024) return `${Math.round(value / 1024)} KB`;
  return `${value} B`;
}

/** The facts behind "is this machine in a state worth trusting" (D61): the scheduler's
 *  heartbeat, the database and the disk, the schema, and the copies on disk. */
function DiagnosticsSection() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  const backups = useQuery({ queryKey: ["backups"], queryFn: api.backups, refetchInterval: 60_000 });
  const data = health.data;
  const beat = data?.worker_heartbeat_at ? Date.now() - new Date(data.worker_heartbeat_at).getTime() : null;
  const quiet = beat !== null && beat > 5 * 60_000;
  return (
    <section>
      <SectionTitle
        icon={<Icon.Verify size={13} {...ICON} />}
        title="Diagnostics"
        hint="what the machine says about itself — read, never set"
      />
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="This installation" icon={<Icon.Monitor size={13} {...ICON} />}>
          {!data ? (
            <SkeletonText lines={4} />
          ) : (
            <>
              <Row label="Worker">
                {!data.worker_running && data.worker_stall_reason ? (
                  // The heartbeat keeps ticking through a claim stall (§231), so "ticking"
                  // in green here contradicted the red banner upstairs for the same outage.
                  <span className="text-bad">stalled · {data.worker_stall_reason}</span>
                ) : data.worker_heartbeat_at ? (
                  <span className={cx(quiet || !data.worker_running ? "text-bad" : "text-good")}>
                    {quiet ? "quiet" : data.worker_running ? "ticking" : "not taking work"} · last
                    heartbeat <RelativeTime value={data.worker_heartbeat_at} />
                  </span>
                ) : data.worker_running ? (
                  <span className="text-muted">running · no heartbeat yet</span>
                ) : (
                  <span className="text-bad">not running</span>
                )}
              </Row>
              <Row label="Queue">{data.pending_tasks} task{data.pending_tasks === 1 ? "" : "s"} waiting</Row>
              <Row label="Database">
                {bytes(data.db_size_bytes)}
                {data.schema_revision && (
                  <span className="ml-2 font-mono text-xs text-faint">{data.schema_revision}</span>
                )}
              </Row>
              <Row label="Disk free">
                <span className={cx(data.disk_free_bytes < 2 * 1024 ** 3 && "text-warn")}>
                  {bytes(data.disk_free_bytes)}
                </span>
              </Row>
              <Row label="Version">
                <span className="font-mono text-sm">{data.version}</span>
                {data.telegram_fake && <span className="ml-2 text-warn">in-memory Telegram</span>}
              </Row>
            </>
          )}
        </Panel>
        <Panel title="Copies on disk" icon={<Icon.Download size={13} {...ICON} />}>
          {!backups.data ? (
            <SkeletonText lines={3} />
          ) : backups.data.length === 0 ? (
            <p className="text-sm text-warn">No backup on this machine yet.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {backups.data.slice(0, 6).map((file) => (
                <li key={file.name} className="flex items-baseline justify-between gap-3">
                  <span className="truncate font-mono text-sm text-ink">{file.name}</span>
                  <span className="shrink-0 text-muted">
                    {bytes(file.bytes)} · <RelativeTime value={file.at} />
                  </span>
                </li>
              ))}
              {backups.data.length > 6 && (
                <li className="text-faint">and {backups.data.length - 6} more</li>
              )}
            </ul>
          )}
          <p className="mt-2.5 text-sm leading-relaxed text-muted">
            Restoring is a command, not a button — a restore over a live database is the one
            move this page will not offer:{" "}
            <code className="rounded bg-sunken px-1 font-mono text-xs">
              tgsell backup --restore data/backups/&lt;file&gt; --to scratch/app.db
            </code>
          </p>
        </Panel>
      </div>
    </section>
  );
}

/* ================================================================== security */

function SecuritySection({
  ttl,
  lockAfter,
  lockFor,
  historyDays,
  loading,
}: {
  ttl: SiteSetting | undefined;
  lockAfter: SiteSetting | undefined;
  lockFor: SiteSetting | undefined;
  historyDays: SiteSetting | undefined;
  loading: boolean;
}) {
  return (
    <section>
      <SectionTitle
        icon={<Icon.Lock size={13} {...ICON} />}
        title="Security"
        hint="who can open this app, for how long, and what a wrong password costs"
      />
      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title="Sign-in" icon={<Icon.SignIn size={13} {...ICON} />}>
          <SettingNumber setting={lockAfter} loading={loading} />
          <Divider />
          <SettingNumber setting={lockFor} loading={loading} />
          <Divider />
          <SettingNumber setting={historyDays} loading={loading} />
        </Panel>
        <Panel title="Session" icon={<Icon.Clock size={13} {...ICON} />}>
          <SettingNumber setting={ttl} loading={loading} />
          <Divider />
          <p className="mt-2.5 flex items-start gap-1.5 text-sm leading-relaxed text-muted">
            <Icon.Info size={12} {...ICON} className="mt-px shrink-0" />
            The vault key and the kookeey credentials are not settings and never appear on
            this page. They live in <code className="rounded bg-sunken px-1 font-mono">.env</code>{" "}
            and in this machine's keyring, where the app can read them and the browser cannot.
            The vault locks with the last session, so the vault key is asked for again at the
            next sign-in.
          </p>
        </Panel>
      </div>
    </section>
  );
}

/* ==================================================================== backup */

function everyWords(seconds: number): string {
  if (seconds % 3600 === 0) {
    const hours = seconds / 3600;
    return hours === 1 ? "every hour" : hours === 24 ? "daily" : `every ${hours} hours`;
  }
  if (seconds % 60 === 0) return `every ${seconds / 60} minutes`;
  return `every ${seconds} seconds`;
}

function BackupSection({
  daily,
  interval,
  keep,
  retention,
  loading,
  onBackup,
  backupPending,
}: {
  daily: SiteSetting | undefined;
  interval: SiteSetting | undefined;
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
        <Panel>
          <SettingSwitch setting={daily} loading={loading} />
          <Divider />
          <SettingNumber setting={interval} loading={loading} />
          <Divider />
          <SettingNumber setting={keep} loading={loading} />
          <Divider />
          <SettingNumber setting={retention} loading={loading} />
        </Panel>

        <Panel title="Run one now" icon={<Icon.Download size={13} {...ICON} />}>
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
              // The real cadence is `backup_interval_seconds` (hourly by default); the row
              // said "daily" whatever it was set to.
              <span className="text-muted">
                {typeof interval?.value === "number" ? everyWords(interval.value) : "hourly"}
              </span>
            )}
          </Row>
          <p className="mt-2.5 text-sm leading-relaxed text-muted">
            Writes an encrypted database snapshot and vault archive into{" "}
            <code className="rounded bg-sunken px-1 py-0.5 font-mono text-xs">
              data/backups
            </code>
            . It needs the vault unlocked — a backup taken while locked would be plaintext, so it
            is skipped and reported instead.
          </p>
          <p className="mt-2 flex items-start gap-1.5 rounded-[6px] bg-warn-soft px-2.5 py-2 text-sm leading-relaxed text-warn">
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
