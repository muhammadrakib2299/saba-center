/**
 * Inventory — the working surface.
 *
 * Filters live in the URL, so a view survives a reload and can be pasted to someone
 * else. Everything is server-paged; the client only renders.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type AccountQuery, type AccountSummary } from "../../api/client";
import {
  Button,
  CountryCell,
  EmptyState,
  ErrorState,
  PhoneCell,
  Pill,
  RelativeTime,
  Skeleton,
  cx,
  inputClass,
} from "../../components/ui";
import { AccountDrawer } from "./AccountDrawer";

const AVAILABILITIES = ["unverified", "sellable", "held", "locked_2fa", "sold", "quarantined"];
const PAGE_SIZE = 50;

export function InventoryPage() {
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openPhone, setOpenPhone] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const query: AccountQuery = useMemo(
    () => ({
      availability: params.getAll("availability"),
      country: params.getAll("country"),
      q: params.get("q") ?? undefined,
      has_2fa: params.get("has_2fa") === "true" ? true : undefined,
      stale: params.get("stale") === "true" ? true : undefined,
      country_ambiguous: params.get("ambiguous") === "true" ? true : undefined,
      page: Number(params.get("page") ?? 1),
      page_size: PAGE_SIZE,
      sort: params.get("sort") ?? "-imported_at",
    }),
    [params],
  );

  const accounts = useQuery({
    queryKey: ["accounts", query],
    queryFn: () => api.accounts(query),
    placeholderData: (previous) => previous,
  });

  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats });

  const bulk = useMutation({
    mutationFn: ({ action, reason }: { action: "hold" | "release"; reason?: string }) =>
      api.bulk(action, [...selected], reason),
    onSuccess: () => {
      setSelected(new Set());
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
    },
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
  const page = query.page ?? 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const activeAvailability = params.getAll("availability");
  const hasFilters = [...params.keys()].some((key) => key !== "page" && key !== "sort");

  const allOnPageSelected = rows.length > 0 && rows.every((row) => selected.has(row.phone));

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Inventory</h1>
          <p className="text-sm text-slate-500">
            {stats.data ? (
              <>
                <strong className="text-slate-700 dark:text-slate-200">{stats.data.total}</strong> accounts
                {stats.data.twofa_gap > 0 && <> · {stats.data.twofa_gap} with a 2FA gap</>}
                {stats.data.stale > 0 && <> · {stats.data.stale} stale</>}
                {stats.data.open_quarantine > 0 && <> · {stats.data.open_quarantine} quarantined</>}
              </>
            ) : (
              "…"
            )}
          </p>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            className={cx(inputClass, "w-56")}
            placeholder="Search number or username"
            defaultValue={params.get("q") ?? ""}
            onKeyDown={(event) => {
              if (event.key === "Enter") patch("q", (event.target as HTMLInputElement).value);
            }}
          />
          <div className="flex flex-wrap gap-1">
            {AVAILABILITIES.map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => toggleAvailability(value)}
                className={cx(
                  "rounded px-2 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
                  activeAvailability.includes(value)
                    ? "bg-indigo-600 text-white ring-indigo-600"
                    : "bg-white text-slate-600 ring-slate-300 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-700",
                )}
              >
                {value.replace(/_/g, " ")}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={params.get("has_2fa") === "true"}
              onChange={(event) => patch("has_2fa", event.target.checked ? "true" : null)}
            />
            has 2FA
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={params.get("ambiguous") === "true"}
              onChange={(event) => patch("ambiguous", event.target.checked ? "true" : null)}
            />
            country unknown
          </label>
          {hasFilters && (
            <Button variant="ghost" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
              Clear filters
            </Button>
          )}
        </div>
      </header>

      {selected.size > 0 && (
        <div className="flex items-center gap-3 border-b border-indigo-200 bg-indigo-50 px-5 py-2 text-sm dark:border-indigo-900 dark:bg-indigo-950/40">
          <span className="font-medium text-indigo-900 dark:text-indigo-200">{selected.size} selected</span>
          <Button onClick={() => bulk.mutate({ action: "hold", reason: "held from inventory" })} disabled={bulk.isPending}>
            Hold
          </Button>
          <Button onClick={() => bulk.mutate({ action: "release" })} disabled={bulk.isPending}>
            Release
          </Button>
          <Button variant="ghost" onClick={() => setSelected(new Set())}>
            Clear
          </Button>
          <span className="text-xs text-slate-500">Selling arrives in P2 — nothing here can reach Telegram yet.</span>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto">
        {accounts.isLoading && <Skeleton rows={12} />}
        {accounts.isError && <ErrorState error={accounts.error} onRetry={() => accounts.refetch()} />}
        {accounts.isSuccess && rows.length === 0 && (
          <EmptyState
            title={hasFilters ? "No accounts match these filters" : "No accounts yet"}
            hint={
              hasFilters
                ? "Try clearing a filter."
                : "Import a folder of .session + .json pairs from the Imports screen."
            }
          />
        )}
        {accounts.isSuccess && rows.length > 0 && (
          <table className="w-full border-collapse text-sm">
            <thead className="sticky top-0 z-10 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500 dark:bg-slate-900">
              <tr className="border-b border-slate-200 dark:border-slate-800">
                <th className="w-8 px-3 py-2">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={(event) => {
                      const next = new Set(selected);
                      rows.forEach((row) => (event.target.checked ? next.add(row.phone) : next.delete(row.phone)));
                      setSelected(next);
                    }}
                  />
                </th>
                <th className="px-3 py-2 font-medium">Number</th>
                <th className="px-3 py-2 font-medium">Country</th>
                <th className="px-3 py-2 font-medium">Availability</th>
                <th className="px-3 py-2 font-medium">Liveness</th>
                <th className="px-3 py-2 font-medium">Verified</th>
                <th className="px-3 py-2 font-medium">2FA</th>
                <th className="px-3 py-2 font-medium">Imported</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {rows.map((account) => (
                <Row
                  key={account.phone}
                  account={account}
                  checked={selected.has(account.phone)}
                  onToggle={() => {
                    const next = new Set(selected);
                    next.has(account.phone) ? next.delete(account.phone) : next.add(account.phone);
                    setSelected(next);
                  }}
                  onOpen={() => setOpenPhone(account.phone)}
                />
              ))}
            </tbody>
          </table>
        )}
      </div>

      <footer className="flex items-center justify-between border-t border-slate-200 px-5 py-2 text-xs text-slate-500 dark:border-slate-800">
        <span>
          {total} account{total === 1 ? "" : "s"}
          {hasFilters ? " matching" : ""} · page {page} of {pages}
        </span>
        <div className="flex gap-2">
          <Button variant="ghost" disabled={page <= 1} onClick={() => patch("page", String(page - 1))}>
            ← Previous
          </Button>
          <Button variant="ghost" disabled={page >= pages} onClick={() => patch("page", String(page + 1))}>
            Next →
          </Button>
        </div>
      </footer>

      {openPhone && <AccountDrawer phone={openPhone} onClose={() => setOpenPhone(null)} />}
    </div>
  );
}

function Row({
  account,
  checked,
  onToggle,
  onOpen,
}: {
  account: AccountSummary;
  checked: boolean;
  onToggle: () => void;
  onOpen: () => void;
}) {
  return (
    <tr
      onClick={onOpen}
      className={cx(
        "h-9 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/60",
        checked && "bg-indigo-50/60 dark:bg-indigo-950/30",
      )}
    >
      <td className="px-3" onClick={(event) => event.stopPropagation()}>
        <input type="checkbox" checked={checked} onChange={onToggle} />
      </td>
      <td className="px-3">
        <PhoneCell phone={account.phone} masked={account.phone_masked} />
      </td>
      <td className="px-3">
        <CountryCell iso={account.country_iso} source={account.country_source} />
      </td>
      <td className="px-3">
        <Pill value={account.availability} />
      </td>
      <td className="px-3">
        <Pill value={account.liveness} kind="liveness" />
      </td>
      <td className="px-3 text-slate-500">
        <RelativeTime value={account.last_verified_at} />
        {account.is_stale && account.last_verified_at && (
          <span className="ml-1 rounded bg-amber-500/10 px-1 text-[10px] font-medium text-amber-700 dark:text-amber-300">
            stale
          </span>
        )}
      </td>
      <td className="px-3">
        {account.twofa_present ? (
          account.twofa_password_stored ? (
            <span className="text-slate-600 dark:text-slate-300">stored</span>
          ) : (
            <span className="text-rose-600 dark:text-rose-400" title="2FA is set but no password is stored (R2)">
              gap
            </span>
          )
        ) : (
          <span className="text-slate-400">—</span>
        )}
      </td>
      <td className="px-3 text-slate-500">
        <RelativeTime value={account.imported_at} />
      </td>
    </tr>
  );
}
