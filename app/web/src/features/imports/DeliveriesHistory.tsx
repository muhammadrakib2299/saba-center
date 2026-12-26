/**
 * Every delivery that has come in (D215): the *Deliveries* tab beside the import history.
 *
 * The card above the wizard shows the deliveries still waiting, because somebody has to act on
 * them. Once one is accepted it left the page, and nothing said who sent what, when, or which
 * import it became. This tab is that record: all of them, newest first, with the sender (a key's
 * name, or the WiFi device), the note they wrote, what came in it, its state, and who accepted it.
 * Read-only: accepting and refusing stay on the card, where the waiting ones are.
 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { IncomingDelivery } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { bytes } from "../../components/format";
import { DataTable, type Column } from "../../components/table";
import { EmptyState, ErrorState, Loading, Pill, RelativeTime } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { useLocalMode } from "../account/session";
import { deliveryContents, deliveryState } from "./deliveryWords";

export function DeliveriesHistory() {
  const hubClosed = useLocalMode();
  // The same list the card reads, all states; it shares the card's key prefix so an accept or
  // a refusal there refreshes this too.
  const deliveries = useQuery({
    queryKey: ["incoming-deliveries", "all"],
    queryFn: () => api.incomingDeliveries(),
    refetchInterval: 30_000,
    refetchOnWindowFocus: true,
  });

  if (deliveries.isLoading) return <Loading label="Reading the deliveries" />;
  if (deliveries.error) return <ErrorState error={deliveries.error} onRetry={() => deliveries.refetch()} />;

  // Four, where there were six: the note is the sender's own words and sits under their name, and
  // who accepted a delivery is the rest of its state (D270).
  const columns: Column<IncomingDelivery>[] = [
    {
      key: "sender",
      header: "From",
      grow: true,
      width: "260px",
      value: (row) => `${row.sender} ${row.note ?? ""}`,
      render: (row) => (
        <Tooltip tip={row.sender_ip ? `Sent from ${row.sender_ip}` : undefined}>
          <span className="block min-w-0 leading-tight">
            <span className="block truncate text-ink">{row.sender || "unknown"}</span>
            {row.note && <span className="block truncate text-xs text-muted">{row.note}</span>}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "contents",
      header: "Accounts",
      width: "190px",
      value: (row) => row.pairs_count,
      render: (row) => (
        <span className="text-sm">
          {deliveryContents(row)} <span className="text-faint">· {bytes(row.size_bytes)}</span>
        </span>
      ),
    },
    {
      key: "received",
      header: "Received",
      width: "130px",
      sortable: true,
      value: (row) => row.received_at,
      render: (row) => (
        <span className="text-sm text-muted">
          <RelativeTime value={row.received_at} />
        </span>
      ),
    },
    {
      key: "state",
      header: "State",
      width: "260px",
      value: (row) => deliveryState(row, hubClosed).label,
      render: (row) => {
        const state = deliveryState(row, hubClosed);
        return (
          <span className="flex min-w-0 items-center gap-2">
            <Pill kind="plain" value={state.label} tone={state.tone} size="sm" title={state.hint} />
            {row.accepted_at && (
              <span className="truncate text-xs text-muted">
                {row.accepted_by ? `by ${row.accepted_by} · ` : ""}
                <RelativeTime value={row.accepted_at} />
              </span>
            )}
          </span>
        );
      },
    },
  ];

  return (
    <DataTable
      id="import-deliveries"
      rows={deliveries.data ?? []}
      columns={columns}
      getKey={(row) => row.id}
      dense
      empty={
        <EmptyState
          icon={<Icon.Upload size={16} {...ICON} />}
          title="No delivery yet"
          hint="A partner with an import key, or a device on this WiFi, sends one to the upload page"
        />
      }
    />
  );
}
