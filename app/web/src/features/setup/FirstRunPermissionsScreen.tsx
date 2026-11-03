import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandMark } from "../../components/brand";
import { Button, SkeletonText, cx } from "../../components/ui";
import { ALL_CAPABILITIES, DEFAULT_SELECTED_PERMISSIONS } from "./permissionsData";

export interface FirstRunPermissionsScreenProps {
  session?: Session;
  onComplete: () => void;
}

export function FirstRunPermissionsScreen({ onComplete }: FirstRunPermissionsScreenProps) {
  const queryClient = useQueryClient();
  const permissionsQuery = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    staleTime: 60_000,
  });

  const [selected, setSelected] = useState<Set<string>>(
    () => new Set(DEFAULT_SELECTED_PERMISSIONS),
  );
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  useEffect(() => {
    if (permissionsQuery.data) {
      setSelected(new Set(permissionsQuery.data.granted_permissions ?? []));
    }
  }, [permissionsQuery.data]);

  const allCount = ALL_CAPABILITIES.length;
  const selectedCount = selected.size;
  const isAllSelected = selectedCount === allCount;
  const isNoneSelected = selectedCount === 0;

  const showToast = (message: string) => {
    setToastMessage(message);
    window.setTimeout(() => {
      setToastMessage((current) => (current === message ? null : current));
    }, 2800);
  };

  const handleToggleAll = (enabled: boolean) => {
    setSelected(enabled ? new Set(ALL_CAPABILITIES.map((capability) => capability.name)) : new Set());
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      api.saveDevicePermissions(Array.from(selected), isAllSelected),
    onSuccess: (data) => {
      localStorage.setItem("tgsell_device_permissions_completed", "true");
      queryClient.setQueryData(["device-permissions"], data);
      showToast("Device access saved successfully.");
      window.setTimeout(onComplete, 400);
    },
    onError: (error) => {
      showToast(`Could not save device access: ${error instanceof Error ? error.message : String(error)}`);
    },
  });

  if (permissionsQuery.isLoading) {
    return (
      <main className="flex h-screen items-center justify-center bg-app px-4 text-ink">
        <section className="w-full max-w-xl rounded-xl border border-line bg-surface p-5" aria-label="Loading device access">
          <SkeletonText lines={2} />
        </section>
      </main>
    );
  }

  return (
    <main className="flex h-screen w-screen flex-col items-center justify-center gap-4 overflow-hidden bg-app px-4 text-ink font-sans">
      <div className="flex flex-col items-center gap-2 text-center" aria-label="TG Sell Automations">
        <BrandMark size={44} />
        <div>
          <p className="text-sm font-bold tracking-tight text-ink">TG Sell Automations</p>
          <p className="mt-0.5 text-2xs uppercase tracking-[0.18em] text-muted">Saba Center</p>
        </div>
      </div>

      <section
        className="w-full max-w-2xl rounded-xl border border-accent-blue/30 bg-surface px-4 py-3 shadow-2xs sm:px-5"
        aria-labelledby="device-access-title"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent-blue/10 text-accent-blue">
              <Icon.ShieldCheck size={15} {...ICON} />
            </span>
            <div className="min-w-0">
              <h1 id="device-access-title" className="text-sm font-bold text-ink">
                Allow device access
              </h1>
              <p className="text-2xs text-muted">
                Let TG Sell use its built-in device capabilities. Windows permissions and UAC are unchanged.
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2.5">
            <span
              className={cx(
                "rounded px-2 py-0.5 text-[10px] font-bold",
                isAllSelected
                  ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-400"
                  : isNoneSelected
                    ? "bg-sunken text-muted"
                    : "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-400",
              )}
            >
              {isAllSelected ? "Allowed" : isNoneSelected ? "Off" : "Partial"}
            </span>
            <label className="relative inline-flex cursor-pointer items-center">
              <input
                type="checkbox"
                className="peer sr-only"
                checked={isAllSelected}
                disabled={saveMutation.isPending}
                onChange={(event) => handleToggleAll(event.target.checked)}
                aria-label="Allow all device access"
              />
              <span className="h-5 w-10 rounded-full bg-line shadow-inner transition-colors peer-checked:bg-accent-blue peer-focus:outline-none after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:border after:border-line after:bg-white after:transition-transform peer-checked:after:translate-x-full peer-checked:after:border-white" />
            </label>
            <Button
              variant="primary"
              size="sm"
              onClick={() => saveMutation.mutate()}
              disabled={saveMutation.isPending}
              className="text-xs"
            >
              {saveMutation.isPending ? "Saving…" : "Continue"}
            </Button>
          </div>
        </div>
      </section>

      {toastMessage && (
        <div className="fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-xl border border-white/10 bg-[#111f36] px-3.5 py-2 text-xs text-white shadow-lg">
          <Icon.Check size={13} {...ICON} className="text-emerald-400" />
          <span>{toastMessage}</span>
        </div>
      )}
    </main>
  );
}
