/**
 * TG Lab — Real Telegram Account Launcher, Interactive Mobile/Web Console & Multi-Client Studio.
 *
 * Integrates official Telegram softwares from the Softwares suite:
 * - Real Telegram Portable (Telegram.exe standalone desktop application with multi-instance support)
 * - Real Telegram Desktop (Windows x64 installer & deep link protocol)
 * - Real Telegram Web Client (Web A & Web K in dedicated popup windows)
 * - Real Telegram Android App (authentic interactive mobile simulator & official Telegram.apk)
 * - Real-time Telegram OTP verification code reader (777000) & Cloud 2FA password reveal.
 */

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";

import {
  api,
  type AccountConversation,
  type AccountDetail,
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
  Modal,
  Page,
  PageFill,
  PageHeader,
  Pill,
  cx,
  problemOf,
} from "../../components/ui";

type ClientViewMode = "portable" | "desktop" | "web" | "android";

export function TgLabPage() {
  const toast = useToast();

  // Search input state
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [selectedPhone, setSelectedPhone] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ClientViewMode>("portable");

  // Inspect / Drawer states
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [serviceMessageOpen, setServiceMessageOpen] = useState(false);
  const [revealed2fa, setRevealed2fa] = useState<string | null>(null);
  const [androidTab, setAndroidTab] = useState<"all" | "personal" | "bots" | "channels">("all");

  // Debounce search query
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);

  // Inventory accounts query
  const accountsQuery = useQuery({
    queryKey: ["inventory-accounts", debouncedSearch],
    queryFn: () => api.accounts({ q: debouncedSearch.trim() || undefined, page_size: 16 }),
  });
  const accounts = accountsQuery.data?.items ?? [];

  // Auto-select the first account if none selected yet
  useEffect(() => {
    if (!selectedPhone && accounts.length > 0) {
      setSelectedPhone(accounts[0].phone);
    }
  }, [selectedPhone, accounts]);

  // Selected account details
  const accountQuery = useQuery({
    queryKey: ["account-detail", selectedPhone],
    queryFn: () => (selectedPhone ? api.account(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountDetail: AccountDetail | null = accountQuery.data ?? null;

  // Selected account's scanned conversations (if any)
  const conversationsQuery = useQuery({
    queryKey: ["account-conversations", selectedPhone],
    queryFn: () => (selectedPhone ? api.accountConversations(selectedPhone) : []),
    enabled: Boolean(selectedPhone),
  });
  const conversations: AccountConversation[] = conversationsQuery.data ?? [];

  // Softwares status query (polls running status every 5 seconds)
  const softwaresQuery = useQuery({
    queryKey: ["tglab-softwares"],
    queryFn: api.tglabSoftwares,
    refetchInterval: 5000,
  });
  const softwares = softwaresQuery.data;

  // Telegram OTP Code Reader for selected account
  const codeReader = useLoginCode(selectedPhone || "");

  // Reveal 2FA Cloud Password Mutation
  const reveal2faMutation = useMutation({
    mutationFn: (phone: string) => api.revealSecret(phone, "twofa_password"),
    onSuccess: (res) => {
      setRevealed2fa(res.value);
      toast.success("2FA Cloud Password Revealed", "Password ready to copy.");
    },
    onError: (err) => {
      toast.error("Could not reveal 2FA", problemOf(err)?.detail ?? "Failed to read 2FA password.");
    },
  });

  // Softwares Launch Mutations
  const launchPortableMutation = useMutation({
    mutationFn: (params: { phone?: string; isolated?: boolean }) =>
      api.tglabLaunchPortable(params),
    onSuccess: (res) => {
      toast.success("Telegram Portable Launched", res.message);
      softwaresQuery.refetch();
    },
    onError: (err) => {
      toast.error("Launch Failed", problemOf(err)?.detail ?? "Failed to launch Telegram Portable.");
    },
  });

  const launchDesktopInstallerMutation = useMutation({
    mutationFn: () => api.tglabLaunchDesktopInstaller(),
    onSuccess: (res) => {
      toast.success("Desktop Installer Started", res.message);
    },
    onError: (err) => {
      toast.error("Installer Failed", problemOf(err)?.detail ?? "Failed to run setup installer.");
    },
  });

  const launchDesktopAppMutation = useMutation({
    mutationFn: (params: { phone?: string }) => api.tglabLaunchDesktopApp(params),
    onSuccess: (res) => {
      toast.success("Desktop Client Triggered", res.message);
      softwaresQuery.refetch();
    },
    onError: (err) => {
      toast.error("Launch Failed", problemOf(err)?.detail ?? "Failed to trigger desktop app.");
    },
  });

  const launchApkMutation = useMutation({
    mutationFn: () => api.tglabLaunchApk(),
    onSuccess: (res) => {
      toast.success("Telegram APK Revealed", res.message);
    },
    onError: (err) => {
      toast.error("Locate Failed", problemOf(err)?.detail ?? "Could not locate Telegram.apk.");
    },
  });

  const openFolderMutation = useMutation({
    mutationFn: () => api.tglabOpenFolder(),
    onSuccess: (res) => {
      toast.success("Softwares Folder Opened", res.message);
    },
    onError: (err) => {
      toast.error("Open Failed", problemOf(err)?.detail ?? "Could not open Softwares folder.");
    },
  });

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  // Filter conversations for Android UI
  const filteredConversations = useMemo(() => {
    if (androidTab === "all") return conversations;
    if (androidTab === "bots") return conversations.filter((c) => c.conversation_type === "bot");
    if (androidTab === "channels") return conversations.filter((c) => c.conversation_type === "channel");
    return conversations.filter((c) => c.conversation_type === "user");
  }, [conversations, androidTab]);

  // Helpers to open Telegram Web in dedicated app popup window
  const launchWebClient = (variant: "a" | "k") => {
    const url = variant === "a" ? "https://web.telegram.org/a/" : "https://web.telegram.org/k/";
    const w = 1040;
    const h = 760;
    const left = window.screenX + (window.outerWidth - w) / 2;
    const top = window.screenY + (window.outerHeight - h) / 2;
    const win = window.open(
      url,
      `tg_web_${variant}`,
      `width=${w},height=${h},top=${top},left=${left},menubar=no,toolbar=no,location=no,status=no`,
    );
    if (!win) {
      window.open(url, "_blank");
    }
    toast.info("Telegram Web Opened", "Dedicated window launched. Paste phone number and fetch login code.");
  };

  return (
    <Page>
      <PageHeader
        title="TG Lab"
        subtitle="Search inventory accounts, launch official Telegram Portable, Desktop, Web & Android environments, and grab real-time Telegram OTP codes."
        lead={
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
            <Icon.Lab size={18} {...ICON} />
          </span>
        }
        tools={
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
            <Button
              size="sm"
              variant="default"
              loading={openFolderMutation.isPending}
              onClick={() => openFolderMutation.mutate()}
              title="Open Softwares suite in Windows Explorer"
            >
              <Icon.OpenExternal size={12} {...ICON} />
              <span>Softwares Folder</span>
            </Button>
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

      <PageFill>
        <div className="scroll-area min-h-0 flex-1 p-3.5 sm:p-5 space-y-4">
          {/* Integrated Softwares Suite Discovery Bar */}
          <div className="panel p-3 bg-surface/90 border border-line shadow-2xs flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-2.5">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
                <Icon.Desktop size={14} {...ICON} />
              </span>
              <div>
                <span className="font-semibold text-ink">Telegram Softwares Suite:</span>
                <span className="text-2xs text-muted ml-2 font-mono">
                  {softwares?.softwares_root || "tools/softwares"}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-3 flex-wrap">
              <span className="inline-flex items-center gap-1.5 text-2xs">
                <span
                  className={cx(
                    "h-2 w-2 rounded-full",
                    softwares?.portable.available ? "bg-good animate-pulse" : "bg-bad",
                  )}
                />
                <strong className="text-ink">Portable:</strong>{" "}
                <span className="text-muted">
                  {softwares?.portable.available
                    ? `Telegram.exe (${softwares.portable.size_mb} MB)`
                    : "Not found"}
                </span>
                {softwares?.portable.is_running && (
                  <span className="rounded bg-good-soft px-1 text-2xs font-mono text-good font-bold">
                    Running
                  </span>
                )}
              </span>

              <span className="inline-flex items-center gap-1.5 text-2xs">
                <span
                  className={cx(
                    "h-2 w-2 rounded-full",
                    softwares?.desktop.installer_available ? "bg-good" : "bg-muted",
                  )}
                />
                <strong className="text-ink">Desktop:</strong>{" "}
                <span className="text-muted">
                  {softwares?.desktop.installed
                    ? "Installed"
                    : softwares?.desktop.installer_available
                      ? `Setup (${softwares.desktop.installer_size_mb} MB)`
                      : "Not installed"}
                </span>
              </span>

              <span className="inline-flex items-center gap-1.5 text-2xs">
                <span
                  className={cx(
                    "h-2 w-2 rounded-full",
                    softwares?.android.apk_available ? "bg-good" : "bg-muted",
                  )}
                />
                <strong className="text-ink">Android:</strong>{" "}
                <span className="text-muted">
                  {softwares?.android.apk_available
                    ? `APK (${softwares.android.apk_size_mb} MB)`
                    : "Not found"}
                </span>
              </span>
            </div>
          </div>

          {/* Account Search & Quick Selection Section */}
          <div className="panel p-3.5 sm:p-4 shadow-xs space-y-3">
            <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
              <div className="relative flex-1">
                <Icon.Search size={14} {...ICON} className="absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
                <input
                  type="text"
                  placeholder="Search inventory account by phone number (+880, +1, +62...), country, or username..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full h-10 rounded-lg border border-line bg-surface pl-9 pr-8 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent transition-colors"
                />
                {search && (
                  <button
                    type="button"
                    onClick={() => setSearch("")}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-1"
                    title="Clear search"
                  >
                    <Icon.X size={13} {...ICON} />
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <span className="text-2xs text-muted">
                  {accountsQuery.isFetching ? (
                    <span className="inline-flex items-center gap-1 text-accent">
                      <Icon.Refresh size={11} {...ICON} className="animate-spin" />
                      Searching...
                    </span>
                  ) : (
                    <span>Found <strong>{accounts.length}</strong> matching accounts</span>
                  )}
                </span>
                <Button
                  size="sm"
                  variant="default"
                  onClick={() => accountsQuery.refetch()}
                  loading={accountsQuery.isFetching}
                >
                  <Icon.Refresh size={11} {...ICON} />
                  <span>Refresh</span>
                </Button>
              </div>
            </div>

            {/* Quick-Pick Accounts Bar */}
            {accounts.length > 0 && (
              <div className="flex items-center gap-2 overflow-x-auto pb-1 pt-0.5 scrollbar-none">
                <span className="text-2xs font-semibold uppercase tracking-wider text-faint shrink-0">
                  Quick Select:
                </span>
                {accounts.slice(0, 6).map((acc) => {
                  const isSelected = acc.phone === selectedPhone;
                  return (
                    <button
                      key={acc.phone}
                      type="button"
                      onClick={() => {
                        setSelectedPhone(acc.phone);
                        setRevealed2fa(null);
                        codeReader.reset();
                      }}
                      className={cx(
                        "press flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-mono transition-all shrink-0 ring-1",
                        isSelected
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface hover:bg-sunken text-ink ring-line",
                      )}
                    >
                      <CountryCell iso={acc.country_iso} name={acc.country_name} compact />
                      <span>{acc.phone_masked || acc.phone}</span>
                      {isSelected && <Icon.Check size={12} {...ICON} className="text-accent" />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* If No Account Selected */}
          {!selectedPhone && (
            <EmptyState
              title="No Account Selected"
              hint="Use the search bar above to locate an inventory account and launch its Telegram environment."
              icon={<Icon.Mobile size={28} {...ICON} />}
            />
          )}

          {/* Active Account Identity Card */}
          {selectedAccount && (
            <div className="panel p-4 shadow-xs border border-line bg-surface/80 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
              <div className="flex items-center gap-3.5 min-w-0">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-2xs font-bold font-mono text-base">
                  {(selectedAccount.first_name || selectedAccount.phone).charAt(0).toUpperCase()}
                </div>

                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-lg font-bold font-mono text-ink tracking-tight">
                      +{selectedAccount.phone}
                    </span>
                    <CopyButton value={`+${selectedAccount.phone}`} label="Copy Phone" size="sm" />
                    <Pill
                      size="sm"
                      kind="plain"
                      dot
                      tone={selectedAccount.availability === "ready" ? "good" : "neutral"}
                      value={selectedAccount.availability || "inventory"}
                    />
                    {selectedAccount.twofa_present ? (
                      <Pill size="sm" kind="plain" tone="warn" value="2FA Active" />
                    ) : (
                      <Pill size="sm" kind="plain" tone="neutral" value="No 2FA" />
                    )}
                  </div>

                  <div className="flex items-center gap-3 text-xs text-muted mt-1 flex-wrap">
                    <CountryCell
                      iso={selectedAccount.country_iso}
                      name={selectedAccount.country_name}
                      dial={selectedAccount.dial_code}
                      compact
                    />
                    {selectedAccount.username && (
                      <span className="text-accent font-mono font-medium">@{selectedAccount.username}</span>
                    )}
                    {selectedAccount.first_name && (
                      <span>
                        {selectedAccount.first_name} {selectedAccount.last_name || ""}
                      </span>
                    )}
                    <span className="text-faint">
                      Exit: {selectedAccount.proxy_host ? `Proxy (${selectedAccount.proxy_host})` : "Direct Machine"}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0 self-end md:self-center">
                <Button
                  size="sm"
                  variant="default"
                  onClick={() => setDrawerPhone(selectedAccount.phone)}
                >
                  <Icon.Scan size={12} {...ICON} />
                  <span>Inspect Account</span>
                </Button>
                <Link
                  to={`/inventory?q=${encodeURIComponent(selectedAccount.phone)}`}
                  className="press inline-flex h-[30px] items-center gap-1.5 rounded-[6px] border border-line bg-surface px-2.5 text-xs font-medium text-ink hover:bg-sunken transition-all shadow-xs"
                >
                  <Icon.OpenExternal size={11} {...ICON} />
                  <span>View in Inventory</span>
                </Link>
              </div>
            </div>
          )}

          {/* Telegram Login OTP Code (777000) & 2FA Helper Row */}
          {selectedPhone && (
            <div className="grid grid-cols-1 md:grid-cols-12 gap-3.5">
              {/* Official Telegram OTP Code Reader */}
              <div className="md:col-span-8 panel p-3.5 sm:p-4 border border-accent/25 bg-accent-soft/10 shadow-xs flex flex-col justify-between gap-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white shadow-xs">
                      <Icon.Otp size={16} {...ICON} />
                    </span>
                    <div>
                      <h4 className="text-sm font-bold text-ink flex items-center gap-1.5">
                        <span>Telegram Service Login Code (777000)</span>
                        <Icon.Verify size={13} {...ICON} className="text-accent" />
                      </h4>
                      <p className="text-2xs text-muted">
                        Official 5-digit verification code sent by Telegram MTProto when signing into Portable, Desktop, Web, or Android.
                      </p>
                    </div>
                  </div>

                  <Button
                    size="sm"
                    variant={codeReader.code ? "default" : "primary"}
                    loading={codeReader.requesting || codeReader.phase === "waiting"}
                    onClick={() => codeReader.request()}
                  >
                    <Icon.Refresh size={12} {...ICON} />
                    <span>{codeReader.code ? "Fetch Fresh Code" : "Fetch Telegram Login Code"}</span>
                  </Button>
                </div>

                <div className="rounded-xl border border-line bg-surface/90 p-3 flex items-center justify-between gap-3">
                  {codeReader.phase === "waiting" ? (
                    <div className="flex items-center gap-2.5 text-xs text-accent py-1">
                      <Icon.Refresh size={15} {...ICON} className="animate-spin text-accent" />
                      <span>
                        Dialing Telegram service messages... Listening for 5-digit code ({codeReader.waitedSeconds}s)
                      </span>
                    </div>
                  ) : codeReader.phase === "found" && codeReader.code ? (
                    <div className="flex items-center gap-4 flex-wrap">
                      <div className="flex items-center gap-2">
                        <span className="text-2xs uppercase tracking-wider font-semibold text-muted">Login Code:</span>
                        <span className="font-mono text-2xl font-black text-good tracking-[0.25em] bg-good-soft/30 px-3 py-1 rounded-lg ring-1 ring-good/30">
                          {codeReader.code}
                        </span>
                      </div>
                      <CopyButton value={codeReader.code} label="Copy 5-Digit Code" size="sm" />
                      <span className="text-2xs text-faint">
                        Arrived {codeReader.codeAgeSeconds}s ago
                        {codeReader.codeIsStale && " (stale)"}
                      </span>
                    </div>
                  ) : (
                    <div className="text-xs text-muted flex items-center gap-2">
                      <Icon.Info size={13} {...ICON} className="text-accent" />
                      <span>
                        {codeReader.note || "No code currently in memory. When prompted by Telegram Portable, Desktop or Web, click 'Fetch Telegram Login Code'."}
                      </span>
                    </div>
                  )}

                  {codeReader.code && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setServiceMessageOpen(true)}
                      className="text-accent underline text-xs"
                    >
                      View Full Message
                    </Button>
                  )}
                </div>
              </div>

              {/* Cloud 2FA Password Helper */}
              <div className="md:col-span-4 panel p-3.5 sm:p-4 border border-line shadow-xs flex flex-col justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Icon.Lock size={15} {...ICON} className="text-warn" />
                    <h4 className="text-sm font-bold text-ink">Cloud 2FA Password</h4>
                  </div>
                  <p className="text-2xs text-muted mt-0.5">
                    Required if the account has Two-Step Verification enabled.
                  </p>
                </div>

                <div className="rounded-lg bg-sunken p-2.5 text-xs flex items-center justify-between gap-2">
                  {revealed2fa ? (
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono font-bold text-ink truncate">{revealed2fa}</span>
                      <CopyButton value={revealed2fa} label="Copy" size="sm" />
                    </div>
                  ) : selectedAccount?.twofa_present ? (
                    <Button
                      size="sm"
                      variant="default"
                      loading={reveal2faMutation.isPending}
                      onClick={() => reveal2faMutation.mutate(selectedPhone)}
                      className="w-full justify-center"
                    >
                      <Icon.Eye size={11} {...ICON} />
                      <span>Reveal 2FA Password</span>
                    </Button>
                  ) : (
                    <span className="text-2xs text-faint">No 2FA password configured</span>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Interactive 4-Mode Launcher Studio */}
          {selectedPhone && (
            <div className="panel overflow-hidden border border-line shadow-xs space-y-0">
              {/* Mode Selector Tabs */}
              <div className="border-b border-line bg-surface/80 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-1.5 p-1 rounded-xl bg-sunken/80 ring-1 ring-line flex-wrap">
                  <button
                    type="button"
                    onClick={() => setViewMode("portable")}
                    className={cx(
                      "press inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                      viewMode === "portable"
                        ? "bg-surface text-ink font-bold shadow-xs ring-1 ring-line"
                        : "text-muted hover:text-ink hover:bg-surface/50",
                    )}
                  >
                    <Icon.Zap size={14} {...ICON} className="text-accent" />
                    <span>Telegram Portable</span>
                    <span className="rounded-full bg-good-soft px-1.5 py-0.2 text-2xs font-mono text-good font-bold">
                      Native App
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("desktop")}
                    className={cx(
                      "press inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                      viewMode === "desktop"
                        ? "bg-surface text-ink font-bold shadow-xs ring-1 ring-line"
                        : "text-muted hover:text-ink hover:bg-surface/50",
                    )}
                  >
                    <Icon.Desktop size={14} {...ICON} className="text-accent" />
                    <span>Telegram Desktop</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("web")}
                    className={cx(
                      "press inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                      viewMode === "web"
                        ? "bg-surface text-ink font-bold shadow-xs ring-1 ring-line"
                        : "text-muted hover:text-ink hover:bg-surface/50",
                    )}
                  >
                    <Icon.Globe size={14} {...ICON} className="text-accent" />
                    <span>Telegram Web Client</span>
                    <span className="rounded-full bg-accent-soft px-1.5 py-0.2 text-2xs font-mono text-accent">
                      Web A / K
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("android")}
                    className={cx(
                      "press inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                      viewMode === "android"
                        ? "bg-surface text-ink font-bold shadow-xs ring-1 ring-line"
                        : "text-muted hover:text-ink hover:bg-surface/50",
                    )}
                  >
                    <Icon.Mobile size={14} {...ICON} className="text-accent" />
                    <span>Telegram Android</span>
                    <span className="rounded-full bg-sunken px-1.5 py-0.2 text-2xs font-mono text-faint">
                      Simulator & APK
                    </span>
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  <span className="text-2xs text-muted font-mono">
                    Account: <strong>+{selectedPhone}</strong>
                  </span>
                </div>
              </div>

              {/* TAB 1: TELEGRAM PORTABLE (REAL STANDALONE EXECUTABLE) */}
              {viewMode === "portable" && (
                <div className="p-4 sm:p-6 space-y-5">
                  <div className="panel p-4 sm:p-5 border border-line bg-gradient-to-r from-good-soft/20 to-surface flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-good text-white shadow-xs">
                          <Icon.Zap size={15} {...ICON} />
                        </span>
                        <h4 className="text-base font-bold text-ink">
                          Official Telegram Desktop Portable (Telegram.exe)
                        </h4>
                        <span className="rounded-full bg-good-soft px-2 py-0.5 text-2xs font-mono font-bold text-good ring-1 ring-good/25">
                          v7.3.1.0 Ready
                        </span>
                      </div>
                      <p className="text-xs text-muted mt-1.5 max-w-xl leading-relaxed">
                        The real, standalone, official Telegram Desktop executable from the Softwares suite.
                        Runs natively on your PC with multi-instance (<code>-many</code>) support. Does not require installation or administrator rights.
                      </p>
                    </div>

                    <div className="flex items-center gap-2.5 flex-wrap shrink-0">
                      <Button
                        variant="primary"
                        loading={launchPortableMutation.isPending}
                        onClick={() =>
                          launchPortableMutation.mutate({ phone: selectedPhone, isolated: false })
                        }
                        className="h-10 px-4 shadow-sm"
                      >
                        <Icon.Play size={14} {...ICON} />
                        <span>Launch Telegram Portable</span>
                      </Button>

                      <Button
                        variant="default"
                        loading={launchPortableMutation.isPending}
                        onClick={() =>
                          launchPortableMutation.mutate({ phone: selectedPhone, isolated: true })
                        }
                        className="h-10 px-3"
                        title="Launches an isolated profile folder for this account so sessions don't conflict"
                      >
                        <Icon.Layers size={13} {...ICON} />
                        <span>Launch Isolated Profile</span>
                      </Button>
                    </div>
                  </div>

                  {/* Operational Status & Path Card */}
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
                    <div className="panel p-3.5 border border-line space-y-1.5">
                      <span className="text-2xs uppercase tracking-wider font-semibold text-faint">Executable Location</span>
                      <p className="font-mono text-xs text-ink truncate" title={softwares?.portable.path || ""}>
                        {softwares?.portable.path || "tools/softwares/Telegram-portable/Telegram.exe"}
                      </p>
                      <p className="text-2xs text-muted">
                        Size: {softwares?.portable.size_mb ?? 225.2} MB · Standalone x64
                      </p>
                    </div>

                    <div className="panel p-3.5 border border-line space-y-1.5">
                      <span className="text-2xs uppercase tracking-wider font-semibold text-faint">Process Status</span>
                      <div className="flex items-center gap-2">
                        <span
                          className={cx(
                            "h-2 w-2 rounded-full",
                            softwares?.portable.is_running ? "bg-good animate-pulse" : "bg-muted",
                          )}
                        />
                        <span className="text-xs font-bold text-ink">
                          {softwares?.portable.is_running
                            ? `Active (${softwares.portable.running_pids.length} process)`
                            : "Idle / Not Running"}
                        </span>
                      </div>
                      <p className="text-2xs text-muted">
                        Multi-instance <code>-many</code> switch active
                      </p>
                    </div>

                    <div className="panel p-3.5 border border-line space-y-1.5">
                      <span className="text-2xs uppercase tracking-wider font-semibold text-faint">Account Target</span>
                      <p className="font-mono text-xs font-bold text-ink">
                        +{selectedPhone}
                      </p>
                      <div className="pt-0.5 flex items-center gap-2">
                        <CopyButton value={`+${selectedPhone}`} label="Copy Phone" size="sm" />
                        <Button
                          size="sm"
                          variant="ghost"
                          loading={openFolderMutation.isPending}
                          onClick={() => openFolderMutation.mutate()}
                        >
                          <Icon.OpenExternal size={11} {...ICON} />
                          <span>Open Folder</span>
                        </Button>
                      </div>
                    </div>
                  </div>

                  {/* 4-Step Quick Instructions */}
                  <div className="rounded-xl border border-line bg-surface p-4 space-y-2.5">
                    <h5 className="text-xs font-bold text-ink uppercase tracking-wider flex items-center gap-1.5">
                      <Icon.Info size={13} {...ICON} className="text-accent" />
                      <span>How to Sign Into Telegram Portable With This Account</span>
                    </h5>
                    <ol className="text-xs text-muted space-y-1.5 list-decimal pl-4 leading-relaxed">
                      <li>
                        Click <strong>Launch Telegram Portable</strong> above to open the native Telegram desktop application window on your PC.
                      </li>
                      <li>
                        In the Telegram window, click <strong>Start Messaging</strong> and enter phone number:{" "}
                        <strong className="font-mono text-ink">+{selectedPhone}</strong>{" "}
                        <CopyButton value={`+${selectedPhone}`} size="sm" />.
                      </li>
                      <li>
                        When Telegram sends the login code, click <strong>Fetch Telegram Login Code</strong> above. The 5-digit verification code will appear immediately.
                      </li>
                      <li>
                        If the account has Two-Step Verification active, click <strong>Reveal 2FA Password</strong> to paste your Cloud Password.
                      </li>
                    </ol>
                  </div>
                </div>
              )}

              {/* TAB 2: TELEGRAM DESKTOP APP (SETUP & INSTALLED) */}
              {viewMode === "desktop" && (
                <div className="p-4 sm:p-6 space-y-4">
                  <div className="panel p-5 border border-line space-y-4">
                    <div className="flex items-start justify-between gap-4 flex-wrap">
                      <div>
                        <h4 className="text-base font-bold text-ink flex items-center gap-2">
                          <Icon.Desktop size={18} {...ICON} className="text-accent" />
                          <span>Official Telegram Desktop App & Setup</span>
                        </h4>
                        <p className="text-xs text-muted mt-1 max-w-xl">
                          Launch installed Telegram Desktop via deep link protocol or run the official Windows x64 setup installer (<code>td-setup-win-x64-7.3.1.exe</code>).
                        </p>
                      </div>

                      <div className="flex items-center gap-2 flex-wrap">
                        <Button
                          variant="primary"
                          loading={launchDesktopAppMutation.isPending}
                          onClick={() => launchDesktopAppMutation.mutate({ phone: selectedPhone })}
                          className="h-10 px-4"
                        >
                          <Icon.Desktop size={14} {...ICON} />
                          <span>Launch Desktop App</span>
                        </Button>

                        <Button
                          variant="default"
                          loading={launchDesktopInstallerMutation.isPending}
                          onClick={() => launchDesktopInstallerMutation.mutate()}
                          className="h-10 px-3"
                          title="Run Telegram Desktop Windows x64 Setup installer"
                        >
                          <Icon.Download size={13} {...ICON} />
                          <span>Run Setup Installer</span>
                        </Button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pt-1">
                      <div className="rounded-xl border border-line bg-sunken/40 p-3.5 space-y-1">
                        <span className="text-2xs font-semibold uppercase tracking-wider text-faint">Setup Installer Package</span>
                        <p className="text-xs font-mono text-ink">
                          {softwares?.desktop.installer_path || "td-setup-win-x64-7.3.1.exe"}
                        </p>
                        <p className="text-2xs text-muted">
                          Official Telegram FZ-LLC Windows x64 Installer ({softwares?.desktop.installer_size_mb ?? 57.2} MB)
                        </p>
                      </div>

                      <div className="rounded-xl border border-line bg-sunken/40 p-3.5 space-y-1">
                        <span className="text-2xs font-semibold uppercase tracking-wider text-faint">Installed Status</span>
                        <p className="text-xs font-semibold text-ink">
                          {softwares?.desktop.installed ? "Installed on PC" : "Not permanently installed"}
                        </p>
                        <p className="text-2xs text-muted">
                          Supports <code>tg://</code> protocol handlers and Windows shell integration
                        </p>
                      </div>
                    </div>

                    <div className="rounded-xl border border-line bg-sunken/60 p-4 space-y-3">
                      <h5 className="text-xs font-bold text-ink uppercase tracking-wider">How to Connect Desktop:</h5>
                      <ol className="text-xs text-muted space-y-2 list-decimal pl-4">
                        <li>
                          Open Telegram Desktop, choose <strong>Log in by phone Number</strong>.
                        </li>
                        <li>
                          Paste phone number: <strong className="font-mono text-ink">+{selectedPhone}</strong>{" "}
                          <CopyButton value={`+${selectedPhone}`} size="sm" />
                        </li>
                        <li>
                          When Telegram prompts for code, click <strong>Fetch Telegram Login Code</strong> above.
                        </li>
                        <li>
                          If 2FA is active, paste the Cloud Password{" "}
                          {revealed2fa ? (
                            <strong className="font-mono text-accent">({revealed2fa})</strong>
                          ) : (
                            <span className="text-faint">(click Reveal 2FA above)</span>
                          )}
                          .
                        </li>
                      </ol>
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 3: TELEGRAM WEB CLIENT LAUNCHER */}
              {viewMode === "web" && (
                <div className="p-4 sm:p-6 space-y-5">
                  {/* Launch Bar */}
                  <div className="panel p-4 sm:p-5 border border-line bg-gradient-to-r from-accent-soft/30 to-surface flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                    <div>
                      <h4 className="text-base font-bold text-ink flex items-center gap-2">
                        <Icon.Globe size={18} {...ICON} className="text-accent" />
                        <span>Official Telegram Web Client</span>
                      </h4>
                      <p className="text-xs text-muted mt-1 max-w-xl">
                        Open the official Telegram Web interface in a dedicated standalone app window.
                        Cross-origin iframe policies prevent iframing Telegram Web directly inside foreign origins,
                        so our 1-click launcher gives you a dedicated frameless app window.
                      </p>
                    </div>

                    <div className="flex items-center gap-2.5 flex-wrap shrink-0">
                      <Button
                        variant="primary"
                        onClick={() => launchWebClient("a")}
                        className="h-10 px-4 shadow-sm"
                      >
                        <Icon.OpenExternal size={14} {...ICON} />
                        <span>Open Telegram Web A (Z Version)</span>
                      </Button>

                      <Button
                        variant="default"
                        onClick={() => launchWebClient("k")}
                        className="h-10 px-3"
                      >
                        <Icon.OpenExternal size={13} {...ICON} />
                        <span>Open Web K</span>
                      </Button>
                    </div>
                  </div>

                  {/* 3-Step Guided Workflow */}
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
                    <div className="panel p-3.5 border border-line space-y-2">
                      <div className="flex items-center gap-2 text-xs font-bold text-ink">
                        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-white font-mono text-2xs">
                          1
                        </span>
                        <span>Copy Phone Number</span>
                      </div>
                      <p className="text-2xs text-muted">
                        Copy the selected number with international country code.
                      </p>
                      <div className="pt-1 flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-bold text-ink">+{selectedPhone}</span>
                        <CopyButton value={`+${selectedPhone}`} label="Copy" size="sm" />
                      </div>
                    </div>

                    <div className="panel p-3.5 border border-line space-y-2">
                      <div className="flex items-center gap-2 text-xs font-bold text-ink">
                        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-white font-mono text-2xs">
                          2
                        </span>
                        <span>Launch Web Window</span>
                      </div>
                      <p className="text-2xs text-muted">
                        Click the launch button to open official Telegram Web in a dedicated frameless window.
                      </p>
                      <div className="pt-1">
                        <Button size="sm" variant="default" onClick={() => launchWebClient("a")}>
                          <Icon.ExternalLink size={11} {...ICON} />
                          <span>Launch Web Window</span>
                        </Button>
                      </div>
                    </div>

                    <div className="panel p-3.5 border border-line space-y-2">
                      <div className="flex items-center gap-2 text-xs font-bold text-ink">
                        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-white font-mono text-2xs">
                          3
                        </span>
                        <span>Fetch 5-Digit OTP</span>
                      </div>
                      <p className="text-2xs text-muted">
                        Telegram sends the login code to this account. Click fetch to grab it instantly.
                      </p>
                      <div className="pt-1 flex items-center justify-between gap-2">
                        <Button
                          size="sm"
                          variant="primary"
                          loading={codeReader.requesting || codeReader.phase === "waiting"}
                          onClick={() => codeReader.request()}
                        >
                          <Icon.Otp size={11} {...ICON} />
                          <span>{codeReader.code ? `Code: ${codeReader.code}` : "Fetch Code"}</span>
                        </Button>
                        {codeReader.code && <CopyButton value={codeReader.code} label="Copy" size="sm" />}
                      </div>
                    </div>
                  </div>

                  {/* Web Simulator Preview Canvas */}
                  <div className="rounded-xl border border-line bg-surface p-5 text-center space-y-3">
                    <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-accent-soft text-accent ring-1 ring-accent-line">
                      <Icon.Globe size={26} {...ICON} />
                    </div>
                    <div>
                      <h4 className="text-sm font-bold text-ink">Official Web Client Launcher Active</h4>
                      <p className="text-xs text-muted mt-1 max-w-md mx-auto">
                        Ready to sign in to <strong>+{selectedPhone}</strong> via Telegram Web. Click below to launch the web client window.
                      </p>
                    </div>
                    <div className="flex items-center justify-center gap-2 pt-2">
                      <Button variant="primary" onClick={() => launchWebClient("a")}>
                        <Icon.OpenExternal size={13} {...ICON} />
                        <span>Open Web A (Z Version)</span>
                      </Button>
                      <Button variant="default" onClick={() => launchWebClient("k")}>
                        <Icon.OpenExternal size={13} {...ICON} />
                        <span>Open Web K</span>
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 4: TELEGRAM ANDROID APP SIMULATOR & APK */}
              {viewMode === "android" && (
                <div className="p-4 sm:p-6 bg-sunken/40 space-y-6">
                  {/* Real APK Package Card */}
                  <div className="panel p-4 border border-line bg-surface flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <div className="h-10 w-10 rounded-xl bg-accent-soft text-accent flex items-center justify-center ring-1 ring-accent-line">
                        <Icon.Mobile size={18} {...ICON} />
                      </div>
                      <div>
                        <h4 className="text-sm font-bold text-ink">Official Telegram Android APK</h4>
                        <p className="text-2xs text-muted">
                          File: <code>Telegram.apk</code> ({softwares?.android.apk_size_mb ?? 78.9} MB) in Softwares suite
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="default"
                        loading={launchApkMutation.isPending}
                        onClick={() => launchApkMutation.mutate()}
                      >
                        <Icon.OpenExternal size={12} {...ICON} />
                        <span>Reveal APK in Explorer</span>
                      </Button>
                    </div>
                  </div>

                  {/* Smartphone Chassis Frame */}
                  <div className="w-full max-w-[420px] mx-auto rounded-[36px] border-[5px] border-line-strong bg-surface shadow-2xl overflow-hidden ring-1 ring-black/10 flex flex-col">
                    {/* Phone Top Notch & Status Bar */}
                    <div className="bg-[#1f2937] text-white px-5 pt-3 pb-2 flex items-center justify-between text-2xs font-mono select-none">
                      <span>10:48</span>
                      <div className="h-4 w-20 rounded-full bg-black/40 flex items-center justify-center">
                        <span className="h-2 w-2 rounded-full bg-black/80" />
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Icon.Activity size={10} {...ICON} />
                        <Icon.Zap size={10} {...ICON} />
                        <span>98%</span>
                      </div>
                    </div>

                    {/* Official Telegram Android App Bar */}
                    <div className="bg-[#2481cc] text-white px-4 py-3 flex items-center justify-between shadow-sm select-none">
                      <div className="flex items-center gap-3">
                        <Icon.Menu size={18} {...ICON} className="cursor-pointer" />
                        <div>
                          <h3 className="text-sm font-bold tracking-tight">Telegram</h3>
                        </div>
                      </div>

                      <div className="flex items-center gap-3">
                        <Icon.Search size={16} {...ICON} className="cursor-pointer" />
                        <Icon.More size={16} {...ICON} className="cursor-pointer" />
                      </div>
                    </div>

                    {/* Telegram Android Tab Folders */}
                    <div className="bg-[#2481cc] text-white/80 px-2 flex items-center justify-between text-xs font-medium border-t border-white/10 select-none">
                      {(["all", "personal", "bots", "channels"] as const).map((tab) => (
                        <button
                          key={tab}
                          type="button"
                          onClick={() => setAndroidTab(tab)}
                          className={cx(
                            "flex-1 py-2 text-center capitalize transition-colors relative",
                            androidTab === tab ? "text-white font-bold" : "hover:text-white",
                          )}
                        >
                          <span>{tab}</span>
                          {tab === "all" && (
                            <span className="ml-1 rounded-full bg-white/20 px-1 text-2xs font-mono">
                              1
                            </span>
                          )}
                          {androidTab === tab && (
                            <span className="absolute bottom-0 left-2 right-2 h-0.5 bg-white rounded-full" />
                          )}
                        </button>
                      ))}
                    </div>

                    {/* Android Dialogs List Viewport */}
                    <div className="h-[430px] overflow-y-auto bg-surface divide-y divide-line/40">
                      {/* Telegram Official Service Chat (777000) - Always Pinned */}
                      <div
                        onClick={() => setServiceMessageOpen(true)}
                        className="press flex items-start gap-3 p-3 bg-accent-soft/20 hover:bg-accent-soft/30 transition-colors cursor-pointer"
                      >
                        <div className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white shadow-xs">
                          <Icon.Send size={18} {...ICON} className="translate-x-0.5 -translate-y-0.5" />
                          <span className="absolute -top-0.5 -right-0.5 h-3.5 w-3.5 rounded-full bg-surface flex items-center justify-center">
                            <Icon.Verify size={12} {...ICON} className="text-[#2481cc]" />
                          </span>
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-1">
                            <p className="font-bold text-xs text-ink flex items-center gap-1 truncate">
                              <span>Telegram</span>
                              <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />
                            </p>
                            <span className="text-2xs font-mono text-accent font-semibold">Just now</span>
                          </div>

                          <p className="text-2xs text-muted font-mono mt-0.5 truncate">
                            {codeReader.code
                              ? `Login code: ${codeReader.code}. Do not give this code to anyone...`
                              : "Login code request: Telegram session handshake..."}
                          </p>

                          <div className="mt-1 flex items-center gap-1 text-2xs text-[#2481cc] font-medium">
                            <Icon.Otp size={10} {...ICON} />
                            <span>Click to inspect official login code message</span>
                          </div>
                        </div>

                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold shadow-xs">
                          1
                        </span>
                      </div>

                      {/* Scanned Real Dialogs (if any) */}
                      {filteredConversations.length > 0 ? (
                        filteredConversations.map((conv) => (
                          <div
                            key={conv.id}
                            className="press flex items-start gap-3 p-3 hover:bg-sunken transition-colors cursor-pointer"
                          >
                            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-sunken text-muted font-bold font-mono text-sm ring-1 ring-line">
                              {conv.title.charAt(0) || "T"}
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center justify-between gap-1">
                                <p className="font-semibold text-xs text-ink truncate">{conv.title}</p>
                                <span className="text-2xs text-faint">
                                  {conv.last_activity_at ? "recent" : "active"}
                                </span>
                              </div>
                              <p className="text-2xs text-muted truncate mt-0.5">
                                {conv.username ? `@${conv.username}` : `Type: ${conv.conversation_type}`}
                              </p>
                            </div>
                          </div>
                        ))
                      ) : (
                        <div className="p-4 text-center text-xs text-muted space-y-1">
                          <p className="font-semibold text-ink">Account Ready</p>
                          <p className="text-2xs text-faint">
                            Official Telegram service channel active. To inspect buyer dialogs, run scan or open Web.
                          </p>
                        </div>
                      )}
                    </div>

                    {/* Android Bottom Bar & Floating Compose Button */}
                    <div className="relative border-t border-line bg-surface p-3 flex items-center justify-between text-muted">
                      <div className="text-2xs text-faint font-mono">
                        Connected: +{selectedPhone}
                      </div>

                      <button
                        type="button"
                        onClick={() => launchWebClient("a")}
                        className="press h-10 w-10 rounded-full bg-[#2481cc] text-white flex items-center justify-center shadow-md hover:bg-[#1f73b6] transition-all"
                        title="Open Telegram Web"
                      >
                        <Icon.Pencil size={16} {...ICON} />
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </PageFill>

      {/* Telegram 777000 Service Notification Message Modal */}
      {serviceMessageOpen && (
        <Modal
          title="Official Telegram Service Notification"
          subtitle="Direct MTProto security message dispatched by Telegram Datacenter"
          icon={<Icon.Verify size={18} {...ICON} className="text-accent" />}
          width="md"
          onClose={() => setServiceMessageOpen(false)}
          footer={
            <div className="flex items-center justify-between w-full">
              <span className="text-2xs text-muted font-mono">Channel: 777000</span>
              <Button variant="default" onClick={() => setServiceMessageOpen(false)}>
                Close
              </Button>
            </div>
          }
        >
          <div className="space-y-4">
            <div className="rounded-xl border border-line bg-accent-soft/20 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-ink flex items-center gap-1.5">
                  <Icon.Verify size={14} {...ICON} className="text-[#2481cc]" />
                  <span>Telegram</span>
                </span>
                <span className="text-2xs text-faint font-mono">Today</span>
              </div>

              <div className="rounded-lg bg-surface p-3 font-mono text-xs text-ink leading-relaxed space-y-2 ring-1 ring-line">
                <p>
                  Login code:{" "}
                  <strong className="text-good font-bold text-base tracking-widest bg-good-soft px-2 py-0.5 rounded">
                    {codeReader.code || "•••••"}
                  </strong>
                </p>
                <p className="text-2xs text-muted">
                  Do not give this code to anyone, even if they say they're from Telegram!
                </p>
                <p className="text-2xs text-faint">
                  This code can be used to log in to your Telegram account. We never ask it for anything else.
                </p>
              </div>

              {codeReader.code && (
                <div className="flex justify-end pt-1">
                  <CopyButton value={codeReader.code} label="Copy 5-Digit Code" size="sm" />
                </div>
              )}
            </div>
          </div>
        </Modal>
      )}

      {/* Account Drawer Inspector */}
      {drawerPhone && (
        <AccountDrawer phone={drawerPhone} onClose={() => setDrawerPhone(null)} />
      )}
    </Page>
  );
}
