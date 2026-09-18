/**
 * Exits — every endpoint a Telegram connection leaves through, and whether it answers.
 *
 * **It moved here from Settings on 2026-09-11 (§219), at the operator's request**, and the
 * move is the right way round: Settings is where you *decide* things, and this decides
 * nothing. An exit's health is something that happened to the machine — the same kind of fact
 * as the log beside it — and the two are read together, because "why did that run fail at
 * 04:05" and "was the exit dead at 04:05" are one question asked twice.
 *
 * Self-contained, unlike the tab it replaced: it owns its query and its *Check now*, so the
 * page hosting it needs to know nothing but where to put it.
 *
 * One line per endpoint is deliberate, and older than this file — a provider that varies only
 * the password (kookeey puts the country there) would otherwise draw seven identical rows for
 * one outage.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ProxyRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import { Button, EmptyState, Panel, Pill, RelativeTime, problemOf } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
};

/** How many exits are not answering. Read by the Activity page for the tab's badge. */
export function useDeadExits(): number {
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  return (proxies.data ?? []).filter((row) => row.health === "dead").length;
}

export function ExitsPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      else toast.success("Exits checked", `${checked.length} answered.`);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => (
        <span className="font-mono text-sm">
          {row.kind}://{row.host}:{row.port}
          {row.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
        </span>
      ),
    },
    {
      key: "health",
      header: "Health",
      width: "210px",
      filter: "select",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? undefined}>
          <span className="flex items-center gap-1.5">
            <Pill
              value={row.health}
              kind="plain"
              dot
              tone={
                row.health === "ok"
                  ? "good"
                  : row.health === "degraded"
                    ? "warn"
                    : row.health === "dead"
                      ? "bad"
                      : "neutral"
              }
            />
            {/* Why, not just whether. A lapsed subscription and a vanished host both read
                "dead", and they need completely different fixes. */}
            {row.last_code && row.last_code !== "reachable" && (
              <span className="text-xs text-bad">{EXIT_REASON[row.last_code] ?? row.last_code}</span>
            )}
            {row.fail_count > 0 && (
              <span className="text-xs text-muted">{row.fail_count} fails</span>
            )}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "accounts",
      header: "Accounts",
      width: "84px",
      align: "right",
      sortable: true,
      value: (row) => row.accounts,
    },
    {
      key: "checked",
      header: "Checked",
      width: "110px",
      sortable: true,
      value: (row) => row.last_check_at ?? "",
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.last_check_at} />
        </span>
      ),
    },
  ];

  return (
    <Panel
      title="Exits"
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="every Telegram connection leaves through one of these"
      bodyClassName="p-0"
      actions={
        <Button size="sm" loading={check.isPending} onClick={() => check.mutate()}>
          <Icon.Refresh size={11} {...ICON} />
          Check now
        </Button>
      }
      footer={
        single
          ? "One exit serves every account: if it fails, every offer fails at once."
          : undefined
      }
    >
      <DataTable
        id="exits"
        rows={rows}
        columns={columns}
        getKey={(row) => row.id}
        loading={proxies.isLoading}
        error={proxies.error}
        onRetry={() => proxies.refetch()}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        empty={
          <EmptyState
            title="No proxies configured"
            hint="Imported accounts carry their own exit in the sidecar file."
            icon={<Icon.Globe size={16} {...ICON} />}
            compact
          />
        }
      />
    </Panel>
  );
}
