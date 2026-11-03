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
  ConfirmDialog,
  RelativeTime,
  plural,
} from "../../components/ui";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function IncomingDeliveriesCard({
  onAccepted,
}: {
  onAccepted?: (task_id: number, source_path: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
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
      toast.success(
        "Delivery accepted!",
        "Archive extracted into deliveries/ and verification task queued.",
      );
      if (onAccepted && data.task_id) {
        onAccepted(data.task_id, data.source_path);
      }
    },
    onError: (err: any) => {
      const msg = err?.response?.data?.detail || err?.message || "Could not accept delivery.";
      toast.error("Failed to accept delivery", msg);
    },
  });

  const reject = useMutation({
    mutationFn: (id: string) => api.deleteIncomingDelivery(id),
    onSuccess: () => {
      setRejecting(null);
      queryClient.invalidateQueries({ queryKey: ["incoming-deliveries"] });
      toast.success("Delivery dismissed", "The incoming file archive has been removed.");
    },
    onError: (err: any) => {
      toast.error("Could not dismiss delivery", err?.message);
    },
  });

  const pending = deliveries.data?.filter((d) => d.status === "pending") ?? [];
  if (pending.length === 0) return null;

  return (
    <div className="flex flex-col gap-2.5 rounded-[10px] border border-accent/40 bg-accent/5 p-3 shadow-sm transition-all">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-accent/20 pb-2.5">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2.5 w-2.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-75" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-accent" />
          </span>
          <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-accent">
            <Icon.Wifi size={13} {...ICON} />
            Incoming WiFi {plural(pending.length, "Delivery", "Deliveries")} Awaiting Acceptance
          </span>
          <span className="rounded-full bg-accent/20 px-2 py-0.5 text-2xs font-bold text-accent">
            {pending.length} new
          </span>
        </div>
        <span className="text-xs text-muted">
          Sent by friend/partner over local network · Review before taking custody
        </span>
      </div>

      <div className="flex flex-col gap-2.5">
        {pending.map((delivery) => (
          <div
            key={delivery.id}
            className="flex flex-col gap-2.5 rounded-[8px] border border-line bg-surface p-3 transition-colors hover:border-line-focus"
          >
            {/* Top row: note quote & time */}
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex items-start gap-2">
                <span className="mt-0.5 text-accent">💬</span>
                <div>
                  <p className="font-semibold text-ink text-sm leading-snug">
                    &ldquo;{delivery.note}&rdquo;
                  </p>
                  <p className="mt-0.5 text-xs text-muted">
                    From <span className="font-medium text-ink">{delivery.sender}</span>
                    {delivery.sender_ip ? ` (${delivery.sender_ip})` : ""} ·{" "}
                    <RelativeTime value={delivery.received_at} />
                  </p>
                </div>
              </div>

              {/* Action buttons */}
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  loading={accept.isPending && accept.variables === delivery.id}
                  onClick={() => accept.mutate(delivery.id)}
                  className="bg-good hover:bg-good/90 text-white border-0 shadow-sm"
                >
                  <Icon.Check size={12} {...ICON} />
                  Accept &amp; Import
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setRejecting(delivery)}
                  className="text-faint hover:text-bad hover:bg-bad/10"
                  title="Dismiss and delete archive"
                >
                  <Icon.Delete size={12} {...ICON} />
                  Dismiss
                </Button>
              </div>
            </div>

            {/* Middle row: File specifications & counts */}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1 rounded bg-sunken px-2 py-0.5 font-mono text-ink">
                <Icon.File size={11} {...ICON} />
                {delivery.filename} ({formatBytes(delivery.size_bytes)})
              </span>
              <span className="inline-flex items-center gap-1 rounded bg-sunken px-2 py-0.5 text-muted">
                <strong>{delivery.pairs_count}</strong> account {plural(delivery.pairs_count, "pair")} ({delivery.file_count} files)
              </span>
              {delivery.sessions_count > 0 && (
                <span className="rounded bg-accent/10 px-1.5 py-0.5 text-accent font-medium text-2xs">
                  {delivery.sessions_count} sessions
                </span>
              )}
            </div>

            {/* Preview files pills */}
            {delivery.preview_items && delivery.preview_items.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 pt-0.5">
                <span className="text-2xs text-faint uppercase font-medium">Contents:</span>
                {delivery.preview_items.map((item, idx) => (
                  <span
                    key={idx}
                    className="rounded border border-line/60 bg-sunken/40 px-1.5 py-0.5 font-mono text-2xs text-muted"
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
              This will remove the uploaded archive <strong>{rejecting.filename}</strong> ({formatBytes(rejecting.size_bytes)}) with note &ldquo;{rejecting.note}&rdquo;.
              <span className="mt-2 block text-muted">
                The account files have not been extracted into the vault yet and will be discarded.
              </span>
            </>
          }
          confirmLabel="Dismiss & Delete"
          loading={reject.isPending}
          onConfirm={() => reject.mutate(rejecting.id)}
          onCancel={() => setRejecting(null)}
        />
      )}
    </div>
  );
}
