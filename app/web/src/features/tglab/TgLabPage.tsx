/**
 * TG Lab — Real Telegram Multi-Client Desktop Console, Account Launcher & Live MTProto OTP Studio.
 *
 * Professional edge-to-edge desktop workbench integrating:
 * - Direct inventory account search with automatic vault credential inspection (.session + .json)
 * - Automatic MTProto Telegram Login Code (OTP) Stream via Telethon from Channel 777000
 * - Real Telegram Portable (Telegram.exe standalone with isolated per-account profiles)
 * - Real Telegram Web A (companion window & direct browser bridges)
 * - Real Telegram Desktop (official Win64 client & setup installer)
 * - Real Telegram Android (official Telegram.apk & sideload helper)
 * - Real 2FA Cloud Password Reveal & Clipboard Integration
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type AccountDetail,
  type AccountFiles,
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
  EmptyState,
  Page,
  PageHeader,
  Pill,
  cx,
  problemOf,
} from "../../components/ui";

type ClientViewMode = "web" | "portable" | "desktop" | "android";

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

export function TgLabPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  // Search input state
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [selectedPhone, setSelectedPhone] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ClientViewMode>("web");

  // Inspector & 2FA State
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [revealed2fa, setRevealed2fa] = useState<string | null>(null);
  const [copiedPhoneFeedback, setCopiedPhoneFeedback] = useState(false);
  const [copiedCodeFeedback, setCopiedCodeFeedback] = useState(false);

  // Debounce search query
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search.trim()), 200);
    return () => clearTimeout(timer);
  }, [search]);

  // Inventory accounts query
  const accountsQuery = useQuery({
    queryKey: ["tglab-accounts"],
    queryFn: () => api.accounts({ page_size: 150 }),
  });
  const accounts = useMemo(() => accountsQuery.data?.items ?? [], [accountsQuery.data]);

  // Filter accounts by search
  const filteredAccounts = useMemo(() => {
    if (!debouncedSearch) return accounts;
    const q = debouncedSearch.toLowerCase().replace(/^\+/, "");
    return accounts.filter((acc) => {
      const p = acc.phone.replace(/^\+/, "");
      return (
        p.includes(q) ||
        (acc.country_name && acc.country_name.toLowerCase().includes(q)) ||
        (acc.country_iso && acc.country_iso.toLowerCase().includes(q)) ||
        (acc.username && acc.username.toLowerCase().includes(q)) ||
        (acc.first_name && acc.first_name.toLowerCase().includes(q))
      );
    });
  }, [accounts, debouncedSearch]);

  // Auto-select first account on initial load if none selected
  useEffect(() => {
    if (!selectedPhone && accounts.length > 0) {
      setSelectedPhone(accounts[0].phone);
    }
  }, [accounts, selectedPhone]);

  // Selected account details
  const accountQuery = useQuery({
    queryKey: ["account-detail", selectedPhone],
    queryFn: () => (selectedPhone ? api.account(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountDetail: AccountDetail | null = accountQuery.data ?? null;

  // Selected account vault files (.session & .json)
  const accountFilesQuery = useQuery({
    queryKey: ["account-files", selectedPhone],
    queryFn: () => (selectedPhone ? api.accountFiles(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountFiles: AccountFiles | null = accountFilesQuery.data ?? null;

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

  // Automatically start listening for code when account changes or client opens
  useEffect(() => {
    if (!selectedPhone) return;
    prevCodeRef.current = null;
    setRevealed2fa(null);
    // Request login code reading via MTProto
    codeReader.request();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedPhone]);

  // Automatic Audio chime & Clipboard Auto-Copy when code arrives
  useEffect(() => {
    if (codeReader.phase === "found" && codeReader.code && codeReader.code !== prevCodeRef.current) {
      prevCodeRef.current = codeReader.code;
      playOtpChime();
      navigator.clipboard.writeText(codeReader.code).catch(() => {});
      toast.success(
        "Telegram Login Code Received!",
        `Code ${codeReader.code} automatically captured and copied to clipboard.`,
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

  // Verify Account Session Mutation
  const verifyMutation = useMutation({
    mutationFn: (phone: string) => api.verifyAccount(phone),
    onSuccess: () => {
      toast.success("Verification Queued", "Session health check running via MTProto.");
      queryClient.invalidateQueries({ queryKey: ["account-detail", selectedPhone] });
      queryClient.invalidateQueries({ queryKey: ["account-files", selectedPhone] });
    },
    onError: (err) => {
      toast.error("Verification Failed", problemOf(err)?.detail ?? "Could not verify account.");
    },
  });

  // Sign out other sessions
  const endOtherSessionsMutation = useMutation({
    mutationFn: (phone: string) => api.endOtherSessions(phone),
    onSuccess: () => {
      toast.success("Terminating Other Sessions", "Signing all other devices out.");
      queryClient.invalidateQueries({ queryKey: ["account-detail", selectedPhone] });
    },
    onError: (err) => {
      toast.error("Failed", problemOf(err)?.detail ?? "Could not sign out other sessions.");
    },
  });

  // Launch Portable Telegram Mutation
  const launchPortableMutation = useMutation({
    mutationFn: (params: { phone: string; isolated: boolean }) =>
      api.tglabLaunchPortable(params),
    onSuccess: (res) => {
      toast.success(
        "Telegram Portable Launched",
        `Running PID ${res.pid} in ${res.mode} mode.`,
      );
      // Ensure MTProto listener is active
      if (codeReader.phase !== "waiting" && codeReader.phase !== "found") {
        codeReader.request();
      }
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Launch Failed", problemOf(err)?.detail ?? "Failed to launch Telegram.exe.");
    },
  });

  // Launch Desktop App Mutation
  const launchDesktopMutation = useMutation({
    mutationFn: (phone: string) => api.tglabLaunchDesktopApp({ phone }),
    onSuccess: (res) => {
      toast.success("Telegram Desktop Triggered", res.message);
      if (codeReader.phase !== "waiting" && codeReader.phase !== "found") {
        codeReader.request();
      }
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Launch Failed", problemOf(err)?.detail ?? "Failed to launch Desktop app.");
    },
  });

  // Launch Desktop Installer Mutation
  const launchInstallerMutation = useMutation({
    mutationFn: () => api.tglabLaunchDesktopInstaller(),
    onSuccess: (res) => {
      toast.success("Desktop Installer Started", res.message);
    },
    onError: (err) => {
      toast.error("Launch Failed", problemOf(err)?.detail ?? "Failed to launch installer.");
    },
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

  // Terminate Telegram Processes Mutation
  const killProcessesMutation = useMutation({
    mutationFn: () => api.tglabKillProcesses(),
    onSuccess: (res) => {
      toast.success("Process Cleanup", res.message);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Failed", problemOf(err)?.detail ?? "Failed to terminate processes.");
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

  // Launch Web A in Popout Window
  const handleLaunchWebA = useCallback(() => {
    if (selectedPhone) {
      handleCopyPhone();
      // Ensure listener is listening
      if (codeReader.phase !== "waiting" && codeReader.phase !== "found") {
        codeReader.request();
      }
    }
    const width = 1050;
    const height = 780;
    const left = Math.max(0, (window.screen.width - width) / 2);
    const top = Math.max(0, (window.screen.height - height) / 2);
    window.open(
      "https://web.telegram.org/a/",
      "TelegramWebA",
      `width=${width},height=${height},left=${left},top=${top},resizable=yes,scrollbars=yes,status=no,toolbar=no`,
    );
    toast.success("Telegram Web A Opened", "Phone copied to clipboard. Paste into Web A login.");
  }, [selectedPhone, handleCopyPhone, codeReader, toast]);

  // Launch Web K in Popout Window
  const handleLaunchWebK = useCallback(() => {
    if (selectedPhone) {
      handleCopyPhone();
      if (codeReader.phase !== "waiting" && codeReader.phase !== "found") {
        codeReader.request();
      }
    }
    const width = 1050;
    const height = 780;
    const left = Math.max(0, (window.screen.width - width) / 2);
    const top = Math.max(0, (window.screen.height - height) / 2);
    window.open(
      "https://web.telegram.org/k/",
      "TelegramWebK",
      `width=${width},height=${height},left=${left},top=${top},resizable=yes,scrollbars=yes,status=no,toolbar=no`,
    );
  }, [selectedPhone, handleCopyPhone, codeReader]);

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  const hasVaultSession = Boolean(accountFiles?.session?.present);
  const hasVaultSidecar = Boolean(accountFiles?.sidecar?.present);

  return (
    <Page>
      {/* Header Bar */}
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

      {/* Control Ribbon: Widened Search Bar */}
      <div className="shrink-0 border-b border-line bg-surface px-4 py-2 flex items-center justify-between gap-4">
        <div className="relative flex-1 max-w-2xl">
          <Icon.Search
            size={14}
            {...ICON}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
          />
          <input
            type="text"
            placeholder="Search account by number (+971...), country, username, or name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full h-8 rounded-md border border-line bg-sunken pl-9 pr-8 text-xs text-ink placeholder:text-muted focus:border-accent focus:bg-surface focus:outline-none transition-colors"
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch("")}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink text-xs"
              title="Clear search"
            >
              ✕
            </button>
          )}
        </div>

        {/* Quick Account Target Pill */}
        {selectedPhone && (
          <div className="flex items-center gap-2 text-2xs font-mono">
            <span className="flex items-center gap-1.5 bg-sunken px-2.5 py-1 rounded-md border border-line">
              <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
              <span className="text-muted">Target:</span>
              <strong className="text-ink">+{selectedPhone}</strong>
            </span>
          </div>
        )}
      </div>

      {/* Edge-to-Edge Desktop Stage */}
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-app">
        <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
          {/* LEFT COLUMN: Account Details & In-App Client Choice */}
          <div className="w-full lg:w-[285px] xl:w-[315px] shrink-0 border-r border-line bg-surface/95 flex flex-col min-h-0 overflow-y-auto">
            {/* Matching Accounts Dropdown / Quick Switcher */}
            {debouncedSearch && filteredAccounts.length > 0 && (
              <div className="p-2 border-b border-line bg-sunken/40 space-y-1">
                <p className="text-2xs font-semibold uppercase tracking-wider text-muted px-1">
                  Matching Numbers ({filteredAccounts.length})
                </p>
                <div className="max-h-36 overflow-y-auto divide-y divide-line/30 rounded border border-line bg-surface">
                  {filteredAccounts.map((acc) => (
                    <button
                      key={acc.phone}
                      type="button"
                      onClick={() => {
                        setSelectedPhone(acc.phone);
                        setSearch("");
                      }}
                      className={cx(
                        "press w-full flex items-center justify-between px-2.5 py-1.5 text-xs text-left transition-colors",
                        selectedPhone === acc.phone
                          ? "bg-accent-soft text-accent font-semibold"
                          : "hover:bg-sunken text-ink",
                      )}
                    >
                      <span className="font-mono">+{acc.phone}</span>
                      <span className="text-2xs text-muted truncate max-w-[100px]">
                        {acc.country_name || acc.availability}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Selected Account Card */}
            <div className="p-3 border-b border-line space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-2xs font-semibold uppercase tracking-wider text-muted">
                  Selected Account
                </span>
                {selectedAccount && (
                  <Pill value={selectedAccount.availability} kind="availability" />
                )}
              </div>

              {selectedPhone ? (
                <div className="rounded-lg border border-line bg-sunken/40 p-2.5 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-mono text-sm font-bold text-ink truncate flex items-center gap-1.5">
                        <span>+{selectedPhone}</span>
                        <button
                          type="button"
                          onClick={handleCopyPhone}
                          className="press text-muted hover:text-accent p-0.5"
                          title="Copy phone"
                        >
                          {copiedPhoneFeedback ? (
                            <Icon.Check size={12} {...ICON} className="text-good" />
                          ) : (
                            <Icon.Copy size={12} {...ICON} />
                          )}
                        </button>
                      </p>
                      <p className="text-2xs text-muted truncate">
                        {selectedAccount?.first_name || "Telegram User"}{" "}
                        {selectedAccount?.username ? `@${selectedAccount.username}` : ""}
                      </p>
                    </div>
                    {selectedAccount?.country_iso && (
                      <CountryCell
                        iso={selectedAccount.country_iso}
                        name={selectedAccount.country_name}
                        compact
                      />
                    )}
                  </div>

                  {/* Metadata Chips */}
                  <div className="grid grid-cols-2 gap-1.5 text-2xs pt-1 border-t border-line/50">
                    <div className="flex items-center justify-between bg-surface px-1.5 py-0.5 rounded border border-line/60">
                      <span className="text-muted">DC:</span>
                      <span className="font-mono font-medium text-ink">
                        {accountFiles?.session?.dc_id ?? "Auto"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between bg-surface px-1.5 py-0.5 rounded border border-line/60">
                      <span className="text-muted">2FA:</span>
                      <span className="font-medium text-ink">
                        {accountDetail?.twofa_present ? (
                          <span className="text-accent flex items-center gap-0.5">
                            <Icon.Lock size={10} {...ICON} /> Yes
                          </span>
                        ) : (
                          <span className="text-muted">None</span>
                        )}
                      </span>
                    </div>
                  </div>

                  {/* Vault Credential Status */}
                  <div className="space-y-1 pt-1 border-t border-line/50 text-2xs">
                    <div className="flex items-center justify-between">
                      <span className="text-muted">.session file:</span>
                      <span
                        className={cx(
                          "font-mono font-semibold flex items-center gap-1",
                          hasVaultSession ? "text-good" : "text-bad",
                        )}
                      >
                        <span
                          className={cx(
                            "h-1.5 w-1.5 rounded-full",
                            hasVaultSession ? "bg-good" : "bg-bad",
                          )}
                        />
                        {hasVaultSession ? "Detected & Valid" : "Missing"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between">
                      <span className="text-muted">.json sidecar:</span>
                      <span
                        className={cx(
                          "font-mono font-semibold flex items-center gap-1",
                          hasVaultSidecar ? "text-good" : "text-bad",
                        )}
                      >
                        <span
                          className={cx(
                            "h-1.5 w-1.5 rounded-full",
                            hasVaultSidecar ? "bg-good" : "bg-bad",
                          )}
                        />
                        {hasVaultSidecar ? "Detected & Valid" : "Missing"}
                      </span>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="py-6 text-center text-xs text-muted">
                  Search or select an account above
                </div>
              )}
            </div>

            {/* In-App Client Choice Section (Bottom of Left Column) */}
            <div className="p-3 mt-auto border-t border-line bg-surface space-y-2.5">
              <div className="flex items-center justify-between text-2xs font-semibold text-ink">
                <span className="flex items-center gap-1.5 uppercase tracking-wider text-muted">
                  <Icon.Zap size={11} {...ICON} className="text-accent" />
                  <span>Active In-App Client</span>
                </span>
                <span className="text-2xs font-mono text-accent capitalize font-bold">
                  {viewMode}
                </span>
              </div>

              <div className="space-y-1.5">
                {/* 1. Telegram Web A */}
                <button
                  type="button"
                  onClick={() => {
                    setViewMode("web");
                    if (selectedPhone && codeReader.phase === "idle") codeReader.request();
                  }}
                  className={cx(
                    "press w-full flex items-center justify-between p-2 rounded-lg text-xs font-medium transition-all border text-left",
                    viewMode === "web"
                      ? "bg-accent-soft text-accent border-accent shadow-2xs font-bold"
                      : "bg-sunken/40 text-muted hover:text-ink border-line hover:bg-sunken",
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <div
                      className={cx(
                        "flex h-7 w-7 shrink-0 items-center justify-center rounded-md",
                        viewMode === "web" ? "bg-accent text-white" : "bg-surface text-muted border border-line",
                      )}
                    >
                      <Icon.Globe size={14} {...ICON} />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-ink font-semibold">Telegram Web A</p>
                      <p className="text-2xs text-muted truncate">In-Browser Companion</p>
                    </div>
                  </div>
                  <span className="text-2xs font-mono font-bold text-accent">Fast</span>
                </button>

                {/* 2. Telegram Portable */}
                <button
                  type="button"
                  onClick={() => {
                    setViewMode("portable");
                    if (selectedPhone && codeReader.phase === "idle") codeReader.request();
                  }}
                  className={cx(
                    "press w-full flex items-center justify-between p-2 rounded-lg text-xs font-medium transition-all border text-left",
                    viewMode === "portable"
                      ? "bg-accent-soft text-accent border-accent shadow-2xs font-bold"
                      : "bg-sunken/40 text-muted hover:text-ink border-line hover:bg-sunken",
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <div
                      className={cx(
                        "flex h-7 w-7 shrink-0 items-center justify-center rounded-md",
                        viewMode === "portable" ? "bg-accent text-white" : "bg-surface text-muted border border-line",
                      )}
                    >
                      <Icon.Zap size={14} {...ICON} />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-ink font-semibold">Telegram Portable</p>
                      <p className="text-2xs text-muted truncate">Isolated Telegram.exe</p>
                    </div>
                  </div>
                  <span
                    className={cx(
                      "text-2xs font-mono font-bold px-1.5 py-0.5 rounded",
                      softwares?.portable?.is_running
                        ? "bg-good-soft text-good"
                        : "bg-sunken text-muted",
                    )}
                  >
                    {softwares?.portable?.is_running ? "Running" : "v7.3.1"}
                  </span>
                </button>

                {/* 3. Telegram Desktop */}
                <button
                  type="button"
                  onClick={() => {
                    setViewMode("desktop");
                    if (selectedPhone && codeReader.phase === "idle") codeReader.request();
                  }}
                  className={cx(
                    "press w-full flex items-center justify-between p-2 rounded-lg text-xs font-medium transition-all border text-left",
                    viewMode === "desktop"
                      ? "bg-accent-soft text-accent border-accent shadow-2xs font-bold"
                      : "bg-sunken/40 text-muted hover:text-ink border-line hover:bg-sunken",
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <div
                      className={cx(
                        "flex h-7 w-7 shrink-0 items-center justify-center rounded-md",
                        viewMode === "desktop" ? "bg-accent text-white" : "bg-surface text-muted border border-line",
                      )}
                    >
                      <Icon.Desktop size={14} {...ICON} />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-ink font-semibold">Telegram Desktop</p>
                      <p className="text-2xs text-muted truncate">Official Win64 Client</p>
                    </div>
                  </div>
                  <span className="text-2xs font-mono text-muted">
                    {softwares?.desktop?.installed ? "Installed" : "Installer"}
                  </span>
                </button>

                {/* 4. Telegram Android */}
                <button
                  type="button"
                  onClick={() => {
                    setViewMode("android");
                    if (selectedPhone && codeReader.phase === "idle") codeReader.request();
                  }}
                  className={cx(
                    "press w-full flex items-center justify-between p-2 rounded-lg text-xs font-medium transition-all border text-left",
                    viewMode === "android"
                      ? "bg-accent-soft text-accent border-accent shadow-2xs font-bold"
                      : "bg-sunken/40 text-muted hover:text-ink border-line hover:bg-sunken",
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <div
                      className={cx(
                        "flex h-7 w-7 shrink-0 items-center justify-center rounded-md",
                        viewMode === "android" ? "bg-accent text-white" : "bg-surface text-muted border border-line",
                      )}
                    >
                      <Icon.Mobile size={14} {...ICON} />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-ink font-semibold">Telegram Android</p>
                      <p className="text-2xs text-muted truncate">Official APK Package</p>
                    </div>
                  </div>
                  <span className="text-2xs font-mono text-muted">78.9 MB</span>
                </button>
              </div>
            </div>
          </div>

          {/* RIGHT COLUMN: Real Client Workflow & MTProto Code Execution Stage */}
          <div className="flex-1 min-h-0 flex flex-col bg-app overflow-hidden">
            {/* Top Bar for Selected Client & MTProto Listener Status */}
            <div className="shrink-0 border-b border-line bg-surface px-4 py-2.5 flex items-center justify-between gap-3 flex-wrap">
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent-soft text-accent border border-accent/20">
                  {viewMode === "web" && <Icon.Globe size={15} {...ICON} />}
                  {viewMode === "portable" && <Icon.Zap size={15} {...ICON} />}
                  {viewMode === "desktop" && <Icon.Desktop size={15} {...ICON} />}
                  {viewMode === "android" && <Icon.Mobile size={15} {...ICON} />}
                </span>
                <div>
                  <h3 className="text-xs font-bold text-ink">
                    {viewMode === "web" && "Telegram Web A — Interactive Sign-In"}
                    {viewMode === "portable" && "Telegram Portable — Sandboxed Execution"}
                    {viewMode === "desktop" && "Telegram Desktop — Native Client"}
                    {viewMode === "android" && "Telegram Android — Mobile Bridge"}
                  </h3>
                  <p className="text-2xs text-muted">
                    Active target: <strong className="text-ink">+{selectedPhone || "None"}</strong>
                  </p>
                </div>
              </div>

              {/* Status & Re-Verify Actions */}
              <div className="flex items-center gap-2">
                {selectedPhone && (
                  <>
                    <Button
                      size="sm"
                      variant="default"
                      onClick={() => verifyMutation.mutate(selectedPhone)}
                      loading={verifyMutation.isPending}
                      title="Verify account session over MTProto"
                    >
                      <Icon.Verify size={12} {...ICON} />
                      <span>Re-Verify Session</span>
                    </Button>

                    <Button
                      size="sm"
                      variant="default"
                      onClick={() => endOtherSessionsMutation.mutate(selectedPhone)}
                      loading={endOtherSessionsMutation.isPending}
                      title="Sign out other devices"
                    >
                      <Icon.LogOut size={12} {...ICON} />
                      <span>Sign Out Others</span>
                    </Button>
                  </>
                )}
              </div>
            </div>

            {/* Main Stage Content */}
            <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
              {selectedPhone ? (
                <>
                  {/* HERO STAGE 1: LIVE MTPROTO LOGIN-CODE (OTP) & CREDENTIAL STATION */}
                  <div className="rounded-xl border border-line bg-surface shadow-xs overflow-hidden">
                    <div className="border-b border-line bg-sunken/40 px-4 py-2.5 flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span className="relative flex h-2.5 w-2.5">
                          <span
                            className={cx(
                              "animate-ping absolute inline-flex h-full w-full rounded-full opacity-75",
                              codeReader.phase === "found"
                                ? "bg-good"
                                : codeReader.phase === "waiting"
                                  ? "bg-accent"
                                  : "bg-muted",
                            )}
                          />
                          <span
                            className={cx(
                              "relative inline-flex rounded-full h-2.5 w-2.5",
                              codeReader.phase === "found"
                                ? "bg-good"
                                : codeReader.phase === "waiting"
                                  ? "bg-accent"
                                  : "bg-muted",
                            )}
                          />
                        </span>
                        <h4 className="text-xs font-bold text-ink">
                          Live MTProto Telegram Login Code Receiver (OTP)
                        </h4>
                      </div>

                      <div className="flex items-center gap-2">
                        <span className="text-2xs font-mono text-muted">
                          Source: <strong className="text-ink">Channel 777000 (.session)</strong>
                        </span>
                        <Button
                          size="sm"
                          variant="default"
                          onClick={() => codeReader.request()}
                          loading={codeReader.requesting}
                          title="Refresh / restart listener"
                        >
                          <Icon.Refresh size={11} {...ICON} />
                          <span>Fetch Fresh Code</span>
                        </Button>
                      </div>
                    </div>

                    <div className="p-4 space-y-3">
                      {/* STATE A: CODE ARRIVED */}
                      {codeReader.phase === "found" && codeReader.code && (
                        <div
                          className={cx(
                            "rounded-lg border p-4 text-center transition-all",
                            codeReader.codeIsStale
                              ? "border-warn/40 bg-warn-soft/20 text-warn"
                              : "border-good/40 bg-good-soft/25 text-good shadow-sm",
                          )}
                        >
                          <p className="text-2xs uppercase tracking-wider font-semibold opacity-90">
                            Telegram Login Verification Code Arrived
                          </p>

                          {/* 5-Digit Display in Individual Monospace Blocks */}
                          <div className="flex items-center justify-center gap-2 sm:gap-3 my-3">
                            {codeReader.code.split("").map((digit, i) => (
                              <span
                                key={i}
                                className={cx(
                                  "flex h-14 w-11 sm:h-16 sm:w-13 items-center justify-center rounded-lg border text-3xl sm:text-4xl font-mono font-bold shadow-xs select-all",
                                  codeReader.codeIsStale
                                    ? "border-warn/50 bg-surface text-warn"
                                    : "border-good/50 bg-surface text-good ring-2 ring-good/20",
                                )}
                              >
                                {digit}
                              </span>
                            ))}
                          </div>

                          <div className="flex items-center justify-center gap-3 flex-wrap">
                            <button
                              type="button"
                              onClick={handleCopyCode}
                              className="press inline-flex items-center gap-1.5 rounded-lg bg-good px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-good/90 transition-all"
                            >
                              {copiedCodeFeedback ? (
                                <Icon.Check size={14} {...ICON} />
                              ) : (
                                <Icon.Copy size={14} {...ICON} />
                              )}
                              <span>
                                {copiedCodeFeedback ? "Copied to Clipboard!" : "Copy 5-Digit Code"}
                              </span>
                            </button>

                            <button
                              type="button"
                              onClick={() => codeReader.request()}
                              className="press inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-xs font-medium text-ink hover:bg-sunken transition-all"
                            >
                              <Icon.Refresh size={13} {...ICON} />
                              <span>Listen for Next Code</span>
                            </button>

                            <span className="text-2xs font-mono text-muted">
                              Age: {codeReader.codeAgeSeconds}s
                              {codeReader.codeIsStale && " (Stale - Telegram codes expire in 2m)"}
                            </span>
                          </div>

                          <p className="text-2xs text-muted mt-2">
                            {codeReader.note || "Code read directly from account service chat."} Automatically copied to your clipboard.
                          </p>
                        </div>
                      )}

                      {/* STATE B: LISTENING FOR CODE */}
                      {codeReader.phase === "waiting" && (
                        <div className="rounded-lg border border-accent/40 bg-accent-soft/20 p-4 text-center space-y-3">
                          <div className="flex items-center justify-center gap-2 text-accent font-semibold text-xs">
                            <Icon.Spinner size={16} {...ICON} className="animate-spin" />
                            <span>Listening to Telegram MTProto Channel 777000...</span>
                          </div>

                          <p className="text-xs text-ink max-w-lg mx-auto">
                            Go to your Telegram client ({viewMode}), start sign in, and enter{" "}
                            <strong className="font-mono text-accent">+{selectedPhone}</strong>.
                            The 5-digit verification code will automatically arrive here!
                          </p>

                          <div className="flex items-center justify-center gap-2">
                            <button
                              type="button"
                              onClick={handleCopyPhone}
                              className="press inline-flex items-center gap-1.5 rounded-md border border-line bg-surface px-3 py-1.5 text-xs font-semibold text-ink shadow-2xs hover:bg-sunken"
                            >
                              <Icon.Copy size={13} {...ICON} />
                              <span>Copy Phone (+{selectedPhone})</span>
                            </button>

                            <span className="font-mono text-xs text-muted bg-surface px-2 py-1 rounded border border-line">
                              {codeReader.waitedSeconds}s elapsed
                            </span>
                          </div>
                        </div>
                      )}

                      {/* STATE C: IDLE OR TIMED OUT */}
                      {(codeReader.phase === "idle" ||
                        codeReader.phase === "none" ||
                        codeReader.phase === "failed") && (
                        <div className="rounded-lg border border-line bg-sunken/40 p-3.5 flex items-center justify-between gap-3 flex-wrap">
                          <div className="space-y-0.5">
                            <p className="text-xs font-semibold text-ink flex items-center gap-1.5">
                              <Icon.Clock size={13} {...ICON} className="text-muted" />
                              <span>
                                {codeReader.phase === "none"
                                  ? "No Code Received in Last Attempt"
                                  : codeReader.phase === "failed"
                                    ? "Listener Issue"
                                    : "Listener Ready for Sign-In"}
                              </span>
                            </p>
                            <p className="text-2xs text-muted">
                              {codeReader.note ||
                                "Telegram sends a login code only when you enter this phone number into Telegram Web, Portable, or Desktop."}
                            </p>
                          </div>

                          <Button
                            size="sm"
                            variant="primary"
                            onClick={() => codeReader.request()}
                            loading={codeReader.requesting}
                          >
                            <Icon.Play size={12} {...ICON} />
                            <span>Start Listening for Code</span>
                          </Button>
                        </div>
                      )}

                      {/* 2FA CLOUD PASSWORD BAR */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-2.5 flex items-center justify-between gap-3 flex-wrap">
                        <div className="flex items-center gap-2">
                          <span className="flex h-6 w-6 items-center justify-center rounded bg-surface border border-line text-muted">
                            <Icon.Lock size={12} {...ICON} />
                          </span>
                          <div>
                            <p className="text-xs font-semibold text-ink flex items-center gap-1.5">
                              <span>Two-Factor Authentication (2FA)</span>
                              {accountDetail?.twofa_present ? (
                                <span className="text-2xs font-semibold text-accent bg-accent-soft px-1.5 rounded">
                                  Password Protected
                                </span>
                              ) : (
                                <span className="text-2xs text-muted">None</span>
                              )}
                            </p>
                            <p className="text-2xs text-muted">
                              {accountDetail?.twofa_present
                                ? "If Telegram prompts for a cloud password after the OTP, use this."
                                : "This account does not require a 2FA cloud password."}
                            </p>
                          </div>
                        </div>

                        {accountDetail?.twofa_present && (
                          <div>
                            {revealed2fa ? (
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-xs font-bold text-good bg-surface px-2 py-1 rounded border border-line">
                                  {revealed2fa}
                                </span>
                                <CopyButton value={revealed2fa} label="Copy 2FA" />
                              </div>
                            ) : (
                              <Button
                                size="sm"
                                variant="default"
                                onClick={() =>
                                  selectedPhone && reveal2faMutation.mutate(selectedPhone)
                                }
                                loading={reveal2faMutation.isPending}
                              >
                                <Icon.Eye size={11} {...ICON} />
                                <span>Reveal 2FA Password</span>
                              </Button>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* STAGE 2: REAL CLIENT EXECUTION WORKSPACE */}
                  {/* WORKFLOW A: TELEGRAM PORTABLE */}
                  {viewMode === "portable" && (
                    <div className="rounded-xl border border-line bg-surface p-4 space-y-4">
                      <div className="flex items-center justify-between border-b border-line pb-3">
                        <div className="space-y-0.5">
                          <h4 className="text-xs font-bold text-ink flex items-center gap-2">
                            <span>Official Telegram Portable (Telegram.exe)</span>
                            <span className="rounded bg-good-soft px-1.5 py-0.5 text-2xs font-mono font-bold text-good">
                              v7.3.1 Standalone
                            </span>
                          </h4>
                          <p className="text-2xs text-muted">
                            Launches with an isolated, dedicated per-account profile directory:{" "}
                            <span className="font-mono text-ink">
                              data/telegram_portable/{selectedPhone}
                            </span>
                          </p>
                        </div>

                        <div className="flex items-center gap-2">
                          <span
                            className={cx(
                              "px-2 py-0.5 rounded text-2xs font-mono font-bold flex items-center gap-1",
                              softwares?.portable?.is_running
                                ? "bg-good-soft text-good"
                                : "bg-sunken text-muted border border-line",
                            )}
                          >
                            <span
                              className={cx(
                                "h-1.5 w-1.5 rounded-full",
                                softwares?.portable?.is_running
                                  ? "bg-good animate-pulse"
                                  : "bg-muted",
                              )}
                            />
                            {softwares?.portable?.is_running
                              ? `Running (${softwares.portable.running_pids.length} process)`
                              : "Not Running"}
                          </span>
                        </div>
                      </div>

                      {/* Action Triggers */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
                        <button
                          type="button"
                          onClick={() => {
                            if (selectedPhone) {
                              launchPortableMutation.mutate({
                                phone: selectedPhone,
                                isolated: true,
                              });
                            }
                          }}
                          disabled={launchPortableMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-accent bg-accent-soft/30 hover:bg-accent-soft/50 text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-bold text-accent">
                            <Icon.Zap size={14} {...ICON} />
                            <span>Launch Isolated Portable</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Dedicated data folder for +{selectedPhone}. Multi-instance safe.
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={() => {
                            if (selectedPhone) {
                              openProfileFolderMutation.mutate(selectedPhone);
                            }
                          }}
                          disabled={openProfileFolderMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-line bg-sunken/40 hover:bg-sunken text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                            <Icon.Document size={14} {...ICON} className="text-accent" />
                            <span>Open Profile Folder</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Inspect session tdata in Windows File Explorer.
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={() => killProcessesMutation.mutate()}
                          disabled={killProcessesMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-line bg-sunken/40 hover:bg-bad-soft/30 text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-bad">
                            <Icon.Close size={14} {...ICON} />
                            <span>Kill Telegram.exe</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Terminate any hanging background Telegram processes.
                          </span>
                        </button>
                      </div>

                      {/* Step-by-Step Interactive Workflow Instructions */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-3 space-y-2">
                        <p className="text-2xs font-semibold uppercase tracking-wider text-muted">
                          How Sign-In Works For This Account
                        </p>
                        <ol className="text-2xs text-ink space-y-1 list-decimal list-inside">
                          <li>Click <strong>Launch Isolated Portable</strong> above.</li>
                          <li>In the Telegram Portable window, click <strong>Start Messaging</strong>.</li>
                          <li>
                            Paste <strong className="font-mono text-accent">+{selectedPhone}</strong>{" "}
                            (click{" "}
                            <button
                              type="button"
                              onClick={handleCopyPhone}
                              className="underline text-accent"
                            >
                              copy phone
                            </button>
                            ).
                          </li>
                          <li>
                            Telegram sends the 5-digit verification code to the active session →{" "}
                            <strong className="text-good">
                              The code automatically streams into the box above!
                            </strong>
                          </li>
                          <li>Paste the 5-digit code. If asked for 2FA, use the Cloud Password revealed above.</li>
                        </ol>
                      </div>
                    </div>
                  )}

                  {/* WORKFLOW B: TELEGRAM WEB A */}
                  {viewMode === "web" && (
                    <div className="rounded-xl border border-line bg-surface p-4 space-y-4">
                      <div className="flex items-center justify-between border-b border-line pb-3">
                        <div className="space-y-0.5">
                          <h4 className="text-xs font-bold text-ink flex items-center gap-2">
                            <span>Telegram Web A — Browser Companion</span>
                            <span className="rounded bg-accent-soft px-1.5 py-0.5 text-2xs font-mono font-bold text-accent">
                              Official Web Client
                            </span>
                          </h4>
                          <p className="text-2xs text-muted">
                            Open official Web A or Web K in a companion window with automatic phone copy and MTProto OTP synchronization.
                          </p>
                        </div>
                      </div>

                      {/* Actions */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
                        <button
                          type="button"
                          onClick={handleLaunchWebA}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-accent bg-accent-soft/30 hover:bg-accent-soft/50 text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-bold text-accent">
                            <Icon.OpenExternal size={14} {...ICON} />
                            <span>Launch Web A Companion</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Opens sized window (1050x780), auto-copies phone, and starts OTP listener.
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={handleLaunchWebK}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-line bg-sunken/40 hover:bg-sunken text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                            <Icon.Globe size={14} {...ICON} className="text-accent" />
                            <span>Launch Web K Companion</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Alternate official Telegram web client interface.
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={handleCopyPhone}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-line bg-sunken/40 hover:bg-sunken text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                            <Icon.Copy size={14} {...ICON} />
                            <span>Copy Phone (+{selectedPhone})</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Quickly copy phone number to paste into Web A.
                          </span>
                        </button>
                      </div>

                      {/* Web Companion Assistant Instructions */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-3 space-y-2">
                        <p className="text-2xs font-semibold uppercase tracking-wider text-muted">
                          Web A Login Sequence
                        </p>
                        <ol className="text-2xs text-ink space-y-1 list-decimal list-inside">
                          <li>Click <strong>Launch Web A Companion</strong> above.</li>
                          <li>On the Web A screen, select <em>Log in by phone number</em>.</li>
                          <li>Paste <strong className="font-mono text-accent">+{selectedPhone}</strong> and click Next.</li>
                          <li>Telegram will send the verification code to this session.</li>
                          <li>
                            <strong className="text-good">
                              The 5-digit code will appear automatically in the Hero Box above!
                            </strong>
                          </li>
                        </ol>
                      </div>
                    </div>
                  )}

                  {/* WORKFLOW C: TELEGRAM DESKTOP */}
                  {viewMode === "desktop" && (
                    <div className="rounded-xl border border-line bg-surface p-4 space-y-4">
                      <div className="flex items-center justify-between border-b border-line pb-3">
                        <div className="space-y-0.5">
                          <h4 className="text-xs font-bold text-ink flex items-center gap-2">
                            <span>Telegram Desktop (Windows Client)</span>
                          </h4>
                          <p className="text-2xs text-muted">
                            Installed:{" "}
                            {softwares?.desktop?.installed ? (
                              <span className="text-good font-semibold">
                                Yes ({softwares.desktop.installed_path})
                              </span>
                            ) : (
                              <span className="text-muted">Not detected in AppData</span>
                            )}
                          </p>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <button
                          type="button"
                          onClick={() => {
                            if (selectedPhone) launchDesktopMutation.mutate(selectedPhone);
                          }}
                          disabled={launchDesktopMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-accent bg-accent-soft/30 hover:bg-accent-soft/50 text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-bold text-accent">
                            <Icon.Desktop size={14} {...ICON} />
                            <span>Launch Desktop App</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Launches installed Telegram.exe or triggers tg:// deep-link protocol.
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={() => launchInstallerMutation.mutate()}
                          disabled={launchInstallerMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-line bg-sunken/40 hover:bg-sunken text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                            <Icon.Download size={14} {...ICON} className="text-accent" />
                            <span>Run Desktop Installer</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Start td-setup-win-x64-7.3.1.exe setup wizard.
                          </span>
                        </button>
                      </div>
                    </div>
                  )}

                  {/* WORKFLOW D: TELEGRAM ANDROID */}
                  {viewMode === "android" && (
                    <div className="rounded-xl border border-line bg-surface p-4 space-y-4">
                      <div className="flex items-center justify-between border-b border-line pb-3">
                        <div className="space-y-0.5">
                          <h4 className="text-xs font-bold text-ink flex items-center gap-2">
                            <span>Telegram Android (Official APK Package)</span>
                            <span className="rounded bg-sunken px-1.5 py-0.5 text-2xs font-mono text-muted">
                              78.9 MB
                            </span>
                          </h4>
                          <p className="text-2xs text-muted">
                            Path: <span className="font-mono text-ink">{softwares?.android?.apk_path || "tools/softwares/Telegram.apk"}</span>
                          </p>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <button
                          type="button"
                          onClick={() => launchApkMutation.mutate()}
                          disabled={launchApkMutation.isPending}
                          className="press flex flex-col items-start gap-1 p-3 rounded-lg border border-accent bg-accent-soft/30 hover:bg-accent-soft/50 text-left transition-all"
                        >
                          <span className="flex items-center gap-1.5 text-xs font-bold text-accent">
                            <Icon.Document size={14} {...ICON} />
                            <span>Highlight Telegram.apk in Explorer</span>
                          </span>
                          <span className="text-2xs text-muted">
                            Selects APK file in Windows File Explorer for sideloading or emulator install.
                          </span>
                        </button>

                        <div className="p-3 rounded-lg border border-line bg-sunken/40 space-y-1">
                          <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                            <Icon.Command size={14} {...ICON} className="text-accent" />
                            <span>ADB Sideload Command</span>
                          </span>
                          <div className="flex items-center gap-1">
                            <code className="text-2xs font-mono text-muted bg-surface px-2 py-0.5 rounded border border-line flex-1 truncate">
                              adb install -r &quot;tools/softwares/Telegram.apk&quot;
                            </code>
                            <CopyButton
                              value="adb install -r tools/softwares/Telegram.apk"
                              label="Copy ADB"
                            />
                          </div>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* STAGE 3: VAULT ASSETS & MTPROTO SESSION DIAGNOSTICS */}
                  <div className="rounded-xl border border-line bg-surface p-4 space-y-3">
                    <div className="flex items-center justify-between border-b border-line pb-2.5">
                      <div className="space-y-0.5">
                        <h4 className="text-xs font-bold text-ink flex items-center gap-1.5">
                          <Icon.Shield size={13} {...ICON} className="text-good" />
                          <span>Vault Credentials & MTProto Session Integrity</span>
                        </h4>
                        <p className="text-2xs text-muted">
                          Direct verification of database credentials that drive the automatic OTP listener.
                        </p>
                      </div>

                      <Button
                        size="sm"
                        variant="default"
                        onClick={() => setDrawerPhone(selectedPhone)}
                      >
                        <Icon.Scan size={11} {...ICON} />
                        <span>Inspect in Drawer</span>
                      </Button>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-2xs">
                      {/* .session Info */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-2.5 space-y-1.5">
                        <p className="font-semibold text-ink flex items-center justify-between">
                          <span className="font-mono">+{selectedPhone}.session</span>
                          <span
                            className={cx(
                              "font-mono font-bold",
                              hasVaultSession ? "text-good" : "text-bad",
                            )}
                          >
                            {hasVaultSession ? "VALID (256-bit AuthKey)" : "MISSING"}
                          </span>
                        </p>
                        <div className="text-muted space-y-0.5">
                          <p>Path: <span className="font-mono text-ink">{accountFiles?.session?.path || "vault"}</span></p>
                          <p>
                            Size:{" "}
                            <span className="font-mono text-ink">
                              {accountFiles?.session?.size
                                ? `${(accountFiles.session.size / 1024).toFixed(1)} KB`
                                : "N/A"}
                            </span>
                          </p>
                          <p>
                            DC ID:{" "}
                            <span className="font-mono text-ink">
                              DC {accountFiles?.session?.dc_id ?? "Auto"}
                            </span>
                          </p>
                          <p>
                            Server:{" "}
                            <span className="font-mono text-ink">
                              {accountFiles?.session?.server_address || "Telegram Official MTProto"}
                            </span>
                          </p>
                        </div>
                      </div>

                      {/* .json Sidecar Info */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-2.5 space-y-1.5">
                        <p className="font-semibold text-ink flex items-center justify-between">
                          <span className="font-mono">+{selectedPhone}.json</span>
                          <span
                            className={cx(
                              "font-mono font-bold",
                              hasVaultSidecar ? "text-good" : "text-bad",
                            )}
                          >
                            {hasVaultSidecar ? "VALID (Fingerprint Ready)" : "MISSING"}
                          </span>
                        </p>
                        <div className="text-muted space-y-0.5">
                          <p>Path: <span className="font-mono text-ink">{accountFiles?.sidecar?.path || "vault"}</span></p>
                          <p>
                            App ID:{" "}
                            <span className="font-mono text-ink">
                              {String(accountFiles?.sidecar?.mapped?.app_id ?? accountDetail?.api_id ?? "Default")}
                            </span>
                          </p>
                          <p>
                            Device:{" "}
                            <span className="text-ink">
                              {String(
                                accountFiles?.sidecar?.mapped?.device ??
                                  accountDetail?.device_fingerprint?.device_model ??
                                  "Android Device",
                              )}
                            </span>
                          </p>
                          <p>
                            OS / SDK:{" "}
                            <span className="text-ink">
                              Android {String(accountFiles?.sidecar?.mapped?.system_version ?? "13")} (SDK{" "}
                              {String(accountFiles?.sidecar?.mapped?.sdk ?? "33")})
                            </span>
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>
                </>
              ) : (
                <EmptyState
                  icon={<Icon.Zap size={28} {...ICON} />}
                  title="Select an Account to Begin"
                  hint="Search by phone number on the left to launch clients and stream login codes automatically."
                />
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Account Drawer Inspector */}
      {drawerPhone && (
        <AccountDrawer phone={drawerPhone} onClose={() => setDrawerPhone(null)} />
      )}
    </Page>
  );
}
