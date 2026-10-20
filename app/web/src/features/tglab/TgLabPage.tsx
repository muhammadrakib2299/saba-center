/**
 * TG Lab — open a real Telegram for one account, through that account's own exit.
 *
 * - The accounts on the left; the selected account's card with its phone, badges, *Live OTP*
 *   (the login code read from the account's own service chat) and its 2FA password.
 * - Two clients, both behind the account's loopback exit bridge: **Telegram Portable** (the
 *   account's own profile) and **Telegram Android** (an emulator or a device over ADB).
 * - *Close* ends this account's Telegram and its bridge — no other Telegram on the machine.
 *
 * Gone on 2026-10-20 (`docs/TODO.md`, the TG Lab review, T2/T3): the Telegram Web panel — a mock
 * sign-in that drew "Live Session Active" and a made-up user id, whose *Launch .exe* opened
 * Portable with no exit — the Desktop panel (the operator's own Telegram), Android's *open
 * blank*, and *Kill Telegram*, which ended every Telegram on the machine.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  api,
  type AccountDetail,
  type AccountSummary,
  type TgLabPrepared,
} from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { AccountDrawer } from "../inventory/AccountDrawer";
import { useLoginCode } from "../inventory/useLoginCode";
import {
  Button,
  CopyButton,
  CountryCell,
  Page,
  PageHeader,
  Pill,
  cx,
  problemOf,
} from "../../components/ui";

export type ClientViewMode = "android" | "portable";

/** Accounts per page of the list; *Show more* asks for the next. */
const LIST_PAGE = 100;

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

/** Render inventory-aligned account status badge (Frozen / Banned / Active / Unknown) */
function AccountStatusBadge({ account }: { account: AccountSummary | AccountDetail | null }) {
  if (!account) return null;

  if (account.disposition === "frozen") {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-cyan-500/15 px-1.5 py-0.5 text-2xs font-bold text-cyan-600 dark:text-cyan-400 border border-cyan-500/30">
        <Icon.Frozen size={10} {...ICON} />
        <span>Frozen</span>
      </span>
    );
  }

  if (account.disposition === "banned" || account.liveness === "banned") {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-bad-soft px-1.5 py-0.5 text-2xs font-bold text-bad border border-bad/30">
        <Icon.Blocked size={10} {...ICON} />
        <span>Banned</span>
      </span>
    );
  }

  if (account.liveness === "alive") {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-good-soft px-1.5 py-0.5 text-2xs font-bold text-good border border-good/30">
        <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
        <span>Active</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded bg-sunken px-1.5 py-0.5 text-2xs text-muted border border-line">
      <span>{account.liveness || "Unknown"}</span>
    </span>
  );
}

/** Render 2FA status badge */
function Account2faBadge({ present }: { present?: boolean }) {
  if (present) {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-accent-soft px-1.5 py-0.5 text-2xs font-bold text-accent border border-accent/25">
        <Icon.Lock size={10} {...ICON} />
        <span>2FA Set</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded bg-sunken px-1.5 py-0.5 text-2xs text-muted border border-line">
      <span>No 2FA</span>
    </span>
  );
}

/** The result of preparing a real client: it's routed through the account's exit, with the
 *  account's own details and the steps for the operator's hand sign-in. No exit credentials. */
function PreparedPanel({ prepared, onDone }: { prepared: TgLabPrepared; onDone: () => void }) {
  const a = prepared.account;
  return (
    <div className="mt-4 rounded-xl border border-good/40 bg-good/5 p-4 text-left space-y-3">
      <div className="flex items-center gap-2">
        <span className="h-2 w-2 rounded-full bg-good" />
        <span className="text-sm font-bold text-ink">
          Routed through this account's exit ({prepared.bridge.exit_kind.toUpperCase()})
        </span>
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <div className="text-2xs uppercase tracking-wider text-muted">Sign in with</div>
          <div className="font-mono font-bold text-ink">{a.phone}</div>
        </div>
        <div>
          <div className="text-2xs uppercase tracking-wider text-muted">Country</div>
          <div className="text-ink">{a.country_name || a.country_iso || "International"}</div>
        </div>
        {a.device?.device && (
          <div className="col-span-2">
            <div className="text-2xs uppercase tracking-wider text-muted">Registered device</div>
            <div className="text-ink">{a.device.device}</div>
          </div>
        )}
      </div>
      <ol className="list-decimal list-inside space-y-1 text-xs text-muted">
        {prepared.steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>
      <button
        type="button"
        onClick={onDone}
        className="press text-2xs font-semibold text-muted hover:text-bad"
      >
        Done — close this account's Telegram and its bridge
      </button>
    </div>
  );
}

export function TgLabPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  // Search input state
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");

  // Selected account state — INITIALLY NULL (empty) per requirement
  const [selectedPhone, setSelectedPhone] = useState<string | null>(null);

  // Active client view mode — INITIALLY NULL (does NOT auto-select app) per requirement
  const [selectedClient, setSelectedClient] = useState<ClientViewMode | null>(null);

  // "Open In..." menu state
  const [openMenuOpen, setOpenMenuOpen] = useState(false);
  const openMenuRef = useRef<HTMLDivElement>(null);

  // Inspector & 2FA State
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [revealed2fa, setRevealed2fa] = useState<string | null>(null);
  const [copiedPhoneFeedback, setCopiedPhoneFeedback] = useState(false);
  const [copiedCodeFeedback, setCopiedCodeFeedback] = useState(false);
  const [copied2faFeedback, setCopied2faFeedback] = useState(false);

  const [adbAddress, setAdbAddress] = useState("127.0.0.1:5555");

  // The latest "prepared real client" result (exit routed, account details, steps).
  const [prepared, setPrepared] = useState<TgLabPrepared | null>(null);
  // A prepared client belongs to the account it was prepared for; drop it when the account changes.
  useEffect(() => {
    setPrepared(null);
  }, [selectedPhone]);

  // Close "Open In..." menu when clicking outside
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (openMenuRef.current && !openMenuRef.current.contains(event.target as Node)) {
        setOpenMenuOpen(false);
      }
    }
    if (openMenuOpen) {
      document.addEventListener("mousedown", handleClickOutside);
      return () => document.removeEventListener("mousedown", handleClickOutside);
    }
  }, [openMenuOpen]);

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
    queryKey: ["tglab-accounts", debouncedSearch],
    queryFn: ({ pageParam }) =>
      api.accounts({
        q: countryCode ? undefined : debouncedSearch.replace(/^\+/, "") || undefined,
        country: countryCode ? [countryCode] : undefined,
        page: pageParam,
        page_size: LIST_PAGE,
      }),
    initialPageParam: 1,
    getNextPageParam: (last) =>
      last.page * last.page_size < last.total ? last.page + 1 : undefined,
    placeholderData: keepPreviousData,
  });
  const accounts = useMemo(
    () => accountsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [accountsQuery.data],
  );
  const accountsTotal = accountsQuery.data?.pages[0]?.total ?? 0;

  // Selected account details
  const accountQuery = useQuery({
    queryKey: ["account-detail", selectedPhone],
    queryFn: () => (selectedPhone ? api.account(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountDetail: AccountDetail | null = accountQuery.data ?? null;

  // Softwares status query (polls running status every 4 seconds)
  const softwaresQuery = useQuery({
    queryKey: ["tglab-softwares"],
    queryFn: api.tglabSoftwares,
    refetchInterval: 4000,
  });
  const softwares = softwaresQuery.data;

  // Telegram OTP Code Reader for selected account
  const codeReader = useLoginCode(selectedPhone || "");

  // Ref to avoid stale closures in effects
  const prevCodeRef = useRef<string | null>(null);

  // Audio chime & Clipboard Auto-Copy when code arrives
  useEffect(() => {
    if (codeReader.phase === "found" && codeReader.code && codeReader.code !== prevCodeRef.current) {
      prevCodeRef.current = codeReader.code;
      playOtpChime();
      navigator.clipboard.writeText(codeReader.code).catch(() => {});
      toast.success(
        "Telegram Login Code Received!",
        `Code ${codeReader.code} captured and copied to clipboard.`,
      );
    }
  }, [codeReader.phase, codeReader.code, toast]);

  // Reveal 2FA Cloud Password Mutation
  const reveal2faMutation = useMutation({
    mutationFn: (phone: string) => api.revealSecret(phone, "twofa_password"),
    onSuccess: (res) => {
      setRevealed2fa(res.value);
      navigator.clipboard.writeText(res.value).catch(() => {});
      toast.success("2FA Cloud Password Revealed", "Password copied to clipboard.");
    },
    onError: (err) => {
      toast.error("Could not reveal 2FA", problemOf(err)?.detail ?? "Failed to read 2FA password.");
    },
  });

  // Prepare a REAL Telegram for the selected account, routed through that account's own exit.
  // The result (exit routed, the account's phone/country/device, the steps) is shown in the
  // client panel; the operator registers or signs in by hand.
  const preparePortableMutation = useMutation({
    mutationFn: (phone: string) => api.tglabPreparePortable(phone),
    onSuccess: (res) => {
      setPrepared(res);
      toast.success("Telegram Portable ready", "Opened through this account's exit.");
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) =>
      toast.error("Could not prepare", problemOf(err)?.detail ?? "Failed to prepare Telegram."),
  });

  const prepareAndroidMutation = useMutation({
    mutationFn: (phone: string) => api.tglabPrepareAndroid(phone),
    onSuccess: (res) => {
      setPrepared(res);
      toast.success("Android Telegram ready", `Routed through the exit on ${res.serial}.`);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) =>
      toast.error("Could not prepare", problemOf(err)?.detail ?? "Failed to prepare Android."),
  });

  // Highlight APK Mutation
  const launchApkMutation = useMutation({
    mutationFn: () => api.tglabLaunchApk(),
    onSuccess: (res) => {
      toast.success("Telegram.apk Located", res.message);
    },
    onError: (err) => {
      toast.error("APK Not Found", problemOf(err)?.detail ?? "Failed to locate APK.");
    },
  });

  // Launch scrcpy Screen Mirror
  const launchScrcpyMutation = useMutation({
    mutationFn: (params?: { serial?: string; phone?: string }) =>
      api.tglabLaunchScrcpy(params),
    onSuccess: (res) => {
      toast.success("Screen Mirror Started", res.message);
    },
    onError: (err) => {
      toast.error("Mirror Failed", problemOf(err)?.detail ?? "Failed to start scrcpy.");
    },
  });

  // Sideload / Install APK to Device via ADB
  const installApkMutation = useMutation({
    mutationFn: (params?: { serial?: string }) =>
      api.tglabInstallApk(params),
    onSuccess: (res) => {
      if (res.ok) {
        toast.success("APK Installed", res.message);
      } else {
        toast.error("Install Issue", res.message);
      }
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Install Failed", problemOf(err)?.detail ?? "Failed to install Telegram.apk.");
    },
  });

  // Connect Wireless ADB / Emulator
  const connectAdbMutation = useMutation({
    mutationFn: (address: string) => api.tglabConnectAdb({ address }),
    onSuccess: (res) => {
      toast.success("ADB Connect", res.output || "Connected to device.");
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Connect Failed", problemOf(err)?.detail ?? "Failed to connect ADB address.");
    },
  });

  // Inject Text into Android App
  const injectTextMutation = useMutation({
    mutationFn: (payload: { text: string; serial?: string }) =>
      api.tglabInjectAdbText(payload),
    onSuccess: (res) => {
      toast.success("Sent to Device", `Typed: "${res.text}" into active Android field.`);
    },
    onError: (err) => {
      toast.error("Input Failed", problemOf(err)?.detail ?? "Failed to inject text into device.");
    },
  });

  // Start the emulator installed here (the emulator only — Telegram opens through the exit)
  const startEmulatorMutation = useMutation({
    mutationFn: () => api.tglabStartEmulator(),
    onSuccess: (res) => {
      if (res.ok) toast.success("Emulator starting", res.message);
      else toast.error("No emulator", res.message);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) =>
      toast.error("Could not start it", problemOf(err)?.detail ?? "Failed to start the emulator."),
  });

  // Install LDPlayer 9 Emulator
  const installEmulatorMutation = useMutation({
    mutationFn: () => api.tglabInstallEmulator(),
    onSuccess: (res) => {
      toast.success("Emulator Setup Started", res.message);
    },
    onError: (err) => {
      toast.error("Setup Failed", problemOf(err)?.detail ?? "Failed to start emulator setup.");
    },
  });

  // Open Isolated Profile Folder Mutation
  const openProfileFolderMutation = useMutation({
    mutationFn: (phone: string) => api.tglabOpenProfileFolder(phone),
    onSuccess: (res) => {
      toast.success("Profile Folder Opened", res.message);
    },
    onError: (err) => {
      toast.error("Error", problemOf(err)?.detail ?? "Failed to open folder.");
    },
  });

  // Done with this account: end the Telegram running *its* profile and close its bridge. Every
  // other Telegram on the machine — the operator's own included — is left alone.
  const closeMutation = useMutation({
    mutationFn: (phone: string) => api.tglabClose(phone),
    onSuccess: (res) => {
      setPrepared(null);
      toast.success("Closed", res.message);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error(
        "Could not close",
        problemOf(err)?.detail ?? "Failed to close this account's Telegram.",
      );
    },
  });

  // Quick Copy Phone Helper
  const handleCopyPhone = useCallback(() => {
    if (!selectedPhone) return;
    const clean = selectedPhone.startsWith("+") ? selectedPhone : `+${selectedPhone}`;
    navigator.clipboard.writeText(clean).catch(() => {});
    setCopiedPhoneFeedback(true);
    setTimeout(() => setCopiedPhoneFeedback(false), 2000);
    toast.success("Phone Number Copied", `${clean} ready to paste.`);
  }, [selectedPhone, toast]);

  // Quick Copy Code Helper
  const handleCopyCode = useCallback(() => {
    if (!codeReader.code) return;
    navigator.clipboard.writeText(codeReader.code).catch(() => {});
    setCopiedCodeFeedback(true);
    setTimeout(() => setCopiedCodeFeedback(false), 2000);
    toast.success("Login Code Copied", `${codeReader.code} ready to paste.`);
  }, [codeReader.code, toast]);

  // Quick Copy 2FA Helper
  const handleCopy2fa = useCallback(() => {
    if (!revealed2fa) return;
    navigator.clipboard.writeText(revealed2fa).catch(() => {});
    setCopied2faFeedback(true);
    setTimeout(() => setCopied2faFeedback(false), 2000);
    toast.success("2FA Password Copied", "Ready to paste.");
  }, [revealed2fa, toast]);

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  // Handler for Selecting Client from "Open" menu (DOES NOT open popups or start workflows automatically)
  const handleSelectClient = (mode: ClientViewMode) => {
    setSelectedClient(mode);
    setOpenMenuOpen(false);
    toast.success(
      `Switched to ${mode === "android" ? "Telegram Android" : "Telegram Portable"}`,
      "Opens through this account's own exit.",
    );
  };

  return (
    <Page>
      {/* Top Header Bar */}
      <PageHeader
        title="TG Lab"
        actions={
          <div className="flex items-center gap-2">
            {selectedPhone && (
              <Button
                size="sm"
                variant="default"
                onClick={() => setDrawerPhone(selectedPhone)}
                title="Open full account drawer"
              >
                <Icon.Scan size={12} {...ICON} />
                <span>Account Inspector</span>
              </Button>
            )}
            <Link
              to="/inventory"
              className="press inline-flex h-[30px] items-center gap-1.5 rounded-[6px] border border-line bg-surface px-2.5 text-xs font-medium text-ink hover:bg-sunken transition-all shadow-xs"
            >
              <Icon.Inventory size={12} {...ICON} />
              <span>Inventory</span>
            </Link>
          </div>
        }
      />

      {/* Main Edge-to-Edge Split Stage */}
      <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden bg-app">
        {/* ========================================================================= */}
        {/* LEFT COLUMN (SIDEBAR): Search, Selected Account Card, & Accounts List     */}
        {/* ========================================================================= */}
        <div className="w-full lg:w-[325px] xl:w-[350px] shrink-0 border-r border-line bg-surface/95 flex flex-col min-h-0 overflow-hidden shadow-xs">
          {/* 1. SEARCH BAR */}
          <div className="p-3 border-b border-line bg-surface shrink-0">
            <div className="relative">
              <Icon.Search
                size={13}
                {...ICON}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
              />
              <input
                type="text"
                placeholder="Search a phone, name, @username — or a country code (mx)"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="w-full h-8 rounded-lg border border-line bg-sunken pl-8 pr-7 text-xs text-ink placeholder:text-muted focus:border-accent focus:bg-surface focus:outline-none transition-colors"
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch("")}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-ink text-xs"
                  title="Clear search"
                >
                  ✕
                </button>
              )}
            </div>
          </div>

          {/* 2. SELECTED ACCOUNT CARD (Empty initially, shows card when selected) */}
          <div className="p-3 border-b border-line bg-surface/60 shrink-0">
            <div className="flex items-center justify-between mb-2">
              <span className="text-2xs font-bold uppercase tracking-wider text-muted flex items-center gap-1.5">
                <span
                  className={cx(
                    "h-1.5 w-1.5 rounded-full",
                    selectedPhone ? "bg-good animate-pulse" : "bg-muted",
                  )}
                />
                <span>Target Account</span>
              </span>

              {/* Close Icon (✕) to remove / deselect account */}
              {selectedPhone && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedPhone(null);
                    setSelectedClient(null);
                  }}
                  className="press flex h-5 w-5 items-center justify-center rounded-md text-muted hover:bg-bad-soft hover:text-bad transition-colors"
                  title="Remove / Deselect account"
                >
                  <Icon.Close size={13} {...ICON} />
                </button>
              )}
            </div>

            {selectedPhone && selectedAccount ? (
              /* Selected Account Card Body */
              <div className="rounded-xl border border-line/80 bg-sunken/40 p-3 space-y-3 shadow-xs">
                {/* Number + Copy Button + Country */}
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 font-mono text-sm font-bold text-ink truncate">
                      <span>+{selectedPhone}</span>
                      <button
                        type="button"
                        onClick={handleCopyPhone}
                        className="press text-muted hover:text-accent p-0.5 rounded"
                        title="Copy phone"
                      >
                        {copiedPhoneFeedback ? (
                          <Icon.Check size={12} {...ICON} className="text-good" />
                        ) : (
                          <Icon.Copy size={12} {...ICON} />
                        )}
                      </button>
                    </div>
                    <p className="text-2xs text-muted truncate mt-0.5">
                      {selectedAccount.first_name || "Telegram User"}
                      {selectedAccount.username ? ` · @${selectedAccount.username}` : ""}
                    </p>
                  </div>

                  {selectedAccount.country_iso && (
                    <CountryCell
                      iso={selectedAccount.country_iso}
                      name={selectedAccount.country_name}
                      compact
                    />
                  )}
                </div>

                {/* Status Badges: 2FA, Active / Frozen / Banned, Availability */}
                <div className="flex items-center gap-1.5 flex-wrap pt-1 border-t border-line/50">
                  <Account2faBadge present={selectedAccount.twofa_present} />
                  <AccountStatusBadge account={selectedAccount} />
                  {selectedAccount.availability && (
                    <Pill value={selectedAccount.availability} kind="availability" size="sm" />
                  )}
                </div>

                {/* Action Buttons: "Live OTP" & "Open In..." */}
                <div className="grid grid-cols-2 gap-2 pt-1 border-t border-line/50">
                  {/* Button 1: Live OTP */}
                  <button
                    type="button"
                    onClick={() => codeReader.request()}
                    disabled={codeReader.requesting}
                    className={cx(
                      "press flex items-center justify-center gap-1.5 h-8 px-2.5 rounded-lg text-xs font-bold transition-all shadow-2xs",
                      codeReader.phase === "waiting"
                        ? "bg-accent text-white animate-pulse"
                        : "bg-accent-soft text-accent hover:bg-accent hover:text-white border border-accent/30",
                    )}
                  >
                    {codeReader.requesting || codeReader.phase === "waiting" ? (
                      <Icon.Spinner size={12} {...ICON} className="animate-spin" />
                    ) : (
                      <Icon.Zap size={12} {...ICON} />
                    )}
                    <span>Live OTP</span>
                  </button>

                  {/* Button 2: Open In... (With Dropdown Menu) */}
                  <div className="relative" ref={openMenuRef}>
                    <button
                      type="button"
                      onClick={() => setOpenMenuOpen(!openMenuOpen)}
                      className={cx(
                        "press w-full flex items-center justify-between h-8 px-2.5 rounded-lg border text-xs font-semibold transition-all shadow-2xs",
                        selectedClient
                          ? "border-accent/40 bg-accent-soft/20 text-accent font-bold"
                          : "border-line bg-surface hover:bg-sunken text-ink",
                      )}
                    >
                      <span className="flex items-center gap-1.5 truncate">
                        <Icon.Play size={11} {...ICON} className="text-accent" />
                        <span className="capitalize">{selectedClient || "Open In..."}</span>
                      </span>
                      <Icon.ChevronDown
                        size={11}
                        {...ICON}
                        className={cx("transition-transform text-muted", openMenuOpen && "rotate-180")}
                      />
                    </button>

                    {/* Dropdown Menu */}
                    {openMenuOpen && (
                      <div className="absolute left-0 right-0 top-full mt-1 z-50 rounded-xl border border-line bg-surface p-1.5 shadow-xl space-y-1">
                        <p className="px-2 py-1 text-2xs font-semibold uppercase tracking-wider text-muted">
                          Choose Client
                        </p>
                        <div className="space-y-0.5">
                          {/* Option 2: Android */}
                          <button
                            type="button"
                            onClick={() => handleSelectClient("android")}
                            className={cx(
                              "press w-full flex items-center gap-2 px-2 py-1.5 rounded-lg text-xs text-left transition-colors",
                              selectedClient === "android"
                                ? "bg-accent-soft text-accent font-semibold"
                                : "hover:bg-sunken text-ink",
                            )}
                          >
                            <Icon.Mobile size={13} {...ICON} className="text-accent" />
                            <div className="min-w-0 flex-1">
                              <p className="font-semibold text-ink">Telegram Android</p>
                              <p className="text-2xs text-muted truncate">Mobile Screen & APK</p>
                            </div>
                          </button>

                          {/* Option 3: Portable */}
                          <button
                            type="button"
                            onClick={() => handleSelectClient("portable")}
                            className={cx(
                              "press w-full flex items-center gap-2 px-2 py-1.5 rounded-lg text-xs text-left transition-colors",
                              selectedClient === "portable"
                                ? "bg-accent-soft text-accent font-semibold"
                                : "hover:bg-sunken text-ink",
                            )}
                          >
                            <Icon.Zap size={13} {...ICON} className="text-accent" />
                            <div className="min-w-0 flex-1">
                              <p className="font-semibold text-ink">Telegram Portable</p>
                              <p className="text-2xs text-muted truncate">Isolated Telegram.exe</p>
                            </div>
                          </button>

                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Bottom OTP & 2FA Display */}
                <div className="pt-2 border-t border-line/60 space-y-2">
                  {/* STATE A: OTP ARRIVED */}
                  {codeReader.phase === "found" && codeReader.code ? (
                    <div className="rounded-lg border border-good/50 bg-good-soft/25 p-2.5 text-center space-y-2">
                      <div className="flex items-center justify-between text-2xs font-semibold text-good">
                        <span className="flex items-center gap-1.5">
                          <span className="h-2 w-2 rounded-full bg-good animate-ping" />
                          <span>Telegram Login Code</span>
                        </span>
                        <span className="text-muted font-mono">{codeReader.codeAgeSeconds}s ago</span>
                      </div>

                      {/* 5-Digit Monospace Display */}
                      <div className="flex items-center justify-center gap-1.5 my-1">
                        {codeReader.code.split("").map((digit, i) => (
                          <span
                            key={i}
                            className="flex h-9 w-8 items-center justify-center rounded-lg border border-good/60 bg-surface font-mono text-xl font-bold text-good shadow-sm"
                          >
                            {digit}
                          </span>
                        ))}
                      </div>

                      {/* Copy OTP Button */}
                      <button
                        type="button"
                        onClick={handleCopyCode}
                        className="press w-full flex items-center justify-center gap-1.5 rounded-lg bg-good h-8 text-xs font-bold text-white shadow-xs hover:bg-good/90 transition-all"
                      >
                        {copiedCodeFeedback ? (
                          <Icon.Check size={13} {...ICON} />
                        ) : (
                          <Icon.Copy size={13} {...ICON} />
                        )}
                        <span>{copiedCodeFeedback ? "Copied to Clipboard!" : "Copy 5-Digit Code"}</span>
                      </button>
                    </div>
                  ) : codeReader.phase === "waiting" ? (
                    /* STATE B: LISTENING FOR OTP */
                    <div className="rounded-lg border border-accent/40 bg-accent-soft/20 p-2.5 text-center space-y-1">
                      <div className="flex items-center justify-center gap-1.5 text-accent text-xs font-semibold">
                        <Icon.Spinner size={13} {...ICON} className="animate-spin" />
                        <span>Listening to Channel 777000...</span>
                      </div>
                      <p className="text-2xs text-muted">
                        Enter phone in the app on the right. ({codeReader.waitedSeconds}s elapsed)
                      </p>
                    </div>
                  ) : (
                    /* STATE C: IDLE */
                    <div className="rounded-lg border border-line bg-surface/50 p-2 flex items-center justify-between text-2xs text-muted">
                      <span className="flex items-center gap-1">
                        <Icon.Clock size={11} {...ICON} />
                        <span>OTP Listener Idle</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => codeReader.request()}
                        className="press text-accent hover:underline font-semibold"
                      >
                        Start Listener
                      </button>
                    </div>
                  )}

                  {/* 2FA Cloud Password Bar */}
                  {selectedAccount.twofa_present && (
                    <div className="rounded-lg border border-line bg-surface/70 p-2 flex items-center justify-between gap-2 text-2xs">
                      <span className="flex items-center gap-1 text-muted">
                        <Icon.Lock size={10} {...ICON} className="text-accent" />
                        <span>2FA Password:</span>
                      </span>
                      {revealed2fa ? (
                        <div className="flex items-center gap-1">
                          <span className="font-mono font-bold text-good bg-sunken px-1.5 py-0.5 rounded border border-line">
                            {revealed2fa}
                          </span>
                          <button
                            type="button"
                            onClick={handleCopy2fa}
                            className="press text-muted hover:text-ink p-1"
                            title="Copy 2FA"
                          >
                            {copied2faFeedback ? (
                              <Icon.Check size={12} {...ICON} className="text-good" />
                            ) : (
                              <Icon.Copy size={12} {...ICON} />
                            )}
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => reveal2faMutation.mutate(selectedPhone)}
                          disabled={reveal2faMutation.isPending}
                          className="press text-accent hover:underline font-semibold"
                        >
                          {reveal2faMutation.isPending ? "Revealing..." : "Reveal Password"}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              /* Empty state when no account is selected */
              <div className="rounded-xl border border-dashed border-line bg-sunken/20 p-5 text-center space-y-2">
                <div className="mx-auto flex h-9 w-9 items-center justify-center rounded-full bg-sunken text-muted">
                  <Icon.Phone size={15} {...ICON} />
                </div>
                <p className="text-xs font-semibold text-ink">No Account Selected</p>
                <p className="text-2xs text-muted">
                  Search or click any number from the inventory list below to inspect and launch.
                </p>
              </div>
            )}
          </div>

          {/* 3. ACCOUNTS LIST (Showing accounts with phone, country & status) */}
          <div className="flex-1 min-h-0 flex flex-col bg-surface/40">
            <div className="px-3 py-2 border-b border-line bg-sunken/40 flex items-center justify-between text-2xs text-muted">
              <span className="font-bold uppercase tracking-wider text-ink">
                Accounts ({accountsTotal.toLocaleString()})
              </span>
              <span className="font-mono text-2xs">Click to target</span>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-line/30">
              {accountsQuery.isLoading ? (
                <div className="py-12 text-center text-xs text-muted">
                  <Icon.Spinner size={18} {...ICON} className="animate-spin mx-auto mb-2 text-accent" />
                  <span>Loading inventory accounts...</span>
                </div>
              ) : accounts.length === 0 ? (
                <div className="py-12 text-center text-xs text-muted">
                  {countryCode
                    ? `No accounts in ${countryCode.toUpperCase()}`
                    : "No accounts matching search"}
                </div>
              ) : (
                accounts.map((acc) => {
                  const isSelected = selectedPhone === acc.phone;
                  return (
                    <button
                      key={acc.phone}
                      type="button"
                      onClick={() => {
                        setSelectedPhone(acc.phone);
                        // Explicitly does NOT auto-select app or start workflows per requirement
                      }}
                      className={cx(
                        "press w-full flex items-center justify-between p-3 text-left transition-colors border-l-2",
                        isSelected
                          ? "bg-accent-soft/40 border-accent"
                          : "border-transparent hover:bg-sunken",
                      )}
                    >
                      <div className="min-w-0 pr-2 space-y-0.5">
                        <p className="font-mono text-xs font-bold text-ink truncate flex items-center gap-1.5">
                          <span>+{acc.phone}</span>
                          {isSelected && (
                            <span className="h-1.5 w-1.5 rounded-full bg-accent" />
                          )}
                        </p>
                        <p className="text-2xs text-muted truncate">
                          {acc.first_name || acc.country_name || acc.country_iso || "Account"}
                          {acc.username ? ` · @${acc.username}` : ""}
                        </p>
                      </div>

                      <div className="flex flex-col items-end gap-1 shrink-0">
                        {acc.country_iso && (
                          <CountryCell iso={acc.country_iso} name={acc.country_name} compact />
                        )}
                        <AccountStatusBadge account={acc} />
                      </div>
                    </button>
                  );
                })
              )}
              {accountsQuery.hasNextPage && (
                <button
                  type="button"
                  onClick={() => accountsQuery.fetchNextPage()}
                  disabled={accountsQuery.isFetchingNextPage}
                  className="press w-full py-2.5 text-2xs font-semibold text-accent hover:bg-sunken"
                >
                  {accountsQuery.isFetchingNextPage
                    ? "Loading…"
                    : `Show more — ${accounts.length.toLocaleString()} of ${accountsTotal.toLocaleString()}`}
                </button>
              )}
            </div>
          </div>
        </div>

        {/* ========================================================================= */}
        {/* RIGHT COLUMN: Realistic In-App Client Workflows (All inside this section) */}
        {/* ========================================================================= */}
        <div className="flex-1 min-h-0 flex flex-col bg-app overflow-y-auto p-4 lg:p-6 items-center justify-center">
          {!selectedPhone ? (
            /* Prompt: No Account Selected */
            <div className="max-w-md text-center p-8 rounded-2xl border border-line bg-surface shadow-xs space-y-3">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-accent-soft text-accent">
                <Icon.Phone size={24} {...ICON} />
              </div>
              <h2 className="text-base font-bold text-ink">Select an Account to Begin</h2>
              <p className="text-xs text-muted">
                Choose an account from the left sidebar to inspect details, stream live MTProto OTPs, and open Telegram Android, Web, Portable, or Desktop.
              </p>
            </div>
          ) : !selectedClient ? (
            /* Prompt: Account Selected, Choose App To Open Inside This Section */
            <div className="max-w-2xl w-full text-center space-y-6">
              <div className="space-y-1">
                <h2 className="text-lg font-bold text-ink">
                  Target Account: <span className="font-mono text-accent">+{selectedPhone}</span>
                </h2>
                <p className="text-xs text-muted">
                  Select a Telegram client below to open its dedicated, isolated profile page inside this section.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5 text-left">
                {/* 2. Telegram Android */}
                <button
                  type="button"
                  onClick={() => handleSelectClient("android")}
                  className="press p-4 rounded-xl border border-line bg-surface hover:border-accent hover:shadow-md transition-all group flex flex-col justify-between space-y-3"
                >
                  <div className="flex items-center gap-3">
                    <div className="h-10 w-10 rounded-lg bg-[#242F3D] text-[#50A7EA] flex items-center justify-center shadow-xs">
                      <Icon.Mobile size={20} {...ICON} />
                    </div>
                    <div>
                      <h4 className="text-sm font-bold text-ink group-hover:text-accent transition-colors">
                        Telegram Android
                      </h4>
                      <p className="text-2xs text-muted">Smartphone screen & APK tools</p>
                    </div>
                  </div>
                  <p className="text-xs text-muted">
                    Realistic mobile screen with Material UI, APK highlights, and ADB install.
                  </p>
                  <span className="text-2xs font-bold text-accent flex items-center gap-1">
                    <span>Open Android Mobile</span>
                    <span>→</span>
                  </span>
                </button>

                {/* 3. Telegram Portable */}
                <button
                  type="button"
                  onClick={() => handleSelectClient("portable")}
                  className="press p-4 rounded-xl border border-line bg-surface hover:border-accent hover:shadow-md transition-all group flex flex-col justify-between space-y-3"
                >
                  <div className="flex items-center gap-3">
                    <div className="h-10 w-10 rounded-lg bg-accent text-white flex items-center justify-center shadow-xs">
                      <Icon.Zap size={20} {...ICON} />
                    </div>
                    <div>
                      <h4 className="text-sm font-bold text-ink group-hover:text-accent transition-colors">
                        Telegram Portable
                      </h4>
                      <p className="text-2xs text-muted">Isolated Telegram.exe</p>
                    </div>
                  </div>
                  <p className="text-xs text-muted">
                    Sandboxed execution with isolated data folder per account.
                  </p>
                  <span className="text-2xs font-bold text-accent flex items-center gap-1">
                    <span>Open Portable Desktop</span>
                    <span>→</span>
                  </span>
                </button>

              </div>
            </div>
          ) : (
            /* =================================================================== */
            /* ISOLATED IN-SECTION CLIENT PROFILE PAGES & REAL WORKFLOWS            */
            /* =================================================================== */
            <div className="w-full max-w-2xl flex flex-col items-center">
              {/* Top Navigation & Client Switcher (NO popout buttons) */}
              <div className="w-full flex items-center justify-between mb-4">
                <button
                  type="button"
                  onClick={() => setSelectedClient(null)}
                  className="press inline-flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink transition-colors"
                >
                  <span>← Switch Client</span>
                </button>

                <div className="flex items-center gap-2">
                  <span className="text-2xs font-bold text-accent bg-accent-soft px-2 py-0.5 rounded border border-accent/20 capitalize">
                    {selectedClient} Profile
                  </span>
                  <span className="text-2xs font-mono text-muted bg-surface px-2.5 py-1 rounded-md border border-line">
                    Target: <strong className="text-ink">+{selectedPhone}</strong>
                  </span>
                </div>
              </div>

              {/* ----------------------------------------------------------------- */}
              {/* 2. TELEGRAM ANDROID — IN-SECTION ISOLATED MOBILE SCREEN           */}
              {/* ----------------------------------------------------------------- */}
              {/* ----------------------------------------------------------------- */}
              {/* 2. TELEGRAM ANDROID — REAL APPLICATION WORKSTATION & RUNNER       */}
              {/* ----------------------------------------------------------------- */}
              {selectedClient === "android" && (
                <div className="w-full max-w-2xl rounded-2xl border border-line bg-surface shadow-xl overflow-hidden flex flex-col">
                  {/* Top Android Station Header */}
                  <div className="px-5 py-3 border-b border-line bg-sunken/40 flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="h-8 w-8 rounded-lg bg-[#242F3D] text-[#50A7EA] flex items-center justify-center font-bold shadow-xs">
                        <Icon.Mobile size={18} {...ICON} />
                      </div>
                      <div>
                        <h3 className="text-sm font-bold text-ink flex items-center gap-2">
                          <span>Telegram Android — Native Application Engine</span>
                        </h3>
                        <p className="text-2xs text-muted">
                          Official package: <span className="font-mono text-ink">Telegram.apk</span> (tools/softwares)
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {softwares?.android?.devices && softwares.android.devices.length > 0 ? (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-good-soft text-good font-bold text-2xs border border-good/30">
                          <span className="h-2 w-2 rounded-full bg-good animate-pulse" />
                          <span>{softwares.android.devices.length} Device Online</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-sunken text-muted font-medium text-2xs border border-line">
                          <span className="h-2 w-2 rounded-full bg-amber-500" />
                          <span>Awaiting Device / Emulator</span>
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Body Workspace */}
                  <div className="p-6 space-y-5">
                    {/* Primary Launch Action Card */}
                    <div className="rounded-xl border border-accent/30 bg-gradient-to-br from-accent-soft/20 via-surface to-sunken/40 p-5 space-y-4 shadow-xs">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                        <div>
                          <h4 className="text-base font-bold text-ink flex items-center gap-2">
                            <span>Execute Actual Android App</span>
                          </h4>
                          <p className="text-xs text-muted mt-0.5">
                            Sideloads and launches <strong className="text-ink">Telegram.apk</strong> onto your Android device or emulator with real-time interactive screen streaming.
                          </p>
                        </div>

                        <div className="flex shrink-0 flex-col gap-2">
                          <Button
                            size="lg"
                            variant="primary"
                            onClick={() => selectedPhone && prepareAndroidMutation.mutate(selectedPhone)}
                            disabled={prepareAndroidMutation.isPending || !selectedPhone}
                            className="font-bold shadow-md"
                            title="Set up Telegram on the emulator routed through this account's exit"
                          >
                            {prepareAndroidMutation.isPending ? (
                              <Icon.Spinner size={16} {...ICON} className="animate-spin" />
                            ) : (
                              <Icon.Play size={16} {...ICON} />
                            )}
                            <span>Open through exit</span>
                          </Button>
                        </div>
                      </div>

                      {prepared?.client === "android" && selectedPhone === prepared.account.phone && (
                        <PreparedPanel
                          prepared={prepared}
                          onDone={() => selectedPhone && closeMutation.mutate(selectedPhone)}
                        />
                      )}

                      {/* Control Quick Actions */}
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-2 border-t border-line/60">
                        <button
                          type="button"
                          onClick={() => launchScrcpyMutation.mutate({ phone: selectedPhone ?? undefined })}
                          disabled={launchScrcpyMutation.isPending}
                          className="press flex items-center justify-center gap-2 py-2 px-3 rounded-lg border border-line bg-surface hover:bg-sunken text-xs font-semibold text-ink transition-colors"
                        >
                          <Icon.Desktop size={14} {...ICON} className="text-accent" />
                          <span>Live Screen Mirror</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => installApkMutation.mutate()}
                          disabled={installApkMutation.isPending}
                          className="press flex items-center justify-center gap-2 py-2 px-3 rounded-lg border border-line bg-surface hover:bg-sunken text-xs font-semibold text-ink transition-colors"
                        >
                          <Icon.Download size={14} {...ICON} className="text-good" />
                          <span>Sideload Telegram.apk</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => launchApkMutation.mutate()}
                          className="press flex items-center justify-center gap-2 py-2 px-3 rounded-lg border border-line bg-surface hover:bg-sunken text-xs font-semibold text-ink transition-colors"
                        >
                          <Icon.Document size={14} {...ICON} className="text-amber-500" />
                          <span>Show APK in Explorer</span>
                        </button>
                      </div>
                    </div>

                    {/* Auto-Fill & Telemetry to Actual Android App */}
                    <div className="rounded-xl border border-line bg-surface p-4 space-y-3">
                      <div className="flex items-center justify-between border-b border-line pb-2">
                        <span className="text-xs font-bold text-ink uppercase tracking-wider flex items-center gap-1.5">
                          <Icon.Zap size={14} {...ICON} className="text-accent" />
                          <span>Direct Auto-Input to Android App</span>
                        </span>
                        <span className="text-2xs text-muted">
                          Focus any input field on the Android screen and click inject
                        </span>
                      </div>

                      {/* Row 1: Target Phone Number */}
                      <div className="flex items-center justify-between gap-3 p-2.5 rounded-lg bg-sunken/40 border border-line/60">
                        <div className="min-w-0">
                          <p className="text-2xs font-semibold text-muted uppercase">Target Phone Number</p>
                          <p className="font-mono text-sm font-bold text-ink">+{selectedPhone}</p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={handleCopyPhone}
                            className="press px-2.5 py-1.5 rounded-md border border-line bg-surface text-2xs font-semibold text-ink hover:bg-sunken transition-colors"
                          >
                            {copiedPhoneFeedback ? "Copied!" : "Copy"}
                          </button>
                          <button
                            type="button"
                            onClick={() => injectTextMutation.mutate({ text: `+${selectedPhone}` })}
                            disabled={injectTextMutation.isPending}
                            className="press px-3 py-1.5 rounded-md bg-accent text-white text-2xs font-bold hover:bg-accent/90 transition-colors shadow-2xs"
                          >
                            Type in App
                          </button>
                        </div>
                      </div>

                      {/* Row 2: Live Telegram OTP (from MTProto Channel 777000) */}
                      <div className="flex items-center justify-between gap-3 p-2.5 rounded-lg bg-sunken/40 border border-line/60">
                        <div className="min-w-0">
                          <p className="text-2xs font-semibold text-muted uppercase">MTProto Login OTP</p>
                          {codeReader.code ? (
                            <p className="font-mono text-base font-bold text-good">{codeReader.code}</p>
                          ) : (
                            <p className="text-2xs text-muted">
                              {codeReader.phase === "waiting"
                                ? "Listening to Channel 777000..."
                                : "Click 'Live OTP' on the left card to stream code"}
                            </p>
                          )}
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {codeReader.code && (
                            <button
                              type="button"
                              onClick={handleCopyCode}
                              className="press px-2.5 py-1.5 rounded-md border border-good/40 bg-good-soft text-good text-2xs font-semibold"
                            >
                              {copiedCodeFeedback ? "Copied!" : "Copy Code"}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => codeReader.code && injectTextMutation.mutate({ text: codeReader.code })}
                            disabled={!codeReader.code || injectTextMutation.isPending}
                            className="press px-3 py-1.5 rounded-md bg-good text-white text-2xs font-bold hover:bg-good/90 transition-colors shadow-2xs disabled:opacity-40"
                          >
                            Type OTP in App
                          </button>
                        </div>
                      </div>

                      {/* Row 3: 2FA Cloud Password (if present) */}
                      {selectedAccount?.twofa_present && (
                        <div className="flex items-center justify-between gap-3 p-2.5 rounded-lg bg-sunken/40 border border-line/60">
                          <div className="min-w-0">
                            <p className="text-2xs font-semibold text-muted uppercase">2FA Cloud Password</p>
                            {revealed2fa ? (
                              <p className="font-mono text-sm font-bold text-accent">{revealed2fa}</p>
                            ) : (
                              <button
                                type="button"
                                onClick={() => reveal2faMutation.mutate(selectedPhone)}
                                disabled={reveal2faMutation.isPending}
                                className="press text-accent hover:underline text-2xs font-semibold"
                              >
                                {reveal2faMutation.isPending ? "Revealing..." : "Reveal 2FA Password"}
                              </button>
                            )}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {revealed2fa && (
                              <button
                                type="button"
                                onClick={handleCopy2fa}
                                className="press px-2.5 py-1.5 rounded-md border border-line bg-surface text-2xs font-semibold text-ink"
                              >
                                {copied2faFeedback ? "Copied!" : "Copy"}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => revealed2fa && injectTextMutation.mutate({ text: revealed2fa })}
                              disabled={!revealed2fa || injectTextMutation.isPending}
                              className="press px-3 py-1.5 rounded-md bg-accent text-white text-2xs font-bold hover:bg-accent/90 transition-colors shadow-2xs disabled:opacity-40"
                            >
                              Type 2FA in App
                            </button>
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Hardware & Diagnostics Details */}
                    <div className="rounded-xl border border-line bg-sunken/30 p-4 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-ink uppercase tracking-wider flex items-center gap-1.5">
                          <Icon.Check size={14} {...ICON} className="text-good" />
                          <span>ADB Bridge & Emulator Environment</span>
                        </span>
                        <span className="text-2xs font-mono text-muted">
                          {softwares?.android?.adb_available ? "ADB v37.0.1 Ready" : "ADB Pending"}
                        </span>
                      </div>

                      {/* Connected Devices Display */}
                      {softwares?.android?.devices && softwares.android.devices.length > 0 ? (
                        <div className="space-y-1.5">
                          {softwares.android.devices.map((dev) => (
                            <div
                              key={dev.serial}
                              className="flex items-center justify-between p-2.5 rounded-lg border border-line bg-surface text-2xs"
                            >
                              <div className="flex items-center gap-2">
                                <span className="h-2 w-2 rounded-full bg-good animate-pulse" />
                                <span className="font-mono font-bold text-ink">{dev.serial}</span>
                                {dev.model && <span className="text-muted font-sans">({dev.model})</span>}
                              </div>
                              <span className="font-semibold text-good uppercase">{dev.state}</span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="p-3 rounded-lg border border-dashed border-line bg-surface/50 text-2xs space-y-2 text-center">
                          <p className="text-muted">
                            No active Android device or emulator currently attached to ADB.
                          </p>
                          <div className="flex items-center justify-center gap-2 flex-wrap">
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() => startEmulatorMutation.mutate()}
                              disabled={startEmulatorMutation.isPending}
                            >
                              <Icon.Play size={12} {...ICON} />
                              <span>Start emulator</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="default"
                              onClick={() => installEmulatorMutation.mutate()}
                              disabled={installEmulatorMutation.isPending}
                            >
                              <Icon.Download size={12} {...ICON} />
                              <span>Install / Launch LDPlayer 9 Emulator</span>
                            </Button>
                            <CopyButton
                              value='adb install -r "tools/softwares/Telegram.apk"'
                              label="Copy Sideload Command"
                            />
                          </div>
                        </div>
                      )}

                      {/* Quick Connect Wireless ADB */}
                      <div className="pt-2 border-t border-line/60 flex items-center gap-2">
                        <input
                          type="text"
                          value={adbAddress}
                          onChange={(e) => setAdbAddress(e.target.value)}
                          placeholder="127.0.0.1:5555"
                          className="h-8 flex-1 px-3 rounded-lg border border-line bg-surface text-xs font-mono text-ink focus:border-accent focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={() => connectAdbMutation.mutate(adbAddress)}
                          disabled={connectAdbMutation.isPending}
                          className="press px-3 h-8 rounded-lg border border-line bg-surface hover:bg-sunken text-xs font-semibold text-ink transition-colors shrink-0"
                        >
                          {connectAdbMutation.isPending ? "Connecting..." : "Connect ADB"}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* ----------------------------------------------------------------- */}
              {/* 3. TELEGRAM PORTABLE — IN-SECTION WINDOW & DESKTOP CONTROLS       */}
              {/* ----------------------------------------------------------------- */}
              {selectedClient === "portable" && (
                <div className="w-full max-w-xl rounded-xl border border-line bg-surface shadow-xl overflow-hidden">
                  {/* Windows Native Title Bar */}
                  <div className="px-3 py-1.5 border-b border-line bg-sunken/70 flex items-center justify-between text-2xs select-none">
                    <div className="flex items-center gap-1.5 font-bold text-ink">
                      <Icon.Zap size={12} {...ICON} className="text-[#2AABEE]" />
                      <span>Telegram Desktop (Portable Standalone)</span>
                    </div>
                    <div className="flex items-center gap-2 text-muted font-mono">
                      {softwares?.portable?.is_running ? (
                        <span className="text-good font-semibold">Running</span>
                      ) : (
                        "v7.3.1"
                      )}
                    </div>
                  </div>

                  {/* Desktop App Canvas */}
                  <div className="p-8 text-center space-y-6">
                    <div className="mx-auto flex h-18 w-18 items-center justify-center rounded-full bg-[#2AABEE] text-white shadow-md">
                      <svg className="h-9 w-9 fill-current -translate-x-0.5" viewBox="0 0 24 24">
                        <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69.01-.03.01-.14-.07-.19-.08-.05-.19-.02-.27 0-.12.03-2.01 1.28-5.69 3.77-.54.37-1.03.55-1.47.54-.48-.01-1.4-.27-2.09-.49-.84-.27-1.51-.42-1.45-.88.03-.24.37-.49 1.02-.75 4-.1.74 6.67-2.9 8.01-3.48 3.82-1.65 4.61-1.93 5.13-1.94.11 0 .37.03.54.17.14.12.18.28.2.45-.02.09-.03.22-.05.42z" />
                      </svg>
                    </div>

                    <div className="space-y-1">
                      <h3 className="text-xl font-bold text-ink">Telegram Desktop</h3>
                      <p className="text-xs text-muted max-w-sm mx-auto">
                        Dedicated sandboxed data folder for +{selectedPhone}.
                      </p>
                    </div>

                    {/* Native Execution Controls */}
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 max-w-md mx-auto pt-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (selectedPhone) {
                            preparePortableMutation.mutate(selectedPhone);
                          }
                        }}
                        disabled={preparePortableMutation.isPending || !selectedPhone}
                        className="press flex flex-col items-center justify-center p-3.5 rounded-xl border border-accent bg-accent-soft/30 hover:bg-accent hover:text-white transition-all text-accent"
                      >
                        <Icon.Zap size={18} {...ICON} />
                        <span className="text-xs font-bold mt-1.5">
                          {preparePortableMutation.isPending ? "Preparing…" : "Open through exit"}
                        </span>
                        <span className="text-[10px] opacity-80">Isolated · proxied</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => selectedPhone && openProfileFolderMutation.mutate(selectedPhone)}
                        disabled={openProfileFolderMutation.isPending}
                        className="press flex flex-col items-center justify-center p-3.5 rounded-xl border border-line bg-sunken/40 hover:bg-sunken transition-all text-ink"
                      >
                        <Icon.Document size={18} {...ICON} className="text-accent" />
                        <span className="text-xs font-semibold mt-1.5">Profile Folder</span>
                        <span className="text-[10px] text-muted">Inspect tdata</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => selectedPhone && closeMutation.mutate(selectedPhone)}
                        disabled={closeMutation.isPending || !selectedPhone}
                        className="press flex flex-col items-center justify-center p-3.5 rounded-xl border border-line bg-sunken/40 hover:bg-bad-soft/30 transition-all text-bad"
                        title="End this account's Telegram and close its exit bridge — no other Telegram is touched"
                      >
                        <Icon.Close size={18} {...ICON} />
                        <span className="text-xs font-semibold mt-1.5">Close</span>
                        <span className="text-[10px] text-muted">This account only</span>
                      </button>
                    </div>

                    {prepared?.client === "portable" && selectedPhone === prepared.account.phone && (
                      <PreparedPanel
                        prepared={prepared}
                        onDone={() => selectedPhone && closeMutation.mutate(selectedPhone)}
                      />
                    )}
                  </div>
                </div>
              )}

            </div>
          )}
        </div>
      </div>

      {/* Account Drawer Inspector */}
      {drawerPhone && (
        <AccountDrawer phone={drawerPhone} onClose={() => setDrawerPhone(null)} />
      )}
    </Page>
  );
}
