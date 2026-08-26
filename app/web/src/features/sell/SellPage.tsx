/**
 * Sell — the matrix, the gate, and the run.
 *
 * The dry-run toggle defaults to dry, the limit starts small, and a live run cannot start
 * until the server hands back a confirmation token naming the exact accounts. If the server
 * lists a blocker, the button is replaced by the reason rather than greyed out with no
 * explanation — a disabled button that will not say why is the worst control in software.
 *
 * The matrix carries each buyer's published demand where they publish one. A country where
 * somebody wants forty accounts at $0.55 is a different opportunity from one where they want
 * two at $0.90, and the price alone does not say which.
 */

import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  ApiError,
  type ReadinessSummary,
  type RunPreview,
  type RunRow,
} from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  ConfirmDialog,
  CountryCell,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Stat,
  Tabs,
  cx,
  inputClass,
  problemOf,
  money,
  plural,
  selectClass,
  useTicker,
} from "../../components/ui";

type CountryRow = NonNullable<
  Awaited<ReturnType<typeof api.sellOverview>>["countries"]
>[number];

export function SellPage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  const [buyer, setBuyer] = useState<string | null>(null);
  const [country, setCountry] = useState<string | null>(null);
  const [limit, setLimit] = useState(10);
  const [dryRun, setDryRun] = useState(true);
  const [preview, setPreview] = useState<RunPreview | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"runs" | "reading">("runs");
  /** Which offer's transcript is open. There was nowhere in the app to read one, while the
   *  dry-run ritual, the tour and the run-preview blocker all say to read them first. */
  const [reading, setReading] = useState<number | null>(null);
  /** Which run the operator has asked to stop. */
  const [stopping, setStopping] = useState<RunRow | null>(null);

  const overview = useQuery({ queryKey: ["sell-overview"], queryFn: () => api.sellOverview({}) });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs(), refetchInterval: 5000 });
  const unreviewed = useQuery({
    queryKey: ["offers", "unreviewed"],
    queryFn: () => api.offers({ unreviewed: true }),
    refetchInterval: 30_000,
  });
  /** Why the rest of the inventory is not on this page. `sellOverview` counts what *is*
   *  sellable; nothing counted what is not, and "31 imported, 0 sellable" with no reason
   *  given is the state this operator sat in for three sessions. */
  const readiness = useQuery({
    queryKey: ["readiness-summary"],
    queryFn: () => api.readinessSummary(),
  });

  /** buyer|country → how many that buyer still says they want. */
  const demand = useMemo(() => {
    const map = new Map<string, number>();
    for (const row of prices.data ?? []) {
      if (row.qty_wanted !== null) map.set(`${row.buyer}|${row.country_iso}`, row.qty_wanted);
    }
    return map;
  }, [prices.data]);

  /** country → dial code, from whichever price row carried one. */
  const dial = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of prices.data ?? []) {
      if (row.dial_code && !map.has(row.country_iso)) map.set(row.country_iso, row.dial_code);
    }
    return map;
  }, [prices.data]);

  const phonesFor = async () => {
    const accounts = await api.accounts({
      availability: ["sellable"],
      country: country ? [country] : undefined,
      page_size: limit,
    });
    return accounts.items.map((account) => account.phone);
  };

  /**
   * The exact accounts the preview was issued for.
   *
   * The run used to call `phonesFor()` a *second* time at click, so it was submitted
   * against whatever a fresh query returned rather than the list the operator had just
   * read and typed the buyer's name to confirm. Anything landing in between — a verify
   * finishing, a sale completing, a new import arriving under the default sort — shifted
   * the set. A live run is caught by the confirmation token (**B15**), but only in the
   * worker, after the UI has already said "Live run started"; a dry run has no token and
   * so was never caught at all.
   */
  const previewedPhones = useRef<string[] | null>(null);

  const previewMutation = useMutation({
    mutationFn: async () => {
      const phones = await phonesFor();
      previewedPhones.current = phones;
      return api.previewRun({ buyer: buyer as string, phones, dry_run: dryRun, limit });
    },
    onSuccess: (data) => {
      setPreview(data);
      setError(null);
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "Preview failed."),
  });

  const markRead = useMutation({
    mutationFn: (offerId: number) => api.reviewOffer(offerId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["offers", "unreviewed"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "Could not mark that read."),
  });

  const stopRun = useMutation({
    mutationFn: (runId: number) => api.stopRun(runId),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      toast.success(
        "Stopping",
        `Run #${run.id} will halt after the account it is on — never mid-settlement.`,
      );
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "Could not stop that run."),
  });

  const startRun = useMutation({
    mutationFn: async () => {
      const phones = previewedPhones.current;
      if (!phones?.length) {
        throw new Error("Preview the run again — the list it was confirmed against is gone.");
      }
      return api.startRun({
        buyer: buyer as string,
        phones,
        dry_run: dryRun,
        limit,
        confirm_token: preview?.confirm_token ?? undefined,
      });
    },
    onSuccess: () => {
      const wasDry = preview?.dry_run ?? true;
      const count = preview?.count ?? 0;
      const name = preview?.display_name ?? buyer;
      setPreview(null);
      setTyped("");
      previewedPhones.current = null;
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
      toast.success(
        wasDry ? "Dry run started" : "Live run started",
        `${count} account${count === 1 ? "" : "s"} to ${name}. Watch it below.`,
      );
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "The run was refused."),
  });

  const data = overview.data;
  const activeBuyers = useMemo(
    () => (buyers.data ?? []).filter((row) => row.active),
    [buyers.data],
  );
  const selectedCountry = data?.countries.find((row) => row.country === country);

  const columns: Column<CountryRow>[] = [
    {
      key: "country",
      header: "Country",
      width: "176px",
      sortable: true,
      pin: true,
      required: true,
      value: (row) => `${countryName(row.country)} ${row.country}`,
      render: (row) => <CountryCell iso={row.country} dial={dial.get(row.country)} />,
      total: () => "Total",
    },
    {
      key: "held",
      header: "Held",
      width: "60px",
      align: "right",
      sortable: true,
      value: (row) => row.count,
      render: (row) => <span className="font-medium tabular-nums text-ink">{row.count}</span>,
      total: (shown) => shown.reduce((sum, row) => sum + row.count, 0),
    },
    ...activeBuyers.map<Column<CountryRow>>((entry) => ({
      key: `b_${entry.key}`,
      header: entry.display_name,
      align: "center" as const,
      width: "138px",
      sortable: true,
      group: "Click a price to plan a run",
      value: (row) => row.per_buyer.find((item) => item.buyer === entry.key)?.price_cents ?? 0,
      render: (row) => {
        const cell = row.per_buyer.find((item) => item.buyer === entry.key);
        const isBest = row.best_buyer === entry.key;
        const blocked = !cell || cell.capacity === "full" || cell.price_cents === null;
        const wanted = demand.get(`${entry.key}|${row.country}`);
        return (
          <button
            type="button"
            disabled={blocked}
            onClick={(event) => {
              event.stopPropagation();
              setBuyer(entry.key);
              setCountry(row.country);
              setLimit(Math.min(row.count, wanted && wanted > 0 ? wanted : 10));
              setError(null);
            }}
            title={
              blocked
                ? cell?.capacity === "full"
                  ? `${entry.display_name} is full for ${row.country.toUpperCase()}`
                  : `No usable price from ${entry.display_name}`
                : `${row.reason} · click to plan a run`
            }
            className={cx(
              "press inline-flex items-center gap-1 rounded-[6px] px-1.5 py-[3px] tabular-nums",
              blocked && "cursor-not-allowed text-faint line-through",
              !blocked && isBest && "bg-good-soft font-semibold text-good hover:brightness-95",
              !blocked && !isBest && "text-muted hover:bg-sunken hover:text-ink",
            )}
          >
            {cell?.price_cents !== null && cell?.price_cents !== undefined
              ? money(cell.price_cents)
              : "—"}
            {!blocked && wanted !== undefined && (
              <span
                className={cx(
                  "rounded px-1 text-[10px] font-semibold",
                  wanted === 0 ? "bg-neutral-soft text-neutral" : "bg-accent-soft text-accent",
                )}
                title={`${entry.display_name} still wants ${wanted}`}
              >
                ×{wanted}
              </span>
            )}
            {!blocked && cell?.price_age_seconds !== null && (
              <Age seconds={cell?.price_age_seconds} />
            )}
          </button>
        );
      },
    })),
    {
      key: "expected",
      header: "Expected",
      width: "96px",
      align: "right",
      sortable: true,
      value: (row) => row.expected_cents,
      render: (row) => (
        <span className="font-medium tabular-nums text-ink">{money(row.expected_cents)}</span>
      ),
      total: (shown) => money(shown.reduce((sum, row) => sum + row.expected_cents, 0)),
    },
  ];

  return (
    <Page>
      <PageHeader
        title="Sell"
        icon={<Icon.Sell size={17} {...ICON} />}
        subtitle={
          data
            ? `${data.sellable_total} sellable · ${plural(data.countries.length, "country", "countries")} with stock`
            : "Working out what is sellable"
        }
        actions={
          <Button onClick={() => overview.refetch()} loading={overview.isFetching}>
            <Icon.Refresh size={12} {...ICON} />
            Recalculate
          </Button>
        }
      />

      <PageFill>
        {/* Three rows now: stats, the blocker strip, then the matrix — which is the one
            that takes the slack. With two row sizes the strip inherited `1fr` and grew
            to fill the page while the matrix was squeezed underneath it. */}
        <div className="grid h-full min-h-0 grid-rows-[auto_auto_minmax(0,1fr)] gap-3">
          <Grid cols={4}>
            <Stat
              label="Sellable"
              value={data?.sellable_total ?? 0}
              icon={<Icon.Inventory size={13} {...ICON} />}
              loading={overview.isLoading}
              tone="good"
              sub={`across ${plural(data?.countries.length ?? 0, "country", "countries")}`}
            />
            <Stat
              label="Expected at best prices"
              value={money(data?.expected_total_cents)}
              icon={<Icon.Money size={13} {...ICON} />}
              loading={overview.isLoading}
              tone="accent"
              sub="routing each country to whoever pays most"
            />
            <Stat
              label="Price age"
              value={
                data?.price_age_seconds !== null && data?.price_age_seconds !== undefined ? (
                  <Age seconds={data.price_age_seconds} />
                ) : (
                  "—"
                )
              }
              icon={<Icon.Clock size={13} {...ICON} />}
              loading={overview.isLoading}
              sub={
                data?.unpriced_countries.length
                  ? `${data.unpriced_countries.length} countries have no usable price`
                  : "every country with stock is priced"
              }
            />
            <Stat
              label="Replies to read"
              value={unreviewed.data?.length ?? 0}
              icon={<Icon.Alert size={13} {...ICON} />}
              loading={unreviewed.isLoading}
              tone={(unreviewed.data?.length ?? 0) > 0 ? "warn" : "good"}
              sub="a reply nobody classified sold nothing and taught nothing"
              onClick={() => setTab("reading")}
            />
          </Grid>

          <HoldingTheRestBack summary={readiness.data} loading={readiness.isLoading} />

          <div className="grid min-h-0 grid-cols-1 gap-3 xl:grid-cols-[1.5fr_1fr]">
            <Panel
              title="Buyer × country"
              icon={<Icon.Globe size={13} {...ICON} />}
              hint="click a price to plan a run"
              fill
              bodyClassName="p-0"
              rise={1}
              busy={overview.isFetching}
              tourId="sell-matrix"
            >
              <DataTable
                id="sell-matrix"
                rows={data?.countries ?? []}
                columns={columns}
                getKey={(row) => row.country}
                totals
                striped
                loading={overview.isLoading}
                error={overview.error}
                onRetry={() => overview.refetch()}
                dense
                empty={
                  <EmptyState
                    title="Nothing sellable"
                    hint="Import and verify accounts first, then pull buyer prices."
                    icon={<Icon.Inventory size={16} {...ICON} />}
                  />
                }
              />
            </Panel>

            <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
              <Panel
                title={
                  buyer
                    ? `Offer ${country?.toUpperCase()} to ${
                        activeBuyers.find((row) => row.key === buyer)?.display_name ?? buyer
                      }`
                    : "Plan a run"
                }
                icon={<Icon.Play size={13} {...ICON} />}
                hint={selectedCountry ? `${selectedCountry.count} held` : undefined}
                rise={2}
                actions={
                  buyer && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setBuyer(null);
                        setCountry(null);
                        setError(null);
                      }}
                    >
                      <Icon.X size={11} {...ICON} />
                      Clear
                    </Button>
                  )
                }
              >
                {!buyer ? (
                  <EmptyState
                    title="Pick a price from the matrix"
                    hint="Clicking a cell sets the buyer, the country, and a sensible batch size."
                    icon={<Icon.Sell size={16} {...ICON} />}
                    compact
                  />
                ) : (
                  <>
                    <div className="grid grid-cols-2 gap-2.5">
                      <Field label="How many">
                        <input
                          type="number"
                          min={1}
                          max={selectedCountry?.count ?? 999}
                          className={inputClass}
                          value={limit}
                          onChange={(event) => setLimit(Math.max(1, Number(event.target.value)))}
                        />
                      </Field>
                      <Field label="Mode">
                        <select
                          className={selectClass}
                          value={dryRun ? "dry" : "live"}
                          onChange={(event) => setDryRun(event.target.value === "dry")}
                        >
                          <option value="dry">Dry run</option>
                          <option value="live">Live — signs accounts out</option>
                        </select>
                      </Field>
                    </div>

                    <Button
                      variant={dryRun ? "primary" : "danger"}
                      className="mt-2.5 w-full"
                      loading={previewMutation.isPending}
                      onClick={() => previewMutation.mutate()}
                    >
                      <Icon.Check size={12} {...ICON} />
                      Preview what would happen
                    </Button>

                    {!dryRun && (
                      <p className="mt-2 flex items-start gap-1.5 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[11.5px] leading-relaxed text-bad">
                        <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
                        A live run signs each sold account out and deletes its session
                        permanently.
                      </p>
                    )}

                    {error && (
                      <p className="mt-2 flex items-start gap-1.5 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[11.5px] text-bad">
                        <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
                        {error}
                      </p>
                    )}
                  </>
                )}
              </Panel>

              <Panel fill bodyClassName="p-0" rise={3}>
                <Tabs
                  value={tab}
                  onChange={setTab}
                  tabs={[
                    { value: "runs", label: "Runs", icon: <Icon.Activity size={12} {...ICON} /> },
                    {
                      value: "reading",
                      label: "Needs reading",
                      icon: <Icon.Alert size={12} {...ICON} />,
                      count: unreviewed.data?.length ?? 0,
                    },
                  ]}
                />

                <div className="scroll-area min-h-0 flex-1">
                  {tab === "runs" ? (
                    (runs.data?.length ?? 0) === 0 ? (
                      <EmptyState
                        title="No runs yet"
                        hint="A dry run costs nothing and tells you exactly what a live one would do."
                        icon={<Icon.Play size={16} {...ICON} />}
                        compact
                      />
                    ) : (
                      <ul>
                        {(runs.data ?? []).map((run) => (
                          <li
                            key={run.id}
                            className="row-hover flex items-center gap-2 border-b border-line px-3 py-1.5 text-[12px] last:border-0"
                          >
                            <Pill
                              value={run.dry_run ? "dry" : "live"}
                              kind="plain"
                              tone={run.dry_run ? "neutral" : "bad"}
                            />
                            <span className="min-w-0 flex-1 truncate">
                              <span className="font-medium text-ink">{run.buyer}</span>
                              <span className="ml-1 text-faint">#{run.id}</span>
                              {run.stop_reason && run.stop_reason !== "completed" && (
                                <span className="ml-1.5 text-warn">({run.stop_reason})</span>
                              )}
                            </span>
                            <span className="shrink-0 tabular-nums text-muted">
                              <span className="text-good">{run.sold}</span>/{run.candidate_count}
                            </span>
                            {run.unknown > 0 && (
                              <span className="shrink-0 tabular-nums text-warn">
                                {run.unknown}?
                              </span>
                            )}
                            <span className="w-[58px] shrink-0 text-right font-medium tabular-nums text-ink">
                              {money(run.earned_cents)}
                            </span>
                            <span className="w-[54px] shrink-0 text-right text-[11px] text-faint">
                              <RelativeTime value={run.started_at} />
                            </span>
                            {["running", "queued"].includes(run.state) && (
                              <Button
                                size="sm"
                                variant="ghost"
                                loading={stopRun.isPending && stopRun.variables === run.id}
                                onClick={() => setStopping(run)}
                              >
                                Stop
                              </Button>
                            )}
                          </li>
                        ))}
                      </ul>
                    )
                  ) : (unreviewed.data?.length ?? 0) === 0 ? (
                    <EmptyState
                      title="Nothing waiting"
                      hint="Every reply was classified, and no offer ended flagged."
                      icon={<Icon.Ok size={16} {...ICON} />}
                      compact
                    />
                  ) : (
                    <ul>
                      {(unreviewed.data ?? []).map((offer) => (
                        <li
                          key={offer.id}
                          className="row-hover border-b border-line px-3 py-1.5 last:border-0"
                        >
                          <div className="flex items-center gap-2 text-[12px]">
                            <span className="font-mono text-[11.5px] text-ink">
                              {offer.phone_masked}
                            </span>
                            <span className="text-muted">{offer.buyer}</span>
                            <Pill value={offer.state} kind="plain" tone="warn" />
                          </div>
                          <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-muted">
                            {offer.detail ?? "No detail recorded."}
                          </p>
                          <div className="mt-1 flex gap-1.5">
                            <Button size="sm" variant="ghost" onClick={() => setReading(offer.id)}>
                              <Icon.Search size={11} {...ICON} />
                              Read it
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              loading={markRead.isPending && markRead.variables === offer.id}
                              onClick={() => markRead.mutate(offer.id)}
                            >
                              <Icon.Check size={11} {...ICON} />
                              Mark read
                            </Button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </Panel>
            </div>
          </div>
        </div>
      </PageFill>

      {reading !== null && <TranscriptModal offerId={reading} onClose={() => setReading(null)} />}

      {stopping && (
        <ConfirmDialog
          title={`Stop run #${stopping.id}?`}
          confirmLabel="Stop after this account"
          loading={stopRun.isPending}
          onCancel={() => setStopping(null)}
          onConfirm={() => {
            stopRun.mutate(stopping.id);
            setStopping(null);
          }}
          body={
            <p className="text-[12.5px] leading-relaxed text-muted">
              The account it is working on right now finishes, including its settlement —
              a run is never abandoned half-way through the one-way door. Nothing after that
              is offered.
            </p>
          }
        />
      )}

      {preview && (
        <Modal
          width="lg"
          title={preview.dry_run ? "Dry run" : "This cannot be undone"}
          subtitle={
            preview.dry_run
              ? "The conversation is opened and the transcript is real. The number and the login code are never sent, so no account is handed over."
              : "Each confirmed sale signs that account out and deletes its session file permanently."
          }
          icon={
            preview.dry_run ? (
              <Icon.Play size={16} {...ICON} />
            ) : (
              <Icon.Alert size={16} {...ICON} />
            )
          }
          onClose={() => {
            setPreview(null);
            setTyped("");
          }}
          footer={
            <>
              <Button
                onClick={() => {
                  setPreview(null);
                  setTyped("");
                }}
              >
                Cancel
              </Button>
              {preview.blockers.length === 0 && (
                <Button
                  variant={preview.dry_run ? "primary" : "danger"}
                  loading={startRun.isPending}
                  disabled={!preview.dry_run && typed.trim() !== preview.confirmation_phrase}
                  onClick={() => startRun.mutate()}
                >
                  {preview.dry_run ? "Start dry run" : `Sell ${preview.count} accounts`}
                </Button>
              )}
            </>
          }
        >
          <p className="text-[12.5px] text-ink">
            <strong className="font-semibold">{preview.count}</strong> account
            {preview.count === 1 ? "" : "s"} will be offered to{" "}
            <strong className="font-semibold">{preview.display_name}</strong>
            {preview.expected_revenue_cents > 0 && (
              <>
                , for an expected{" "}
                <strong className="font-semibold">{money(preview.expected_revenue_cents)}</strong>
              </>
            )}
            .
          </p>

          {preview.blockers.length > 0 && (
            <div className="mt-3 rounded-[8px] bg-warn-soft p-2.5">
              <p className="text-[12px] font-semibold text-warn">This run cannot start:</p>
              <ul className="mt-1 space-y-0.5 text-[12px] text-warn">
                {preview.blockers.map((blocker) => (
                  <li key={blocker} className="flex gap-1.5">
                    <span>·</span>
                    <span>{blocker}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {preview.warnings.length > 0 && (
            <ul className="mt-2.5 space-y-1 text-[12px] text-muted">
              {preview.warnings.map((warning) => (
                <li key={warning} className="flex gap-1.5">
                  <Icon.Info size={12} {...ICON} className="mt-0.5 shrink-0 text-faint" />
                  <span>{warning}</span>
                </li>
              ))}
            </ul>
          )}

          {!preview.dry_run && preview.blockers.length === 0 && (
            <div className="mt-3 rounded-[8px] bg-bad-soft p-3">
              <p className="mb-2.5 flex items-start gap-1.5 text-[12px] font-medium leading-relaxed text-bad">
                <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
                Each confirmed sale signs that account out and deletes its session file
                permanently. This cannot be undone.
              </p>
              <Field label={`Type “${preview.confirmation_phrase}” to continue`}>
                <input
                  className={inputClass}
                  value={typed}
                  autoFocus
                  onChange={(event) => setTyped(event.target.value)}
                />
              </Field>
            </div>
          )}

          <div className="mt-3">
            <p className="mb-1 text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
              Exactly these accounts
            </p>
            <ul className="scroll-area grid max-h-40 grid-cols-2 gap-x-4 rounded-[8px] border border-line bg-sunken p-2 font-mono text-[11px] text-muted sm:grid-cols-3">
              {preview.candidates.map((phone) => (
                <li key={phone}>{phone}</li>
              ))}
            </ul>
          </div>
        </Modal>
      )}
    </Page>
  );
}


/**
 * The verbatim exchange behind one verdict.
 *
 * `GET /offers/{id}/transcript` has existed since P2 and no screen called it, so there was
 * nowhere in the product to do the thing the dry-run ritual, the tour and the run-preview
 * blocker all insist on: *read the transcripts before enabling live runs*.
 *
 * Buyer text is untrusted input (SECURITY §6). It renders as a React text node in a
 * monospace block — never as markup, never through `dangerouslySetInnerHTML`.
 */
function TranscriptModal({ offerId, onClose }: { offerId: number; onClose: () => void }) {
  const transcript = useQuery({
    queryKey: ["transcript", offerId],
    queryFn: () => api.transcript(offerId),
  });

  return (
    <Modal
      width="lg"
      title={`Transcript — offer #${offerId}`}
      subtitle="Exactly what was said, in order. This is the evidence behind the verdict."
      icon={<Icon.Activity size={16} {...ICON} />}
      onClose={onClose}
    >
      {transcript.isLoading && <p className="text-[12.5px] text-muted">Reading…</p>}
      {transcript.isError && (
        <p className="text-[12.5px] text-bad">
          {problemOf(transcript.error)?.detail ?? "That transcript could not be read."}
        </p>
      )}
      {transcript.data && (
        <ul className="scroll-area max-h-[60vh] space-y-1.5">
          {transcript.data.messages.map((line, index) => (
            <li
              key={index}
              className={cx(
                "rounded-[7px] px-2.5 py-1.5 font-mono text-[11.5px] leading-relaxed",
                line.direction === "out"
                  ? "bg-accent-soft text-ink"
                  : line.direction === "in"
                    ? "bg-sunken text-ink"
                    : "text-faint",
              )}
            >
              <span className="mr-2 select-none text-[10px] uppercase tracking-[0.06em] text-faint">
                {line.direction === "out" ? "us" : line.direction === "in" ? "them" : "·"}
              </span>
              {line.text}
            </li>
          ))}
          {!transcript.data.messages.length && (
            <li className="text-[12.5px] text-muted">Nothing was recorded for this offer.</li>
          )}
        </ul>
      )}
    </Modal>
  );
}

/** What each readiness check means when it is the reason an account is not sellable.
 *
 *  The key is the check that failed *first*. Counting every failure would report "28 need
 *  verifying, 28 need an exit" about the same 28 accounts and hide that one fix clears both,
 *  so each account appears exactly once, under the thing to fix next. */
const BLOCKER_COPY: Record<string, { label: string; fix: string }> = {
  alive: { label: "Not verified yet", fix: "Verify them on Inventory" },
  exit: { label: "No working exit", fix: "Check proxies on Ops" },
  credentials: { label: "Missing API credentials", fix: "Re-import with the sidecar" },
  twofa: { label: "2FA set, password not held", fix: "Add the password on the account" },
  country: { label: "Country unknown", fix: "Set it on the account" },
  buyer: { label: "No buyer wants that country", fix: "Pull prices, or enable a buyer" },
};

/**
 * The other half of the page: everything that is *not* sellable, and why.
 *
 * `sellOverview` answers "what can I sell?" and the four stats above it are all drawn from
 * that. Nothing answered "and why not the rest?" — so an inventory reading *31 imported, 0
 * sellable* gave the operator a number and no next step. This is the work list.
 */
function HoldingTheRestBack({
  summary,
  loading,
}: {
  summary: ReadinessSummary | undefined;
  loading: boolean;
}) {
  const rows = Object.entries(summary?.blockers ?? {}).sort((a, b) => b[1] - a[1]);
  if (loading || !summary || rows.length === 0) return null;

  const stuck = rows.reduce((sum, [, count]) => sum + count, 0);

  return (
    <Panel
      title="Holding the rest back"
      icon={<Icon.Alert size={13} {...ICON} />}
      hint={`${stuck} of ${summary.total} not sellable · ${summary.in_flight} in flight`}
      rise={1}
    >
      <div className="flex flex-wrap gap-2">
        {rows.map(([key, count]) => {
          const copy = BLOCKER_COPY[key] ?? { label: key, fix: "" };
          return (
            <div
              key={key}
              className="flex min-w-[168px] flex-1 items-baseline gap-2 rounded-[8px] bg-sunken px-3 py-2"
            >
              <span className="font-mono text-[15px] font-medium tabular-nums text-ink">
                {count}
              </span>
              <span className="min-w-0">
                <span className="block truncate text-[12px] text-ink">{copy.label}</span>
                {copy.fix && (
                  <span className="block truncate text-[11px] text-muted">{copy.fix}</span>
                )}
              </span>
            </div>
          );
        })}
      </div>
    </Panel>
  );
}
