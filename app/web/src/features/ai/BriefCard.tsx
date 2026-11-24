/**
 * The day's brief on the dashboard (D221, AI-03): the last 24 hours in a few lines, written by
 * the AI from this site's own reads. Made on demand, or by the schedule at the owner's hour, and
 * kept for the day. Drawn only on the site, for `ai.use`, once a key is set.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, ErrorState, Panel, RelativeTime } from "../../components/ui";
import { useCan, useOnAServer } from "../account/session";
import { AnswerView } from "./AssistantPage";

export function BriefCard() {
  const onAServer = useOnAServer();
  const { can } = useCan();
  const allowed = onAServer && can("ai.use");
  const status = useQuery({ queryKey: ["ai", "status"], queryFn: api.aiStatus, enabled: allowed, staleTime: 60_000 });
  const brief = useQuery({ queryKey: ["ai", "brief"], queryFn: api.aiBrief, enabled: allowed && !!status.data?.ready });
  const queryClient = useQueryClient();
  const make = useMutation({
    mutationFn: () => api.aiMakeBrief(),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ai", "brief"] }),
  });
  if (!allowed || !status.data?.ready) return null;
  const kept = brief.data?.brief ?? null;
  const today = new Date().toISOString().slice(0, 10);
  return (
    <Panel
      title="Today's brief"
      icon={<Icon.Assistant size={13} {...ICON} />}
      meta={kept ? <RelativeTime value={kept.made_at} /> : undefined}
      actions={
        <Button size="sm" variant="ghost" onClick={() => make.mutate()} loading={make.isPending} title="Write it again now">
          <Icon.Refresh {...ICON} />
        </Button>
      }
    >
      <div className="p-3">
        {make.isError && <ErrorState error={make.error} />}
        {kept && kept.day === today ? (
          <AnswerView
            compact
            answer={{
              text: kept.text,
              provider: kept.provider,
              provider_label: kept.provider === "gemini" ? "Gemini" : "Claude",
              model: kept.model,
              tools: [],
              input_tokens: 0,
              output_tokens: 0,
              stopped: kept.stopped,
            }}
          />
        ) : (
          <p className="text-sm text-muted">
            {make.isPending ? "Writing today's brief…" : "No brief yet today. Press the arrow to write one now."}
          </p>
        )}
      </div>
    </Panel>
  );
}
