/**
 * The one question the unreachable ladder puts to a person (§260).
 *
 * *Unreachable* is a fact about the network, so retrying belongs to the app: an account whose
 * dial never reached Telegram is given a fresh exit and asked again — an hour after the miss, then
 * 3, 6 and 12 hours, then daily — for fourteen days, by the hourly `unreachable_sweep`. The verdict
 * *dead* does not belong to the app, because an unreachable account may be alive; so after a week
 * and three real attempts the accounts still in the pool are put here, once, with the evidence.
 *
 * It replaces a click per account. On the operator's other machine 240 unverified accounts were
 * marked dead by hand ahead of any verdict, one at a time; here it is one banner, one list and one
 * button, and the server checks every number again at the moment the button is pressed.
 *
 * The bell's notice (`unreachable_week`) links here with `?review=unreachable`, which opens the
 * list straight away.
 */

import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type UnreachableAccount } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Banner, Button, CountryCell, Modal, RelativeTime, problemOf } from "../../components/ui";

const PARAM = "review";
const VALUE = "unreachable";

export function UnreachableReview() {
  const [params, setParams] = useSearchParams();
  const proposal = useQuery({
    queryKey: ["unreachable-proposal"],
    queryFn: api.unreachableProposal,
    refetchInterval: 60_000,
  });
  const accounts = proposal.data?.accounts ?? [];
  const days = proposal.data?.days ?? 7;
  const reviewing = params.get(PARAM) === VALUE;

  const setReviewing = (open: boolean) => {
    const next = new URLSearchParams(params);
    if (open) next.set(PARAM, VALUE);
    else next.delete(PARAM);
    setParams(next, { replace: true });
  };

  if (!accounts.length && !reviewing) return null;
  return (
    <>
      {accounts.length > 0 && (
        <Banner
          tone="warn"
          icon={<Icon.Alert size={13} {...ICON} />}
          action={
            <Button size="sm" variant="ghost" onClick={() => setReviewing(true)}>
              Review
            </Button>
          }
        >
          {accounts.length} account{accounts.length === 1 ? " has" : "s have"} not reached
          Telegram in {days} days of retries through fresh exits. Nothing is marked dead without
          you.
        </Banner>
      )}
      {reviewing && (
        <ReviewDialog
          accounts={accounts}
          days={days}
          loading={proposal.isLoading}
          onClose={() => setReviewing(false)}
        />
      )}
    </>
  );
}

function ReviewDialog({
  accounts,
  days,
  loading,
  onClose,
}: {
  accounts: UnreachableAccount[];
  days: number;
  loading: boolean;
  onClose: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const markDead = useMutation({
    mutationFn: () => api.markUnreachableDead(accounts.map((account) => account.phone)),
    onSuccess: (result) => {
      const marked = result.marked.length;
      toast.success(
        `${marked} account${marked === 1 ? "" : "s"} marked dead`,
        result.skipped.length
          ? `${result.skipped.length} left out — ${result.skipped[0].reason}`
          : "Set aside under Dead with the evidence on each row. A later sign-in puts one back.",
      );
      for (const key of ["accounts", "account-stats", "unreachable-proposal", "notifications"]) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
      onClose();
    },
    onError: (error) => toast.error("Nothing was marked", problemOf(error)?.detail),
  });

  return (
    <Modal
      width="xl"
      title="Not answered for a week"
      subtitle={`The app kept asking — a fresh exit and a re-verify an hour after each miss, then 3, 6 and 12 hours, then daily. These are still in the pool after ${days} days. Mark them dead, or leave them: the asking goes on for fourteen days either way.`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose} disabled={markDead.isPending}>
            Not now
          </Button>
          <Button
            variant="danger"
            onClick={() => markDead.mutate()}
            loading={markDead.isPending}
            disabled={!accounts.length}
          >
            Mark {accounts.length} dead
          </Button>
        </>
      }
    >
      {loading ? (
        <p className="text-sm text-muted">Reading the list…</p>
      ) : !accounts.length ? (
        <p className="text-sm text-muted">
          Nothing is waiting on this now — every account either answered Telegram or has been
          decided.
        </p>
      ) : (
        <div className="overflow-x-auto scroll-x">
          <table className="w-full min-w-[520px] text-sm">
            <thead>
              <tr className="text-left text-xs text-faint">
                <th className="py-1 pr-3 font-medium">Number</th>
                <th className="py-1 pr-3 font-medium">Country</th>
                <th className="py-1 pr-3 font-medium">No answer since</th>
                <th className="py-1 pr-3 text-right font-medium">Attempts</th>
                <th className="py-1 pr-3 font-medium">Last try</th>
                <th className="py-1 font-medium">Exit now</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((account) => (
                <tr key={account.phone} className="border-t border-line">
                  <td className="py-1.5 pr-3 font-mono tabular-nums">{account.phone_masked}</td>
                  <td className="py-1.5 pr-3">
                    <CountryCell iso={account.country_iso} name={account.country_name} compact />
                  </td>
                  <td className="py-1.5 pr-3">
                    <RelativeTime value={account.since} />
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono tabular-nums">{account.attempts}</td>
                  <td className="py-1.5 pr-3">
                    <RelativeTime value={account.last_at} />
                  </td>
                  <td className="py-1.5 text-xs text-muted">
                    {account.exit ? `${account.exit} · ${account.exit_health ?? "unknown"}` : "none"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}
