/**
 * The recovery pass — what the app found in progress when it last started, and the button
 * that runs the same check again.
 *
 * After a crash or a power cut some offers were in the middle of something. At every start
 * the app goes through them and never sends anything a second time: an offer whose number had
 * not gone out is ended and its account handed back; one whose number may be with the buyer is
 * held for a person. `GET /sell/recovery` has always told what that pass found, and
 * `POST /sell/recovery` runs it again — and neither had a screen (5c-3). The only way to see
 * the result was the log, and the only way to run it was to restart.
 *
 * It lives on *Live runs*, because that is where a person looks after a restart to see what
 * became of the run that was going. The pass is refused while a run is running — it rewrites
 * every offer in flight — and the server says which run, in its own words.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Recovery } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Button, Modal, RelativeTime, Row, plural, problemOf } from "../../components/ui";
import { useCan } from "../account/session";

/** The three things a pass can find, in the words a person needs. */
export const RECOVERY_WORDS: { key: keyof Omit<Recovery, "at">; label: string; means: string }[] = [
  {
    key: "needs_attention",
    label: "Waiting for you",
    means: "The number may be with the buyer. The account is held until you settle the offer.",
  },
  {
    key: "resumable",
    label: "Sale recorded, sign-out not finished",
    means: "The money is on record. Settling the offer finishes our sign-out.",
  },
  {
    key: "aborted",
    label: "Ended, account handed back",
    means: "The number had not gone out. Nothing was lost, and a new run can offer it.",
  },
];

/** How many offers the pass found anything to say about. */
export function recoveryCount(found: Recovery | undefined): number {
  return found ? found.needs_attention.length + found.resumable.length + found.aborted.length : 0;
}

export function RecoveryButton() {
  const [open, setOpen] = useState(false);
  const found = useQuery({ queryKey: ["sell-recovery"], queryFn: api.recovery, staleTime: 30_000 });
  const waiting = found.data?.needs_attention.length ?? 0;

  return (
    <>
      <Button
        variant="ghost"
        onClick={() => setOpen(true)}
        title="What the app found in progress when it last started"
      >
        <Icon.Reset size={12} {...ICON} />
        Recovery{waiting > 0 ? ` · ${waiting} waiting` : ""}
      </Button>
      {open && <RecoveryModal found={found.data} onClose={() => setOpen(false)} />}
    </>
  );
}

function RecoveryModal({ found, onClose }: { found: Recovery | undefined; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();

  const run = useMutation({
    mutationFn: api.runRecovery,
    onSuccess: (result) => {
      queryClient.setQueryData(["sell-recovery"], result);
      ["runs", "notifications", "accounts"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      const total = recoveryCount(result);
      toast.success(
        "Recovery pass finished",
        total === 0 ? "Nothing was in progress." : `${plural(total, "offer")} looked at.`,
      );
    },
    // 409 while a run is going: the server names the run, and that sentence is the answer.
    onError: (error) => toast.error("The pass did not run", problemOf(error)?.detail),
  });

  return (
    <Modal
      title="Recovery pass"
      subtitle="What was in progress when the app last started"
      icon={<Icon.Reset size={15} {...ICON} />}
      onClose={onClose}
      footer={
        can("sell.run") ? (
          <Button variant="primary" size="sm" loading={run.isPending} onClick={() => run.mutate()}>
            Run the pass now
          </Button>
        ) : undefined
      }
    >
      <p className="mb-3 text-sm text-muted">
        After a crash or a power cut, the app checks every offer that was in the middle of
        something. It never sends anything a second time.
      </p>
      <Row label="Last pass">
        {found?.at ? <RelativeTime value={found.at} /> : "not since this data was created"}
      </Row>
      {RECOVERY_WORDS.map((row) => {
        const ids = found?.[row.key] ?? [];
        return (
          <Row key={row.key} label={row.label}>
            <span className="block">
              {ids.length === 0 ? "none" : plural(ids.length, "offer")}
              {ids.length > 0 && (
                <span className="ml-1.5 font-mono text-xs text-muted">
                  {ids
                    .slice(0, 8)
                    .map((id) => `#${id}`)
                    .join(" ")}
                  {ids.length > 8 ? " …" : ""}
                </span>
              )}
            </span>
            {ids.length > 0 && <span className="block text-xs text-muted">{row.means}</span>}
          </Row>
        );
      })}
    </Modal>
  );
}
