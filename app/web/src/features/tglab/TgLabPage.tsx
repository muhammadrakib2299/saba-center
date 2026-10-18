/**
 * TG Lab — Real Telegram Multi-Client Desktop Console, Account Launcher & Live OTP Studio.
 *
 * Professional edge-to-edge desktop workbench integrating:
 * - Direct inventory account search (supports +971524696311, country, username)
 * - Real Telegram Portable (Telegram.exe standalone with multi-instance & sandboxed profiles)
 * - Real Telegram Desktop (Windows x64 installer & deep link protocol)
 * - Real Telegram Web Client (Web A & Web K dedicated popup windows)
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
    queryFn: () => api.accounts({ q: debouncedSearch.trim() || undefined, page_size: 24 }),
  });
  const accounts = accountsQuery.data?.items ?? [];

  // Direct phone search handler (e.g. searching "+971524696311" or pressing Enter)
  const handleDirectSearch = async (queryText: string) => {
    const trimmed = queryText.trim();
    if (!trimmed) return;

    const cleanDigits = trimmed.replace(/\D/g, "");

    // Check if matching account is already in current query items
    const matchInItems = accounts.find(
      (a) =>
        a.phone === cleanDigits ||
        a.phone === trimmed.replace(/^\+/, "") ||
        a.phone.includes(cleanDigits),
    );
    if (matchInItems) {
      setSelectedPhone(matchInItems.phone);
      setRevealed2fa(null);
      toast.success("Account Selected", `+${matchInItems.phone}`);
      return;
    }

    // If query has 7+ digits, try direct account lookup by phone
    if (cleanDigits.length >= 7) {
      try {
        const direct = await api.account(cleanDigits);
        if (direct?.phone) {
          setSelectedPhone(direct.phone);
          setRevealed2fa(null);
          toast.success("Account Found", `+${direct.phone}`);
          return;
        }
      } catch {
        // Fall through to query refetch
      }
    }

    setDebouncedSearch(trimmed);
  };

  // Auto-select the first account if none selected yet
  useEffect(() => {
    if (!selectedPhone && accounts.length > 0) {
      setSelectedPhone(accounts[0].phone);
    }
  }, [selectedPhone, accounts]);

  // If debounced search matches an exact phone number, auto-select it
  useEffect(() => {
    const clean = debouncedSearch.replace(/\D/g, "");
    if (clean.length >= 7) {
      const exact = accounts.find((a) => a.phone === clean);
      if (exact && exact.phone !== selectedPhone) {
        setSelectedPhone(exact.phone);
        setRevealed2fa(null);
      }
    }
  }, [debouncedSearch, accounts, selectedPhone]);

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
      {/* Sleek, Clean Desktop Header Bar (Subtitle & Icon removed per user instruction) */}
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

      {/* Flush PageFill: Removes outer margin/padding whitespace with topbar and sidebar */}
      <PageFill flush>
        <div className="flex flex-col h-full min-h-0 bg-app">
          {/* Top Control Ribbon: Direct Phone Search (+971524696311) & Quick Select Bar */}
          <div className="shrink-0 border-b border-line bg-surface/95 px-3 py-2 flex flex-col md:flex-row items-stretch md:items-center justify-between gap-2.5">
            {/* Search Input with Direct Phone Lookup */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleDirectSearch(search);
              }}
              className="relative flex-1 max-w-md flex items-center gap-1.5"
            >
              <div className="relative flex-1">
                <Icon.Search
                  size={13}
                  {...ICON}
                  className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint pointer-events-none"
                />
                <input
                  type="text"
                  placeholder="Search phone (+971524696311), country, or username..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full h-8 rounded-md border border-line bg-surface pl-8 pr-7 text-xs font-mono text-ink placeholder:font-sans placeholder:text-faint focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent transition-colors"
                />
                {search && (
                  <button
                    type="button"
                    onClick={() => {
                      setSearch("");
                      setDebouncedSearch("");
                    }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-0.5"
                    title="Clear"
                  >
                    <Icon.X size={12} {...ICON} />
                  </button>
                )}
              </div>

              <Button size="sm" variant="default" type="submit" className="h-8 px-2.5 shrink-0 text-xs">
                <span>Find</span>
              </Button>
            </form>

            {/* Quick Pick Chips */}
            {accounts.length > 0 && (
              <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none py-0.5">
                <span className="text-2xs font-semibold uppercase tracking-wider text-faint shrink-0 mr-0.5">
                  Accounts:
                </span>
                {accounts.slice(0, 5).map((acc) => {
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
                        "press flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-mono transition-all shrink-0 ring-1",
                        isSelected
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface hover:bg-sunken text-ink ring-line",
                      )}
                    >
                      <CountryCell iso={acc.country_iso} name={acc.country_name} compact />
                      <span>{acc.phone_masked || acc.phone}</span>
                      {isSelected && <Icon.Check size={11} {...ICON} className="text-accent" />}
                    </button>
                  );
                })}
              </div>
            )}

            {/* Softwares Status Pill */}
            <div className="hidden lg:flex items-center gap-2 text-2xs text-muted shrink-0 pl-2 border-l border-line">
              <span className="flex items-center gap-1">
                <span
                  className={cx(
                    "h-2 w-2 rounded-full",
                    softwares?.portable.available ? "bg-good animate-pulse" : "bg-bad",
                  )}
                />
                <span className="font-semibold text-ink">Portable:</span>{" "}
                <span>{softwares?.portable.available ? "v7.3.1" : "Missing"}</span>
              </span>
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-good" />
                <span className="font-semibold text-ink">Web:</span> Ready
              </span>
            </div>
          </div>

          {/* Desktop Split Workbench: Left Console (Account & OTP) + Right Canvas (Multi-Client Stage) */}
          <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
            {/* LEFT COLUMN: Account Identity, Live 777000 OTP Reader & Credentials */}
            <div className="w-full lg:w-[380px] xl:w-[410px] shrink-0 border-b lg:border-b-0 lg:border-r border-line bg-surface/40 overflow-y-auto p-3 sm:p-4 space-y-3">
              {/* Account Identity Card */}
              {selectedAccount ? (
                <div className="panel p-3.5 border border-line bg-surface shadow-2xs space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-2xs font-bold font-mono text-sm">
                        {(selectedAccount.first_name || selectedAccount.phone).charAt(0).toUpperCase()}
                      </div>

                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-base font-bold font-mono text-ink tracking-tight">
                            +{selectedAccount.phone}
                          </span>
                          <CopyButton value={`+${selectedAccount.phone}`} label="Copy" size="sm" />
                        </div>
                        <div className="flex items-center gap-2 text-xs text-muted mt-0.5">
                          <CountryCell
                            iso={selectedAccount.country_iso}
                            name={selectedAccount.country_name}
                            dial={selectedAccount.dial_code}
                            compact
                          />
                          {selectedAccount.username && (
                            <span className="text-accent font-mono">@{selectedAccount.username}</span>
                          )}
                        </div>
                      </div>
                    </div>

                    <Pill
                      size="sm"
                      kind="plain"
                      dot
                      tone={selectedAccount.availability === "ready" ? "good" : "neutral"}
                      value={selectedAccount.availability || "inventory"}
                    />
                  </div>

                  <div className="flex items-center gap-2 pt-2 border-t border-line/60 text-2xs text-muted flex-wrap">
                    {selectedAccount.twofa_present ? (
                      <Pill size="sm" kind="plain" tone="warn" value="2FA Active" />
                    ) : (
                      <Pill size="sm" kind="plain" tone="neutral" value="No 2FA" />
                    )}
                    <span className="text-faint">
                      Exit: {selectedAccount.proxy_host ? selectedAccount.proxy_host : "Direct"}
                    </span>
                    <Link
                      to={`/inventory?q=${encodeURIComponent(selectedAccount.phone)}`}
                      className="ml-auto text-accent hover:underline flex items-center gap-1"
                    >
                      <span>In Inventory</span>
                      <Icon.OpenExternal size={10} {...ICON} />
                    </Link>
                  </div>
                </div>
              ) : (
                <EmptyState
                  title="No Account Selected"
                  hint="Type a phone number (+971...) in the search bar above."
                  icon={<Icon.Mobile size={22} {...ICON} />}
                  compact
                />
              )}

              {/* Telegram Service Login Code (777000) - High-Visibility Console */}
              {selectedPhone && (
                <div className="panel p-3.5 border border-accent/30 bg-accent-soft/10 shadow-2xs space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent text-white shadow-xs">
                        <Icon.Otp size={14} {...ICON} />
                      </span>
                      <div>
                        <h4 className="text-xs font-bold text-ink flex items-center gap-1">
                          <span>Service Login Code</span>
                          <Icon.Verify size={12} {...ICON} className="text-accent" />
                        </h4>
                        <span className="text-2xs text-muted font-mono">Channel 777000</span>
                      </div>
                    </div>

                    <Button
                      size="sm"
                      variant={codeReader.code ? "default" : "primary"}
                      loading={codeReader.requesting || codeReader.phase === "waiting"}
                      onClick={() => codeReader.request()}
                      className="h-7 px-2 text-xs"
                    >
                      <Icon.Refresh size={11} {...ICON} />
                      <span>{codeReader.code ? "Fresh Code" : "Fetch Code"}</span>
                    </Button>
                  </div>

                  <div className="rounded-lg border border-line bg-surface p-2.5 flex items-center justify-between gap-2">
                    {codeReader.phase === "waiting" ? (
                      <div className="flex items-center gap-2 text-xs text-accent py-0.5">
                        <Icon.Refresh size={14} {...ICON} className="animate-spin text-accent" />
                        <span>Listening for MTProto code ({codeReader.waitedSeconds}s)...</span>
                      </div>
                    ) : codeReader.phase === "found" && codeReader.code ? (
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-xl font-black text-good tracking-[0.2em] bg-good-soft/40 px-2.5 py-0.5 rounded ring-1 ring-good/30">
                          {codeReader.code}
                        </span>
                        <CopyButton value={codeReader.code} label="Copy" size="sm" />
                      </div>
                    ) : (
                      <span className="text-2xs text-muted">
                        {codeReader.note || "Click 'Fetch Code' when prompted by Telegram"}
                      </span>
                    )}

                    {codeReader.code && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setServiceMessageOpen(true)}
                        className="text-accent underline text-2xs p-1 h-auto"
                      >
                        Inspect
                      </Button>
                    )}
                  </div>
                </div>
              )}

              {/* Cloud 2FA Password Drawer */}
              {selectedPhone && (
                <div className="panel p-3 border border-line bg-surface shadow-2xs space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-ink flex items-center gap-1.5">
                      <Icon.Lock size={13} {...ICON} className="text-warn" />
                      <span>Cloud 2FA Password</span>
                    </span>
                    {selectedAccount?.twofa_present ? (
                      <span className="text-2xs text-warn font-medium">Protected</span>
                    ) : (
                      <span className="text-2xs text-faint">None</span>
                    )}
                  </div>

                  {revealed2fa ? (
                    <div className="flex items-center justify-between gap-2 rounded bg-sunken p-2 font-mono text-xs text-ink">
                      <span className="font-bold truncate">{revealed2fa}</span>
                      <CopyButton value={revealed2fa} label="Copy" size="sm" />
                    </div>
                  ) : selectedAccount?.twofa_present ? (
                    <Button
                      size="sm"
                      variant="default"
                      loading={reveal2faMutation.isPending}
                      onClick={() => reveal2faMutation.mutate(selectedPhone)}
                      className="w-full justify-center text-xs h-7"
                    >
                      <Icon.Eye size={11} {...ICON} />
                      <span>Reveal 2FA Password</span>
                    </Button>
                  ) : (
                    <p className="text-2xs text-faint">No cloud password active on this account</p>
                  )}
                </div>
              )}

              {/* Quick Launch Buttons in Left Sidebar */}
              {selectedPhone && (
                <div className="panel p-3 border border-line bg-surface shadow-2xs space-y-2">
                  <span className="text-2xs font-semibold uppercase tracking-wider text-faint">
                    Quick Launchers
                  </span>
                  <div className="grid grid-cols-2 gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      loading={launchPortableMutation.isPending}
                      onClick={() =>
                        launchPortableMutation.mutate({ phone: selectedPhone, isolated: false })
                      }
                      className="h-8 text-xs justify-center"
                    >
                      <Icon.Zap size={12} {...ICON} />
                      <span>Portable</span>
                    </Button>

                    <Button
                      size="sm"
                      variant="default"
                      onClick={() => launchWebClient("a")}
                      className="h-8 text-xs justify-center"
                    >
                      <Icon.Globe size={12} {...ICON} />
                      <span>Web A</span>
                    </Button>
                  </div>
                </div>
              )}
            </div>

            {/* RIGHT COLUMN: Multi-Client Execution Stage */}
            <div className="flex-1 min-h-0 flex flex-col bg-app overflow-hidden">
              {/* Desktop Client Mode Tabs */}
              <div className="shrink-0 border-b border-line bg-surface px-3 py-2 flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 p-0.5 rounded-lg bg-sunken ring-1 ring-line">
                  <button
                    type="button"
                    onClick={() => setViewMode("portable")}
                    className={cx(
                      "press inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-all",
                      viewMode === "portable"
                        ? "bg-surface text-ink font-bold shadow-2xs ring-1 ring-line"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <Icon.Zap size={13} {...ICON} className="text-accent" />
                    <span>Telegram Portable</span>
                    <span className="rounded bg-good-soft px-1 text-2xs font-mono font-bold text-good">
                      v7.3.1
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("desktop")}
                    className={cx(
                      "press inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-all",
                      viewMode === "desktop"
                        ? "bg-surface text-ink font-bold shadow-2xs ring-1 ring-line"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <Icon.Desktop size={13} {...ICON} className="text-accent" />
                    <span>Telegram Desktop</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("web")}
                    className={cx(
                      "press inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-all",
                      viewMode === "web"
                        ? "bg-surface text-ink font-bold shadow-2xs ring-1 ring-line"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <Icon.Globe size={13} {...ICON} className="text-accent" />
                    <span>Telegram Web</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setViewMode("android")}
                    className={cx(
                      "press inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-all",
                      viewMode === "android"
                        ? "bg-surface text-ink font-bold shadow-2xs ring-1 ring-line"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <Icon.Mobile size={13} {...ICON} className="text-accent" />
                    <span>Android View & APK</span>
                  </button>
                </div>

                {selectedPhone && (
                  <span className="text-2xs text-muted font-mono hidden sm:inline">
                    Target: <strong>+{selectedPhone}</strong>
                  </span>
                )}
              </div>

              {/* Active Tab Viewport */}
              <div className="flex-1 overflow-y-auto p-3 sm:p-5">
                {/* TAB 1: TELEGRAM PORTABLE */}
                {viewMode === "portable" && (
                  <div className="max-w-3xl space-y-4">
                    <div className="panel p-4 sm:p-5 border border-line bg-surface shadow-2xs space-y-4">
                      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                        <div>
                          <div className="flex items-center gap-2">
                            <h3 className="text-base font-bold text-ink">
                              Official Telegram Desktop Portable
                            </h3>
                            <span className="rounded-full bg-good-soft px-2 py-0.5 text-2xs font-mono font-bold text-good ring-1 ring-good/25">
                              v7.3.1.0 Ready
                            </span>
                          </div>
                          <p className="text-xs text-muted mt-1">
                            Real standalone <code>Telegram.exe</code> (225.2 MB) from the Softwares suite.
                            Runs natively on your desktop with <code>-many</code> multi-instance support.
                          </p>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <Button
                            variant="primary"
                            loading={launchPortableMutation.isPending}
                            onClick={() =>
                              launchPortableMutation.mutate({ phone: selectedPhone ?? undefined, isolated: false })
                            }
                            className="h-9 px-3.5 shadow-sm"
                          >
                            <Icon.Play size={13} {...ICON} />
                            <span>Launch Portable</span>
                          </Button>

                          <Button
                            variant="default"
                            loading={launchPortableMutation.isPending}
                            onClick={() =>
                              launchPortableMutation.mutate({ phone: selectedPhone ?? undefined, isolated: true })
                            }
                            className="h-9 px-3"
                            title="Launches an isolated profile folder for this account so sessions don't collide"
                          >
                            <Icon.Layers size={13} {...ICON} />
                            <span>Isolated Profile</span>
                          </Button>
                        </div>
                      </div>

                      {/* Process & Executable Status */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                        <div className="rounded-lg border border-line bg-sunken/40 p-3 space-y-1">
                          <span className="text-2xs font-semibold uppercase tracking-wider text-faint">
                            Executable Path
                          </span>
                          <p className="font-mono text-xs text-ink truncate" title={softwares?.portable.path || ""}>
                            {softwares?.portable.path || "tools/softwares/Telegram-portable/Telegram.exe"}
                          </p>
                        </div>

                        <div className="rounded-lg border border-line bg-sunken/40 p-3 space-y-1">
                          <span className="text-2xs font-semibold uppercase tracking-wider text-faint">
                            Process State
                          </span>
                          <div className="flex items-center gap-2">
                            <span
                              className={cx(
                                "h-2 w-2 rounded-full",
                                softwares?.portable.is_running ? "bg-good animate-pulse" : "bg-muted",
                              )}
                            />
                            <span className="text-xs font-bold text-ink">
                              {softwares?.portable.is_running
                                ? `Active (${softwares.portable.running_pids.length} running)`
                                : "Idle (Ready to launch)"}
                            </span>
                          </div>
                        </div>
                      </div>

                      {/* Step-by-step connection guide */}
                      <div className="rounded-lg border border-line bg-sunken/30 p-3.5 space-y-2">
                        <h5 className="text-xs font-bold text-ink uppercase tracking-wider">How to Connect:</h5>
                        <ol className="text-xs text-muted space-y-1.5 list-decimal pl-4">
                          <li>Click <strong>Launch Portable</strong> to open Telegram Desktop on your PC.</li>
                          <li>
                            Enter phone: <strong className="font-mono text-ink">+{selectedPhone || "phone"}</strong>{" "}
                            {selectedPhone && <CopyButton value={`+${selectedPhone}`} size="sm" />}
                          </li>
                          <li>Click <strong>Fetch Code</strong> in the left console to get your 5-digit OTP.</li>
                          <li>If 2FA is prompted, click <strong>Reveal 2FA Password</strong> to paste it.</li>
                        </ol>
                      </div>
                    </div>
                  </div>
                )}

                {/* TAB 2: TELEGRAM DESKTOP */}
                {viewMode === "desktop" && (
                  <div className="max-w-3xl space-y-4">
                    <div className="panel p-4 sm:p-5 border border-line bg-surface shadow-2xs space-y-4">
                      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                        <div>
                          <h3 className="text-base font-bold text-ink">
                            Official Telegram Desktop & Setup
                          </h3>
                          <p className="text-xs text-muted mt-1">
                            Launch installed Telegram via <code>tg://</code> deep link or run the official installer (<code>td-setup-win-x64-7.3.1.exe</code>).
                          </p>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <Button
                            variant="primary"
                            loading={launchDesktopAppMutation.isPending}
                            onClick={() => launchDesktopAppMutation.mutate({ phone: selectedPhone ?? undefined })}
                            className="h-9 px-3.5"
                          >
                            <Icon.Desktop size={13} {...ICON} />
                            <span>Launch Desktop App</span>
                          </Button>

                          <Button
                            variant="default"
                            loading={launchDesktopInstallerMutation.isPending}
                            onClick={() => launchDesktopInstallerMutation.mutate()}
                            className="h-9 px-3"
                          >
                            <Icon.Download size={13} {...ICON} />
                            <span>Run Setup Installer</span>
                          </Button>
                        </div>
                      </div>

                      <div className="rounded-lg border border-line bg-sunken/30 p-3.5 space-y-1.5 text-xs text-muted">
                        <p className="font-semibold text-ink">Desktop Client Instructions:</p>
                        <p>1. Open Telegram Desktop on your computer.</p>
                        <p>
                          2. Enter phone: <strong className="font-mono text-ink">+{selectedPhone || "phone"}</strong>.
                        </p>
                        <p>3. Grab the login code from the left panel using <strong>Fetch Code</strong>.</p>
                      </div>
                    </div>
                  </div>
                )}

                {/* TAB 3: TELEGRAM WEB */}
                {viewMode === "web" && (
                  <div className="max-w-3xl space-y-4">
                    <div className="panel p-4 sm:p-5 border border-line bg-surface shadow-2xs space-y-4">
                      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                        <div>
                          <h3 className="text-base font-bold text-ink">
                            Official Telegram Web Client
                          </h3>
                          <p className="text-xs text-muted mt-1">
                            Open official Telegram Web in a dedicated frameless app window (Web A or Web K).
                          </p>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <Button
                            variant="primary"
                            onClick={() => launchWebClient("a")}
                            className="h-9 px-3.5"
                          >
                            <Icon.OpenExternal size={13} {...ICON} />
                            <span>Open Web A (Z Version)</span>
                          </Button>

                          <Button
                            variant="default"
                            onClick={() => launchWebClient("k")}
                            className="h-9 px-3"
                          >
                            <Icon.OpenExternal size={13} {...ICON} />
                            <span>Open Web K</span>
                          </Button>
                        </div>
                      </div>

                      <div className="rounded-lg border border-line bg-sunken/30 p-3.5 space-y-1.5 text-xs text-muted">
                        <p className="font-semibold text-ink">Web Login Helper:</p>
                        <p>
                          1. Click <strong>Open Web A</strong> above to launch the dedicated web window.
                        </p>
                        <p>
                          2. Paste phone: <strong className="font-mono text-ink">+{selectedPhone || "phone"}</strong>{" "}
                          {selectedPhone && <CopyButton value={`+${selectedPhone}`} size="sm" />}.
                        </p>
                        <p>3. Use <strong>Fetch Code</strong> on the left to copy the 5-digit verification code.</p>
                      </div>
                    </div>
                  </div>
                )}

                {/* TAB 4: TELEGRAM ANDROID SIMULATOR & APK */}
                {viewMode === "android" && (
                  <div className="space-y-4">
                    <div className="panel p-3.5 border border-line bg-surface shadow-2xs flex items-center justify-between gap-3 max-w-xl mx-auto">
                      <div>
                        <h4 className="text-xs font-bold text-ink">Official Telegram Android APK</h4>
                        <p className="text-2xs text-muted">
                          File: <code>Telegram.apk</code> ({softwares?.android.apk_size_mb ?? 78.9} MB)
                        </p>
                      </div>

                      <Button
                        size="sm"
                        variant="default"
                        loading={launchApkMutation.isPending}
                        onClick={() => launchApkMutation.mutate()}
                      >
                        <Icon.OpenExternal size={11} {...ICON} />
                        <span>Reveal APK in Explorer</span>
                      </Button>
                    </div>

                    {/* Smartphone Chassis Frame */}
                    <div className="w-full max-w-[400px] mx-auto rounded-[32px] border-[4px] border-line-strong bg-surface shadow-xl overflow-hidden ring-1 ring-black/10 flex flex-col">
                      {/* Phone Top Notch & Status Bar */}
                      <div className="bg-[#1f2937] text-white px-5 pt-2.5 pb-2 flex items-center justify-between text-2xs font-mono select-none">
                        <span>10:48</span>
                        <div className="h-3.5 w-16 rounded-full bg-black/40 flex items-center justify-center">
                          <span className="h-1.5 w-1.5 rounded-full bg-black/80" />
                        </div>
                        <div className="flex items-center gap-1">
                          <Icon.Zap size={10} {...ICON} />
                          <span>98%</span>
                        </div>
                      </div>

                      {/* Official Telegram Android App Bar */}
                      <div className="bg-[#2481cc] text-white px-3.5 py-2.5 flex items-center justify-between shadow-sm select-none">
                        <div className="flex items-center gap-2.5">
                          <Icon.Menu size={16} {...ICON} />
                          <h3 className="text-xs font-bold tracking-tight">Telegram</h3>
                        </div>

                        <div className="flex items-center gap-2.5">
                          <Icon.Search size={14} {...ICON} />
                          <Icon.More size={14} {...ICON} />
                        </div>
                      </div>

                      {/* Telegram Android Tab Folders */}
                      <div className="bg-[#2481cc] text-white/80 px-2 flex items-center justify-between text-2xs font-medium border-t border-white/10 select-none">
                        {(["all", "personal", "bots", "channels"] as const).map((tab) => (
                          <button
                            key={tab}
                            type="button"
                            onClick={() => setAndroidTab(tab)}
                            className={cx(
                              "flex-1 py-1.5 text-center capitalize transition-colors relative",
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
                      <div className="h-[380px] overflow-y-auto bg-surface divide-y divide-line/40">
                        {/* Telegram Official Service Chat (777000) */}
                        <div
                          onClick={() => setServiceMessageOpen(true)}
                          className="press flex items-start gap-2.5 p-2.5 bg-accent-soft/20 hover:bg-accent-soft/30 transition-colors cursor-pointer"
                        >
                          <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white shadow-xs">
                            <Icon.Send size={15} {...ICON} className="translate-x-0.5 -translate-y-0.5" />
                            <span className="absolute -top-0.5 -right-0.5 h-3 w-3 rounded-full bg-surface flex items-center justify-center">
                              <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />
                            </span>
                          </div>

                          <div className="flex-1 min-w-0">
                            <div className="flex items-center justify-between gap-1">
                              <p className="font-bold text-xs text-ink flex items-center gap-1 truncate">
                                <span>Telegram</span>
                                <Icon.Verify size={10} {...ICON} className="text-[#2481cc]" />
                              </p>
                              <span className="text-2xs font-mono text-accent font-semibold">Just now</span>
                            </div>

                            <p className="text-2xs text-muted font-mono mt-0.5 truncate">
                              {codeReader.code
                                ? `Login code: ${codeReader.code}. Do not give this code to anyone...`
                                : "Official Telegram service channel active."}
                            </p>
                          </div>

                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold">
                            1
                          </span>
                        </div>

                        {/* Conversations list */}
                        {filteredConversations.length > 0 ? (
                          filteredConversations.map((conv) => (
                            <div
                              key={conv.id}
                              className="press flex items-start gap-2.5 p-2.5 hover:bg-sunken transition-colors cursor-pointer"
                            >
                              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-sunken text-muted font-bold font-mono text-xs ring-1 ring-line">
                                {conv.title.charAt(0) || "T"}
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center justify-between gap-1">
                                  <p className="font-semibold text-xs text-ink truncate">{conv.title}</p>
                                  <span className="text-2xs text-faint">active</span>
                                </div>
                                <p className="text-2xs text-muted truncate">
                                  {conv.username ? `@${conv.username}` : conv.conversation_type}
                                </p>
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className="p-4 text-center text-xs text-muted space-y-1">
                            <p className="font-semibold text-ink">Service Channel Active</p>
                            <p className="text-2xs text-faint">
                              Telegram service channel ready for verification codes.
                            </p>
                          </div>
                        )}
                      </div>

                      {/* Android Bottom Bar */}
                      <div className="border-t border-line bg-surface p-2.5 flex items-center justify-between text-muted text-2xs font-mono">
                        <span>Connected: +{selectedPhone}</span>
                        <button
                          type="button"
                          onClick={() => launchWebClient("a")}
                          className="press h-8 w-8 rounded-full bg-[#2481cc] text-white flex items-center justify-center shadow hover:bg-[#1f73b6] transition-all"
                          title="Open Telegram Web"
                        >
                          <Icon.Pencil size={13} {...ICON} />
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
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
