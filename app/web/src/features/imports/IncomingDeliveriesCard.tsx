/**
 * Incoming Deliveries Card — Review and accept account packages sent over WiFi or API.
 *
 * When a friend or partner uploads account files (.session + .json) over the local WiFi network,
 * the server stages the package with its short note without automatically starting the import.
 * This component lets the operator review the sender, note, file count, and preview items,
 * and click "Accept & Import" to extract the files and begin verification.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { IncomingDelivery } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ConfirmDialog,
  RelativeTime,
  plural,
  problemOf,
} from "../../components/ui";
import { bytes } from "../../components/format";
import { deliveryState } from "./deliveryWords";
import { useOnAServer } from "../account/session";

export function IncomingDeliveriesCard({
  onAccepted,
}: {
  onAccepted?: (task_id: number, source_path: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const onAServer = useOnAServer();
  const [rejecting, setRejecting] = useState<IncomingDelivery | null>(null);

  // A delivery arrives from another device, unannounced, so this has to look on its own — but
  // not every 3 s for ever: a quarter of a minute, and again whenever the operator comes back
  // to the tab, is as fresh as a card nobody is staring at needs to be. An upload from this
  // page invalidates the query directly.
  const deliveries = useQuery({
    queryKey: ["incoming-deliveries"],
    queryFn: () => api.incomingDeliveries("pending"),
    refetchInterval: 15_000,
    refetchOnWindowFocus: true,
  });

  const accept = useMutation({
    mutationFn: (id: string) => api.acceptIncomingDelivery(id),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["incoming-deliveries"] });
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
      queryClient.invalidateQueries({ queryKey: ["imports"] });
      toast.success("Delivery accepted", "Unpacked and queued for import");
      if (onAccepted && data.task_id) {
        onAccepted(data.task_id, data.source_path);
      }
    },
    onError: (err: unknown) => {
      const msg = problemOf(err)?.detail || (err instanceof Error ? err.message : "Could not accept delivery.");
      toast.error("Failed to accept delivery", msg);
    },
  });

  const sendAgain = useMutation({
    mutationFn: (id: string) => api.sendIncomingDeliveryAgain(id),
    onSuccess: () => {
      void deliveries.refetch();
      toast.success("Back in line", "It is sent to the hub on the next pass");
    },
    onError: (err) =>
      toast.error("Could not send it again", problemOf(err)?.detail || "Try again in a moment."),
  });

  const reject = useMutation({
    mutationFn: (id: string) => api.deleteIncomingDelivery(id),
    onSuccess: () => {
      setRejecting(null);
      queryClient.invalidateQueries({ queryKey: ["incoming-deliveries"] });
      toast.success("Delivery dismissed");
    },
    onError: (err: unknown) => {
      toast.error("Could not dismiss delivery", problemOf(err)?.detail || (err instanceof Error ? err.message : undefined));
    },
  });

  const pending = deliveries.data?.filter((d) => d.status === "pending") ?? [];
  if (deliveries.isError)
    return (
      <Callout
        tone="bad"
        action={
          <Button size="sm" onClick={() => deliveries.refetch()}>
            Retry
          </Button>
        }
      >
        Incoming deliveries could not be read
      </Callout>
    );
  if (pending.length === 0) return null;

  return (
    <div className="flex flex-col gap-2.5 rounded-panel border border-accent-line bg-accent-soft p-3 shadow-sm transition-all">
      <div className="flex items-center gap-2 border-b border-accent-line pb-2.5">
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-accent" />
        {onAServer ? (
          <Icon.Imports size={14} {...ICON} className="text-accent" />
        ) : (
          <Icon.Wifi size={14} {...ICON} className="text-accent" />
        )}
        <span className="text-sm font-medium text-ink">
          {plural(pending.length, "delivery", "deliveries")} waiting to be accepted
        </span>
      </div>

      <div className="flex flex-col gap-2.5">
        {pending.map((delivery) => (
          <div
            key={delivery.id}
            className="flex flex-col gap-2.5 rounded-panel border border-line bg-surface p-3"
          >
            {/* Top row: note quote & time */}
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex items-start gap-2">
                <div>
                  <p className="font-semibold text-ink text-sm leading-snug">
                    &ldquo;{delivery.note}&rdquo;
                  </p>
                  <p className="mt-0.5 text-xs text-muted">
                    From <span className="font-medium text-ink">{delivery.sender}</span>
                    {delivery.sender_ip ? ` (${delivery.sender_ip})` : ""} ·{" "}
                    <RelativeTime value={delivery.received_at} />
                  </p>
                  {/* An import of this delivery did not finish (review I4). The delivery is
                      kept rather than removed with the stop, and this is the line that says
                      why it is back, and what Accept does a second time. */}
                  {/* A client's delivery (D234): it goes to the hub by itself, and is never
                      accepted here. The line says where it has got to, in the hub's words when
                      the hub refused it. */}
                  {delivery.hub && (
                    <p className={`mt-1 text-xs ${delivery.hub.state === "parked" || delivery.hub.error ? "text-warn" : "text-muted"}`}>
                      {deliveryState(delivery).label === "parked" ? "The hub refused it: " : "A client's delivery, for the hub: "}
                      {deliveryState(delivery).hint}
                    </p>
                  )}
                  {delivery.stopped_at && (
                    <p className="mt-1 text-xs text-warn">
                      Its import stopped before the end, <RelativeTime value={delivery.stopped_at} />.
                      Accept imports the rest — what is already in is skipped.
                    </p>
                  )}
                </div>
              </div>

              {/* Action buttons */}
              <div className="flex items-center gap-2">
                {delivery.hub ? (
                  delivery.hub.state === "parked" && (
                    <Button
                      size="sm"
                      variant="primary"
                      loading={sendAgain.isPending && sendAgain.variables === delivery.id}
                      onClick={() => sendAgain.mutate(delivery.id)}
                    >
                      Send again
                    </Button>
                  )
                ) : (
                  <Button
                    size="sm"
                    variant="primary"
                    loading={accept.isPending && accept.variables === delivery.id}
                    onClick={() => accept.mutate(delivery.id)}
                  >
                    <Icon.Check {...ICON} />
                    Accept
                  </Button>
                )}
                {/* While the hub has it and has not checked it, center's copy is the only one
                    that could be sent again: no Dismiss until the hub has said how it came out. */}
                {delivery.hub?.state !== "sent" && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setRejecting(delivery)}
                    title="Deletes the uploaded archive"
                  >
                    Dismiss
                  </Button>
                )}
              </div>
            </div>

            {/* Middle row: File specifications & counts */}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1 rounded-sm bg-sunken px-2 py-0.5 font-mono text-ink">
                <Icon.File size={11} {...ICON} />
                {delivery.filename} ({bytes(delivery.size_bytes)})
              </span>
              <span className="inline-flex items-center gap-1 rounded-sm bg-sunken px-2 py-0.5 text-muted">
                <strong>{delivery.pairs_count}</strong> account {delivery.pairs_count === 1 ? "pair" : "pairs"} ({plural(delivery.file_count, "file")})
              </span>
              {delivery.sessions_count > 0 && (
                <span className="rounded-sm bg-accent-soft px-1.5 py-0.5 text-accent font-medium text-2xs">
                  {delivery.sessions_count} sessions
                </span>
              )}
            </div>

            {/* Preview files pills */}
            {delivery.preview_items && delivery.preview_items.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 pt-0.5">
                <span className="text-xs text-muted">Contents</span>
                {delivery.preview_items.map((item, idx) => (
                  <span
                    key={idx}
                    className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 font-mono text-2xs text-muted"
                  >
                    {item}
                  </span>
                ))}
                {delivery.file_count > delivery.preview_items.length && (
                  <span className="text-2xs text-faint">
                    +{delivery.file_count - delivery.preview_items.length} more
                  </span>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      {rejecting && (
        <ConfirmDialog
          title={`Dismiss delivery from ${rejecting.sender}?`}
          icon={<Icon.Alert size={16} {...ICON} />}
          tone="danger"
          body={
            <>
              Deletes <strong>{rejecting.filename}</strong> ({bytes(rejecting.size_bytes)}); nothing was imported from it.
            </>
          }
          confirmLabel="Dismiss"
          loading={reject.isPending}
          onConfirm={() => reject.mutate(rejecting.id)}
          onCancel={() => setRejecting(null)}
        />
      )}
    </div>
  );
}
