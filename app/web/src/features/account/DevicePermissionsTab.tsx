/**
 * Device access: two boxes, nothing to read (the operator, 2026-11-13: *"don't explain in UI …
 * keep so simple and one or two checkbox type"*).
 *
 * **Allow device access** turns every capability this app uses on or off at once (the server's
 * allow-list; it grants no Windows rights). **Run as Administrator** shows whether this copy runs
 * elevated, and offers the elevated restart when some capability needs it. Under each box is its
 * state, in a word or three — whether what was allowed actually works comes from the same check as
 * before, run by itself when the page opens and again from the refresh icon. The per-capability
 * list, its descriptions and the *This PC* panel are gone from the screen; the checks behind them
 * are unchanged.
 *
 * The second box is `start.bat`'s (D237): the restart is `start.bat elevated`. The installed app
 * has no `start.bat`, and there the box only ever failed with a sentence naming it, so the
 * installed app draws the first box alone (`onAServer.ts`, LAUNCHER_ONLY).
 */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { DeviceVerification } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Checkbox, ConfirmDialog, ErrorState, IconButton, Panel, SkeletonText, problemOf } from "../../components/ui";
import { useToast } from "../../components/toast";
import { ALL_CAPABILITIES } from "../setup/permissionsData";
import { offeredHere } from "./onAServer";
import { useInstalledApp, useOnAServer } from "./session";

export function DevicePermissionsTab() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const elevateHere = offeredHere("elevate", useOnAServer(), useInstalledApp());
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
    onError: (error) => toast.error("Could not check device access", problemOf(error)?.detail),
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
    onError: (error) => toast.error("Device access was not changed", problemOf(error)?.detail),
  });

  const elevate = useMutation({
    mutationFn: api.elevateDevicePermissions,
    onSuccess: (result) => {
      if (result.already_admin) {
        toast.info("Already Administrator");
      } else if (result.launched) {
        toast.success("Restarting as Administrator");
      } else if (result.cancelled || result.rc === 1223) {
        toast.info("Restart cancelled");
      } else {
        toast.error("Windows refused the restart", `code ${result.rc ?? "unknown"}`);
      }
    },
    onError: (error) => toast.error("Could not restart as Administrator", problemOf(error)?.detail),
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
     next check the state reads the live availability instead. */
  const stale = verification ? verification.is_admin !== data.device_info.is_admin : false;
  const needsElevation =
    verification && !stale ? verification.needs_elevation : (data.needs_elevation ?? []);
  const isAdmin = Boolean(data.device_info.is_admin);
  const partly = !allAccess && data.granted_count > 0;
  const failing =
    verification && !stale ? verification.granted_count - verification.verified_ok : 0;

  const accessState = verify.isPending
    ? "Checking…"
    : allAccess
      ? failing > 0
        ? `On · ${failing} not working`
        : "On"
      : partly
        ? "Partly on"
        : "Off";
  const adminState = isAdmin
    ? "Yes"
    : needsElevation.length > 0
      ? `No · ${needsElevation.length} need it`
      : "No · not needed";

  return (
    <>
      <Panel
        title="Device access"
        icon={<Icon.ShieldCheck {...ICON} />}
        actions={
          <IconButton label="Check again" disabled={verify.isPending} onClick={() => verify.mutate()}>
            <Icon.Refresh {...ICON} className={verify.isPending ? "animate-spin" : undefined} />
          </IconButton>
        }
      >
        <div className="flex flex-col gap-4 py-1">
          <Checkbox
            checked={allAccess}
            indeterminate={partly}
            disabled={save.isPending}
            onChange={(next) => (next ? save.mutate(true) : setConfirming("off"))}
            label="Allow device access"
            description={accessState}
          />
          {elevateHere && (
            <Checkbox
              checked={isAdmin}
              disabled={isAdmin || !data.can_elevate || elevate.isPending}
              onChange={(next) => next && setConfirming("elevate")}
              label="Run as Administrator"
              description={adminState}
            />
          )}
        </div>
      </Panel>

      {confirming === "off" && (
        <ConfirmDialog
          title="Turn off device access?"
          tone="danger"
          body="Telegram clients and the bundled tools stop until it is on again."
          confirmLabel="Turn off"
          cancelLabel="Keep on"
          loading={save.isPending}
          onConfirm={() => save.mutate(false, { onSettled: () => setConfirming(null) })}
          onCancel={() => setConfirming(null)}
        />
      )}
      {confirming === "elevate" && (
        <ConfirmDialog
          title="Restart as Administrator?"
          body="Windows asks you to approve it, then this window reopens."
          confirmLabel="Restart"
          loading={elevate.isPending}
          onConfirm={() => elevate.mutate(undefined, { onSettled: () => setConfirming(null) })}
          onCancel={() => setConfirming(null)}
        />
      )}
    </>
  );
}
