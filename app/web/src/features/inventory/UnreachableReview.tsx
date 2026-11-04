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
import { DataTable, type Column } from "../../components/table";
import { Banner, Button, CountryCell, EmptyState, Modal, RelativeTime, problemOf } from "../../components/ui";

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
          {accounts.length} account{accounts.length === 1 ? "" : "s"} unreachable for {days} days
        </Banner>
      )}
      {reviewing && (
        <ReviewDialog
          accounts={accounts}
          days={days}
          loading={proposal.isLoading}
          error={proposal.error}
          onRetry={() => proposal.refetch()}
          onClose={() => setReviewing(false)}
        />
      )}
    </>
  );
}

const COLUMNS: Column<UnreachableAccount>[] = [
  {
    key: "number",
    header: "Number",
    width: "140px",
    value: (row) => row.phone_masked,
    render: (row) => <span className="font-mono tabular-nums">{row.phone_masked}</span>,
  },
  {
    key: "country",
    header: "Country",
    width: "150px",
    value: (row) => row.country_name ?? row.country_iso ?? "",
    render: (row) => <CountryCell iso={row.country_iso} name={row.country_name} compact />,
  },
  {
    key: "attempts",
    header: "Attempts",
    width: "90px",
    align: "right",
    value: (row) => row.attempts,
    render: (row) => <span className="font-mono tabular-nums">{row.attempts}</span>,
  },
  { key: "last", header: "Last try", width: "120px", value: (row) => row.last_at, render: (row) => <RelativeTime value={row.last_at} /> },
  { key: "since", header: "Since", width: "120px", value: (row) => row.since, render: (row) => <RelativeTime value={row.since} /> },
];

function ReviewDialog({
  accounts,
  days,
  loading,
  error,
  onRetry,
  onClose,
}: {
  accounts: UnreachableAccount[];
  days: number;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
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
          : "Set aside under Dead; a later sign-in puts one back",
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
      subtitle={`Still unreachable after ${days} days of retries through fresh exits`}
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
      <div className="h-[360px]">
        <DataTable
          id="unreachable-review"
          rows={accounts}
          columns={COLUMNS}
          getKey={(row) => row.phone}
          loading={loading}
          error={error ?? undefined}
          onRetry={onRetry}
          searchable={false}
          empty={<EmptyState compact title="Nothing waiting" hint="Every account answered or has been decided" />}
        />
      </div>
    </Modal>
  );
}
