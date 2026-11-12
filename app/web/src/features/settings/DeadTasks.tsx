/**
 * Work that gave up — the list the bell's *"background work gave up"* counts, and the place
 * it sends you.
 *
 * Until 5c the notice opened Site Settings, where no task was listed, and `POST
 * /tasks/{id}/dismiss` — built for exactly this notice — had no caller. The one way out was
 * the API. Here each task says what it was about and why it stopped, and offers the two
 * answers a person has: **Retry**, only where the server will queue it again (an import, a chat
 * scan — everything else is retried by the sweep that made it), and **Dismiss**, which changes
 * nothing about the task but that someone has seen it.
 *
 * Work withdrawn on purpose — *Cancel*, *Stop importing*, a deleted account — is never here:
 * withdrawing it was the decision (`Task.withdraw`).
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { DeadTask } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Button, ErrorState, Panel, RelativeTime, plural, problemOf } from "../../components/ui";
import { useCan } from "../account/session";

export function DeadTasksPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();
  const tasks = useQuery({ queryKey: ["tasks", "dead"], queryFn: api.deadTasks, refetchInterval: 15_000 });

  const settle = () => {
    queryClient.invalidateQueries({ queryKey: ["tasks", "dead"] });
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };
  const retry = useMutation({
    mutationFn: (task: DeadTask) => api.retryTask(task.id),
    onSuccess: (_, task) => {
      settle();
      toast.success("Queued again", `${task.kind}${task.about ? ` — ${task.about}` : ""}`);
    },
    onError: (error) => toast.error("Could not retry", problemOf(error)?.detail),
  });
  const dismiss = useMutation({
    mutationFn: (task: DeadTask) => api.dismissTask(task.id),
    onSuccess: settle,
    onError: (error) => toast.error("Could not dismiss", problemOf(error)?.detail),
  });

  if (tasks.error) return <ErrorState error={tasks.error} onRetry={() => tasks.refetch()} />;
  const rows = tasks.data ?? [];
  // Nothing to say when nothing gave up: the panel is the notice's destination, not a fixture.
  if (rows.length === 0) return null;

  const mayChangeStock = can("inventory.write");
  const mayRetry = (task: DeadTask) =>
    task.retryable && (mayChangeStock || (task.kind === "import_path" && can("imports.run")));

  return (
    <Panel
      title="Work that gave up"
      icon={<Icon.Alert size={13} {...ICON} />}
      hint="Every attempt was spent. Retry where it can be queued again, or dismiss it once you have read why"
      footer={`${plural(rows.length, "task")} nobody has looked at`}
    >
      <ul className="flex flex-col divide-y divide-line">
        {rows.map((task) => (
          <li key={task.id} className="flex items-start gap-3 py-2 first:pt-0 last:pb-0">
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-mono text-sm text-ink">{task.kind}</span>
                {task.about && <span className="font-mono text-sm text-muted">{task.about}</span>}
                <span className="text-xs text-faint">
                  #{task.id} · {plural(task.attempts, "attempt")} · <RelativeTime value={task.gave_up_at} />
                </span>
              </span>
              {task.last_error && <span className="mt-0.5 block break-words text-xs text-bad">{task.last_error}</span>}
            </span>
            <span className="flex shrink-0 gap-1.5">
              {mayRetry(task) && (
                <Button
                  size="sm"
                  loading={retry.isPending && retry.variables?.id === task.id}
                  onClick={() => retry.mutate(task)}
                  title="Queue it again with a clean slate"
                >
                  Retry
                </Button>
              )}
              {mayChangeStock && (
                <Button
                  size="sm"
                  variant="ghost"
                  loading={dismiss.isPending && dismiss.variables?.id === task.id}
                  onClick={() => dismiss.mutate(task)}
                  title="Seen: stop reporting it. Nothing about the task changes"
                >
                  Dismiss
                </Button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
