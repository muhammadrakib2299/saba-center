/**
 * Files that could not become accounts — where the bell's *"files that could not become
 * accounts"* sends you.
 *
 * The open list was fetched on this page and drawn nowhere, and `POST /quarantine/resolve` —
 * the other half of §113 — had no caller. So a heap of correctly-refused files was reported as
 * work owed until somebody used the API. Here each kind is named in words and can be marked as
 * seen. **Nothing is deleted**: the files stay in `data/quarantine/` with the verdict they got.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { QuarantineItem } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Button, Panel, plural, problemOf } from "../../components/ui";
import { useCan } from "../account/session";

/** Every `QuarantineReason` the server writes, as a person reads it. */
export const HELD_ASIDE_REASON: Record<string, string> = {
  orphan_session: "A session file with no details file beside it",
  orphan_sidecar: "A details file with no session file beside it",
  bad_sidecar: "A details file that could not be read",
  bad_session: "A session file that could not be read",
  legacy_marker: "An old-format marker, not an account",
  collision: "A pair that names two numbers: the file name says one, its .json another",
  dead_session: "Telegram holds no sign-in for it any more",
  banned_account: "Telegram says the account is banned",
};

export function reasonWords(reason: string): string {
  return HELD_ASIDE_REASON[reason] ?? reason.replace(/_/g, " ");
}

export function HeldAsidePanel({ query }: { query: UseQueryResult<QuarantineItem[]> }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();
  const resolve = useMutation({
    mutationFn: (body: { ids?: number[]; reason?: string }) => api.resolveQuarantine(body),
    onSuccess: (changed) => {
      queryClient.invalidateQueries({ queryKey: ["quarantine"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["health"] });
      toast.success("Marked as seen", `${plural(changed.length, "file")} — nothing was deleted.`);
    },
    onError: (error) => toast.error("Could not mark them as seen", problemOf(error)?.detail),
  });

  const items = query.data ?? [];
  if (items.length === 0) return null;

  const groups = new Map<string, QuarantineItem[]>();
  for (const item of items) groups.set(item.reason, [...(groups.get(item.reason) ?? []), item]);
  const mayResolve = can("inventory.write");

  return (
    <Panel
      title="Held aside"
      icon={<Icon.Alert size={13} {...ICON} />}
      meta={String(items.length)}
      hint="Files that could not become accounts. They stay in data/quarantine; marking them as seen deletes nothing"
      className="shrink-0"
      actions={
        mayResolve && (
          <Button
            size="sm"
            variant="ghost"
            loading={resolve.isPending && resolve.variables?.ids !== undefined}
            onClick={() => resolve.mutate({ ids: items.map((item) => item.id) })}
            title="Every file listed here, seen. Nothing is deleted"
          >
            Mark all as seen
          </Button>
        )
      }
    >
      <ul className="flex flex-col divide-y divide-line">
        {[...groups.entries()].map(([reason, rows]) => (
          <li key={reason} className="flex items-start gap-3 py-2 first:pt-0 last:pb-0">
            <span className="min-w-0 flex-1">
              <span className="block text-sm text-ink">
                {reasonWords(reason)} <span className="text-muted">· {plural(rows.length, "file")}</span>
              </span>
              <span className="mt-0.5 block truncate font-mono text-xs text-muted">
                {rows
                  .slice(0, 4)
                  .map((row) => row.phone_masked ?? row.filename)
                  .join(" · ")}
                {rows.length > 4 ? ` and ${rows.length - 4} more` : ""}
              </span>
            </span>
            {mayResolve && (
              <Button
                size="sm"
                variant="ghost"
                loading={resolve.isPending && resolve.variables?.reason === reason}
                onClick={() => resolve.mutate({ reason })}
                title="Seen: stop reporting these. Nothing is deleted"
              >
                Mark as seen
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
