/**
 * Inventory — the working surface.
 *
 * Filters live in the URL, so a view survives a reload and can be pasted to someone else.
 * Everything is server-paged; the client only renders. The table's filters are therefore
 * wired to the server rather than filtering the fifty rows that happen to be on screen —
 * filtering one page is not filtering.
 *
 * Two columns are computed here rather than stored: **worth** and **best buyer**. An
 * account's value is its country's best live price, and that changes hourly, so it belongs
 * beside the row rather than in it.
 *
 * The actions column is for the operator who sells one account by hand: copy the number,
 * read the login code, record the sale. Everything else — verify, hold, release — is a
 * click away in the same place.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type AccountQuery, type AccountSummary } from "../../api/client";
import { MiniStack } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, Pagination, type Column, type SortState } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  CopyButton,
  CountryCell,
  Dropdown,
  EmptyState,
  IconButton,
  IdentityCell,
  MenuDivider,
  MenuItem,
  MenuLabel,
  Page,
  PageFill,
  PageHeader,
  Panel,
  PhoneCell,
  Pill,
  RelativeTime,
  cx,
  money,
  problemOf,
  useTicker,
  type FilterChip,
} from "../../components/ui";
import { AccountDrawer } from "./AccountDrawer";
import { ManualSellDrawer } from "./ManualSell";
import { SellSelectionModal } from "./SellSelection";

const AVAILABILITIES = ["sellable", "unverified", "held", "locked_2fa", "offered", "sold", "quarantined"];
const LIVENESS = ["alive", "unknown", "dead", "banned"];
const DEFAULT_PAGE_SIZE = 50;

/** The six readiness checks, in plain words — the same vocabulary as the imports report. */
const BLOCKER_LABEL: Record<string, string> = {
  credentials: "no API credentials",
  exit: "exit not working",
  alive: "not verified yet",
  twofa: "2FA password missing",
  country: "country unresolved",
  buyer: "no buyer wants it",
};

/** Server sort keys, and the table columns that map to them. */
const SERVER_SORT: Record<string, string> = {
  phone: "phone",
  country: "country_iso",
  availability: "availability",
  verified: "last_verified_at",
  imported: "imported_at",
};

export function InventoryPage() {
  useTicker(60_000);

  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openPhone, setOpenPhone] = useState<string | null>(null);
  const [selling, setSelling] = useState<AccountSummary | null>(null);
  const [confirm, setConfirm] = useState<"hold" | "release" | "quarantine" | null>(null);
  /** The numbers the operator ticked, once they have asked to sell them. */
  const [sellingBatch, setSellingBatch] = useState<string[] | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

  const page = Number(params.get("page") ?? 1);
  const pageSize = Number(params.get("size") ?? DEFAULT_PAGE_SIZE);
  const sortParam = params.get("sort") ?? "-imported_at";

  // Selection is per view, not cumulative.
  //
  // `selected` was never cleared when the server-side filter or page changed, so the
  // floating bar acted on rows the operator could no longer see — chosen under a filter
  // that had since been changed, or on a page they had left. Hold and Release confirm with
  // a count, which softened it; bulk Verify fires immediately on the whole hidden set.
  const viewKey = params.toString();
  useEffect(() => {
    setSelected(new Set());
  }, [viewKey]);

  const query: AccountQuery = useMemo(
    () => ({
      availability: params.getAll("availability"),
      liveness: params.getAll("liveness"),
      country: params.getAll("country"),
      q: params.get("q") ?? undefined,
      has_2fa: params.get("has_2fa") === "true" ? true : params.get("has_2fa") === "false" ? false : undefined,
      stale: params.get("stale") === "true" ? true : undefined,
      country_ambiguous: params.get("ambiguous") === "true" ? true : undefined,
      import_id: params.get("import") ? Number(params.get("import")) : undefined,
      page,
      page_size: pageSize,
      sort: sortParam,
    }),
    [params, page, pageSize, sortParam],
  );

  const accounts = useQuery({
    queryKey: ["accounts", query],
    queryFn: () => api.accounts(query),
    placeholderData: (previous) => previous,
    refetchInterval: 20_000,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats, refetchInterval: 30_000 });
  const readySummary = useQuery({ queryKey: ["readiness-summary"], queryFn: api.readinessSummary, refetchInterval: 30_000 });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  // Arriving here asks "what can I sell?", so the page prefers to open on Sellable. But a
  // fresh import has nothing sellable yet, and a blank "no accounts match" would hide the
  // stock just brought in — so decide once the counts are in: default to Sellable only when
  // there is some, and otherwise leave it on All. Applied once per mount; an explicit filter
  // (e.g. a deep link) is left untouched, and clicking a filter afterwards sticks.
  const defaulted = useRef(false);
  useEffect(() => {
    if (defaulted.current) return;
    if (params.getAll("availability").length > 0) {
      defaulted.current = true; // an explicit filter — leave it alone
      return;
    }
    if (!stats.data) return; // wait for the counts before choosing
    defaulted.current = true;
    if ((stats.data.by_availability?.["sellable"] ?? 0) > 0) {
      const next = new URLSearchParams(params);
      next.append("availability", "sellable");
      setParams(next, { replace: true });
    }
  }, [stats.data, params, setParams]);

  /** country → the best live price and who pays it. Recomputed as prices move. */
  const best = useMemo(() => {
    const names = new Map((buyers.data ?? []).map((b) => [b.key, b.display_name]));
    const active = new Set((buyers.data ?? []).filter((b) => b.active).map((b) => b.key));
    const map = new Map<string, { cents: number; buyer: string; name: string }>();
    for (const row of prices.data ?? []) {
      if (!active.has(row.buyer) || row.capacity === "full") continue;
      const current = map.get(row.country_iso);
      if (!current || row.price_cents > current.cents) {
        map.set(row.country_iso, { cents: row.price_cents, buyer: row.buyer, name: names.get(row.buyer) ?? row.buyer });
      }
    }
    return map;
  }, [prices.data, buyers.data]);

  const bulk = useMutation({
    mutationFn: ({ action, phones }: { action: "hold" | "release" | "quarantine" | "verify"; phones: string[] }) =>
      api.bulk(action, phones, action === "hold" ? "held from inventory" : undefined),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirm(null);
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      const verb =
        result.action === "hold"
          ? "held"
          : result.action === "release"
            ? "released"
            : result.action === "verify"
              ? "queued for verification"
              : "quarantined";
      toast.success(
        `${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`,
        result.skipped.length ? `${result.skipped.length} skipped: ${result.skipped[0].reason}` : undefined,
      );
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });

  const verifyOne = useMutation({
    mutationFn: (phone: string) => api.verifyAccount(phone),
    onSuccess: (_task, phone) => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success("Verification queued", `+${phone} will be dialled by the worker in a moment.`);
    },
    onError: (error) => toast.error("Could not queue that", problemOf(error)?.detail),
  });

  /* ---- URL helpers -------------------------------------------------------- */
  const patch = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, value);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  const setMulti = (key: string, values: string[]) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    values.filter(Boolean).forEach((value) => next.append(key, value));
    next.delete("page");
    setParams(next, { replace: true });
  };
  const drop = (key: string, value?: string) => () => {
    const next = new URLSearchParams(params);
    if (value === undefined) next.delete(key);
    else {
      const kept = next.getAll(key).filter((entry) => entry !== value);
      next.delete(key);
      kept.forEach((entry) => next.append(key, entry));
    }
    next.delete("page");
    setParams(next, { replace: true });
  };

  const rows = accounts.data?.items ?? [];
  const total = accounts.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const activeAvailability = params.getAll("availability");
  const hasFilters = [...params.keys()].some((key) => !["page", "sort", "size"].includes(key));
  const mix = stats.data?.by_availability ?? {};

  /* ---- table ↔ URL ---------------------------------------------------------- */
  const columnFilters: Record<string, string> = {
    country: params.getAll("country").join(","),
    availability: activeAvailability.join(","),
    health: params.getAll("liveness")[0] ?? "",
    twofa: params.get("has_2fa") === "true" ? "set" : params.get("has_2fa") === "false" ? "none" : "",
  };
  const onColumnFilters = (next: Record<string, string>) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    for (const key of ["country", "availability", "liveness", "has_2fa"]) search.delete(key);
    (next.country ?? "").split(",").filter(Boolean).forEach((iso) => search.append("country", iso.toLowerCase()));
    (next.availability ?? "").split(",").filter(Boolean).forEach((state) => search.append("availability", state));
    if (next.health) search.append("liveness", next.health);
    if (next.twofa === "set") search.set("has_2fa", "true");
    if (next.twofa === "none") search.set("has_2fa", "false");
    setParams(search, { replace: true });
  };

  const sort: SortState = useMemo(() => {
    const desc = sortParam.startsWith("-");
    const server = sortParam.replace(/^-/, "");
    const key = Object.entries(SERVER_SORT).find(([, value]) => value === server)?.[0];
    return key ? { key, dir: desc ? "desc" : "asc" } : null;
  }, [sortParam]);
  const onSortChange = (next: SortState) => {
    if (!next || !SERVER_SORT[next.key]) {
      patch("sort", null);
      return;
    }
    patch("sort", `${next.dir === "desc" ? "-" : ""}${SERVER_SORT[next.key]}`);
  };

  const extraChips: FilterChip[] = [];
  if (params.get("stale") === "true") extraChips.push({ key: "stale", label: "", value: "stale", onRemove: drop("stale") });
  if (params.get("ambiguous") === "true") extraChips.push({ key: "ambiguous", label: "", value: "no country", onRemove: drop("ambiguous") });
  if (params.get("import")) extraChips.push({ key: "import", label: "import", value: `#${params.get("import")}`, onRemove: drop("import") });

  const countryOptions = useMemo(
    () =>
      Object.keys(stats.data?.by_country ?? {})
        .filter((iso) => iso !== "??")
        .sort((a, b) => countryName(a).localeCompare(countryName(b)))
        .map((iso) => ({ value: iso, label: `${countryName(iso)} (${iso.toUpperCase()})` })),
    [stats.data],
  );

  // Only what could actually be sold. This counted sold, held and quarantined rows at
  // full best-price, so the header's total was an inventory valuation of things that are
  // not for sale.
  const worthOnPage = rows.reduce(
    (sum, row) =>
      sum +
      (row.availability === "sellable" && row.country_iso
        ? (best.get(row.country_iso)?.cents ?? 0)
        : 0),
    0,
  );
  const readyOnPage = rows.filter((row) => row.ready).length;

  /* ---- columns --------------------------------------------------------------- */
  const columns: Column<AccountSummary>[] = [
    {
      key: "phone",
      header: "Number",
      width: "196px",
      pin: true,
      required: true,
      sortable: true,
      value: (row) => row.phone,
      render: (row) => (
        <IdentityCell
          mark={<Icon.Phone size={12} {...ICON} />}
          tone={
            row.availability === "sellable"
              ? "good"
              : row.availability === "quarantined"
                ? "bad"
                : row.availability === "sold"
                  ? "info"
                  : row.availability === "held" || row.availability === "locked_2fa"
                    ? "warn"
                    : "neutral"
          }
          primary={<PhoneCell phone={row.phone} masked={row.phone_masked} />}
          secondary={
            [row.first_name, row.last_name].filter(Boolean).join(" ") ||
            (row.username ? `@${row.username}` : "no name")
          }
        />
      ),
    },
    {
      key: "country",
      header: "Country",
      title: "Resolved from the number itself; the sidecar is only a fallback (marked *).",
      width: "176px",
      sortable: true,
      filter: "multi",
      options: countryOptions,
      value: (row) => row.country_iso ?? "",
      render: (row) => (
        <CountryCell iso={row.country_iso} name={row.country_name} dial={row.dial_code} source={row.country_source} />
      ),
    },
    {
      key: "availability",
      header: "Status",
      title: "May we sell it? Only sellable accounts enter a run.",
      width: "112px",
      sortable: true,
      filter: "multi",
      options: AVAILABILITIES,
      value: (row) => row.availability,
      render: (row) => (
        <span className="inline-flex flex-col items-start gap-0.5">
          <Pill value={row.availability} dot />
          {row.held_reason && <span className="max-w-[110px] truncate text-[10px] text-faint">{row.held_reason}</span>}
        </span>
      ),
    },
    {
      key: "ready",
      header: "Ready",
      title:
        "Can it be sold right now? A sellable account can still be blocked — a dead exit, a missing buyer, a 2FA gap. Checked server-side, never guessed.",
      width: "112px",
      value: (row) => (row.ready ? "ready" : row.blocker ?? ""),
      render: (row) =>
        row.availability !== "sellable" ? (
          <span className="text-[11px] text-faint">—</span>
        ) : row.ready ? (
          <Pill value="ready" kind="plain" size="sm" tone="good" />
        ) : (
          <Pill
            value="blocked"
            kind="plain"
            size="sm"
            tone="warn"
            title={row.blocker ? BLOCKER_LABEL[row.blocker] ?? row.blocker : undefined}
          />
        ),
    },
    {
      key: "health",
      // Narrow drops detail before it scrolls — the health story needs three lines of room to be worth showing.
      hideBelow: "lg",
      header: "Health",
      title: "Does the credential still sign in, when was that last proved, and is its exit up?",
      width: "170px",
      filter: "select",
      options: LIVENESS,
      value: (row) => row.liveness,
      render: (row) => <HealthCell row={row} />,
    },
    {
      key: "worth",
      // Narrow drops detail before it scrolls — price and buyer, both secondary to knowing which account this is.
      hideBelow: "md",
      header: "Worth",
      title: "The best live price for this account's country, at an active buyer",
      width: "118px",
      align: "right",
      value: (row) => (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
      total: (shown) =>
        money(shown.reduce((sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0), 0)),
      render: (row) => {
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        if (!entry) return <span className="text-[11px] text-faint">no price</span>;
        return (
          <span className="inline-flex flex-col items-end">
            <span className={cx("tabular-nums", row.availability === "sellable" ? "font-semibold text-good" : "text-muted")}>
              {money(entry.cents)}
            </span>
            <span className="max-w-[100px] truncate text-[10.5px] text-faint">{entry.name}</span>
          </span>
        );
      },
    },
    {
      key: "twofa",
      // Narrow drops detail before it scrolls — a one-glyph column, first to go when there is no room.
      hideBelow: "lg",
      header: "2FA",
      title: "Two-step verification. A gap — set, with no stored password — will stall a buyer that asks.",
      width: "78px",
      filter: "select",
      options: [
        { value: "set", label: "set" },
        { value: "none", label: "not set" },
      ],
      value: (row) => (row.twofa_present ? (row.twofa_password_stored ? "stored" : "gap") : "none"),
      render: (row) =>
        row.twofa_present ? (
          row.twofa_password_stored ? (
            <Pill value="stored" kind="plain" tone="neutral" size="sm" />
          ) : (
            <Pill value="gap" kind="plain" tone="bad" size="sm" title="2FA is set and no password is stored (R2)" />
          )
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "registered",
      header: "Registered",
      width: "110px",
      defaultHidden: true,
      value: (row) => row.register_time ?? "",
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.register_time} />
        </span>
      ),
    },
    {
      key: "imported",
      header: "Imported",
      width: "110px",
      sortable: true,
      defaultHidden: true,
      value: (row) => row.imported_at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.imported_at} />
          {row.import_id && <span className="ml-1 text-faint">#{row.import_id}</span>}
        </span>
      ),
    },
    {
      key: "username",
      header: "Username",
      width: "130px",
      defaultHidden: true,
      value: (row) => row.username,
      render: (row) => (row.username ? <span className="text-muted">@{row.username}</span> : <span className="text-faint">—</span>),
    },
  ];

  const canSellByHand = (row: AccountSummary) =>
    !["sold", "quarantined"].includes(row.availability);

  return (
    <Page>
      <PageHeader
        title="Inventory"
        icon={<Icon.Inventory size={17} {...ICON} />}
        tourId="inventory-header"
        subtitle={
          stats.data ? (
            <>
              <strong className="font-semibold text-ink">{stats.data.total}</strong> accounts
              {(mix.sellable ?? 0) > 0 && <> · {mix.sellable} sellable</>}
              {readySummary.data !== undefined && <> · {readySummary.data.ready} ready to sell</>}
              {stats.data.twofa_gap > 0 && <> · {stats.data.twofa_gap} with a 2FA gap</>}
              {stats.data.stale > 0 && <> · {stats.data.stale} not verified recently</>}
            </>
          ) : (
            "Counting"
          )
        }
        actions={
          <>
            <div className="mr-1 hidden w-[140px] xl:block" title="Availability mix">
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
            <Dropdown
              width={230}
              trigger={({ toggle }) => (
                <Button onClick={toggle}>
                  <Icon.Export size={12} {...ICON} />
                  Export
                </Button>
              )}
            >
              {(close) => (
                <div className="py-1">
                  <MenuLabel>This filter, as CSV</MenuLabel>
                  <MenuItem
                    icon={<Icon.Download size={13} {...ICON} />}
                    onClick={() => {
                      close();
                      window.open(api.accountsExportUrl({ ...query, page: undefined, page_size: undefined }), "_blank");
                    }}
                  >
                    Masked numbers
                  </MenuItem>
                  <MenuItem
                    icon={<Icon.Eye size={13} {...ICON} />}
                    onClick={() => {
                      close();
                      window.open(api.accountsExportUrl({ ...query, page: undefined, page_size: undefined, reveal: true }), "_blank");
                    }}
                  >
                    Full numbers
                  </MenuItem>
                </div>
              )}
            </Dropdown>
            <Button onClick={() => accounts.refetch()} loading={accounts.isFetching}>
              <Icon.Refresh size={12} {...ICON} />
              Refresh
            </Button>
          </>
        }
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
          <DataTable
            id="inventory"
            tourId="inventory-table"
            rows={rows}
            columns={columns}
            getKey={(row) => row.phone}
            slStart={(page - 1) * pageSize}
            totals
            keyboard
            title={`${total.toLocaleString()} account${total === 1 ? "" : "s"} · ${money(worthOnPage)} sellable on this page · ${readyOnPage} ready to sell`}
            search={params.get("q") ?? ""}
            onSearchChange={(value) => patch("q", value || null)}
            searchPlaceholder="Number or username"
            quick={{
              value: activeAvailability.length === 1 ? activeAvailability[0] : activeAvailability.length ? "multi" : "",
              onChange: (value) => setMulti("availability", value && value !== "multi" ? [value] : []),
              options: [
                { value: "", label: "All", count: stats.data?.total },
                { value: "sellable", label: "Sellable", count: mix.sellable ?? 0 },
                { value: "unverified", label: "Unverified", count: mix.unverified ?? 0 },
                { value: "held", label: "Held", count: (mix.held ?? 0) + (mix.locked_2fa ?? 0) },
                { value: "sold", label: "Sold", count: mix.sold ?? 0 },
                // Dead: an account that failed to sign in (quarantined + banned). Every account
                // an import verifies as dead lands here, and this is where the operator looks for
                // the stock that came in dead.
                { value: "quarantined", label: "Dead", count: (mix.quarantined ?? 0) + (mix.banned ?? 0) },
                ...(activeAvailability.length > 1 ? [{ value: "multi", label: `${activeAvailability.length} states` }] : []),
              ],
            }}
            toolbarLeft={
              <>
                <Checkbox
                  checked={params.get("stale") === "true"}
                  onChange={(next) => patch("stale", next ? "true" : null)}
                  label="Stale"
                />
                <Checkbox
                  checked={params.get("ambiguous") === "true"}
                  onChange={(next) => patch("ambiguous", next ? "true" : null)}
                  label="No country"
                />
              </>
            }
            extraChips={extraChips}
            onClearAll={() => setParams(new URLSearchParams(), { replace: true })}
            /* Two actions, because this bar is now where a sale starts. Hold, Release and
               Copy stay in each row's `…` menu, where they already were. */
            selectionActions={(chosen) => (
              <>
                <Button
                  size="sm"
                  onClick={() => bulk.mutate({ action: "verify", phones: [...chosen] })}
                  loading={bulk.isPending}
                >
                  <Icon.Verify size={12} {...ICON} />
                  Verify
                </Button>
                <Button size="sm" variant="primary" onClick={() => setSellingBatch([...chosen])}>
                  <Icon.Sell size={12} {...ICON} />
                  Sell
                </Button>
              </>
            )}
            actions={(row) => (
              <>
                <CopyButton value={`+${row.phone}`} label="Copy the number" />
                <IconButton
                  size="sm"
                  label={canSellByHand(row) ? "Sell by hand — copy, get the login code, record" : "Sold or quarantined"}
                  disabled={!canSellByHand(row)}
                  onClick={() => setSelling(row)}
                  className="text-accent hover:bg-accent-soft"
                >
                  <Icon.SellByHand size={14} {...ICON} />
                </IconButton>
                <Dropdown
                  width={220}
                  trigger={({ open, toggle }) => (
                    <IconButton size="sm" label="More" active={open} onClick={toggle}>
                      <Icon.More size={14} {...ICON} />
                    </IconButton>
                  )}
                >
                  {(close) => (
                    <div className="py-1">
                      <MenuItem
                        icon={<Icon.Eye size={13} {...ICON} />}
                        onClick={() => {
                          close();
                          setOpenPhone(row.phone);
                        }}
                        right={<Icon.ChevronRight size={12} {...ICON} />}
                      >
                        Open details
                      </MenuItem>
                      <MenuItem
                        icon={<Icon.Otp size={13} {...ICON} />}
                        disabled={!canSellByHand(row)}
                        onClick={() => {
                          close();
                          setSelling(row);
                        }}
                      >
                        Get the login code
                      </MenuItem>
                      <MenuDivider />
                      <MenuItem
                        icon={<Icon.Verify size={13} {...ICON} />}
                        disabled={row.availability === "sold"}
                        onClick={() => {
                          close();
                          verifyOne.mutate(row.phone);
                        }}
                      >
                        Verify now
                      </MenuItem>
                      {row.availability === "held" ? (
                        <MenuItem
                          icon={<Icon.Play size={13} {...ICON} />}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "release", phones: [row.phone] });
                          }}
                        >
                          Release
                        </MenuItem>
                      ) : (
                        <MenuItem
                          icon={<Icon.Pin size={13} {...ICON} />}
                          disabled={["sold", "quarantined"].includes(row.availability)}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "hold", phones: [row.phone] });
                          }}
                        >
                          Hold back
                        </MenuItem>
                      )}
                    </div>
                  )}
                </Dropdown>
              </>
            )}
            actionsWidth="118px"
            loading={accounts.isLoading}
            error={accounts.error}
            onRetry={() => accounts.refetch()}
            onRowClick={(row) => setOpenPhone(row.phone)}
            activeKey={openPhone}
            rowTone={(row) =>
              row.twofa_present && !row.twofa_password_stored && row.availability === "sellable" ? "warn" : undefined
            }
            selected={selected}
            onSelectedChange={setSelected}
            sort={sort}
            onSortChange={onSortChange}
            filters={columnFilters}
            onFiltersChange={onColumnFilters}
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
                    <Button size="sm" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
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

      {openPhone && (
        <AccountDrawer
          phone={openPhone}
          onClose={() => setOpenPhone(null)}
          onSell={(row) => {
            setOpenPhone(null);
            setSelling(row);
          }}
        />
      )}
      {selling && (
        <ManualSellDrawer
          account={selling}
          defaultBuyer={selling.country_iso ? best.get(selling.country_iso)?.buyer : undefined}
          onClose={() => setSelling(null)}
        />
      )}

      {sellingBatch && sellingBatch.length > 0 && (
        <SellSelectionModal
          phones={sellingBatch}
          onClose={() => setSellingBatch(null)}
          onStarted={() => {
            setSelected(new Set());
            setSellingBatch(null);
          }}
        />
      )}

      {confirm && (
        <ConfirmDialog
          title={
            confirm === "hold" ? "Hold these accounts?" : confirm === "release" ? "Release these accounts?" : "Quarantine these accounts?"
          }
          icon={<Icon.Inventory size={16} {...ICON} />}
          body={
            confirm === "hold" ? (
              <>
                <strong>{selected.size}</strong> account{selected.size === 1 ? "" : "s"} will be held back from every run until
                released. Nothing is destroyed and nothing is offered.
              </>
            ) : (
              <>
                <strong>{selected.size}</strong> account{selected.size === 1 ? "" : "s"} go back into the pool. Verified ones become
                sellable again and can be offered by the next run.
              </>
            )
          }
          confirmLabel={confirm === "hold" ? "Hold them" : "Release them"}
          loading={bulk.isPending}
          onConfirm={() => bulk.mutate({ action: confirm, phones: [...selected] })}
          onCancel={() => setConfirm(null)}
        />
      )}
    </Page>
  );
}

/** Liveness, the last proof, and the exit — one glance says whether this can be sold. */
function HealthCell({ row }: { row: AccountSummary }) {
  const proxy = row.proxy_health;
  const proxyTone = proxy === "ok" ? "bg-good" : proxy === "dead" ? "bg-bad" : proxy === "degraded" ? "bg-warn" : "bg-line-strong";
  return (
    <span className="inline-flex items-center gap-2">
      <Pill value={row.liveness} kind="liveness" size="sm" />
      <span className="inline-flex flex-col leading-tight">
        <span className="text-[11.5px] text-muted">
          {row.verify_result === "unreachable" ? (
            <span className="text-warn">unreachable</span>
          ) : row.last_verified_at ? (
            <>
              proved <RelativeTime value={row.last_verified_at} />
              {row.is_stale && (
                <span className="ml-1.5 rounded bg-warn-soft px-1 py-px text-[9.5px] font-semibold text-warn">stale</span>
              )}
            </>
          ) : (
            "never proved"
          )}
        </span>
        <span className="flex items-center gap-1 text-[10.5px] text-faint">
          <span className={cx("h-[6px] w-[6px] rounded-full", proxyTone)} />
          {proxy ? `exit ${proxy}` : "no exit"}
        </span>
      </span>
    </span>
  );
}
