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

import { api, type AccountQuery, type AccountSummary, type BulkActionKind } from "../../api/client";
import { MiniStack } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, Pagination, type Column, type SortState } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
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
import { RunConsole } from "./RunConsole";
import { SellSelectionModal } from "./SellSelection";

const LIVENESS = ["alive", "unknown", "dead", "banned"];
/** The fates a hand-sale that did not sell can record. Each is a `quarantined` account with
 *  a `disposition`, so its tab filters on `disposition`, not `availability`. */
const FATES = ["banned", "frozen", "dead", "deleted"] as const;
const FATE_LABEL: Record<string, string> = { banned: "Banned", frozen: "Frozen", dead: "Dead", deleted: "Deleted" };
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
  /** When a run was asked for. `POST /sell/runs` answers with the *task*; the run row is
   *  created by the worker when it claims it, so the id has to be discovered rather than
   *  returned. */
  const [watchSince, setWatchSince] = useState<number | null>(null);
  /** The run the console is watching lives in the URL (`?run=`), so a reload mid-run — or a
   *  console closed too soon — comes straight back to it, and Runs in the header can open any
   *  run by id. It used to be component state, which is how a run in flight could be lost. */
  const consoleRunId = params.get("run") ? Number(params.get("run")) : null;
  const openConsole = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id === null) next.delete("run");
    else next.set("run", String(id));
    setParams(next, { replace: true });
  };
  /** Until when to poll quickly. Verifying and bulk actions only *queue* work — the verdict
   *  lands seconds later, from the worker, and at the resting 20s cadence the operator
   *  watches a row they just acted on sit unchanged for most of a minute. */
  const [busyUntil, setBusyUntil] = useState(0);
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
      disposition: params.getAll("disposition"),
      undispositioned: params.get("undispositioned") === "true" ? true : undefined,
      country: params.getAll("country"),
      q: params.get("q") ?? undefined,
      has_2fa: params.get("has_2fa") === "true" ? true : params.get("has_2fa") === "false" ? false : undefined,
      stale: params.get("stale") === "true" ? true : undefined,
      country_ambiguous: params.get("ambiguous") === "true" ? true : undefined,
      // "Ready" is not an availability — it is today's answer about an account that is
      // already sellable, so it rides beside the availability filter rather than inside it.
      ready: params.get("ready") === "true" ? true : undefined,
      import_id: params.get("import") ? Number(params.get("import")) : undefined,
      page,
      page_size: pageSize,
      sort: sortParam,
    }),
    [params, page, pageSize, sortParam],
  );

  // Fast while the worker is expected to be doing something the operator just asked for,
  // slow the rest of the time. The three queries move together so the rows and the badges
  // above them never disagree about the same moment.
  const beat = () => (Date.now() < busyUntil ? 3_000 : 20_000);
  const accounts = useQuery({
    queryKey: ["accounts", query],
    queryFn: () => api.accounts(query),
    placeholderData: (previous) => previous,
    refetchInterval: beat,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats, refetchInterval: beat });
  const readySummary = useQuery({ queryKey: ["readiness-summary"], queryFn: api.readinessSummary, refetchInterval: beat });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  /* Find the run the operator just started, so the console can watch it. It exists only once
     the worker claims the task, so this polls the run list briefly and takes the newest one
     that began after the click. */
  const startedRun = useQuery({
    queryKey: ["runs", "latest"],
    queryFn: () => api.runs(),
    enabled: watchSince !== null,
    refetchInterval: 1200,
  });
  useEffect(() => {
    if (watchSince === null) return;
    const newest = startedRun.data?.[0];
    if (!newest?.started_at) return;
    // A little slack: `started_at` is stamped server-side and the request took a moment.
    if (Date.parse(newest.started_at) >= watchSince - 10_000) {
      setWatchSince(null);
      openConsole(newest.id);
    }
    // `openConsole` closes over the current params; the effect keys on the run data.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startedRun.data, watchSince]);

  /* Every run, newest first — the way back into a console that was closed, and the answer
     to "what happened last night". Fast while one is going, slow the rest of the time. */
  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: api.runs,
    refetchInterval: (query) =>
      query.state.data?.some((run) => ["running", "queued", "stopping"].includes(run.state))
        ? 3_000
        : 30_000,
  });
  const runningCount = (runs.data ?? []).filter((run) =>
    ["running", "queued", "stopping"].includes(run.state),
  ).length;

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
    if (params.get("ready") === "true") return; // a deep link to Ready
    const next = new URLSearchParams(params);
    // Land on what can be sold. Anything an import took in but Telegram has not answered
    // for yet is under "Awaiting proof", and everything is under All — nothing is hidden,
    // it simply is not the first thing shown.
    if ((stats.data.by_availability?.["sellable"] ?? 0) > 0) next.append("availability", "sellable");
    else return;
    setParams(next, { replace: true });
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

  /* The table, the tab counts and the "ready to sell" header are three queries over the
     same facts. Refreshing only the first left the badges describing the inventory as it
     was up to 30s ago — and since D41 a verification can *remove* an account, so a stale
     count is not merely late, it is wrong. */
  const refreshInventory = ({ worker = false }: { worker?: boolean } = {}) => {
    ["accounts", "account-stats", "readiness-summary"].forEach((key) =>
      queryClient.invalidateQueries({ queryKey: [key] }),
    );
    // Queued work is not finished work: keep watching for a while so the verdict appears
    // on its own rather than on the next slow tick.
    if (worker) setBusyUntil(Date.now() + 90_000);
  };

  const bulk = useMutation({
    mutationFn: ({ action, phones }: { action: BulkActionKind; phones: string[] }) =>
      api.bulk(action, phones, action === "hold" ? "held from inventory" : undefined),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirm(null);
      refreshInventory({ worker: result.action === "verify" || result.action === "refresh_exit" });
      const verb =
        result.action === "hold"
          ? "held"
          : result.action === "release"
            ? "released"
            : result.action === "verify"
              ? "queued for verification"
              : result.action === "refresh_exit"
                ? "queued for a fresh exit"
                : result.action === "quarantine"
                  ? "set aside"
                  : `moved to ${result.action}`;
      const hint =
        result.action === "refresh_exit"
          ? "Each gets a new exit IP in its own country, then is re-verified — a working one becomes sellable on its own."
          : result.skipped.length
            ? `${result.skipped.length} skipped: ${result.skipped[0].reason}`
            : undefined;
      toast.success(`${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`, hint);
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });

  const verifyOne = useMutation({
    mutationFn: (phone: string) => api.verifyAccount(phone),
    onSuccess: (_task, phone) => {
      refreshInventory({ worker: true });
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
  // Accounts whose exit could not carry a sign-in to Telegram — the ones a fresh exit is for.
  // From the rows in view (a fresh import's unreachable accounts land together), so the header
  // button can hand exactly them to a re-proxy without a second query.
  const unreachable = rows.filter((row) => row.verify_result === "unreachable");
  const total = accounts.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const activeAvailability = params.getAll("availability");
  const activeDisposition = params.getAll("disposition");
  const undispositioned = params.get("undispositioned") === "true";
  const readyOnly = params.get("ready") === "true";

  /** One tab, one URL state. `ready` and `availability` are different axes, so selecting
   *  either must clear the other — otherwise "Ready" would silently keep whatever
   *  availability was selected before it and show a subset nobody asked for. */
  const setStateFilter = (value: string) => {
    const next = new URLSearchParams(params);
    next.delete("availability");
    next.delete("disposition");
    next.delete("undispositioned");
    next.delete("ready");
    next.delete("page");
    if (value === "ready") next.set("ready", "true");
    else if ((FATES as readonly string[]).includes(value)) next.append("disposition", value);
    else if (value === "quarantined") {
      // *Set aside* is generic quarantine only — the fated ones (frozen/banned/dead/deleted)
      // each have their own tab, so this narrows to the accounts with no disposition.
      next.append("availability", "quarantined");
      next.set("undispositioned", "true");
    } else if (value && value !== "multi") next.append("availability", value);
    setParams(next, { replace: true });
  };
  const hasFilters = [...params.keys()].some((key) => !["page", "sort", "size"].includes(key));
  const mix = stats.data?.by_availability ?? {};
  const dispo = stats.data?.by_disposition ?? {};
  // *Set aside* is generic quarantine: everything quarantined that carries no fate. The
  // fated ones (frozen/banned/dead/deleted) are also `quarantined` but each has its own tab,
  // so subtract them or the same account is counted twice.
  const fatedTotal = FATES.reduce((sum, fate) => sum + (dispo[fate] ?? 0), 0);
  const setAsideGeneric = (mix.quarantined ?? 0) - fatedTotal;

  /* ---- table ↔ URL ---------------------------------------------------------- */
  // Availability is not here: the Status column no longer carries a filter (the quick tabs
  // are its one control), so only the axes the tabs do not cover remain — country, health
  // (liveness) and the 2FA gap.
  const columnFilters: Record<string, string> = {
    country: params.getAll("country").join(","),
    health: params.getAll("liveness")[0] ?? "",
    twofa: params.get("has_2fa") === "true" ? "set" : params.get("has_2fa") === "false" ? "none" : "",
  };
  const onColumnFilters = (next: Record<string, string>) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    for (const key of ["country", "liveness", "has_2fa"]) search.delete(key);
    (next.country ?? "").split(",").filter(Boolean).forEach((iso) => search.append("country", iso.toLowerCase()));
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
  // `ready` lives outside the availability chips, so without this it filtered the table
  // with nothing on screen saying so and nothing to click to undo it.
  if (readyOnly)
    extraChips.push({ key: "ready", label: "", value: "ready to sell", onRemove: drop("ready") });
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
      // Not filterable here on purpose: the quick tabs above are the one control for this
      // axis. It used to carry a `multi` dropdown of the same seven states the tabs show —
      // the same states under two controls, one naming them `unverified`/`quarantined` and
      // the other `Unverified`/`Set aside`. The column still sorts.
      title: "May we sell it? Filter by the tabs above. Only sellable accounts enter a run.",
      width: "112px",
      sortable: true,
      value: (row) => row.availability,
      render: (row) => (
        <span className="inline-flex flex-col items-start gap-0.5">
          {/* Green is a promise. A `sellable` account whose exit is down cannot be sold, and
              painting it the same green as one that can put a reassuring pill directly
              beside an amber "blocked" — the screen contradicting itself in two adjacent
              columns. The state is still `sellable`; it just stops claiming to be good until
              readiness agrees. */}
          {/* A set-aside account reads its fate — `frozen`, `dead` — rather than the bare
              "set aside", so the Status column matches the tab it was found under. */}
          <Pill
            value={row.disposition ?? row.availability}
            dot
            tone={row.availability === "sellable" && !row.ready ? "neutral" : undefined}
            title={
              row.availability === "sellable" && !row.ready && row.blocker
                ? `sellable, but not right now — ${BLOCKER_LABEL[row.blocker] ?? row.blocker}`
                : row.disposition
                  ? "set aside by hand"
                  : undefined
            }
          />
          {row.held_reason && <span className="max-w-[110px] truncate text-[10px] text-faint">{row.held_reason}</span>}
        </span>
      ),
    },
    {
      key: "ready",
      header: "Ready",
      title:
        "Can it be sold right now? A sellable account can still be blocked — a dead exit, a missing buyer, a 2FA gap. Checked server-side, never guessed.",
      width: "132px",
      value: (row) => (row.ready ? "ready" : row.blocker ?? ""),
      render: (row) =>
        row.availability !== "sellable" ? (
          <span className="text-[11px] text-faint">—</span>
        ) : row.ready ? (
          <Pill value="ready" kind="plain" size="sm" tone="good" />
        ) : (
          /* The reason, not the word "blocked". Every row on the operator's screen said
             `blocked` and the one thing they needed — *why* — was hidden in a tooltip, so
             seven identical amber pills conveyed nothing. */
          <Pill
            value={row.blocker ? BLOCKER_LABEL[row.blocker] ?? row.blocker : "blocked"}
            kind="plain"
            size="sm"
            tone="warn"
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
            <span className={cx("font-mono tabular-nums", row.availability === "sellable" ? "font-semibold text-good" : "text-muted")}>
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

  /* An account is sellable by hand unless selling it again would be a mistake.
     `offered` was missing from this list: an account already in flight through a run could
     be sold a second time by hand, which books two sales for one number and signs out a
     session the run still believes it owns. `sold` and `quarantined` were already excluded;
     `unverified` is allowed on purpose — proving it is what the sale itself does. */
  const NOT_SELLABLE_BY_HAND = ["sold", "quarantined", "offered"];
  /* …except when *we* are the ones offering it. Since the hand-sale reservation (D45) an open
     drawer makes the account `offered`, so this rule — written against a run mid-conversation —
     also disabled the operator's own unfinished sale, and a drawer closed by closing the tab
     could not be reopened until the reaper ran. `hand_sale_offer_id` is the difference. */
  const canSellByHand = (row: AccountSummary) =>
    !NOT_SELLABLE_BY_HAND.includes(row.availability) || row.hand_sale_offer_id !== null;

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
            {/* Every state, so the bar is the whole inventory rather than most of it —
                `offered` was missing, and `locked_2fa` was drawn as `held`, which is a
                different decision by a different person. A bar that does not add up to the
                total is worse than no bar. */}
            <div className="mr-1 hidden w-[140px] xl:block" title="Every account by state">
              <MiniStack
                parts={[
                  { label: "sellable", value: mix.sellable ?? 0, color: "var(--c-good)" },
                  { label: "unverified", value: mix.unverified ?? 0, color: "var(--c-neutral)" },
                  { label: "2FA", value: mix.locked_2fa ?? 0, color: "var(--c-accent)" },
                  { label: "held", value: mix.held ?? 0, color: "var(--c-warn)" },
                  { label: "offered", value: mix.offered ?? 0, color: "var(--c-info)" },
                  { label: "sold", value: mix.sold ?? 0, color: "var(--c-info)" },
                  { label: "set aside", value: mix.quarantined ?? 0, color: "var(--c-bad)" },
                ]}
              />
            </div>
            {unreachable.length > 0 && (
              <Button
                variant="primary"
                onClick={() =>
                  bulk.mutate({ action: "refresh_exit", phones: unreachable.map((row) => row.phone) })
                }
                loading={bulk.isPending}
                title="Give each unreachable account a fresh exit IP in its own country, then re-verify. A working one becomes sellable on its own."
              >
                <Icon.Refresh size={12} {...ICON} />
                Fresh exit · {unreachable.length}
              </Button>
            )}
            <Dropdown
              width={340}
              trigger={({ toggle }) => (
                <Button onClick={toggle} title="Every run, newest first. Open one to watch it or read its transcript.">
                  {runningCount > 0 ? (
                    <span className="live-dot h-[7px] w-[7px] rounded-full bg-accent" aria-hidden="true" />
                  ) : (
                    <Icon.Sell size={12} {...ICON} />
                  )}
                  Runs
                  {runningCount > 0 && <span className="font-mono text-[11px] text-accent">{runningCount} going</span>}
                </Button>
              )}
            >
              {(close) => (
                <div className="py-1">
                  <MenuLabel>Recent runs</MenuLabel>
                  {(runs.data ?? []).length === 0 && (
                    <p className="px-2.5 pb-2 text-[11.5px] text-muted">
                      No runs yet. Tick accounts and press Sell to start one.
                    </p>
                  )}
                  {(runs.data ?? []).slice(0, 8).map((run) => {
                    const going = ["running", "queued", "stopping"].includes(run.state);
                    const name = buyers.data?.find((b) => b.key === run.buyer)?.display_name ?? run.buyer;
                    return (
                      <MenuItem
                        key={run.id}
                        icon={run.dry_run ? <Icon.Scan size={13} {...ICON} /> : <Icon.Sell size={13} {...ICON} />}
                        active={going}
                        onClick={() => {
                          close();
                          openConsole(run.id);
                        }}
                        right={
                          /* What it did, not `sold/offered`: a run that handed over an account
                             and booked a pending sale has a `sold` count of 0 (the verdict is
                             the buyer's later credit), and `0/1` beside a signed-out account
                             read as a failure. */
                          <span className={cx("font-mono text-[10.5px]", going ? "text-accent" : "text-faint")}>
                            {going
                              ? run.state
                              : run.state === "failed"
                                ? "failed"
                                : run.earned_cents
                                  ? money(run.earned_cents)
                                  : `${run.offered} offered`}
                          </span>
                        }
                      >
                        <span className="text-ink">{run.dry_run ? "Dry run" : "Selling"}</span>
                        <span className="text-muted"> · {name} · </span>
                        <span className="text-faint">
                          <RelativeTime value={run.started_at} />
                        </span>
                      </MenuItem>
                    );
                  })}
                </div>
              )}
            </Dropdown>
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
            search={params.get("q") ?? ""}
            onSearchChange={(value) => patch("q", value || null)}
            searchPlaceholder="Number or username"
            /* A count that matches what clicking it shows.

               Two of these used to lie. "Held" counted `held + locked_2fa` but filtered on
               `held` alone, so the badge said 2 and the tab showed 1; "Dead" added
               `mix.banned`, and `banned` is a *liveness* that can never appear in the
               availability map, so that term was always zero. `offered` had no tab at all,
               so an account mid-sale was invisible everywhere except All.

               `Ready` leads because it is the question the operator opens this page to ask.
               It is not an availability — a sellable account with a dead exit is still
               sellable — so it rides in its own URL parameter. The niche states appear only
               when they hold something, which keeps the bar short without ever hiding a
               non-zero state.

               `Held` has no tab (removed on the operator's instruction, 2026-08-31). Holding
               is still an action in each row's menu, and `held` is still one of the Status
               column filter's options, so a held account is found there rather than here. */
            quick={{
              value: readyOnly
                ? "ready"
                : activeDisposition.length === 1
                  ? activeDisposition[0]
                  : undispositioned
                    ? "quarantined"
                    : activeAvailability.length === 1
                      ? activeAvailability[0]
                      : activeAvailability.length || activeDisposition.length
                        ? "multi"
                        : "",
              onChange: (value) => setStateFilter(value),
              options: [
                { value: "", label: "All", count: stats.data?.total },
                // One tab, not two. `Ready` and `Sellable` are different questions — a
                // sellable account with a dead exit is sellable and not ready, which is
                // exactly what this machine showed at 2 sellable / 0 ready earlier on
                // 2026-08-31 — but they answer the same *set* almost all the time, and two
                // tabs showing the same fifteen rows read as a mistake. The distinction
                // lives where it is actionable instead: the **Ready** column names each
                // row's blocker, and the header counts "N ready to sell". `?ready=true`
                // still works as a link and still shows a removable chip.
                { value: "sellable", label: "Sellable", count: mix.sellable ?? 0 },
                // Not a standing category. Imports are meant to produce accounts that sign
                // in, so in the ordinary case this is empty and the tab is not there.
                //
                // It cannot be removed outright, because under D41 this is also where an
                // account waits when Telegram could not be *reached* — a refusal removes the
                // row, but a network failure never does. With every exit rejecting on
                // 2026-08-31 all seven accounts sat here, and with no tab the operator would
                // have imported seven and seen "Sellable 0 · Ready 0" with nothing on screen
                // holding them. So it appears only when something is actually waiting, under
                // the name D41 and the import report both use.
                ...((mix.unverified ?? 0) > 0
                  ? [{ value: "unverified", label: "Unverified", count: mix.unverified ?? 0 }]
                  : []),
                ...((mix.locked_2fa ?? 0) > 0
                  ? [{ value: "locked_2fa", label: "2FA", count: mix.locked_2fa ?? 0 }]
                  : []),
                // Held is reachable only from a tab now that the Status column's duplicate
                // filter is gone (§71 removed the standing Held tab and leaned on that filter;
                // this brings it back conditionally — present only when an account is held).
                ...((mix.held ?? 0) > 0
                  ? [{ value: "held", label: "Held", count: mix.held ?? 0 }]
                  : []),
                ...((mix.offered ?? 0) > 0
                  ? [{ value: "offered", label: "Offered", count: mix.offered ?? 0 }]
                  : []),
                { value: "sold", label: "Sold", count: mix.sold ?? 0 },
                // The fate of stock that did not sell — the operator's own verdict, set from
                // the sell-by-hand drawer or a row action when a number could not be sold.
                // Each is a `quarantined` account carrying a `disposition`, so the tab filters
                // on that. Conditional like the niche states above: a bucket with nothing in
                // it is not a tab (§71). Ordered after Sold, as asked.
                ...FATES.flatMap((fate) =>
                  (dispo[fate] ?? 0) > 0
                    ? [{ value: fate, label: FATE_LABEL[fate], count: dispo[fate] }]
                    : [],
                ),
                // Since D41 an account Telegram refused has no row at all — its pair is in
                // `data/quarantine/` instead. What is left here is what an operator set aside
                // by hand *without* a stated fate; the fated ones are counted under their own
                // tabs above, so this is the generic remainder.
                ...(setAsideGeneric > 0
                  ? [{ value: "quarantined", label: "Set aside", count: setAsideGeneric }]
                  : []),
                ...(activeAvailability.length > 1 ? [{ value: "multi", label: `${activeAvailability.length} states` }] : []),
              ],
            }}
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
                <Button
                  size="sm"
                  onClick={() => bulk.mutate({ action: "refresh_exit", phones: [...chosen] })}
                  loading={bulk.isPending}
                  title="Give each a fresh exit IP in its own country, then re-verify. Use it on unreachable accounts."
                >
                  <Icon.Refresh size={12} {...ICON} />
                  Fresh exit
                </Button>
                <Button size="sm" variant="primary" onClick={() => setSellingBatch([...chosen])}>
                  <Icon.Sell size={12} {...ICON} />
                  Sell
                </Button>
              </>
            )}
            actions={(row) => (
              /* No copy button here. The Number column already carries one (it fades in on
                 hover, `PhoneCell copy`), and the hand-sale drawer opens on a big *Copy number*
                 of its own — a third door to the same clipboard was spending width the real
                 actions need. */
              <>
                <IconButton
                  size="sm"
                  label={
                    row.hand_sale_offer_id !== null
                      ? "Back to the hand-sale you have open on this number"
                      : canSellByHand(row)
                        ? "Sell by hand — copy, get the login code, record"
                        : row.availability === "offered"
                          ? "A run is offering this to a buyer"
                          : "Sold or quarantined"
                  }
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
                      {/* For an unreachable account: a new exit IP in its own country, then a
                          re-verify. A working one becomes sellable on its own. */}
                      <MenuItem
                        icon={<Icon.Refresh size={13} {...ICON} />}
                        disabled={row.availability === "sold"}
                        onClick={() => {
                          close();
                          bulk.mutate({ action: "refresh_exit", phones: [row.phone] });
                        }}
                      >
                        Try a fresh exit
                      </MenuItem>
                      {row.availability === "held" || row.availability === "quarantined" ? (
                        <MenuItem
                          icon={<Icon.Play size={13} {...ICON} />}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "release", phones: [row.phone] });
                          }}
                        >
                          {row.disposition ? "Put back to sellable" : "Release"}
                        </MenuItem>
                      ) : (
                        <MenuItem
                          icon={<Icon.Pin size={13} {...ICON} />}
                          disabled={row.availability === "sold"}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "hold", phones: [row.phone] });
                          }}
                        >
                          Hold back
                        </MenuItem>
                      )}
                      {/* Didn't sell? Record why — same fates as the sell-by-hand drawer.
                          A reversible re-label: it sets the account aside with a disposition
                          and makes no Telegram call, so Release above puts it back. Shown only
                          on rows that could still be sold, so a set-aside row is not offered
                          its own fate again. */}
                      {canSellByHand(row) && (
                        <>
                          <MenuDivider />
                          <MenuLabel>Didn&apos;t sell — set its fate</MenuLabel>
                          {FATES.map((fate) => (
                            <MenuItem
                              key={fate}
                              icon={<Icon.Alert size={13} {...ICON} />}
                              onClick={() => {
                                close();
                                bulk.mutate({ action: fate, phones: [row.phone] });
                              }}
                            >
                              Move to {FATE_LABEL[fate]}
                            </MenuItem>
                          ))}
                        </>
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
          /* The buyer this page already names as best for the ticked rows.
             Computed from the same `best` map the Worth column renders, so the modal cannot
             open on a different buyer than the one every row just recommended — which is
             what happened when both pay the same and each screen broke the tie its own way. */
          preferBuyer={
            (() => {
              const totals = new Map<string, number>();
              for (const row of rows) {
                if (!sellingBatch.includes(row.phone) || !row.country_iso) continue;
                const top = best.get(row.country_iso);
                if (top) totals.set(top.buyer, (totals.get(top.buyer) ?? 0) + top.cents);
              }
              return [...totals.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
            })()
          }
          onClose={() => setSellingBatch(null)}
          onStarted={() => {
            setSelected(new Set());
            setSellingBatch(null);
            // Watch it. The run id is not known here — the worker creates the run when it
            // picks the task up — so the console is opened on the newest run that started
            // after this click.
            setWatchSince(Date.now());
          }}
        />
      )}

      {consoleRunId !== null && !Number.isNaN(consoleRunId) && (
        <RunConsole runId={consoleRunId} onClose={() => openConsole(null)} />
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
