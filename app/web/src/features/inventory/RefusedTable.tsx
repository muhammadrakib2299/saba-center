/**
 * The numbers Telegram refused — dead stock, on a screen at last.
 *
 * **D41** takes custody of every readable pair and then lets Telegram decide. A session it
 * refuses is not inventory: the pair goes to `data/quarantine/` with the verdict on it and
 * the account row is removed, which is the right call for every total the operator reads —
 * a revoked session is not stock and counting it as stock is what made 31 of 50 accounts on
 * the operator's laptop a lie.
 *
 * What that left was a population with no screen. Thirty-eight numbers on the operator's own
 * machine had been taken in, dialled and refused, and the only place they appeared was the
 * Imports page's *Dead & broken* list — which showed **files**: a `.session` and a `.json`
 * per number, so every number was there twice, under a filename, with no country and nothing
 * to sort by.
 *
 * They belong here, beside the fates the operator sets by hand, because the question is the
 * same one — *what happened to this number* — and only the answer's author differs. The two
 * are kept in separate tabs for exactly that reason: a fate is a judgement and can be undone;
 * a refusal is Telegram's and cannot.
 */

import { useQuery } from "@tanstack/react-query";

import { api, type RefusedNumber } from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column, type QuickFilter } from "../../components/table";
import { CountryCell, EmptyState, Pill, RelativeTime, dayLabel, timeLabel } from "../../components/ui";

/** Telegram's two verdicts, which mean different things commercially: a revoked session may
 *  sit on a perfectly good number, a ban does not. */
const VERDICT: Record<string, { label: string; tone: "bad" | "warn"; why: string }> = {
  dead_session: {
    label: "dead session",
    tone: "warn",
    why: "Telegram refused the authorisation behind these files. The number itself may be fine — a re-registration would import and be asked again.",
  },
  banned_account: {
    label: "banned",
    tone: "bad",
    why: "Telegram says the account is banned. Unlike a revoked session, this is about the number.",
  },
};

export function RefusedTable({
  search,
  onSearch,
  quick,
}: {
  search: string;
  onSearch: (next: string) => void;
  /** The Inventory tab bar, so leaving this view is where entering it was. */
  quick: QuickFilter;
}) {
  const refused = useQuery({
    queryKey: ["refused", search],
    queryFn: () => api.refusedNumbers({ q: search || undefined, limit: 500 }),
  });
  const rows = refused.data?.items ?? [];

  const columns: Column<RefusedNumber>[] = [
    {
      key: "phone",
      header: "Number",
      width: "196px",
      required: true,
      value: (row) => row.phone_masked ?? "",
      render: (row) => (
        <span className="font-mono text-[12px] text-ink">{row.phone_masked ?? "—"}</span>
      ),
    },
    {
      key: "country",
      header: "Country",
      width: "196px",
      value: (row) => (row.country_iso ? countryName(row.country_iso) : ""),
      /* The quarantine row has never carried a country — it is joined back from the import's
         own line for that number, which is the only place it survives the deleted account. */
      render: (row) =>
        row.country_iso ? (
          <CountryCell iso={row.country_iso} />
        ) : (
          <span className="text-faint">not known</span>
        ),
    },
    {
      key: "reason",
      header: "Telegram said",
      width: "132px",
      filter: "select",
      value: (row) => row.reason,
      render: (row) => {
        const verdict = VERDICT[row.reason];
        return (
          <Pill
            value={verdict?.label ?? row.reason.replace(/_/g, " ")}
            kind="plain"
            size="sm"
            tone={verdict?.tone ?? "bad"}
            title={verdict?.why}
          />
        );
      },
    },
    {
      key: "note",
      header: "Note",
      grow: true,
      width: "260px",
      /* Written at the moment of rejection, in Telegram's own words, by `reject_account`.
         It has been in the database since D41 and on no screen until now. */
      value: (row) => row.note ?? "",
      render: (row) => (
        <span className="line-clamp-1 text-[11.5px] text-muted" title={row.note ?? undefined}>
          {row.note ?? "—"}
        </span>
      ),
    },
    {
      key: "refused_at",
      header: "Refused",
      width: "168px",
      sortable: true,
      value: (row) => row.refused_at,
      render: (row) => (
        <span className="flex flex-col leading-tight" title={new Date(row.refused_at).toLocaleString()}>
          <span className="text-[11.5px] tabular-nums text-muted">{dayLabel(row.refused_at)}</span>
          <span className="text-[10.5px] text-faint">
            {timeLabel(row.refused_at)} · <RelativeTime value={row.refused_at} />
          </span>
        </span>
      ),
    },
    {
      key: "import_id",
      header: "From import",
      width: "116px",
      align: "right",
      hideBelow: "lg",
      value: (row) => row.import_id ?? "",
      render: (row) =>
        row.import_id ? (
          <span className="font-mono tabular-nums text-muted">#{row.import_id}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "files",
      header: "Files kept",
      width: "104px",
      align: "right",
      hideBelow: "xl",
      /* Two for a whole pair. It is worth showing because it is the answer to "is anything
         recoverable" — nothing was destroyed, and one file rather than two says the delivery
         was already half a pair when it arrived. */
      title: "Artefacts held in data/quarantine/ for this number. Nothing is ever destroyed.",
      value: (row) => row.files,
      render: (row) => <span className="font-mono tabular-nums text-muted">{row.files}</span>,
    },
  ];

  return (
    <DataTable
      id="refused"
      rows={rows}
      columns={columns}
      getKey={(row) => `${row.phone_masked}:${row.reason}`}
      search={search}
      onSearchChange={onSearch}
      searchPlaceholder="Number"
      quick={quick}
      loading={refused.isLoading}
      error={refused.error}
      onRetry={() => refused.refetch()}
      striped
      empty={
        <EmptyState
          title={search ? "No refused number matches" : "Telegram has refused nothing"}
          hint={
            search
              ? "Clear the search to see them all."
              : "Every account this app took in has been accepted. Refusals appear here with the verdict Telegram gave."
          }
          icon={<Icon.Alert size={16} {...ICON} />}
          compact
        />
      }
      footer={
        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span>
            {rows.length} number{rows.length === 1 ? "" : "s"} Telegram refused
          </span>
          <span className="text-faint">
            The files are kept in <span className="font-mono">data/quarantine/</span> — nothing is
            destroyed, and re-delivering the folder asks Telegram again.
          </span>
        </span>
      }
    />
  );
}
