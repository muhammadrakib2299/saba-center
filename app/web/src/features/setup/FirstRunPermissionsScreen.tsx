import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandMark } from "../../components/brand";
import { useToast } from "../../components/toast";
import { Button, Pill, SkeletonText, Toggle, problemOf } from "../../components/ui";
import { ALL_CAPABILITIES } from "./permissionsData";

export interface FirstRunPermissionsScreenProps {
  session?: Session;
  onComplete: () => void;
}

/** The first-run question: may TG Sell use its own device capabilities. All or none here; the
 *  account page's Device access tab grants them one by one. */
export function FirstRunPermissionsScreen({ onComplete }: FirstRunPermissionsScreenProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const permissionsQuery = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    staleTime: 60_000,
  });

  // What the server says is granted; the switch sets every capability or none.
  const [granted, setGranted] = useState<string[]>([]);
  useEffect(() => {
    if (permissionsQuery.data) setGranted(permissionsQuery.data.granted_permissions ?? []);
  }, [permissionsQuery.data]);

  const allowed = granted.length === ALL_CAPABILITIES.length;
  const state = allowed ? "allowed" : granted.length === 0 ? "off" : "partial";

  const saveMutation = useMutation({
    mutationFn: () => api.saveDevicePermissions(granted, allowed),
    onSuccess: (data) => {
      queryClient.setQueryData(["device-permissions"], data);
      toast.success("Device access saved");
      window.setTimeout(onComplete, 400);
    },
    onError: (error) => toast.error("Could not save device access", problemOf(error)?.detail),
  });

  return (
    <main className="flex h-full w-full flex-col items-center justify-center gap-4 overflow-y-auto bg-app px-4 text-ink">
      <div className="flex flex-col items-center gap-2 text-center">
        <BrandMark size={44} />
        <p className="text-base font-semibold text-ink">TG Sell Automations</p>
      </div>

      <section
        className="w-full max-w-2xl rounded-panel border border-line bg-surface px-4 py-3 sm:px-5"
        aria-labelledby="device-access-title"
      >
        {permissionsQuery.isLoading ? (
          <SkeletonText lines={2} />
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent">
                <Icon.ShieldCheck size={15} {...ICON} />
              </span>
              <div className="min-w-0">
                <h1 id="device-access-title" className="text-base font-semibold text-ink">
                  Allow device access
                </h1>
                <p className="text-xs text-muted">Windows permissions and UAC are unchanged</p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2.5">
              <Pill
                kind="plain"
                size="sm"
                value={state}
                tone={state === "allowed" ? "good" : state === "partial" ? "warn" : "neutral"}
              />
              <Toggle
                checked={allowed}
                disabled={saveMutation.isPending}
                onChange={(next) => setGranted(next ? ALL_CAPABILITIES.map((capability) => capability.name) : [])}
                label="Allow all device access"
              />
              <Button variant="primary" size="sm" loading={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
                Continue
              </Button>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
