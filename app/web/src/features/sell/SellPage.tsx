/**
 * Sell — the matrix, the gate, and the run.
 *
 * The dry-run toggle defaults to dry, the limit starts small, and a live run cannot start
 * until the server hands back a confirmation token naming the exact accounts. If the server
 * lists a blocker, the button is replaced by the reason rather than greyed out with no
 * explanation — a disabled button that will not say why is the worst control in software.
 *
 * The matrix now carries each buyer's published demand where they publish one: a country
 * where somebody wants forty accounts at $0.55 is a different opportunity from one where
 * they want two at $0.90, and the price alone does not say which.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type RunPreview } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  CountryCell,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SkeletonRows,
  Stat,
  Td,
  Th,
  cx,
  inputClass,
  money,
  selectClass,
} from "../../components/ui";

export function SellPage() {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [buyer, setBuyer] = useState<string | null>(null);
  const [country, setCountry] = useState<string | null>(null);
  const [limit, setLimit] = useState(10);
  const [dryRun, setDryRun] = useState(true);
  const [preview, setPreview] = useState<RunPreview | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);

  const overview = useQuery({ queryKey: ["sell-overview"], queryFn: () => api.sellOverview({}) });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs(), refetchInterval: 5000 });
  const unreviewed = useQuery({
    queryKey: ["offers", "unreviewed"],
    queryFn: () => api.offers({ unreviewed: true }),
    refetchInterval: 30_000,
  });

  /** buyer|country → how many that buyer still says they want. */
  const demand = useMemo(() => {
    const map = new Map<string, number>();
    for (const row of prices.data ?? []) {
      if (row.qty_wanted !== null) map.set(`${row.buyer}|${row.country_iso}`, row.qty_wanted);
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

  const previewMutation = useMutation({
    mutationFn: async () =>
      api.previewRun({ buyer: buyer as string, phones: await phonesFor(), dry_run: dryRun, limit }),
    onSuccess: (data) => {
      setPreview(data);
      setError(null);
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "Preview failed."),
  });

  const startRun = useMutation({
    mutationFn: async () =>
      api.startRun({
        buyer: buyer as string,
        phones: await phonesFor(),
        dry_run: dryRun,
        limit,
        confirm_token: preview?.confirm_token ?? undefined,
      }),
    onSuccess: () => {
      const wasDry = preview?.dry_run ?? true;
      const count = preview?.count ?? 0;
      setPreview(null);
      setTyped("");
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
      toast.success(
        wasDry ? "Dry run started" : "Live run started",
        `${count} account${count === 1 ? "" : "s"} to ${preview?.display_name ?? buyer}. Watch it below.`,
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

  return (
    <Page>
      <PageHeader
        title="Sell"
        icon={<Icon.Send size={18} />}
        subtitle={
          data
            ? `${data.sellable_total} sellable · ${data.countries.length} countries with stock`
            : "Working out what is sellable"
        }
        actions={
          <Button onClick={() => overview.refetch()} loading={overview.isFetching}>
            <Icon.Refresh size={13} />
            Recalculate
          </Button>
        }
      />

      <PageBody className="space-y-4">
        <Grid cols={4}>
          <Stat
            label="Sellable"
            value={data?.sellable_total ?? 0}
            icon={<Icon.Package size={14} />}
            loading={overview.isLoading}
            tone="good"
          />
          <Stat
            label="Expected at best prices"
            value={money(data?.expected_total_cents)}
            icon={<Icon.Dollar size={14} />}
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
            icon={<Icon.Clock size={14} />}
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
            icon={<Icon.Alert size={14} />}
            loading={unreviewed.isLoading}
            tone={(unreviewed.data?.length ?? 0) > 0 ? "warn" : "good"}
            sub="a reply nobody classified sold nothing and taught nothing"
          />
        </Grid>

        {/* --------------------------------------------------------- matrix */}
        <Panel
          title="Buyer × country"
          icon={<Icon.Globe size={14} />}
          hint="click a price to plan a run · ×n is how many that buyer still wants"
          loading={overview.isLoading}
          busy={overview.isFetching}
          error={overview.error}
          onRetry={() => overview.refetch()}
          skeleton={<SkeletonRows rows={8} cols={5} />}
          bodyClassName="p-0"
        >
          {(data?.countries.length ?? 0) === 0 ? (
            <EmptyState
              title="Nothing sellable"
              hint="Import and verify accounts first, then pull buyer prices."
              icon={<Icon.Package size={20} />}
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="110px">Country</Th>
                  <Th align="right" width="70px">
                    Held
                  </Th>
                  {activeBuyers.map((row) => (
                    <Th key={row.key} align="center">
                      {row.display_name}
                    </Th>
                  ))}
                  <Th align="right" width="110px">
                    Expected
                  </Th>
                </tr>
              </thead>
              <tbody>
                {(data?.countries ?? []).map((row) => (
                  <tr key={row.country} className={cx(country === row.country ? "bg-accent-soft" : "row-hover")}>
                    <Td>
                      <CountryCell iso={row.country} />
                    </Td>
                    <Td align="right" className="text-muted">
                      {row.count}
                    </Td>
                    {activeBuyers.map((entry) => {
                      const cell = row.per_buyer.find((item) => item.buyer === entry.key);
                      const isBest = row.best_buyer === entry.key;
                      const blocked =
                        !cell || cell.capacity === "full" || cell.price_cents === null;
                      const wanted = demand.get(`${entry.key}|${row.country}`);
                      return (
                        <Td key={entry.key} align="center">
                          <button
                            type="button"
                            disabled={blocked}
                            onClick={() => {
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
                              "inline-flex items-center gap-1.5 rounded-[6px] px-2 py-1 tabular-nums transition-colors",
                              blocked && "cursor-not-allowed text-faint line-through",
                              !blocked &&
                                isBest &&
                                "bg-good-soft font-semibold text-good hover:brightness-95",
                              !blocked && !isBest && "text-muted hover:bg-sunken hover:text-ink",
                            )}
                          >
                            {cell?.price_cents !== null && cell?.price_cents !== undefined
                              ? money(cell.price_cents)
                              : "—"}
                            {!blocked && wanted !== undefined && (
                              <span
                                className={cx(
                                  "rounded px-1 py-px text-[10.5px] font-semibold",
                                  wanted === 0
                                    ? "bg-neutral-soft text-neutral"
                                    : "bg-accent-soft text-accent",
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
                        </Td>
                      );
                    })}
                    <Td align="right" className="font-medium">
                      {money(row.expected_cents)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        {/* ------------------------------------------------------ the plan */}
        {buyer && (
          <Panel
            title={`Offer ${country?.toUpperCase()} to ${
              activeBuyers.find((row) => row.key === buyer)?.display_name ?? buyer
            }`}
            icon={<Icon.Play size={14} />}
            hint={
              selectedCountry
                ? `${selectedCountry.count} held · ${selectedCountry.reason}`
                : undefined
            }
            actions={
              <Button
                variant="ghost"
                onClick={() => {
                  setBuyer(null);
                  setCountry(null);
                  setError(null);
                }}
              >
                <Icon.X size={13} />
                Clear
              </Button>
            }
          >
            <div className="grid gap-3 sm:grid-cols-[120px_220px_1fr]">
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
              <Field label="Mode" hint="Dry runs talk to the buyer and destroy nothing.">
                <select
                  className={selectClass}
                  value={dryRun ? "dry" : "live"}
                  onChange={(event) => setDryRun(event.target.value === "dry")}
                >
                  <option value="dry">Dry run</option>
                  <option value="live">Live — signs accounts out</option>
                </select>
              </Field>
              <div className="flex items-end">
                <Button
                  variant={dryRun ? "primary" : "danger"}
                  className="w-[160px]"
                  loading={previewMutation.isPending}
                  onClick={() => previewMutation.mutate()}
                >
                  <Icon.Check size={13} />
                  Preview
                </Button>
              </div>
            </div>

            {!dryRun && (
              <p className="mt-3 flex items-start gap-2 rounded-[8px] bg-bad-soft px-3 py-2.5 text-[12.5px] leading-relaxed text-bad">
                <Icon.Alert size={14} className="mt-0.5 shrink-0" />
                A live run signs each sold account out and deletes its session permanently.
                Nothing about that is reversible.
              </p>
            )}

            {error && (
              <p className="mt-3 flex items-start gap-2 rounded-[8px] bg-bad-soft px-3 py-2 text-[12.5px] text-bad">
                <Icon.Alert size={14} className="mt-px shrink-0" />
                {error}
              </p>
            )}
          </Panel>
        )}

        {/* ----------------------------------------------------- attention */}
        {(unreviewed.data?.length ?? 0) > 0 && (
          <Panel
            title="Replies nobody has read"
            icon={<Icon.Alert size={14} />}
            hint="each one sold nothing and taught the classifier nothing"
            bodyClassName="p-0"
            busy={unreviewed.isFetching}
          >
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="140px">Account</Th>
                  <Th width="110px">Buyer</Th>
                  <Th width="90px">State</Th>
                  <Th>What came back</Th>
                </tr>
              </thead>
              <tbody>
                {(unreviewed.data ?? []).slice(0, 20).map((offer) => (
                  <tr key={offer.id} className="row-hover">
                    <Td className="font-mono text-[12px]">{offer.phone_masked}</Td>
                    <Td>{offer.buyer}</Td>
                    <Td>
                      <Pill value={offer.state} kind="plain" tone="warn" />
                    </Td>
                    <Td className="text-muted">
                      <span className="line-clamp-1">{offer.detail ?? "—"}</span>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        )}

        {/* --------------------------------------------------------- runs */}
        <Panel
          title="Runs"
          icon={<Icon.Activity size={14} />}
          loading={runs.isLoading}
          busy={runs.isFetching}
          error={runs.error}
          onRetry={() => runs.refetch()}
          skeleton={<SkeletonRows rows={5} cols={6} />}
          bodyClassName="p-0"
        >
          {(runs.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="No runs yet"
              hint="A dry run costs nothing and tells you exactly what a live one would do."
              icon={<Icon.Play size={20} />}
              compact
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="100px">When</Th>
                  <Th width="110px">Buyer</Th>
                  <Th width="70px">Mode</Th>
                  <Th>State</Th>
                  <Th align="right" width="80px">
                    Offered
                  </Th>
                  <Th align="right" width="70px">
                    Sold
                  </Th>
                  <Th align="right" width="80px">
                    Unknown
                  </Th>
                  <Th align="right" width="90px">
                    Earned
                  </Th>
                </tr>
              </thead>
              <tbody>
                {(runs.data ?? []).map((run) => (
                  <tr key={run.id} className="row-hover">
                    <Td className="text-muted">
                      <RelativeTime value={run.started_at} />
                    </Td>
                    <Td>{run.buyer}</Td>
                    <Td>
                      <Pill
                        value={run.dry_run ? "dry" : "live"}
                        kind="plain"
                        tone={run.dry_run ? "neutral" : "bad"}
                      />
                    </Td>
                    <Td className="text-muted">
                      {run.state}
                      {run.stop_reason && run.stop_reason !== "completed" && (
                        <span className="ml-1.5 text-warn">({run.stop_reason})</span>
                      )}
                    </Td>
                    <Td align="right">{run.offered}</Td>
                    <Td align="right" className="font-medium text-good">
                      {run.sold}
                    </Td>
                    <Td align="right" className={run.unknown > 0 ? "text-warn" : "text-faint"}>
                      {run.unknown}
                    </Td>
                    <Td align="right" className="font-medium">
                      {money(run.earned_cents)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </PageBody>

      {preview && (
        <Modal
          width="lg"
          title={preview.dry_run ? "Dry run" : "This cannot be undone"}
          subtitle={
            preview.dry_run
              ? "The buyer will be talked to. Nothing will be signed out and nothing will be deleted."
              : "Each confirmed sale signs that account out and deletes its session file permanently."
          }
          icon={preview.dry_run ? <Icon.Play size={17} /> : <Icon.Alert size={17} />}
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
          <p className="text-[13px] text-ink">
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
            <div className="mt-4 rounded-[8px] bg-warn-soft p-3">
              <p className="text-[12.5px] font-semibold text-warn">This run cannot start:</p>
              <ul className="mt-1 space-y-0.5 text-[12.5px] text-warn">
                {preview.blockers.map((blocker) => (
                  <li key={blocker} className="flex gap-2">
                    <span>·</span>
                    <span>{blocker}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {preview.warnings.length > 0 && (
            <ul className="mt-3 space-y-1 text-[12.5px] text-muted">
              {preview.warnings.map((warning) => (
                <li key={warning} className="flex gap-2">
                  <Icon.Info size={13} className="mt-0.5 shrink-0 text-faint" />
                  <span>{warning}</span>
                </li>
              ))}
            </ul>
          )}

          {!preview.dry_run && preview.blockers.length === 0 && (
            <div className="mt-4 rounded-[8px] bg-bad-soft p-3.5">
              <p className="mb-3 flex items-start gap-2 text-[12.5px] font-medium leading-relaxed text-bad">
                <Icon.Alert size={14} className="mt-0.5 shrink-0" />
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

          <div className="mt-4">
            <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
              Exactly these accounts
            </p>
            <ul className="grid max-h-48 grid-cols-2 gap-x-4 overflow-auto rounded-[8px] border border-line bg-sunken p-2.5 font-mono text-[11.5px] text-muted sm:grid-cols-3">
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
