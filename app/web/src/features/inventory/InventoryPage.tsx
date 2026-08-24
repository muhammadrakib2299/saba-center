/**
 * Inventory — the working surface.
 *
 * Filters live in the URL, so a view survives a reload and can be pasted to someone else.
 * Everything is server-paged; the client only renders. The column filter row is therefore
 * wired to the server rather than filtering the fifty rows that happen to be on screen —
 * filtering one page is not filtering.
 *
 * Two columns are computed here rather than stored: **worth** and **best buyer**. An
 * account's value is its country's best live price, and that changes hourly, so it belongs
 * beside the row rather than in the row. It is what turns a list of numbers into a list of
 * things worth different amounts.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type AccountQuery, type AccountSummary } from "../../api/client";
import { MiniStack } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, Pagination, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  CountryCell,
  EmptyState,
  Page,
  PageFill,
  PageHeader,
  Panel,
  PhoneCell,
  Pill,
  RelativeTime,
  SearchInput,
  cx,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";
import { AccountDrawer } from "./AccountDrawer";

const AVAILABILITIES = ["unverified", "sellable", "held", "locked_2fa", "sold", "quarantined"];
const DEFAULT_PAGE_SIZE = 50;

export function InventoryPage() {
  useTicker(60_000);

  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openPhone, setOpenPhone] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<"hold" | "release" | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

  const page = Number(params.get("page") ?? 1);
  const pageSize = Number(params.get("size") ?? DEFAULT_PAGE_SIZE);

  const query: AccountQuery = useMemo(
    () => ({
      availability: params.getAll("availability"),
      country: params.getAll("country"),
      q: params.get("q") ?? undefined,
      has_2fa: params.get("has_2fa") === "true" ? true : undefined,
      stale: params.get("stale") === "true" ? true : undefined,
      country_ambiguous: params.get("ambiguous") === "true" ? true : undefined,
      page,
      page_size: pageSize,
      sort: params.get("sort") ?? "-imported_at",
    }),
    [params, page, pageSize],
  );

  const accounts = useQuery({
    queryKey: ["accounts", query],
    queryFn: () => api.accounts(query),
    placeholderData: (previous) => previous,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  /** country → the best live price and who pays it. Recomputed as prices move. */
  const best = useMemo(() => {
    const active = new Set((buyers.data ?? []).filter((b) => b.active).map((b) => b.key));
    const map = new Map<string, { cents: number; buyer: string }>();
    for (const row of prices.data ?? []) {
      if (!active.has(row.buyer) || row.capacity === "full") continue;
      const current = map.get(row.country_iso);
      if (!current || row.price_cents > current.cents) {
        map.set(row.country_iso, { cents: row.price_cents, buyer: row.buyer });
      }
    }
    return map;
  }, [prices.data, buyers.data]);

  const bulk = useMutation({
    mutationFn: ({ action }: { action: "hold" | "release" }) =>
      api.bulk(action, [...selected], action === "hold" ? "held from inventory" : undefined),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirm(null);
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      toast.success(
        `${result.changed} account${result.changed === 1 ? "" : "s"} ${result.action === "hold" ? "held" : "released"}`,
        result.skipped.length
          ? `${result.skipped.length} skipped: ${result.skipped[0].reason}`
          : undefined,
      );
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });

  const patch = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, value);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const toggleAvailability = (value: string) => {
    const next = new URLSearchParams(params);
    const current = next.getAll("availability");
    next.delete("availability");
    const updated = current.includes(value)
      ? current.filter((item) => item !== value)
      : [...current, value];
    updated.forEach((item) => next.append("availability", item));
    next.delete("page");
    setParams(next, { replace: true });
  };

  const rows = accounts.data?.items ?? [];
  const total = accounts.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const activeAvailability = params.getAll("availability");
  const hasFilters = [...params.keys()].some(
    (key) => key !== "page" && key !== "sort" && key !== "size",
  );

  /** Server-side column filters, expressed as the URL params the API already understands. */
  const columnFilters = {
    phone: params.get("q") ?? "",
    availability: activeAvailability.length === 1 ? activeAvailability[0] : "",
    country: params.getAll("country")[0] ?? "",
  };

  const onColumnFilters = (next: Record<string, string>) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    if (next.phone) search.set("q", next.phone);
    else search.delete("q");
    search.delete("availability");
    if (next.availability) search.append("availability", next.availability);
    search.delete("country");
    if (next.country) search.append("country", next.country.toLowerCase());
    setParams(search, { replace: true });
  };

  const worthOnPage = rows.reduce(
    (sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
    0,
  );

  const columns: Column<AccountSummary>[] = [
    {
      key: "phone",
      header: "Number",
      width: "136px",
      filter: "text",
      pin: true,
      required: true,
      value: (row) => row.phone_masked,
      render: (row) => <PhoneCell phone={row.phone} masked={row.phone_masked} />,
    },
    {
      key: "country",
      header: "Country",
      width: "92px",
      filter: "text",
      value: (row) => row.country_iso ?? "",
      render: (row) => <CountryCell iso={row.country_iso} source={row.country_source} />,
    },
    {
      key: "availability",
      header: "State",
      width: "104px",
      filter: "select",
      options: AVAILABILITIES,
      value: (row) => row.availability,
      render: (row) => <Pill value={row.availability} dot />,
    },
    {
      key: "liveness",
      header: "Alive",
      width: "84px",
      value: (row) => row.liveness,
      render: (row) => <Pill value={row.liveness} kind="liveness" />,
      hideBelow: "sm",
    },
    {
      key: "worth",
      header: "Worth",
      width: "78px",
      align: "right",
      sortable: true,
      title: "The best live price for this account's country, at an active buyer",
      value: (row) => (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
      total: (shown) =>
        money(
          shown.reduce(
            (sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
            0,
          ),
        ),
      render: (row) => {
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        if (!entry) return <span className="text-faint">—</span>;
        return (
          <span
            className={cx(
              "tabular-nums",
              row.availability === "sellable" ? "font-medium text-good" : "text-muted",
            )}
          >
            {money(entry.cents)}
          </span>
        );
      },
    },
    {
      key: "best_buyer",
      header: "Best buyer",
      width: "104px",
      value: (row) => (row.country_iso ? (best.get(row.country_iso)?.buyer ?? "") : ""),
      render: (row) => {
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        return entry ? (
          <span className="truncate text-muted">{entry.buyer}</span>
        ) : (
          <span className="text-faint">no price</span>
        );
      },
      hideBelow: "lg",
    },
    {
      key: "twofa",
      header: "2FA",
      width: "72px",
      value: (row) =>
        row.twofa_present ? (row.twofa_password_stored ? "stored" : "gap") : "none",
      render: (row) =>
        row.twofa_present ? (
          row.twofa_password_stored ? (
            <span className="text-muted">stored</span>
          ) : (
            <span
              className="font-medium text-bad"
              title="2FA is set and no password is stored — a buyer that asks will refuse mid-sale (R2)"
            >
              gap
            </span>
          )
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "md",
    },
    {
      key: "verified",
      header: "Verified",
      width: "116px",
      sortable: true,
      value: (row) => row.last_verified_at ?? "",
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.last_verified_at} />
          {row.is_stale && row.last_verified_at && (
            <span className="ml-1.5 rounded bg-warn-soft px-1 py-px text-[9.5px] font-semibold text-warn">
              stale
            </span>
          )}
        </span>
      ),
      hideBelow: "md",
    },
    {
      key: "imported",
      header: "Imported",
      sortable: true,
      value: (row) => row.imported_at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.imported_at} />
        </span>
      ),
      hideBelow: "xl",
    },
  ];

  const mix = stats.data?.by_availability ?? {};

  return (
    <Page>
      <PageHeader
        title="Inventory"
        icon={<Icon.Inventory size={17} {...ICON} />}
        subtitle={
          stats.data ? (
            <>
              <strong className="font-semibold text-ink">{stats.data.total}</strong> accounts
              {stats.data.twofa_gap > 0 && <> · {stats.data.twofa_gap} with a 2FA gap</>}
              {stats.data.stale > 0 && <> · {stats.data.stale} not verified recently</>}
            </>
          ) : (
            "Counting"
          )
        }
        actions={
          <>
            <div className="mr-1 hidden w-[132px] lg:block" title="Availability mix">
              <MiniStack
                parts={[
                  { label: "sellable", value: mix.sellable ?? 0, color: "var(--c-good)" },
                  { label: "unverified", value: mix.unverified ?? 0, color: "var(--c-neutral)" },
                  { label: "held", value: (mix.held ?? 0) + (mix.locked_2fa ?? 0), color: "var(--c-warn)" },
                  { label: "sold", value: mix.sold ?? 0, color: "var(--c-info)" },
                  { label: "quarantined", value: mix.quarantined ?? 0, color: "var(--c-bad)" },
                ]}
              />
            </div>
            <Button onClick={() => accounts.refetch()} loading={accounts.isFetching}>
              <Icon.Refresh size={12} {...ICON} />
              Refresh
            </Button>
          </>
        }
        tools={
          <>
            <SearchInput
              className="w-52"
              value={params.get("q") ?? ""}
              onChange={(value) => patch("q", value || null)}
              placeholder="Number or username"
            />

            <div className="flex flex-wrap gap-1">
              {AVAILABILITIES.map((value) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => toggleAvailability(value)}
                  className={cx(
                    "press h-[24px] rounded-[6px] border px-2 text-[11.5px] font-medium capitalize",
                    activeAvailability.includes(value)
                      ? "border-accent bg-accent text-white"
                      : "border-line-strong bg-surface text-muted hover:text-ink",
                  )}
                >
                  {value.replace(/_/g, " ")}
                </button>
              ))}
            </div>

            <Checkbox
              checked={params.get("has_2fa") === "true"}
              onChange={(next) => patch("has_2fa", next ? "true" : null)}
              label="has 2FA"
            />
            <Checkbox
              checked={params.get("stale") === "true"}
              onChange={(next) => patch("stale", next ? "true" : null)}
              label="stale"
            />
            <Checkbox
              checked={params.get("ambiguous") === "true"}
              onChange={(next) => patch("ambiguous", next ? "true" : null)}
              label="no country"
            />

            {hasFilters && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setParams(new URLSearchParams(), { replace: true })}
              >
                <Icon.X size={11} {...ICON} />
                Clear
              </Button>
            )}

            <span className="ml-auto text-[11px] tabular-nums text-faint">
              {money(worthOnPage)} on this page
            </span>
          </>
        }
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
          <DataTable
            id="inventory"
            rows={rows}
            columns={columns}
            getKey={(row) => row.phone}
            slStart={(page - 1) * pageSize}
            totals
            title={`${total.toLocaleString()} account${total === 1 ? "" : "s"}`}
            selectionActions={() => (
              <>
                <Button size="sm" onClick={() => setConfirm("hold")}>
                  Hold
                </Button>
                <Button size="sm" onClick={() => setConfirm("release")}>
                  Release
                </Button>
              </>
            )}
            loading={accounts.isLoading}
            error={accounts.error}
            onRetry={() => accounts.refetch()}
            onRowClick={(row) => setOpenPhone(row.phone)}
            rowTone={(row) =>
              row.twofa_present && !row.twofa_password_stored && row.availability === "sellable"
                ? "warn"
                : undefined
            }
            selected={selected}
            onSelectedChange={setSelected}
            filters={columnFilters}
            onFiltersChange={onColumnFilters}
            dense
            empty={
              <EmptyState
                title={hasFilters ? "No accounts match these filters" : "No accounts yet"}
                hint={
                  hasFilters
                    ? "Try clearing a filter."
                    : "Import a folder of .session and .json pairs from the Imports screen."
                }
                icon={<Icon.Inventory size={16} {...ICON} />}
                action={
                  hasFilters ? (
                    <Button
                      size="sm"
                      onClick={() => setParams(new URLSearchParams(), { replace: true })}
                    >
                      Clear filters
                    </Button>
                  ) : undefined
                }
              />
            }
            footer={
              <Pagination
                page={page}
                pages={pages}
                total={total}
                pageSize={pageSize}
                onPageSize={(next) => {
                  const search = new URLSearchParams(params);
                  search.set("size", String(next));
                  search.delete("page");
                  setParams(search, { replace: true });
                }}
                onPage={(next) => patch("page", String(next))}
                unit="account"
              />
            }
          />
        </Panel>
      </PageFill>

      {openPhone && <AccountDrawer phone={openPhone} onClose={() => setOpenPhone(null)} />}

      {confirm && (
        <ConfirmDialog
          title={confirm === "hold" ? "Hold these accounts?" : "Release these accounts?"}
          icon={<Icon.Inventory size={16} {...ICON} />}
          body={
            confirm === "hold" ? (
              <>
                <strong>{selected.size}</strong> account{selected.size === 1 ? "" : "s"} will be
                held back from every run until released. Nothing is destroyed and nothing is
                offered.
              </>
            ) : (
              <>
                <strong>{selected.size}</strong> account{selected.size === 1 ? "" : "s"} go back
                into the pool. Verified ones become sellable again and can be offered by the next
                run.
              </>
            )
          }
          confirmLabel={confirm === "hold" ? "Hold them" : "Release them"}
          loading={bulk.isPending}
          onConfirm={() => bulk.mutate({ action: confirm })}
          onCancel={() => setConfirm(null)}
        />
      )}
    </Page>
  );
}
