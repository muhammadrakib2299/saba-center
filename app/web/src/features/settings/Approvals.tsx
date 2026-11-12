/**
 * What a program asked for, waiting for a person (D108, D109).
 *
 * A key cannot start a live run by itself: the confirmation a live run needs is a person's.
 * So a program asks, and the ask lands here and on the bell. Approving it starts the run as
 * yours, for exactly the numbers that were asked for; if the stock has changed since, it does
 * not start, and the row says so. Unanswered for half an hour, a request lapses.
 *
 * The panel is not drawn at all until a program has asked for something.
 */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Approval } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  Field,
  Panel,
  Pill,
  RelativeTime,
  inputClass,
  plural,
  problemOf,
} from "../../components/ui";
import { STATE_TONE, STATE_WORD, lapsesIn, namedNumbers, splitRequests } from "./approvalWords";

export function ApprovalsPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [approving, setApproving] = useState<Approval | null>(null);
  const [refusing, setRefusing] = useState<Approval | null>(null);
  const [reason, setReason] = useState("");
  // A request lapses on the clock, so the panel looks at the clock.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 20_000);
    return () => window.clearInterval(timer);
  }, []);

  const list = useQuery({ queryKey: ["approvals"], queryFn: api.approvals, refetchInterval: 10_000 });

  const answered = () => {
    queryClient.invalidateQueries({ queryKey: ["approvals"] });
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };

  const approve = useMutation({
    mutationFn: (id: number) => api.approveRequest(id),
    onSuccess: (row) => {
      setApproving(null);
      answered();
      if (row.state === "approved") {
        toast.success("Run started", `${plural(row.count, "number")} to ${row.buyer_name}. Live run has the console.`);
      } else {
        // The yes was given and the run could not be queued as asked: say why, plainly.
        toast.error("It could not start", row.note ?? undefined);
      }
    },
    onError: (error) => {
      setApproving(null);
      answered();
      toast.error("Could not approve", problemOf(error)?.detail);
    },
  });

  const refuse = useMutation({
    mutationFn: ({ id, why }: { id: number; why: string }) => api.refuseRequest(id, why),
    onSuccess: () => {
      setRefusing(null);
      setReason("");
      answered();
      toast.success("Refused", "Nothing was started.");
    },
    onError: (error) => {
      setRefusing(null);
      answered();
      toast.error("Could not refuse", problemOf(error)?.detail);
    },
  });

  const { waiting, decided } = splitRequests(list.data ?? []);
  if (!waiting.length && !decided.length) return null;

  return (
    <>
      <Panel
        title="Asked by a program"
        icon={<Icon.Shield size={13} {...ICON} />}
        hint="A key cannot start a live run. It asks, and you answer."
        footer={
          waiting.length
            ? `${plural(waiting.length, "request")} waiting. Unanswered, a request lapses after half an hour.`
            : "Nothing is waiting."
        }
      >
        <ul className="flex flex-col gap-2">
          {waiting.map((row) => (
            <li key={row.id} className="rounded-md border border-line bg-warn-soft p-3">
              <p className="text-sm text-fg">{row.summary}</p>
              <p className="mt-1 font-mono text-xs text-muted">{namedNumbers(row.phones_masked)}</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-muted">
                  asked <RelativeTime value={row.created_at} /> · lapses {lapsesIn(row.expires_at, now)}
                </span>
                <span className="flex items-center gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setRefusing(row)}>
                    Refuse
                  </Button>
                  <Button size="sm" variant="primary" onClick={() => setApproving(row)}>
                    Approve…
                  </Button>
                </span>
              </div>
            </li>
          ))}
          {decided.map((row) => (
            <li key={row.id} className="flex flex-col gap-1 rounded-md border border-line p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm text-muted">{row.summary}</span>
                <Pill value={STATE_WORD[row.state] ?? row.state} kind="plain" tone={STATE_TONE[row.state] ?? "neutral"} size="sm" />
              </div>
              <span className="text-xs text-muted">
                {row.decided_by ? `${row.decided_by} · ` : ""}
                <RelativeTime value={row.decided_at ?? row.created_at} />
                {row.note ? ` · ${row.note}` : ""}
              </span>
            </li>
          ))}
        </ul>
      </Panel>

      {approving && (
        <ConfirmDialog
          title="Start this live run?"
          tone="danger"
          body={
            <div className="flex flex-col gap-2">
              <p>{approving.summary}</p>
              <p className="font-mono text-xs text-muted">{namedNumbers(approving.phones_masked, 8)}</p>
              <p>
                It offers {plural(approving.count, "real account")} to {approving.buyer_name} and signs each one
                out when the buyer takes it. That cannot be undone. If the stock has changed since it was asked,
                nothing starts.
              </p>
            </div>
          }
          phrase={approving.buyer_name}
          confirmLabel="Approve and start"
          loading={approve.isPending}
          onConfirm={() => approve.mutate(approving.id)}
          onCancel={() => setApproving(null)}
        />
      )}

      {refusing && (
        <ConfirmDialog
          title="Refuse this request?"
          body={
            <div className="flex flex-col gap-2">
              <p>{refusing.summary}</p>
              <Field label="Why (optional). The program that asked can read it.">
                <input
                  className={inputClass}
                  value={reason}
                  maxLength={500}
                  onChange={(event) => setReason(event.target.value)}
                />
              </Field>
            </div>
          }
          confirmLabel="Refuse"
          loading={refuse.isPending}
          onConfirm={() => refuse.mutate({ id: refusing.id, why: reason })}
          onCancel={() => {
            setRefusing(null);
            setReason("");
          }}
        />
      )}
    </>
  );
}
