/**
 * Account Lab — an account's number, its login code and its 2FA password, for signing in to it
 * by hand. **The site's page since 2026-11-25** (the owner: "in the exe TG Lab is in the sidebar,
 * remove that in the desktop exe, keep the TG Lab page in center.sabamobela.com only"; asked how,
 * he chose the web version: what a server can do, and none of the PC's launchers).
 *
 * - The accounts on the left, searched by the server; Frozen, Banned and 2FA filters.
 * - The selected account: its number to copy, its badges, the **login code** read from its own
 *   service chat by the server (codes that arrive after *Listen* only), and its **2FA password**,
 *   revealed with an audit line.
 * - Under 2FA, the **recovery batch**: Telegram's official seven-day reset, previewed first.
 *
 * What it was on a PC, and is no more: Telegram Portable and Telegram Android opened behind the
 * account's own loopback exit (D94), the number and the code put on the clipboard by the server.
 * A server has no desktop to open them on, so they left with the page; its server refuses those
 * routes (`deps.pc_only("Account Lab")`), and the desktop app no longer offers the page at all
 * (`onAServer.ts`). A sign-in made from a person's own Telegram app goes out from their own
 * network, not the account's exit — the page says so where the sign-in is described.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  api,
  type AccountDetail,
  type AccountSummary,
  type TwofaRecoveryBatch,
} from "../../api/client";
import { writeClipboard } from "../../components/clipboard";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { AccountDrawer } from "../inventory/AccountDrawer";
import { useLoginCode } from "../inventory/useLoginCode";
import {
  Button,
  Callout,
  CopyButton,
  CountryCell,
  EmptyState,
  ErrorState,
  IconButton,
  Loading,
  Page,
  PageHeader,
  Panel,
  Pill,
  SearchInput,
  Segmented,
  cx,
  problemOf,
} from "../../components/ui";
import { momentLabel } from "../../components/format";
import { Tooltip } from "../../components/tooltip";

type TglabStatusFilter = "all" | "frozen" | "banned" | "twofa";

/** Accounts per page of the list; *Show more* asks for the next. */
const LIST_PAGE = 100;

/** How long *Listen for a code* waits — time to type the number in Telegram, and then some. */
const OTP_LISTEN_S = 300;

/** Remembered between visits: the 2FA recovery batch on screen. */
const TWOFA_BATCH_KEY = "tglab.twofa.batch";

function stored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function store(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // private mode: the choice lasts for this visit only
  }
}

/** Every availability but `sold`: a sold account's session is gone and the code listener
 *  refuses it, so the picker never offers one. The same list the server filters by. */
const LISTED_AVAILABILITY = ["unverified", "sellable", "held", "locked_2fa", "offered", "quarantined"];

function playOtpChime() {
  try {
    const AudioContextClass =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioContextClass) return;
    const ctx = new AudioContextClass();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = "sine";
    osc.frequency.setValueAtTime(659.25, ctx.currentTime);
    osc.frequency.setValueAtTime(880, ctx.currentTime + 0.12);
    gain.gain.setValueAtTime(0.2, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
    osc.start();
    osc.stop(ctx.currentTime + 0.4);
  } catch {
    // browser auto-play policy may suppress audio without user interaction
  }
}

/** The account's state as Inventory stamps it: frozen, banned, alive, or what liveness says. */
function AccountStatusBadge({ account }: { account: AccountSummary | AccountDetail | null }) {
  if (!account) return null;
  if (account.disposition === "frozen") return <Pill value="frozen" kind="plain" size="sm" tone="info" />;
  if (account.disposition === "banned" || account.liveness === "banned") {
    return <Pill value="banned" kind="plain" size="sm" tone="bad" />;
  }
  return <Pill value={account.liveness || "unknown"} kind="liveness" size="sm" />;
}

export function TgLabPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  // Search input state
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<TglabStatusFilter>("all");
  const [batchSelectedPhones, setBatchSelectedPhones] = useState<string[]>([]);
  const [batchId, setBatchId] = useState<string | null>(() => stored(TWOFA_BATCH_KEY));
  const [batchConfirmArmed, setBatchConfirmArmed] = useState(false);

  // Nothing is selected at first. `?phone=` — *Open in Account Lab* from the account drawer —
  // selects that account, and does nothing else.
  const [searchParams] = useSearchParams();
  const [selectedPhone, setSelectedPhone] = useState<string | null>(
    () => searchParams.get("phone")?.replace(/^\+/, "") || null,
  );
  const selectedRef = useRef(selectedPhone);
  selectedRef.current = selectedPhone;
  const pageActiveRef = useRef(true);
  useEffect(() => {
    pageActiveRef.current = true;
    return () => {
      pageActiveRef.current = false;
    };
  }, []);

  // Inspector & 2FA State
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [revealed2fa, setRevealed2fa] = useState<{ phone: string; value: string } | null>(null);
  const selected2faPassword =
    revealed2fa?.phone === selectedPhone ? revealed2fa.value : null;
  const selectAccount = useCallback((phone: string | null) => {
    selectedRef.current = phone;
    setSelectedPhone(phone);
    setRevealed2fa(null);
  }, []);

  // Debounce search query
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search.trim()), 150);
    return () => clearTimeout(timer);
  }, [search]);

  // The accounts, searched by the server — every one of them. The list used to load the first
  // 200 and filter those in the browser, so 1,400 of 1,623 could not be found at all (T4). Two
  // letters are read as a country code (`mx`), anything else as a phone, name or username.
  const countryCode = /^[a-z]{2}$/i.test(debouncedSearch) ? debouncedSearch.toLowerCase() : null;
  const accountsQuery = useInfiniteQuery({
    queryKey: ["tglab-accounts", debouncedSearch, statusFilter],
    queryFn: ({ pageParam }) =>
      api.accounts({
        q: countryCode ? undefined : debouncedSearch.replace(/^\+/, "") || undefined,
        country: countryCode ? [countryCode] : undefined,
        availability: LISTED_AVAILABILITY,
        disposition: statusFilter === "frozen" ? ["frozen"] : statusFilter === "banned" ? ["banned"] : undefined,
        twofa_waiting: statusFilter === "twofa" ? true : undefined,
        page: pageParam,
        page_size: LIST_PAGE,
      }),
    initialPageParam: 1,
    getNextPageParam: (last) =>
      last.page * last.page_size < last.total ? last.page + 1 : undefined,
    // Keep the list steady while a search is changing, but never leave Frozen rows on screen
    // after the operator has switched to Banned or 2FA Waiting.
    placeholderData: (previousData, previousQuery) =>
      previousQuery?.queryKey[2] === statusFilter ? previousData : undefined,
  });
  const accounts = useMemo(
    () => accountsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [accountsQuery.data],
  );
  const accountsTotal = accountsQuery.data?.pages[0]?.total ?? 0;

  const batchQuery = useQuery({
    queryKey: ["twofa-recovery-batch", batchId],
    queryFn: () => api.twofaRecoveryBatch(batchId as string),
    enabled: Boolean(batchId),
    // A reset has three server-side phases: queue/worker execution, Telegram's waiting timer,
    // and the final account verdict. Keep the durable card live through the first two so a
    // refresh is never required to see a worker lease, a seven-day timer, or a restriction.
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      if (state === "queued" || state === "running") return 2000;
      if (state === "waiting") return 10000;
      return false;
    },
  });
  const batch = batchQuery.data;

  const batchPreviewMutation = useMutation({
    mutationFn: (phones: string[]) => api.previewTwofaRecoveryBatch(phones),
    onSuccess: (res: TwofaRecoveryBatch) => {
      setBatchId(res.batch_id);
      store(TWOFA_BATCH_KEY, res.batch_id);
      setBatchConfirmArmed(false);
      setBatchSelectedPhones([]);
      queryClient.setQueryData(["twofa-recovery-batch", res.batch_id], res);
      toast.success("Preview ready", `${res.eligible_count} eligible · ${res.already_active_count} waiting · ${res.blocked_count} blocked`);
    },
    onError: (err) => toast.error("Could not preview", problemOf(err)?.detail),
  });

  const batchConfirmMutation = useMutation({
    mutationFn: (id: string) => api.confirmTwofaRecoveryBatch(id),
    onSuccess: (res: TwofaRecoveryBatch) => {
      queryClient.setQueryData(["twofa-recovery-batch", res.batch_id], res);
      setBatchConfirmArmed(false);
      queryClient.invalidateQueries({ queryKey: ["tglab-accounts"] });
      toast.success("Resets queued", `${res.queued_count} queued`);
    },
    onError: (err) => toast.error("Could not queue", problemOf(err)?.detail),
  });

  // Selected account details
  const accountQuery = useQuery({
    queryKey: ["account-detail", selectedPhone],
    queryFn: () => (selectedPhone ? api.account(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountDetail: AccountDetail | null = accountQuery.data ?? null;

  // The login code, read by the server from the account's own service chat.
  const codeReader = useLoginCode(selectedPhone || "");

  // Ref to avoid stale closures in effects
  const prevCodeRef = useRef<string | null>(null);

  // A code belongs to the account it was read for: another account starts with none on screen.
  const resetCode = codeReader.reset;
  useEffect(() => {
    resetCode();
    prevCodeRef.current = null;
  }, [selectedPhone, resetCode]);

  // The code arrives while the person is in their own Telegram app: a chime, and a try at the
  // clipboard. A page without the focus is refused it, and the toast says to type it in.
  useEffect(() => {
    if (codeReader.phase === "found" && codeReader.code && codeReader.code !== prevCodeRef.current) {
      const code = codeReader.code;
      prevCodeRef.current = code;
      playOtpChime();
      void writeClipboard(code).then((copied) =>
        copied ? toast.success(`Code ${code}`, "On the clipboard") : toast.success(`Code ${code}`, "Type it in Telegram"),
      );
    }
  }, [codeReader.phase, codeReader.code, toast]);

  // Reveal 2FA Cloud Password Mutation
  const reveal2faMutation = useMutation({
    mutationFn: (phone: string) => api.revealSecret(phone, "twofa_password"),
    onSuccess: (res, phone) => {
      if (!pageActiveRef.current || selectedRef.current !== phone) return;
      setRevealed2fa({ phone, value: res.value });
      void writeClipboard(res.value).then((copied) =>
        toast.success(copied ? "2FA password copied" : "2FA password shown", copied ? undefined : "The clipboard refused it"),
      );
    },
    onError: (err, phone) => {
      if (!pageActiveRef.current || selectedRef.current !== phone) return;
      toast.error("Could not reveal 2FA", problemOf(err)?.detail);
    },
  });

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  const banned = selectedAccount?.disposition === "banned" || selectedAccount?.liveness === "banned";
  const restriction = !selectedAccount
    ? null
    : selectedAccount.disposition === "frozen"
      ? "Frozen: inspect it in Telegram; a recheck does not clear it"
      : banned
        ? "Banned: only Telegram's official appeal clears it"
        : selectedAccount.availability === "locked_2fa"
          ? selectedAccount.twofa_wall
            ? "2FA waiting: never signed in past the password, so no reset"
            : selectedAccount.twofa_password_stored
              ? "2FA waiting: a saved password can be revealed"
              : "2FA waiting: select it under 2FA and preview a recovery"
          : null;

  return (
    <Page>
      <PageHeader
        title="Account Lab"
        actions={
          selectedPhone ? (
            <Button size="sm" onClick={() => setDrawerPhone(selectedPhone)}>
              <Icon.Scan {...ICON} />
              Account details
            </Button>
          ) : undefined
        }
      />

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <aside className="flex w-full shrink-0 flex-col border-b border-line bg-surface lg:min-h-0 lg:w-[340px] lg:border-b-0 lg:border-r">
          <div className="space-y-2 border-b border-line p-3">
            <SearchInput value={search} onChange={setSearch} placeholder="Phone, name, @username or country code" />
            <div className="flex items-center gap-2">
              <Segmented
                size="sm"
                ariaLabel="Status"
                value={statusFilter}
                onChange={setStatusFilter}
                options={[
                  { value: "all", label: "All" },
                  { value: "frozen", label: "Frozen" },
                  { value: "banned", label: "Banned" },
                  { value: "twofa", label: "2FA" },
                ]}
              />
              <span className="ml-auto font-mono text-xs text-muted" aria-live="polite">
                {accountsTotal.toLocaleString()}
              </span>
            </div>
          </div>

          {selectedPhone && selectedAccount && (
            <section className="space-y-3 border-b border-line p-3" aria-label="Selected account">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="flex items-center gap-1 font-mono text-md text-ink">
                    +{selectedPhone}
                    <CopyButton value={`+${selectedPhone}`} size="sm" />
                  </p>
                  <p className="truncate text-xs text-muted">
                    {selectedAccount.first_name || "Telegram user"}
                    {selectedAccount.username ? ` · @${selectedAccount.username}` : ""}
                  </p>
                </div>
                <span className="flex shrink-0 items-center gap-1">
                  {selectedAccount.country_iso && (
                    <CountryCell iso={selectedAccount.country_iso} name={selectedAccount.country_name} compact />
                  )}
                  <IconButton size="sm" label="Deselect" onClick={() => selectAccount(null)}>
                    <Icon.Close {...ICON} />
                  </IconButton>
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <Pill
                  value={selectedAccount.twofa_present ? "2FA set" : "no 2FA"}
                  kind="plain"
                  size="sm"
                  tone={selectedAccount.twofa_present ? "accent" : "neutral"}
                />
                <AccountStatusBadge account={selectedAccount} />
                {selectedAccount.availability && (
                  <Pill value={selectedAccount.availability} kind="availability" size="sm" />
                )}
              </div>

              {restriction && (
                <Callout tone={banned ? "bad" : "warn"} compact>
                  {restriction}
                </Callout>
              )}

              {codeReader.phase === "found" && codeReader.code ? (
                <div className="rounded-control border border-line bg-sunken p-2.5">
                  <p className="flex items-center justify-between text-xs">
                    <span className="text-good">Login code</span>
                    <span className="font-mono text-muted">{codeReader.codeAgeSeconds}s ago</span>
                  </p>
                  <p className="mt-1 flex items-center justify-between gap-2">
                    <span className="font-mono text-2xl tracking-widest text-good">{codeReader.code}</span>
                    <CopyButton value={codeReader.code} label="Copy" size="sm" />
                  </p>
                </div>
              ) : codeReader.phase === "waiting" ? (
                <p className="flex items-center gap-1.5 text-sm text-accent">
                  <Icon.Spinner size={13} {...ICON} className="animate-spin" />
                  Listening for the code · {codeReader.waitedSeconds}s
                </p>
              ) : (
                <div className="flex items-center justify-between gap-2 text-sm text-muted">
                  {codeReader.note && (codeReader.phase === "none" || codeReader.phase === "failed") ? (
                    <Tooltip tip={codeReader.note} focusable>
                      <span>No code came</span>
                    </Tooltip>
                  ) : (
                    <span>{codeReader.phase === "none" || codeReader.phase === "failed" ? "No code came" : "Not listening"}</span>
                  )}
                  <Button
                    size="sm"
                    variant="link"
                    onClick={() => codeReader.requestFresh(OTP_LISTEN_S)}
                    title="Read a code that arrives from now on: listen first, then ask Telegram for one"
                  >
                    Listen for a code
                  </Button>
                </div>
              )}

              {selectedAccount.twofa_present && (
                <div className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-muted">2FA password</span>
                  {selected2faPassword ? (
                    <span className="flex items-center gap-1">
                      <span className="font-mono text-ink">{selected2faPassword}</span>
                      <CopyButton value={selected2faPassword} size="sm" />
                    </span>
                  ) : (
                    <Button
                      size="sm"
                      variant="link"
                      loading={reveal2faMutation.isPending}
                      onClick={() => reveal2faMutation.mutate(selectedPhone)}
                    >
                      Reveal
                    </Button>
                  )}
                </div>
              )}
            </section>
          )}

          {statusFilter === "twofa" && (
            <section className="max-h-[300px] shrink-0 space-y-2 overflow-y-auto border-b border-line p-3" aria-label="2FA batch recovery">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-ink">2FA recovery batch</h3>
                <span className="font-mono text-xs text-muted">{batchSelectedPhones.length}/500</span>
              </div>
              <p className="text-xs text-muted">Up to 500; preview checks each, and only Telegram's official reset is queued</p>
              <div className="flex flex-wrap gap-1.5">
                <Button
                  size="sm"
                  disabled={!accounts.length}
                  onClick={() =>
                    setBatchSelectedPhones((current) =>
                      Array.from(new Set([...current, ...accounts.map((account) => account.phone)])).slice(0, 500),
                    )
                  }
                >
                  Select loaded
                </Button>
                <Button size="sm" variant="ghost" disabled={!batchSelectedPhones.length} onClick={() => setBatchSelectedPhones([])}>
                  Clear
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={!batchSelectedPhones.length}
                  loading={batchPreviewMutation.isPending}
                  onClick={() => batchPreviewMutation.mutate(batchSelectedPhones)}
                >
                  Preview
                </Button>
                {batchId && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="ml-auto"
                    onClick={() => {
                      setBatchId(null);
                      store(TWOFA_BATCH_KEY, "");
                      setBatchConfirmArmed(false);
                    }}
                  >
                    Hide
                  </Button>
                )}
              </div>

              {batchId && (
                <div className="space-y-2 rounded-control border border-line bg-sunken p-2.5">
                  {batchQuery.isLoading ? (
                    <p className="text-xs text-muted">Reading the saved batch…</p>
                  ) : batchQuery.isError ? (
                    <p className="flex items-center justify-between gap-2 text-xs text-muted">
                      <span>The saved batch is gone; preview again</span>
                      <Button size="sm" variant="link" onClick={() => batchQuery.refetch()}>
                        Retry
                      </Button>
                    </p>
                  ) : batch ? (
                    <>
                      <p className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-ink">
                          {batch.state === "preview" ? "Preview" : batch.state.replace(/_/g, " ")}
                          <span className="ml-1.5 font-normal text-muted">{batch.total} accounts</span>
                        </span>
                        <span className="font-mono text-muted">
                          {batch.eligible_count} eligible · {batch.already_active_count} active · {batch.blocked_count} blocked
                        </span>
                      </p>

                      {batch.state === "preview" && (
                        <div className="space-y-2 rounded-control border border-line bg-surface p-2">
                          <label className="flex items-start gap-2 text-xs text-ink">
                            <input
                              type="checkbox"
                              checked={batchConfirmArmed}
                              onChange={(event) => setBatchConfirmArmed(event.target.checked)}
                              className="mt-0.5 accent-accent"
                            />
                            <span>
                              I am authorized to administer these accounts. Queue Telegram's official seven-day
                              password-reset process only for the eligible rows shown.
                            </span>
                          </label>
                          <Button
                            size="sm"
                            variant="primary"
                            className="w-full"
                            disabled={!batchConfirmArmed || batch.eligible_count === 0}
                            loading={batchConfirmMutation.isPending}
                            onClick={() => batchConfirmMutation.mutate(batch.batch_id)}
                          >
                            Queue {batch.eligible_count} reset{batch.eligible_count === 1 ? "" : "s"}
                          </Button>
                          <p className="text-xs text-muted">
                            Expires {new Date(batch.expires_at).toLocaleTimeString()}
                          </p>
                        </div>
                      )}

                      {batch.state === "expired" && <p className="text-xs text-warn">Expired; preview again</p>}

                      {batch.queued_count +
                        batch.running_count +
                        batch.completed_count +
                        batch.waiting_count +
                        batch.restricted_count +
                        batch.failed_count +
                        batch.skipped_count >
                        0 && (
                        <p className="font-mono text-xs text-muted" aria-live="polite">
                          {batch.queued_count} queued · {batch.running_count} running · {batch.completed_count} done ·{" "}
                          {batch.waiting_count} waiting · {batch.restricted_count} restricted · {batch.failed_count} to
                          review · {batch.skipped_count} skipped
                        </p>
                      )}

                      <ul className="space-y-1 border-t border-line pt-2">
                        {batch.items.map((item, index) => (
                          <li
                            key={`${item.account_id ?? item.phone_masked}-${index}`}
                            className="flex items-start justify-between gap-2 text-xs"
                          >
                            <span className="font-mono text-muted">{item.phone_masked}</span>
                            <span className="text-right">
                              <span
                                className={cx(
                                  item.status === "blocked" || item.status === "failed" || item.status === "skipped"
                                    ? "text-bad"
                                    : item.status === "completed"
                                      ? "text-good"
                                      : "text-ink",
                                )}
                              >
                                {item.status.replace(/_/g, " ")}
                              </span>
                              {item.waiting_until && (
                                <span className="ml-1 text-muted">until {momentLabel(item.waiting_until)}</span>
                              )}
                              {item.reason && <span className="ml-1 text-muted">· {item.reason}</span>}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                </div>
              )}
            </section>
          )}

          <div className="max-h-[40vh] min-h-0 overflow-y-auto lg:max-h-none lg:flex-1">
            {accountsQuery.isLoading ? (
              <Loading label="Reading accounts" />
            ) : accountsQuery.isError ? (
              <ErrorState error={accountsQuery.error} onRetry={() => accountsQuery.refetch()} />
            ) : accounts.length === 0 ? (
              <EmptyState
                compact
                title={countryCode ? `No accounts in ${countryCode.toUpperCase()}` : "No account matches"}
              />
            ) : (
              <ul className="divide-y divide-line">
                {accounts.map((acc) => {
                  const isSelected = selectedPhone === acc.phone;
                  return (
                    <li key={acc.phone} className="flex items-stretch">
                      {statusFilter === "twofa" && (
                        <label className="flex shrink-0 items-center px-2">
                          <input
                            type="checkbox"
                            aria-label={`Select +${acc.phone} for the 2FA recovery batch`}
                            checked={batchSelectedPhones.includes(acc.phone)}
                            onChange={(event) => {
                              const checked = event.target.checked;
                              setBatchSelectedPhones((current) => {
                                if (checked) {
                                  return current.includes(acc.phone) || current.length >= 500
                                    ? current
                                    : [...current, acc.phone];
                                }
                                return current.filter((phone) => phone !== acc.phone);
                              });
                            }}
                            className="accent-accent"
                          />
                        </label>
                      )}
                      <button
                        type="button"
                        aria-current={isSelected || undefined}
                        onClick={() => selectAccount(acc.phone)}
                        className={cx(
                          "flex flex-1 items-center justify-between gap-2 border-l-2 px-3 py-2 text-left transition-colors",
                          isSelected ? "border-accent bg-accent-soft" : "border-transparent hover:bg-sunken",
                        )}
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-mono text-sm text-ink">+{acc.phone}</span>
                          <span className="block truncate text-xs text-muted">
                            {acc.first_name || acc.country_name || acc.country_iso || "Account"}
                            {acc.username ? ` · @${acc.username}` : ""}
                          </span>
                        </span>
                        <span className="flex shrink-0 flex-col items-end gap-1">
                          {acc.country_iso && <CountryCell iso={acc.country_iso} name={acc.country_name} compact />}
                          <AccountStatusBadge account={acc} />
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {accountsQuery.hasNextPage && (
              <Button
                size="sm"
                variant="ghost"
                className="w-full"
                loading={accountsQuery.isFetchingNextPage}
                onClick={() => accountsQuery.fetchNextPage()}
              >
                Show more · {accounts.length.toLocaleString()} of {accountsTotal.toLocaleString()}
              </Button>
            )}
          </div>
        </aside>

        <main className="flex shrink-0 flex-col items-center p-4 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:p-6">
          {!selectedPhone ? (
            <EmptyState
              title="Choose an account"
              hint="Copy its number, read its login code and its 2FA password here, and sign in from your own Telegram"
              icon={<Icon.Phone size={16} {...ICON} />}
            />
          ) : (
            <Panel
              className="w-full max-w-2xl"
              title="Sign in to it by hand"
              icon={<Icon.Phone {...ICON} />}
              meta={`+${selectedPhone}`}
            >
              <ol className="list-inside list-decimal space-y-1.5 text-sm text-ink">
                <li>Copy the number, beside it on the left.</li>
                <li>
                  Press <span className="font-semibold">Listen for a code</span> first: only a code that
                  arrives after it is read, so one already in the chat is never taken for yours.
                </li>
                <li>In your Telegram app, sign in with the number and ask for the code.</li>
                <li>
                  The code appears on the left within moments. If Telegram then asks for the cloud
                  password, <span className="font-semibold">Reveal</span> gives the 2FA password.
                </li>
              </ol>
              <Callout tone="warn" compact className="mt-4">
                Your Telegram app signs in from your own network, not through this account's exit. A
                sign-in from a new place can make Telegram ask for more checks or limit the account.
              </Callout>
            </Panel>
          )}
        </main>
      </div>

      {drawerPhone && <AccountDrawer phone={drawerPhone} onClose={() => setDrawerPhone(null)} />}
    </Page>
  );
}
