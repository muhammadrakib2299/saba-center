import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api } from "../../api/client";
import type { CapabilityVerification, DeviceVerification } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
  problemOf,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { useToast } from "../../components/toast";
import { ALL_CAPABILITIES, CAPABILITY_GROUPS } from "../setup/permissionsData";

/** The one word each verification state is shown as. `Not checked` is not a state the backend
 *  returns — it is this screen's word for a capability no check has covered yet. */
const STATE_PILL: Record<CapabilityVerification["state"], { label: string; tone: Tone }> = {
  verified: { label: "Verified", tone: "good" },
  needs_elevation: { label: "Needs admin", tone: "warn" },
  unavailable: { label: "Not available", tone: "warn" },
  not_granted: { label: "Not granted", tone: "neutral" },
};

export function DevicePermissionsTab() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const permsQuery = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    refetchInterval: 60_000,
  });

  const data = permsQuery.data;
  const allAccess = Boolean(data?.all_access);

  /* The last run, kept here as well as on the response. On a machine with no saved grant the
     backend returns the summary but stores nothing, so the 60-second refetch would blank it. */
  const [lastResult, setLastResult] = useState<DeviceVerification | null>(null);
  const verification = data?.last_verification ?? lastResult;

  const verify = useMutation({
    mutationFn: api.verifyDevicePermissions,
    onSuccess: (updated) => {
      queryClient.setQueryData(["device-permissions"], updated);
      setLastResult(updated.last_verification ?? null);
    },
    onError: (error) =>
      toast.error("The capabilities could not be checked", problemOf(error)?.detail ?? "Try again."),
  });

  const save = useMutation({
    mutationFn: (enabled: boolean) =>
      api.saveDevicePermissions(
        enabled ? ALL_CAPABILITIES.map((capability) => capability.name) : [],
        enabled,
      ),
    onSuccess: (updated) => {
      queryClient.setQueryData(["device-permissions"], updated);
      // A save rewrites the record, so the stored verification is gone; the fallback must not
      // outlive the grant it described.
      setLastResult(null);
      toast.success(
        updated.all_access ? "All device access enabled" : "Device access disabled",
        updated.all_access
          ? "TG Sell can use its built-in device capabilities. Windows permissions are unchanged."
          : "TG Sell's gated device capabilities are now turned off.",
      );
      if (updated.granted_count > 0) verify.mutate();
    },
    onError: (error) =>
      toast.error("Device access was not changed", problemOf(error)?.detail ?? "Try again."),
  });

  const elevate = useMutation({
    mutationFn: api.elevateDevicePermissions,
    onSuccess: (result) => {
      if (result.already_admin) {
        toast.info(
          "Already running as Administrator",
          "Use Verify now to check the capabilities again.",
        );
      } else if (result.launched) {
        toast.success(
          "Restarting as Administrator",
          "This window closes once the elevated copy has the port.",
        );
      } else if (result.cancelled || result.rc === 1223) {
        toast.info("Restart cancelled", "The Windows prompt was dismissed; nothing changed.");
      } else {
        toast.error(
          "Could not restart as Administrator",
          `Windows refused the request (code ${result.rc ?? "unknown"}).`,
        );
      }
    },
    onError: (error) =>
      toast.error("Could not restart as Administrator", problemOf(error)?.detail ?? "Try again."),
  });

  /* An elevated restart leaves the stored result behind: it was taken as a standard user and
     still says so. Check once on mount when there is no result, or when the one we have was
     taken at a different elevation than the process now runs at. */
  const autoVerified = useRef(false);
  useEffect(() => {
    if (autoVerified.current || !data) return;
    autoVerified.current = true;
    if (!verification || verification.is_admin !== data.device_info.is_admin) verify.mutate();
    // The ref guard runs this once; `verify.mutate` and `verification` are read, not tracked.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  if (permsQuery.isLoading) {
    return (
      <section className="panel p-4 sm:p-5" aria-label="Loading device access">
        <SkeletonText lines={2} />
      </section>
    );
  }

  if (permsQuery.isError || !data) {
    return (
      <section className="panel flex items-center justify-between gap-3 p-4 sm:p-5">
        <div className="flex items-center gap-2 text-sm text-muted">
          <Icon.Alert size={14} {...ICON} className="text-warn" />
          Could not read this device's access setting.
        </div>
        <Button size="sm" variant="default" onClick={() => permsQuery.refetch()}>
          Retry
        </Button>
      </section>
    );
  }

  function changeAccess(enabled: boolean) {
    if (
      !enabled &&
      !window.confirm(
        "Turn off all TG Sell device access? Device-dependent features such as Telegram clients and bundled tools will be unavailable until access is enabled again.",
      )
    ) {
      return;
    }
    save.mutate(enabled);
  }

  function restartAsAdmin() {
    if (
      !window.confirm(
        "Restart TG Sell as Administrator? Windows will ask you to approve it, and this window closes once the elevated copy takes over.",
      )
    ) {
      return;
    }
    elevate.mutate();
  }

  /* A result taken at a different elevation than the process now holds is stale: an elevated
     restart fixes the admin capabilities, and the old result would still ask for one. Until the
     next check the callout reads the live availability instead. */
  const stale = verification ? verification.is_admin !== data.device_info.is_admin : false;
  const needsElevation =
    verification && !stale ? verification.needs_elevation : (data.needs_elevation ?? []);
  const checking = verify.isPending;

  return (
    <div className="flex flex-col gap-3">
      <section className="panel overflow-hidden" aria-labelledby="device-access-title">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-4 py-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-accent/20 bg-accent-soft text-accent">
              <Icon.ShieldCheck size={15} {...ICON} />
            </span>
            <div className="min-w-0">
              <h2 id="device-access-title" className="text-sm font-semibold text-ink">
                Device Access
              </h2>
              <p className="text-2xs text-muted">
                A local allow-list for features used by this app.
              </p>
            </div>
          </div>
          <Pill
            value={allAccess ? "All access on" : data.granted_count ? "Partial access" : "Access off"}
            kind="plain"
            tone={allAccess ? "good" : data.granted_count ? "warn" : "neutral"}
            dot
          />
        </div>

        <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
          <p
            id="device-access-description"
            className="max-w-[76ch] text-xs leading-relaxed text-muted"
          >
            Allow TG Sell to use its built-in device capabilities; this does not grant Windows
            Administrator rights or bypass UAC.
          </p>
          <label
            className={cx(
              "flex min-h-10 shrink-0 items-center gap-2.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-colors",
              allAccess
                ? "border-good/40 bg-good-soft/30 text-ink"
                : "border-line bg-sunken text-ink hover:border-accent/40",
              save.isPending && "cursor-wait opacity-70",
            )}
          >
            <input
              type="checkbox"
              checked={allAccess}
              disabled={save.isPending}
              onChange={(event) => changeAccess(event.target.checked)}
              aria-describedby="device-access-description"
              className="h-4 w-4 accent-[var(--accent)]"
            />
            <span>{save.isPending ? "Saving access…" : "Allow all device access"}</span>
          </label>
        </div>

        <div className="flex items-center gap-2 border-t border-line bg-sunken/50 px-4 py-2 text-2xs text-muted sm:px-5">
          {allAccess ? (
            <>
              <Icon.Check size={12} {...ICON} className="text-good" />
              <span>All {data.total_count} app capabilities are allowed.</span>
            </>
          ) : (
            <>
              <Icon.Info size={12} {...ICON} className="text-muted" />
              <span>
                {data.granted_count} of {data.total_count} capabilities allowed. Windows may still
                ask for approval.
              </span>
            </>
          )}
        </div>
      </section>

      <section className="panel overflow-hidden" aria-labelledby="device-verify-title">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-4 py-3 sm:px-5">
          <div className="min-w-0">
            <h2 id="device-verify-title" className="text-sm font-semibold text-ink">
              Verified on this device
            </h2>
            <p className="mt-0.5 text-2xs text-muted" aria-live="polite">
              {checking ? (
                "Exercising each granted capability once…"
              ) : verification ? (
                <>
                  {verification.granted_count === 0 ? (
                    "No capabilities are granted, so there is nothing to check."
                  ) : (
                    <>
                      {verification.verified_ok} of {verification.granted_count} granted
                      capabilities work
                    </>
                  )}
                  {" · checked "}
                  <RelativeTime value={verification.checked_at} />
                </>
              ) : (
                "Not checked yet — each capability is shown as the OS reports it."
              )}
            </p>
          </div>
          <Button
            size="sm"
            variant="default"
            loading={checking}
            onClick={() => verify.mutate()}
            title="Reads a file, opens the database, starts and stops a process and opens a socket — once each, for every granted capability."
          >
            {!checking && <Icon.Refresh size={12} {...ICON} />}
            {checking ? "Checking…" : "Verify now"}
          </Button>
        </div>

        {needsElevation.length > 0 && (
          <div className="border-b border-line p-3 sm:p-4">
            <Callout
              tone="warn"
              title={`${needsElevation.length} ${
                needsElevation.length === 1 ? "capability needs" : "capabilities need"
              } Administrator rights`}
              action={
                data.can_elevate ? (
                  <Button
                    size="sm"
                    variant="soft"
                    loading={elevate.isPending}
                    onClick={restartAsAdmin}
                  >
                    {!elevate.isPending && <Icon.Unlock size={12} {...ICON} />}
                    Restart as Administrator
                  </Button>
                ) : undefined
              }
            >
              {needsElevation.join(", ")} {needsElevation.length === 1 ? "is" : "are"} allowed, but
              this app runs as a standard user. Windows will not let it do{" "}
              {needsElevation.length === 1 ? "that" : "those"} until it is restarted elevated — you
              approve the restart in Windows' own prompt.
            </Callout>
          </div>
        )}

        <div className="divide-y divide-line">
          {CAPABILITY_GROUPS.map((group) => (
            <div key={group.name}>
              <p className="bg-sunken/50 px-4 py-1.5 text-2xs font-semibold uppercase tracking-wide text-muted sm:px-5">
                {group.name}
              </p>
              <ul className="divide-y divide-line/70">
                {group.items.map((capability) => {
                  const result = verification?.results?.[capability.name];
                  const pill = result
                    ? STATE_PILL[result.state]
                    : { label: "Not checked", tone: "neutral" as Tone };
                  const detail =
                    result?.detail ??
                    data.availability?.[capability.name]?.detail ??
                    capability.desc;
                  const showTunnelLink =
                    capability.name === "Remote Access" && result?.state === "unavailable";
                  return (
                    <li
                      key={capability.id}
                      className="flex items-start justify-between gap-3 px-4 py-2 sm:px-5"
                    >
                      <div className="min-w-0">
                        <p className="text-xs font-medium text-ink">{capability.name}</p>
                        <p className="mt-0.5 text-2xs leading-relaxed text-muted">
                          {detail}
                          {showTunnelLink && (
                            <>
                              {" — "}
                              <Link
                                to="/settings?tab=keys"
                                className="text-accent underline-offset-2 hover:underline"
                              >
                                Set up a tunnel
                              </Link>
                            </>
                          )}
                        </p>
                      </div>
                      <Pill value={pill.label} kind="plain" tone={pill.tone} size="sm" />
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>

        <div className="flex items-start gap-2 border-t border-line bg-sunken/50 px-4 py-2 text-2xs text-muted sm:px-5">
          <Icon.Info size={12} {...ICON} className="mt-px shrink-0 text-muted" />
          <span>
            Every check runs inside this app's own data folder and cleans up after itself. The
            firewall and installer checks confirm the tool and the rights only — neither changes a
            system setting.
          </span>
        </div>
      </section>
    </div>
  );
}
