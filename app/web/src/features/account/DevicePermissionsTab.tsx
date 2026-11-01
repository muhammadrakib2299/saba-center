import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Pill, SkeletonText, cx, problemOf } from "../../components/ui";
import { useToast } from "../../components/toast";
import { ALL_CAPABILITIES } from "../setup/permissionsData";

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
  const save = useMutation({
    mutationFn: (enabled: boolean) =>
      api.saveDevicePermissions(
        enabled ? ALL_CAPABILITIES.map((capability) => capability.name) : [],
        enabled,
      ),
    onSuccess: (updated) => {
      queryClient.setQueryData(["device-permissions"], updated);
      toast.success(
        updated.all_access ? "All device access enabled" : "Device access disabled",
        updated.all_access
          ? "TG Sell can use its built-in device capabilities. Windows permissions are unchanged."
          : "TG Sell's gated device capabilities are now turned off.",
      );
    },
    onError: (error) =>
      toast.error("Device access was not changed", problemOf(error)?.detail ?? "Try again."),
  });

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

  return (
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
            <p className="text-2xs text-muted">A local allow-list for features used by this app.</p>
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
        <p id="device-access-description" className="max-w-[76ch] text-xs leading-relaxed text-muted">
          Allow TG Sell to use its built-in device capabilities; this does not grant Windows Administrator rights or bypass UAC.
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
              {data.granted_count} of {data.total_count} capabilities allowed. Windows may still ask for approval.
            </span>
          </>
        )}
      </div>
    </section>
  );
}
