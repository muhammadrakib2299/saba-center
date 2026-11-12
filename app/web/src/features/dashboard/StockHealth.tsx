/**
 * Stock health by country — how often a number stops signing in, and how often its login
 * code does not arrive.
 *
 * Two reports the server has always had and no screen read (5c-3). `GET /reports/decay` is
 * the one figure that changes what is worth buying: of the checks made in the window, how many
 * found the account gone. `GET /reports/otp` is where a sale fails for a reason that is not
 * the buyer: a country whose code keeps not arriving points at its route or its exit, not at
 * bad luck. One table, one row a country, because the question is asked by country: *is this
 * stock still good, and does it still sell?*
 *
 * A rate over three checks is not a trend, so a country is listed only once it has enough of
 * either to mean something, and the server's own caveat is printed under the table.
 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { EmptyState, ErrorState, Flag, Panel } from "../../components/ui";
import { ENOUGH, healthRows, type HealthRow } from "./stockHealth";

const percent = (rate: number | null) => (rate === null ? "–" : `${Math.round(rate * 100)}%`);

const COLUMNS: Column<HealthRow>[] = [
  {
    key: "country",
    header: "Country",
    grow: true,
    value: (row) => countryName(row.country) ?? row.country,
    render: (row) => (
      <span className="flex items-center gap-1.5">
        <Flag iso={row.country} size={16} />
        <span className="truncate">{countryName(row.country) ?? row.country}</span>
      </span>
    ),
  },
  { key: "checks", header: "Checked", align: "right", width: "84px", value: (row) => row.checks },
  { key: "lost", header: "Gone", align: "right", width: "70px", value: (row) => row.lost },
  {
    key: "loss",
    header: "Gone, of checked",
    align: "right",
    width: "128px",
    value: (row) => row.lossRate ?? -1,
    render: (row) => (
      <span className={row.lossRate !== null && row.lossRate >= 0.2 ? "text-bad" : undefined}>
        {percent(row.lossRate)}
      </span>
    ),
  },
  { key: "asked", header: "Codes asked", align: "right", width: "104px", value: (row) => row.asked },
  {
    key: "arrival",
    header: "Codes arrived",
    align: "right",
    width: "112px",
    value: (row) => row.arrivalRate ?? 2,
    render: (row) => (
      <span className={row.arrivalRate !== null && row.arrivalRate < 0.8 ? "text-warn" : undefined}>
        {percent(row.arrivalRate)}
      </span>
    ),
  },
];

export function StockHealthPanel() {
  const decay = useQuery({ queryKey: ["report-decay"], queryFn: () => api.decayReport(30), staleTime: 300_000 });
  const codes = useQuery({ queryKey: ["report-otp"], queryFn: api.otpReport, staleTime: 300_000 });
  const rows = healthRows(decay.data, codes.data);
  const error = decay.error ?? codes.error;

  return (
    <Panel
      title="Stock health by country"
      icon={<Icon.Activity size={13} {...ICON} />}
      hint="how often a number is found gone, and how often its login code arrives — last 30 days"
      flush
      bodyClassName="p-0"
      footer={decay.data?.note || undefined}
    >
      {error ? (
        <ErrorState
          error={error}
          onRetry={() => {
            decay.refetch();
            codes.refetch();
          }}
        />
      ) : rows.length === 0 ? (
        <EmptyState
          title={decay.isLoading || codes.isLoading ? "Reading the reports" : "Not enough checks yet"}
          hint={`A country is listed once it has ${ENOUGH} checks or ${ENOUGH} login codes asked for`}
          icon={<Icon.Activity size={16} {...ICON} />}
          compact
        />
      ) : (
        <DataTable id="stock-health" rows={rows} columns={COLUMNS} getKey={(row) => row.country} dense searchable={false} />
      )}
    </Panel>
  );
}
