/**
 * Dead & broken — the artefacts an import could not turn into stock.
 *
 * Two things were wrong here, and they were the same thing twice.
 *
 * **It counted files and called them numbers.** A refused pair puts two rows in quarantine —
 * the session and its sidecar — so 58 dead numbers arrived as 116 rows. The tab badge tried
 * to correct for that by counting distinct `phone_masked`, and a mask is lossy: three pairs
 * in the live data collide (`963995271718` and `963991941718` both mask to `96399…718`), so
 * the badge said **55** while the sidebar and `/health` said **58** about the same rows. The
 * grouping key is now the filename stem, which carries the number in full, is already on the
 * wire, and is used as a key and never shown in place of the mask.
 *
 * **It had no way out.** `POST /quarantine/resolve` has existed since the day quarantine
 * started filling with sessions Telegram had correctly refused, and `docs/UI-UX.md` §4.7 says
 * this screen carries "every skipped artefact with its reason and a resolve action". There
 * was none, so 58 numbers badged the rail for ever — and *a notification you cannot act on is
 * a worry with no exit, and the operator learns to ignore the bell.*
 *
 * Resolving deletes nothing. The files stay with their verdict; the row records that a person
 * has looked.
 */

import { useMemo, useState } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type QuarantineItem } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Pill,
  RelativeTime,
  dayLabel,
  plural,
  timeLabel,
} from "../../components/ui";
import {
  REASON_LABEL,
  REASON_TONE,
  groupQuarantine,
  problemDetail,
  type QuarantineGroup,
} from "./vocabulary";
import { Tooltip } from "../../components/tooltip";

export function QuarantinePanel({
  query,
  onOpenReport,
  controlsPortal,
}: {
  query: UseQueryResult<QuarantineItem[]>;
  onOpenReport: (importId: number) => void;
  /** The tab bar slot the view menu is drawn into. */
  controlsPortal?: Element | null;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [reason, setReason] = useState("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  /** A pending bulk resolve, held until the operator confirms what it covers. */
  const [confirming, setConfirming] = useState<{ label: string; body: string; body2?: string; run: () => void } | null>(
    null,
  );

  const groups = useMemo(() => groupQuarantine(query.data ?? []), [query.data]);

  const counts = useMemo(() => {
    const out: Record<string, number> = { all: groups.length };
    for (const group of groups) out[group.reason] = (out[group.reason] ?? 0) + 1;
    return out;
  }, [groups]);

  const shown = reason === "all" ? groups : groups.filter((group) => group.reason === reason);

  const resolve = useMutation({
    mutationFn: (body: { ids?: number[]; reason?: string }) => api.resolveQuarantine(body),
    onSuccess: (changed) => {
      setSelected(new Set());
      setConfirming(null);
      // The rail's badge, the notices and this list all count the same rows.
      ["quarantine", "health", "notifications", "imports"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      const numbers = new Set(changed.filter((row) => row.phone_masked).map((row) => row.filename.replace(/\.[^.]+$/, "")));
      toast.success(
        "Marked as seen",
        `${plural(numbers.size || changed.length, "number")} cleared from the list. The files are untouched.`,
      );
    },
    onError: (error) => {
      setConfirming(null);
      toast.error("Could not resolve those", problemDetail(error));
    },
  });

  const askResolveSelected = () => {
    const chosen = shown.filter((group) => selected.has(group.key));
    const ids = chosen.flatMap((group) => group.ids);
    setConfirming({
      label: `Mark ${plural(chosen.length, "number")} as seen`,
      body: `${plural(chosen.length, "number")} will stop being reported as work owed.`,
      body2: `Nothing is deleted: ${ids.length} file${ids.length === 1 ? "" : "s"} stay in data/quarantine/ with the verdict on them, and re-importing a resolved pair still works.`,
      run: () => resolve.mutate({ ids }),
    });
  };

  const askResolveReason = (key: string) => {
    setConfirming({
      label: `Mark every "${REASON_LABEL[key] ?? key}" as seen`,
      body: `All ${plural(counts[key] ?? 0, "number")} filed under ${REASON_LABEL[key] ?? key} will stop being reported as work owed.`,
      body2:
        "Nothing is deleted. The files stay in data/quarantine/ with the verdict on them, and re-importing a resolved pair still works.",
      run: () => resolve.mutate({ reason: key }),
    });
  };

  const columns: Column<QuarantineGroup>[] = [
    {
      key: "phone",
      header: "Number",
      width: "132px",
      required: true,
      value: (row) => row.phoneMasked ?? row.files[0],
      render: (row) =>
        row.phoneMasked ? (
          <span className="font-mono text-xs text-ink">{row.phoneMasked}</span>
        ) : (
          <span className="font-mono text-xs text-faint">no number</span>
        ),
    },
    {
      key: "reason",
      header: "Reason",
      width: "168px",
      filter: "select",
      sortable: true,
      value: (row) => row.reason,
      render: (row) => (
        <Pill
          size="sm"
          kind="plain"
          value={REASON_LABEL[row.reason] ?? row.reason}
          tone={REASON_TONE[row.reason] ?? "warn"}
          title={row.reason}
        />
      ),
    },
    {
      key: "note",
      header: "What happened",
      grow: true,
      /* Wrapped, not ellipsed. This column is the one sentence saying why a file is on this
         page, and `ellipsis` cut it at the width of whatever was left over after the fixed
         columns — so the half that named the cause was routinely the half that went. */
      value: (row) => row.note ?? "",
      render: (row) => (
        <span className="block whitespace-pre-wrap break-words text-muted">{row.note ?? "—"}</span>
      ),
    },
    {
      key: "files",
      header: "Files",
      width: "180px",
      hideBelow: "lg",
      value: (row) => row.files.join(" "),
      render: (row) => (
        <Tooltip tip={row.files.join("\n")}>
          <span className="truncate font-mono text-xs text-faint">
            {/* One number, both halves of its pair. Two rows for one event was the whole
                confusion; naming the extensions keeps the detail without the second row. */}
            {row.files.length === 1
              ? row.files[0]
              : `${row.files.length} files · ${row.files
                  .map((name) => name.slice(name.lastIndexOf(".")))
                  .join(" ")}`}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "import",
      header: "From",
      width: "84px",
      hideBelow: "xl",
      value: (row) => row.importId ?? 0,
      render: (row) =>
        row.importId ? (
          <Button
            size="sm"
            variant="link"
            title="Open that import's report"
            onClick={(event) => {
              event.stopPropagation();
              onOpenReport(row.importId as number);
            }}
          >
            #{row.importId}
          </Button>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "when",
      header: "Date & time",
      width: "168px",
      sortable: true,
      value: (row) => row.createdAt,
      render: (row) => (
        <Tooltip tip={new Date(row.createdAt).toLocaleString()}>
          <span className="flex flex-col leading-tight">
            <span className="text-ink">{dayLabel(row.createdAt)}</span>
            <span className="text-xs text-faint">
              <span className="font-mono tabular-nums">{timeLabel(row.createdAt)}</span>
              {" · "}
              <RelativeTime value={row.createdAt} />
            </span>
          </span>
        </Tooltip>
      ),
    },
  ];

  return (
    <>
      <DataTable
        id="quarantine"
        rows={shown}
        columns={columns}
        getKey={(row) => row.key}
        loading={query.isLoading}
        error={query.error}
        onRetry={() => query.refetch()}
        dense
        controlsPortal={controlsPortal}
        searchPlaceholder="Number, file or reason"
        selected={selected}
        onSelectedChange={setSelected}
        selectionActions={() => (
          <Button size="sm" variant="primary" loading={resolve.isPending} onClick={askResolveSelected}>
            <Icon.Check size={11} {...ICON} />
            Mark as seen
          </Button>
        )}
        quick={{
          value: reason,
          onChange: (next) => {
            setReason(next);
            setSelected(new Set());
          },
          options: [
            { value: "all", label: "All", count: counts.all },
            ...Object.keys(counts)
              .filter((key) => key !== "all")
              .sort((a, b) => (counts[b] ?? 0) - (counts[a] ?? 0))
              .map((key) => ({
                value: key,
                label: REASON_LABEL[key] ?? key,
                count: counts[key],
                title: key,
              })),
          ],
        }}
        toolbar={
          reason !== "all" && (counts[reason] ?? 0) > 0 ? (
            <Button size="sm" variant="ghost" onClick={() => askResolveReason(reason)}>
              <Icon.CheckCheck size={12} {...ICON} />
              Mark all {counts[reason]} as seen
            </Button>
          ) : undefined
        }
        empty={
          <EmptyState
            title={reason === "all" ? "Nothing set aside" : "Nothing left under that reason"}
            hint={
              reason === "all"
                ? "Accounts Telegram refused, and files that arrived broken or half a pair, wait here. A session with no .json is often what a finished sale leaves behind, not a fault."
                : "Everything of this kind has been dealt with."
            }
            icon={<Icon.Ok size={16} {...ICON} />}
          />
        }
      />

      {confirming && (
        <ConfirmDialog
          title={confirming.label}
          confirmLabel="Mark as seen"
          loading={resolve.isPending}
          icon={<Icon.Check size={16} {...ICON} />}
          onCancel={() => setConfirming(null)}
          onConfirm={confirming.run}
          body={
            <div className="space-y-2">
              <p>{confirming.body}</p>
              {confirming.body2 && <p className="text-muted">{confirming.body2}</p>}
            </div>
          }
        />
      )}
    </>
  );
}

/**
 * How many **numbers** are sitting in quarantine.
 *
 * The one number the tab badge, the rail badge and this table must agree on. Derived from the
 * same grouping the table uses, so they cannot drift.
 */
export function quarantineCount(rows: QuarantineItem[] | undefined): number {
  return rows ? groupQuarantine(rows).length : 0;
}
