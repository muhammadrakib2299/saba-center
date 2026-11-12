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
  ConfirmDialog,
  ErrorState,
  Panel,
  Pill,
  RelativeTime,
  SkeletonText,
  Toggle,
  problemOf,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import type { Tone } from "../../components/ui";
import { useToast } from "../../components/toast";
import { ALL_CAPABILITIES, CAPABILITY_GROUPS } from "../setup/permissionsData";
import { WorkstationPanel } from "../setup/WorkstationPanel";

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
  const [confirming, setConfirming] = useState<"off" | "elevate" | null>(null);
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
      toast.error("Could not check the capabilities", problemOf(error)?.detail),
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
      toast.success(updated.all_access ? "Device access on" : "Device access off");
      if (updated.granted_count > 0) verify.mutate();
    },
    onError: (error) =>
      toast.error("Device access was not changed", problemOf(error)?.detail),
  });

  const elevate = useMutation({
    mutationFn: api.elevateDevicePermissions,
    onSuccess: (result) => {
      if (result.already_admin) {
        toast.info("Already Administrator", "Verify now checks again");
      } else if (result.launched) {
        toast.success("Restarting as Administrator");
      } else if (result.cancelled || result.rc === 1223) {
        toast.info("Restart cancelled");
      } else {
        toast.error("Windows refused the restart", `code ${result.rc ?? "unknown"}`);
      }
    },
    onError: (error) =>
      toast.error("Could not restart as Administrator", problemOf(error)?.detail),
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
      <Panel title="Device access" icon={<Icon.ShieldCheck {...ICON} />}>
        <SkeletonText lines={2} />
      </Panel>
    );
  }

  if (permsQuery.isError || !data) {
    return (
      <Panel title="Device access" icon={<Icon.ShieldCheck {...ICON} />}>
        <ErrorState error={permsQuery.error} onRetry={() => permsQuery.refetch()} />
      </Panel>
    );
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
      <Panel
        title="Device access"
        icon={<Icon.ShieldCheck {...ICON} />}
        hint="A local allow-list for this app's own capabilities; it grants no Windows Administrator rights"
        actions={
          <Pill
            value={allAccess ? "all on" : data.granted_count ? "partial" : "off"}
            kind="plain"
            tone={allAccess ? "good" : data.granted_count ? "warn" : "neutral"}
            dot
          />
        }
        footer={
          allAccess
            ? `All ${data.total_count} capabilities allowed`
            : `${data.granted_count} of ${data.total_count} capabilities allowed`
        }
      >
        <div className="flex min-h-10 items-center justify-between gap-3">
          <span className="text-base text-ink">Allow all device access</span>
          <Toggle
            checked={allAccess}
            pending={save.isPending}
            disabled={save.isPending}
            onChange={(next) => (next ? save.mutate(true) : setConfirming("off"))}
            label="Allow all device access"
          />
        </div>
      </Panel>

      <Panel
        title="Verified on this device"
        icon={<Icon.Verify {...ICON} />}
        meta={
          checking ? (
            "checking"
          ) : verification ? (
            <span aria-live="polite">
              {verification.granted_count === 0
                ? "nothing granted"
                : `${verification.verified_ok} of ${verification.granted_count} work`}
              {" · "}
              <RelativeTime value={verification.checked_at} />
            </span>
          ) : (
            "not checked"
          )
        }
        actions={
          <Button
            size="sm"
            loading={checking}
            onClick={() => verify.mutate()}
            title="Reads a file, opens the database, starts a process and opens a socket, once each"
          >
            <Icon.Refresh {...ICON} />
            Verify now
          </Button>
        }
        bodyClassName="p-0"
        footer="Every check runs in this app's data folder and changes no system setting"
      >
        {needsElevation.length > 0 && (
          <div className="border-b border-line p-3">
            <Callout
              tone="warn"
              compact
              action={
                data.can_elevate ? (
                  <Button size="sm" loading={elevate.isPending} onClick={() => setConfirming("elevate")}>
                    <Icon.Unlock {...ICON} />
                    Restart as Administrator
                  </Button>
                ) : undefined
              }
            >
              {needsElevation.join(", ")} {needsElevation.length === 1 ? "needs" : "need"} Administrator rights
            </Callout>
          </div>
        )}

        <div className="divide-y divide-line">
          {CAPABILITY_GROUPS.map((group) => (
            <div key={group.name}>
              <p className="bg-sunken px-3 py-1.5 text-xs font-medium text-muted">{group.name}</p>
              <ul className="divide-y divide-line">
                {group.items.map((capability) => {
                  const result = verification?.results?.[capability.name];
                  const pill = result ? STATE_PILL[result.state] : { label: "Not checked", tone: "neutral" as Tone };
                  const detail = result?.detail ?? data.availability?.[capability.name]?.detail ?? capability.desc;
                  const showTunnelLink = capability.name === "Remote Access" && result?.state === "unavailable";
                  return (
                    <li key={capability.id} className="flex min-h-10 items-center justify-between gap-3 px-3 py-1.5">
                      <span className="min-w-0">
                        <span className="block text-sm text-ink">{capability.name}</span>
                        <Tooltip tip={detail} whenClipped>
                          <span className="block truncate text-xs text-muted">{detail}</span>
                        </Tooltip>
                      </span>
                      <span className="flex shrink-0 items-center gap-2">
                        {showTunnelLink && (
                          <Link to="/settings?tab=keys" className="text-xs text-accent hover:underline">
                            Set up a tunnel
                          </Link>
                        )}
                        <Pill value={pill.label} kind="plain" tone={pill.tone} size="sm" />
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      </Panel>

      <WorkstationPanel />

      {confirming === "off" && (
        <ConfirmDialog
          title="Turn off all device access?"
          tone="danger"
          body="Telegram clients and the bundled tools stop working until it is on again."
          confirmLabel="Turn it off"
          cancelLabel="Keep it on"
          loading={save.isPending}
          onConfirm={() => save.mutate(false, { onSettled: () => setConfirming(null) })}
          onCancel={() => setConfirming(null)}
        />
      )}
      {confirming === "elevate" && (
        <ConfirmDialog
          title="Restart as Administrator?"
          body="Windows asks you to approve it; this window closes once the elevated copy takes over."
          confirmLabel="Restart"
          loading={elevate.isPending}
          onConfirm={() => elevate.mutate(undefined, { onSettled: () => setConfirming(null) })}
          onCancel={() => setConfirming(null)}
        />
      )}
    </div>
  );
}
