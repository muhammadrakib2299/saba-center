/**
 * This PC — what `start.bat` has put on this machine for the app.
 *
 * It was the first step of the first-run wizard until 2026-11-12. The wizard is gone (**D111**): a
 * new PC opens on signing in, because the Administrator prompt `start.bat` shows before it
 * installs anything is the consent, and nothing is withheld until somebody changes it under
 * *Device access*. What the wizard's first step showed is still worth seeing — a tool still
 * downloading, a build the next start redoes — so it lives here, beside the capabilities, read
 * live from `GET /system/permissions/workstation` every five seconds while it is open.
 */

import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Tooltip } from "../../components/tooltip";
import { ErrorState, Panel, Progress, SkeletonText, cx } from "../../components/ui";
import { readinessRows, readinessSummary, type ReadinessRow } from "./setupModel";

export function WorkstationPanel() {
  const workstation = useQuery({
    queryKey: ["workstation"],
    queryFn: api.getWorkstation,
    refetchInterval: 5_000,
  });

  return (
    <Panel
      title="This PC"
      icon={<Icon.Monitor {...ICON} />}
      hint="What start.bat has set up here for the app: the interface, its window and Account Lab's tools"
    >
      {workstation.isLoading ? (
        <SkeletonText lines={4} />
      ) : workstation.isError || !workstation.data ? (
        <ErrorState error={workstation.error} onRetry={() => void workstation.refetch()} />
      ) : (
        <Readiness rows={readinessRows(workstation.data)} />
      )}
    </Panel>
  );
}

function Readiness({ rows }: { rows: ReadinessRow[] }) {
  const readiness = readinessSummary(rows);
  const pct = readiness.total ? Math.round((readiness.ready / readiness.total) * 100) : 100;
  const complete = readiness.ready === readiness.total;
  const tone = readiness.pending ? "accent" : complete ? "good" : "warn";
  const text = readiness.pending
    ? "Setting up"
    : complete
      ? "Everything is in place"
      : "Still to fetch on the next start";
  const figure = `${readiness.ready} / ${readiness.total} · ${pct}%${
    readiness.toFetchMb ? ` · ${readiness.toFetchMb} MB to fetch` : ""
  }`;

  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-panel border border-line px-4 py-3" aria-label={text}>
        <div className="flex items-center justify-between gap-3">
          <p className="flex min-w-0 items-center gap-2 text-sm text-ink" aria-live="polite">
            <span className="shrink-0 [&_svg]:size-3.5">
              {readiness.pending ? (
                <Icon.Spinner {...ICON} className="animate-spin text-accent" />
              ) : (
                <Icon.ListChecks {...ICON} className="text-faint" />
              )}
            </span>
            <span className="truncate">{text}</span>
          </p>
          <span className="shrink-0 font-mono text-xs text-muted">{figure}</span>
        </div>
        <Progress value={pct} max={100} tone={tone} className="mt-2" />
      </section>

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {rows.map((row) => (
          <Chip
            key={row.key}
            icon={readinessIcon(row.state)}
            label={`${row.label} · ${row.pill}`}
            tip={row.detail}
            dim={row.state === "optional"}
          />
        ))}
      </div>
    </div>
  );
}

function readinessIcon(state: ReadinessRow["state"]) {
  if (state === "ready") return <Icon.Ok {...ICON} className="text-good" />;
  if (state === "pending") return <Icon.Spinner {...ICON} className="animate-spin text-accent" />;
  if (state === "failed") return <Icon.Fail {...ICON} className="text-bad" />;
  if (state === "missing") return <Icon.Download {...ICON} className="text-warn" />;
  return <Icon.Pending {...ICON} className="text-faint" />;
}

/** A small chip: an icon for the state, a name, nothing else. The tooltip says the rest. */
function Chip({
  icon,
  label,
  tip,
  dim,
}: {
  icon: ReactNode;
  label: string;
  tip: string;
  dim?: boolean;
}) {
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
