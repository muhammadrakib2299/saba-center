/**
 * *Explain* in an account's drawer (D221, AI-04): what happened to this account and what to do
 * next, written by the AI from the account's own history. Drawn only on the site, for `ai.use`,
 * once a key is set; nothing is asked until the button is pressed.
 */

import { useMutation, useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, ErrorState } from "../../components/ui";
import { useCan, useOnAServer } from "../account/session";
import { AnswerView } from "./AssistantPage";

export function ExplainAccount({ phone }: { phone: string }) {
  const onAServer = useOnAServer();
  const { can } = useCan();
  const allowed = onAServer && can("ai.use");
  const status = useQuery({ queryKey: ["ai", "status"], queryFn: api.aiStatus, enabled: allowed, staleTime: 60_000 });
  const explain = useMutation({ mutationFn: () => api.aiExplain(phone) });
  if (!allowed || !status.data?.ready) return null;
  return (
    <div className="flex flex-col gap-2">
      {!explain.data && (
        <Button size="sm" onClick={() => explain.mutate()} loading={explain.isPending} title="Ask the AI what happened to this account">
          <Icon.Assistant {...ICON} />
          Explain
        </Button>
      )}
      {explain.isError && <ErrorState error={explain.error} onRetry={() => explain.mutate()} />}
      {explain.data && <AnswerView answer={explain.data.answer} />}
    </div>
  );
}
