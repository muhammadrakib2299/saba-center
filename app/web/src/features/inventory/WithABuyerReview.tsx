/**
 * The numbers for sale that a buyer already has, put to a person (D263).
 *
 * The import holds such a number back (D140). One that was in stock before the buyer's receipt was
 * read stays for sale, and a run could offer it to somebody else. The app finds them and moves
 * none: *Set aside* files the ticked ones as the import does, *Keep for sale* is a person's word
 * that the buyer does not have them. It is about what the row said, and is sent back with it, so
 * that it is never filed over something the buyer said since.
 *
 * All are ticked when the list opens; a row that arrives later is not. The bell's notice (`for_sale_with_a_buyer`) links here with
 * `?review=with-a-buyer`.
 */

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type WithABuyerAccount } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { DataTable, type Column } from "../../components/table";
import { Banner, Button, CountryCell, EmptyState, Modal, RelativeTime, problemOf } from "../../components/ui";
import { answeredWords, bannerWords, rowKey, tickedRows, type BuyerAnswer } from "./withABuyerWords";

const PARAM = "review";
const VALUE = "with-a-buyer";

export function WithABuyerReview() {
  const [params, setParams] = useSearchParams();
  const proposal = useQuery({
    queryKey: ["with-a-buyer-proposal"],
    queryFn: api.withABuyerProposal,
    refetchInterval: 60_000,
  });
  const accounts = proposal.data?.accounts ?? [];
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
          {bannerWords(accounts.length)}
        </Banner>
      )}
      {reviewing && (
        <ReviewDialog
          accounts={accounts}
          loading={proposal.isLoading}
          error={proposal.error}
          onRetry={() => proposal.refetch()}
          onClose={() => setReviewing(false)}
        />
      )}
    </>
  );
}

const COLUMNS: Column<WithABuyerAccount>[] = [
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
    width: "90px",
    value: (row) => row.country_name ?? row.country_iso ?? "",
    render: (row) => <CountryCell iso={row.country_iso} name={row.country_name} compact />,
  },
  { key: "buyer", header: "Buyer", width: "130px", value: (row) => row.buyer, render: (row) => row.buyer },
  { key: "since", header: "Since", width: "110px", value: (row) => row.at, render: (row) => <RelativeTime value={row.at} /> },
  { key: "why", header: "Why", width: "360px", value: (row) => row.why, render: (row) => <span className="text-muted">{row.why}</span> },
];

function ReviewDialog({
  accounts,
  loading,
  error,
  onRetry,
  onClose,
}: {
  accounts: WithABuyerAccount[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  onClose: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  /* The rows the list opened with. From the bell's link that is the first answer, not the first draw. */
  const [openedWith, setOpenedWith] = useState<ReadonlySet<string> | null>(null);
  if (openedWith === null && !loading && !error) setOpenedWith(new Set(accounts.map(rowKey)));
  const [byHand, setByHand] = useState<ReadonlyMap<string, boolean>>(new Map());
  const ticked = useMemo(() => tickedRows(accounts, openedWith ?? new Set(), byHand), [accounts, openedWith, byHand]);
  const phones = useMemo(() => ticked.map((row) => row.phone), [ticked]);

  const answer = useMutation({
    mutationFn: (what: BuyerAnswer) =>
      what === "aside"
        ? api.setAsideWithABuyer(phones)
        : api.keepWithABuyer(ticked.map(({ phone, evidence }) => ({ phone, evidence }))),
    onSuccess: (result, what) => {
      const said = answeredWords(what, result);
      (result.changed.length ? toast.success : toast.info)(said.title, said.hint);
      for (const key of ["accounts", "account-stats", "with-a-buyer-proposal", "notifications"]) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
      onClose();
    },
    onError: (problem) => toast.error("Nothing was changed", problemOf(problem)?.detail),
  });

  return (
    <Modal
      width="xl"
      title="For sale, and a buyer has it"
      subtitle="Set them aside, or keep those the buyer does not have"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose} disabled={answer.isPending}>
            Not now
          </Button>
          <Button
            onClick={() => answer.mutate("keep")}
            loading={answer.isPending && answer.variables === "keep"}
            disabled={!phones.length || answer.isPending}
          >
            Keep {phones.length} for sale
          </Button>
          <Button
            variant="primary"
            onClick={() => answer.mutate("aside")}
            loading={answer.isPending && answer.variables === "aside"}
            disabled={!phones.length || answer.isPending}
          >
            Set {phones.length} aside
          </Button>
        </>
      }
    >
      <div className="h-[360px]">
        <DataTable
          id="with-a-buyer-review"
          rows={accounts}
          columns={COLUMNS}
          getKey={(row) => row.phone}
          rowLabel={(row) => row.phone_masked}
          loading={loading}
          error={error ?? undefined}
          onRetry={onRetry}
          searchable={false}
          selectionBar={false}
          selected={new Set(phones)}
          onSelectedChange={(next) =>
            setByHand(new Map([...byHand, ...accounts.map((row) => [rowKey(row), next.has(row.phone)] as const)]))
          }
          empty={<EmptyState compact title="Nothing to answer" hint="No number for sale is with a buyer" />}
        />
      </div>
    </Modal>
  );
}
