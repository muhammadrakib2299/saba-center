/**
 * Inventory — the working surface.
 *
 * Filters live in the URL, so a view survives a reload and can be pasted to someone else.
 * Everything is server-paged; the client only renders.
 *
 * The table fills the window and scrolls under a header and above a footer that do not.
 * At fifty rows a page that scrolls as a whole loses the column headings after two flicks,
 * and the columns here are not guessable from their contents.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type AccountQuery, type AccountSummary } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  CountryCell,
  EmptyState,
  Page,
  PageHeader,
  PhoneCell,
  Pill,
  RelativeTime,
  SearchInput,
  SkeletonRows,
  Td,
  Th,
  cx,
  problemOf,
} from "../../components/ui";
import { AccountDrawer } from "./AccountDrawer";

const AVAILABILITIES = ["unverified", "sellable", "held", "locked_2fa", "sold", "quarantined"];
const PAGE_SIZE = 50;

export function InventoryPage() {
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openPhone, setOpenPhone] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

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
    onSuccess: (result) => {
      setSelected(new Set());
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      toast.success(
        `${result.changed} account${result.changed === 1 ? "" : "s"} ${result.action === "hold" ? "held" : "released"}`,
        result.skipped.length ? `${result.skipped.length} skipped: ${result.skipped[0].reason}` : undefined,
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
  const page = query.page ?? 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const activeAvailability = params.getAll("availability");
  const hasFilters = [...params.keys()].some((key) => key !== "page" && key !== "sort");
  const allOnPageSelected = rows.length > 0 && rows.every((row) => selected.has(row.phone));

  return (
    <Page>
      <PageHeader
        title="Inventory"
        icon={<Icon.Package size={18} />}
        subtitle={
          stats.data ? (
            <>
              <strong className="font-semibold text-ink">{stats.data.total}</strong> accounts
              {stats.data.twofa_gap > 0 && <> · {stats.data.twofa_gap} with a 2FA gap</>}
              {stats.data.stale > 0 && <> · {stats.data.stale} not verified recently</>}
              {stats.data.open_quarantine > 0 && <> · {stats.data.open_quarantine} quarantined</>}
            </>
          ) : (
            "Counting"
          )
        }
      >
        <SearchInput
          className="w-56"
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
                "h-[26px] rounded-[6px] border px-2 text-[12px] font-medium capitalize transition-colors",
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
          label="country unknown"
        />

        {hasFilters && (
          <Button variant="ghost" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
            <Icon.X size={13} />
            Clear
          </Button>
        )}
      </PageHeader>

      {selected.size > 0 && (
        <div className="flex shrink-0 items-center gap-2 border-b border-line bg-accent-soft px-5 py-2">
          <span className="text-[12.5px] font-semibold text-accent">
            {selected.size} selected
          </span>
          <Button
            className="ml-2"
            loading={bulk.isPending}
            onClick={() => bulk.mutate({ action: "hold", reason: "held from inventory" })}
          >
            Hold
          </Button>
          <Button loading={bulk.isPending} onClick={() => bulk.mutate({ action: "release" })}>
            Release
          </Button>
          <Button variant="ghost" onClick={() => setSelected(new Set())}>
            Clear selection
          </Button>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto bg-surface">
        {accounts.isLoading ? (
          <SkeletonRows rows={14} cols={6} />
        ) : accounts.isError ? (
          <div className="p-4">
            <EmptyState
              title="Could not load the inventory"
              hint={problemOf(accounts.error)?.detail}
              icon={<Icon.Alert size={20} />}
              action={
                <Button onClick={() => accounts.refetch()}>
                  <Icon.Refresh size={13} />
                  Try again
                </Button>
              }
            />
          </div>
        ) : rows.length === 0 ? (
          <EmptyState
            title={hasFilters ? "No accounts match these filters" : "No accounts yet"}
            hint={
              hasFilters
                ? "Try clearing a filter."
                : "Import a folder of .session and .json pairs from the Imports screen."
            }
            icon={<Icon.Package size={20} />}
            action={
              hasFilters ? (
                <Button onClick={() => setParams(new URLSearchParams(), { replace: true })}>
                  Clear filters
                </Button>
              ) : undefined
            }
          />
        ) : (
          <table className="w-full border-collapse">
            <thead className="thead">
              <tr>
                <Th width="34px">
                  <input
                    type="checkbox"
                    className="accent-[var(--c-accent)]"
                    checked={allOnPageSelected}
                    onChange={(event) => {
                      const next = new Set(selected);
                      rows.forEach((row) =>
                        event.target.checked ? next.add(row.phone) : next.delete(row.phone),
                      );
                      setSelected(next);
                    }}
                  />
                </Th>
                <Th width="150px">Number</Th>
                <Th width="100px">Country</Th>
                <Th width="110px">Availability</Th>
                <Th width="90px">Liveness</Th>
                <Th width="130px">Verified</Th>
                <Th width="80px">2FA</Th>
                <Th>Imported</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((account) => (
                <AccountRow
                  key={account.phone}
                  account={account}
                  checked={selected.has(account.phone)}
                  onToggle={() => {
                    const next = new Set(selected);
                    if (next.has(account.phone)) next.delete(account.phone);
                    else next.add(account.phone);
                    setSelected(next);
                  }}
                  onOpen={() => setOpenPhone(account.phone)}
                />
              ))}
            </tbody>
          </table>
        )}
      </div>

      <footer className="flex shrink-0 items-center justify-between border-t border-line bg-surface px-5 py-2 text-[11.5px] text-muted">
        <span>
          {total} account{total === 1 ? "" : "s"}
          {hasFilters ? " matching" : ""} · page {page} of {pages}
          {accounts.isFetching && <Icon.Spinner size={11} className="ml-2 inline align-middle" />}
        </span>
        <div className="flex gap-1.5">
          <Button variant="ghost" disabled={page <= 1} onClick={() => patch("page", String(page - 1))}>
            Previous
          </Button>
          <Button
            variant="ghost"
            disabled={page >= pages}
            onClick={() => patch("page", String(page + 1))}
          >
            Next
          </Button>
        </div>
      </footer>

      {openPhone && <AccountDrawer phone={openPhone} onClose={() => setOpenPhone(null)} />}
    </Page>
  );
}

function Checkbox({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  return (
    <label
      className={cx(
        "inline-flex h-[26px] cursor-pointer select-none items-center gap-1.5 rounded-[6px] border px-2 text-[12px] transition-colors",
        checked
          ? "border-accent bg-accent-soft text-accent"
          : "border-line-strong bg-surface text-muted hover:text-ink",
      )}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="h-3 w-3 accent-[var(--c-accent)]"
      />
      {label}
    </label>
  );
}

function AccountRow({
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
      className={cx("cursor-pointer", checked ? "bg-accent-soft" : "row-hover")}
    >
      <Td>
        <input
          type="checkbox"
          checked={checked}
          onChange={onToggle}
          onClick={(event) => event.stopPropagation()}
          className="accent-[var(--c-accent)]"
        />
      </Td>
      <Td>
        <PhoneCell phone={account.phone} masked={account.phone_masked} />
      </Td>
      <Td>
        <CountryCell iso={account.country_iso} source={account.country_source} />
      </Td>
      <Td>
        <Pill value={account.availability} />
      </Td>
      <Td>
        <Pill value={account.liveness} kind="liveness" />
      </Td>
      <Td className="text-muted">
        <RelativeTime value={account.last_verified_at} />
        {account.is_stale && account.last_verified_at && (
          <span className="ml-1.5 rounded bg-warn-soft px-1 py-px text-[10px] font-semibold text-warn">
            stale
          </span>
        )}
      </Td>
      <Td>
        {account.twofa_present ? (
          account.twofa_password_stored ? (
            <span className="text-muted">stored</span>
          ) : (
            <span
              className="font-medium text-bad"
              title="2FA is set but no password is stored — this account cannot be sold to a buyer that needs it (R2)"
            >
              gap
            </span>
          )
        ) : (
          <span className="text-faint">—</span>
        )}
      </Td>
      <Td className="text-muted">
        <RelativeTime value={account.imported_at} />
      </Td>
    </tr>
  );
}
