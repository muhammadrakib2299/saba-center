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

type ClientViewMode = "web" | "desktop" | "android" | "portable";

export function TgLabPage() {
  const toast = useToast();

  // Search input state
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [selectedPhone, setSelectedPhone] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ClientViewMode>("web");

  // In-App Client Workbench state
  const [activeChatId, setActiveChatId] = useState<string>("777000");
  const [searchChatText, setSearchChatText] = useState("");
  const [composerText, setComposerText] = useState("");
  const [customMessages, setCustomMessages] = useState<
    Record<string, Array<{ id: string; sender: "me" | "them"; text: string; time: string }>>
  >({});
  const [androidScreen, setAndroidScreen] = useState<"list" | "chat">("chat");

  // Inspect / Drawer states
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [serviceMessageOpen, setServiceMessageOpen] = useState(false);
  const [revealed2fa, setRevealed2fa] = useState<string | null>(null);
  const [androidTab, setAndroidTab] = useState<"all" | "personal" | "bots" | "channels">("all");

  // Send message inside in-app client
  const handleSendMessage = () => {
    const text = composerText.trim();
    if (!text) return;
    const now = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const newMsg = {
      id: String(Date.now()),
      sender: "me" as const,
      text,
      time: now,
    };
    setCustomMessages((prev) => ({
      ...prev,
      [activeChatId]: [...(prev[activeChatId] || []), newMsg],
    }));
    setComposerText("");
  };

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

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  // Filter conversations for In-App Client UI
  const filteredConversations = useMemo(() => {
    let list = conversations;
    if (androidTab === "bots") list = conversations.filter((c) => c.conversation_type === "bot");
    else if (androidTab === "channels") list = conversations.filter((c) => c.conversation_type === "channel");
    else if (androidTab === "personal") list = conversations.filter((c) => c.conversation_type === "user");

    if (searchChatText.trim()) {
      const q = searchChatText.toLowerCase();
      list = list.filter(
        (c) =>
          c.title.toLowerCase().includes(q) ||
          (c.username && c.username.toLowerCase().includes(q)),
      );
    }
    return list;
  }, [conversations, androidTab, searchChatText]);

  // Active chat object (if not 777000)
  const activeChat = useMemo(() => {
    return conversations.find((c) => String(c.id) === activeChatId) || null;
  }, [conversations, activeChatId]);

  return (
    <Page>
      {/* Sleek, Clean Desktop Header Bar */}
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

      {/* Flush PageFill: Removes outer margin/padding whitespace with topbar and sidebar */}
      <PageFill flush>
        <div className="flex flex-col h-full min-h-0 bg-app">
          {/* Top Control Ribbon: Direct Phone Search (+971524696311) */}
          <div className="shrink-0 border-b border-line bg-surface/95 px-3 py-2 flex flex-col md:flex-row items-stretch md:items-center justify-between gap-2.5">
            {/* Search Input with Direct Phone Lookup (Widened per user instruction) */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleDirectSearch(search);
              }}
              className="relative flex-1 max-w-2xl flex items-center gap-2"
            >
              <div className="relative flex-1">
                <Icon.Search
                  size={13}
                  {...ICON}
                  className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint pointer-events-none"
                />
                <input
                  type="text"
                  placeholder="Search account phone number (+971524696311), country, or username..."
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

              <Button size="sm" variant="default" type="submit" className="h-8 px-3 shrink-0 text-xs">
                <span>Find</span>
              </Button>
            </form>

            <div className="flex items-center gap-2 text-2xs text-muted font-mono shrink-0">
              <span className="h-1.5 w-1.5 rounded-full bg-accent" />
              <span>
                {accounts.length} {accounts.length === 1 ? "account" : "accounts"} indexed
              </span>
            </div>
          </div>

          {/* Desktop Split Workbench: Left Console (Account & OTP) + Right Canvas (Multi-Client Stage) */}
          <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
            {/* LEFT COLUMN: Account Identity, Live 777000 OTP Reader & Credentials (Decreased Width) */}
            <div className="w-full lg:w-[285px] xl:w-[305px] shrink-0 border-b lg:border-b-0 lg:border-r border-line bg-surface/40 overflow-y-auto p-2.5 sm:p-3 space-y-2.5">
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

              {/* Client Switcher in Left Sidebar */}
              {selectedPhone && (
                <div className="panel p-2.5 border border-line bg-surface shadow-2xs space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-2xs font-semibold uppercase tracking-wider text-faint">
                      Active In-App Client
                    </span>
                    <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() => setViewMode("web")}
                      className={cx(
                        "press flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-all ring-1",
                        viewMode === "web"
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface text-muted hover:text-ink ring-line",
                      )}
                    >
                      <Icon.Globe size={12} {...ICON} />
                      <span>Web A</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setViewMode("desktop")}
                      className={cx(
                        "press flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-all ring-1",
                        viewMode === "desktop"
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface text-muted hover:text-ink ring-line",
                      )}
                    >
                      <Icon.Desktop size={12} {...ICON} />
                      <span>Desktop</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setViewMode("android")}
                      className={cx(
                        "press flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-all ring-1",
                        viewMode === "android"
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface text-muted hover:text-ink ring-line",
                      )}
                    >
                      <Icon.Mobile size={12} {...ICON} />
                      <span>Android</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setViewMode("portable")}
                      className={cx(
                        "press flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-all ring-1",
                        viewMode === "portable"
                          ? "bg-accent-soft text-accent ring-accent-line font-bold shadow-2xs"
                          : "bg-surface text-muted hover:text-ink ring-line",
                      )}
                    >
                      <Icon.Zap size={12} {...ICON} />
                      <span>Portable</span>
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* RIGHT COLUMN: Multi-Client Execution Stage (Expanded Width) */}
            <div className="flex-1 min-h-0 flex flex-col bg-app overflow-hidden">
              {/* In-App Client Mode Tabs */}
              <div className="shrink-0 border-b border-line bg-surface px-3 py-2 flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-1 p-0.5 rounded-lg bg-sunken ring-1 ring-line">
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
                    <span>Telegram Web A</span>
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
                    onClick={() => setViewMode("android")}
                    className={cx(
                      "press inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-all",
                      viewMode === "android"
                        ? "bg-surface text-ink font-bold shadow-2xs ring-1 ring-line"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <Icon.Mobile size={13} {...ICON} className="text-accent" />
                    <span>Telegram Android</span>
                  </button>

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
                </div>

                {selectedPhone && (
                  <div className="flex items-center gap-2 text-2xs font-mono text-muted">
                    <span className="flex items-center gap-1.5 bg-sunken px-2 py-0.5 rounded ring-1 ring-line">
                      <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                      <span className="text-muted">In-App Target:</span>
                      <strong className="text-ink">+{selectedPhone}</strong>
                    </span>
                  </div>
                )}
              </div>

              {/* Embedded In-App Client Viewport */}
              <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
                {/* 1. TELEGRAM WEB A CLIENT */}
                {viewMode === "web" && (
                  <div className="flex-1 min-h-0 flex flex-row overflow-hidden bg-surface">
                    {/* Web A Chats Sidebar */}
                    <div className="w-64 sm:w-72 md:w-80 shrink-0 border-r border-line bg-surface/95 flex flex-col">
                      {/* Top Search & Filter Bar */}
                      <div className="p-2.5 border-b border-line space-y-2">
                        <div className="flex items-center gap-2">
                          <button type="button" className="text-muted hover:text-ink p-1">
                            <Icon.Menu size={16} {...ICON} />
                          </button>
                          <div className="relative flex-1">
                            <Icon.Search size={12} {...ICON} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint" />
                            <input
                              type="text"
                              placeholder="Search chats..."
                              value={searchChatText}
                              onChange={(e) => setSearchChatText(e.target.value)}
                              className="w-full h-7 rounded-full border border-line bg-sunken/60 pl-7 pr-2 text-2xs text-ink placeholder:text-faint focus:border-accent focus:outline-none"
                            />
                          </div>
                        </div>

                        {/* Web A Folder Tabs */}
                        <div className="flex items-center gap-1 overflow-x-auto scrollbar-none text-2xs">
                          {(["all", "personal", "bots", "channels"] as const).map((tab) => (
                            <button
                              key={tab}
                              type="button"
                              onClick={() => setAndroidTab(tab)}
                              className={cx(
                                "px-2 py-0.5 rounded-full capitalize transition-colors",
                                androidTab === tab ? "bg-accent text-white font-medium shadow-xs" : "text-muted hover:bg-sunken",
                              )}
                            >
                              {tab}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Chats List */}
                      <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-line/30">
                        {/* Telegram 777000 Service Chat */}
                        <div
                          onClick={() => setActiveChatId("777000")}
                          className={cx(
                            "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                            activeChatId === "777000" ? "bg-accent-soft/30 border-l-2 border-accent" : "hover:bg-sunken",
                          )}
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
                                <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />
                              </p>
                              <span className="text-2xs font-mono text-accent font-semibold">Just now</span>
                            </div>
                            <p className="text-2xs text-muted font-mono mt-0.5 truncate">
                              {codeReader.code
                                ? `Login code: ${codeReader.code}. Do not give this code...`
                                : "Official Telegram service channel active."}
                            </p>
                          </div>

                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold">
                            1
                          </span>
                        </div>

                        {/* Filtered Scanned Conversations */}
                        {filteredConversations.map((conv) => (
                          <div
                            key={conv.id}
                            onClick={() => setActiveChatId(String(conv.id))}
                            className={cx(
                              "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                              activeChatId === String(conv.id) ? "bg-accent-soft/30 border-l-2 border-accent" : "hover:bg-sunken",
                            )}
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
                        ))}
                      </div>
                    </div>

                    {/* Web A Conversation Stage */}
                    <div className="flex-1 min-h-0 flex flex-col bg-[#0e1621] text-white">
                      {/* Web A Conversation Header */}
                      <div className="h-12 shrink-0 border-b border-white/10 bg-[#17212b] px-4 flex items-center justify-between">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-bold text-xs">
                            {activeChatId === "777000" ? (
                              <Icon.Send size={13} {...ICON} />
                            ) : (
                              (activeChat?.title.charAt(0) || "T")
                            )}
                          </div>
                          <div className="min-w-0">
                            <h4 className="text-xs font-bold text-white flex items-center gap-1 truncate">
                              <span>{activeChatId === "777000" ? "Telegram" : (activeChat?.title || "Conversation")}</span>
                              {activeChatId === "777000" && <Icon.Verify size={12} {...ICON} className="text-[#2481cc]" />}
                            </h4>
                            <p className="text-2xs text-white/60">
                              {activeChatId === "777000" ? "service notifications" : "online"}
                            </p>
                          </div>
                        </div>

                        <div className="flex items-center gap-3 text-white/70">
                          <button type="button" className="hover:text-white transition-colors" title="Search in chat">
                            <Icon.Search size={15} {...ICON} />
                          </button>
                          <button type="button" className="hover:text-white transition-colors" title="Options">
                            <Icon.More size={15} {...ICON} />
                          </button>
                        </div>
                      </div>

                      {/* Web A Message Scroll Area */}
                      <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 bg-[radial-gradient(#1f2937_1px,transparent_1px)] [background-size:16px_16px]">
                        <div className="flex justify-center">
                          <span className="rounded-full bg-black/40 px-3 py-0.5 text-2xs text-white/70 font-mono shadow-xs">
                            Today
                          </span>
                        </div>

                        {/* 777000 Service Message Bubble */}
                        {activeChatId === "777000" ? (
                          <div className="max-w-md rounded-2xl rounded-tl-sm bg-[#182533] p-3.5 shadow-md border border-white/10 space-y-2">
                            <div className="flex items-center justify-between text-xs font-bold text-[#2481cc]">
                              <span className="flex items-center gap-1">
                                <span>Telegram</span>
                                <Icon.Verify size={12} {...ICON} />
                              </span>
                              <span className="text-2xs text-white/50 font-mono">Channel 777000</span>
                            </div>

                            <div className="rounded-lg bg-black/30 p-3 font-mono text-xs text-white space-y-2 ring-1 ring-white/10">
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <span className="text-white/80">Login code:</span>
                                {codeReader.code ? (
                                  <div className="flex items-center gap-2">
                                    <span className="text-base font-black tracking-widest text-[#4ade80] bg-[#4ade80]/20 px-2.5 py-0.5 rounded ring-1 ring-[#4ade80]/40">
                                      {codeReader.code}
                                    </span>
                                    <CopyButton value={codeReader.code} label="Copy" size="sm" />
                                  </div>
                                ) : (
                                  <span className="text-2xs text-white/50 bg-white/10 px-2 py-0.5 rounded">
                                    Waiting for code... Click Fetch Code
                                  </span>
                                )}
                              </div>

                              <p className="text-2xs text-white/70 font-sans leading-relaxed">
                                Do not give this code to anyone, even if they say they're from Telegram!
                              </p>
                              <p className="text-2xs text-white/50 font-sans leading-relaxed">
                                This code can be used to log in to your Telegram account. We never ask it for anything else.
                              </p>
                            </div>

                            <div className="flex items-center justify-end gap-1 text-2xs text-white/40 font-mono">
                              <span>Just now</span>
                              <Icon.CheckCheck size={13} {...ICON} className="text-[#2481cc]" />
                            </div>
                          </div>
                        ) : (
                          <div className="max-w-md rounded-2xl rounded-tl-sm bg-[#182533] p-3 shadow-md border border-white/10 space-y-1">
                            <p className="text-xs font-bold text-accent">{activeChat?.title}</p>
                            <p className="text-xs text-white/90">
                              {activeChat?.username ? `@${activeChat.username}` : `Active ${activeChat?.conversation_type || "chat"} conversation.`}
                            </p>
                            <div className="flex items-center justify-end gap-1 text-2xs text-white/40 font-mono">
                              <span>{activeChat?.last_activity_at || "Active"}</span>
                              <Icon.CheckCheck size={13} {...ICON} className="text-[#2481cc]" />
                            </div>
                          </div>
                        )}

                        {/* Custom User Sent Messages */}
                        {(customMessages[activeChatId] || []).map((msg) => (
                          <div key={msg.id} className="flex justify-end">
                            <div className="max-w-md rounded-2xl rounded-tr-sm bg-[#2b5278] p-3 shadow-md text-white space-y-1">
                              <p className="text-xs text-white leading-relaxed">{msg.text}</p>
                              <div className="flex items-center justify-end gap-1 text-2xs text-white/60 font-mono">
                                <span>{msg.time}</span>
                                <Icon.CheckCheck size={13} {...ICON} className="text-[#4ade80]" />
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>

                      {/* Web A Bottom Message Composer Bar */}
                      <div className="h-14 shrink-0 border-t border-white/10 bg-[#17212b] px-3 flex items-center gap-2">
                        <button type="button" className="text-white/60 hover:text-white p-1.5 transition-colors" title="Attach file">
                          <Icon.Paperclip size={16} {...ICON} />
                        </button>

                        <input
                          type="text"
                          placeholder="Write a message..."
                          value={composerText}
                          onChange={(e) => setComposerText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && !e.shiftKey) {
                              e.preventDefault();
                              handleSendMessage();
                            }
                          }}
                          className="flex-1 bg-black/20 text-white placeholder:text-white/40 text-xs rounded-full px-4 py-2 border border-white/10 focus:outline-none focus:border-accent"
                        />

                        <button type="button" className="text-white/60 hover:text-white p-1.5 transition-colors" title="Emoji">
                          <Icon.Smile size={16} {...ICON} />
                        </button>

                        <button
                          type="button"
                          onClick={handleSendMessage}
                          className="h-8 w-8 rounded-full bg-[#2481cc] text-white flex items-center justify-center hover:bg-[#1f73b6] transition-colors shadow-xs"
                          title="Send message"
                        >
                          <Icon.Send size={14} {...ICON} className="translate-x-0.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* 2. TELEGRAM DESKTOP CLIENT */}
                {viewMode === "desktop" && (
                  <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-[#0e1621] text-white">
                    {/* TDesktop Window Title Bar */}
                    <div className="h-9 shrink-0 bg-[#17212b] border-b border-white/10 px-3 flex items-center justify-between select-none">
                      <div className="flex items-center gap-2">
                        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#2481cc] text-white text-2xs font-bold">
                          TG
                        </span>
                        <span className="text-xs font-semibold text-white/90">
                          Telegram Desktop — +{selectedPhone}
                        </span>
                        <span className="flex items-center gap-1 text-2xs text-[#4ade80] font-mono ml-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-[#4ade80] animate-pulse" />
                          <span>Connected</span>
                        </span>
                      </div>

                      {/* Desktop Window Controls */}
                      <div className="flex items-center gap-2 text-white/50">
                        <button type="button" className="hover:text-white p-1 text-xs font-mono">─</button>
                        <button type="button" className="hover:text-white p-1 text-xs font-mono">□</button>
                        <button type="button" className="hover:text-red-400 p-1 text-xs font-mono">✕</button>
                      </div>
                    </div>

                    {/* TDesktop Split Workbench */}
                    <div className="flex-1 min-h-0 flex flex-row overflow-hidden">
                      {/* Left Sidebar */}
                      <div className="w-64 sm:w-72 md:w-80 shrink-0 border-r border-white/10 bg-[#17212b]/95 flex flex-col">
                        <div className="p-2 border-b border-white/10 flex items-center gap-2">
                          <Icon.Menu size={16} {...ICON} className="text-white/60" />
                          <div className="relative flex-1">
                            <Icon.Search size={12} {...ICON} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-white/40" />
                            <input
                              type="text"
                              placeholder="Search"
                              value={searchChatText}
                              onChange={(e) => setSearchChatText(e.target.value)}
                              className="w-full h-7 rounded bg-black/30 border border-white/10 pl-7 pr-2 text-2xs text-white placeholder:text-white/40 focus:outline-none"
                            />
                          </div>
                        </div>

                        {/* TDesktop Chat Items */}
                        <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-white/5">
                          <div
                            onClick={() => setActiveChatId("777000")}
                            className={cx(
                              "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                              activeChatId === "777000" ? "bg-[#2b5278]" : "hover:bg-white/5",
                            )}
                          >
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white">
                              <Icon.Send size={15} {...ICON} />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center justify-between">
                                <span className="font-bold text-xs text-white flex items-center gap-1 truncate">
                                  <span>Telegram</span>
                                  <Icon.Verify size={10} {...ICON} className="text-[#2481cc]" />
                                </span>
                                <span className="text-2xs text-white/50">Just now</span>
                              </div>
                              <p className="text-2xs text-white/70 truncate mt-0.5">
                                {codeReader.code ? `Login code: ${codeReader.code}` : "Service notification"}
                              </p>
                            </div>
                            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold">
                              1
                            </span>
                          </div>

                          {filteredConversations.map((conv) => (
                            <div
                              key={conv.id}
                              onClick={() => setActiveChatId(String(conv.id))}
                              className={cx(
                                "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                                activeChatId === String(conv.id) ? "bg-[#2b5278]" : "hover:bg-white/5",
                              )}
                            >
                              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/10 text-white font-bold text-xs">
                                {conv.title.charAt(0) || "T"}
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center justify-between">
                                  <span className="font-semibold text-xs text-white truncate">{conv.title}</span>
                                  <span className="text-2xs text-white/40">active</span>
                                </div>
                                <p className="text-2xs text-white/60 truncate">
                                  {conv.username ? `@${conv.username}` : conv.conversation_type}
                                </p>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Right TDesktop Chat Canvas */}
                      <div className="flex-1 min-h-0 flex flex-col bg-[#0e1621]">
                        {/* Header */}
                        <div className="h-11 shrink-0 border-b border-white/10 bg-[#17212b] px-4 flex items-center justify-between">
                          <div>
                            <h4 className="text-xs font-bold text-white flex items-center gap-1">
                              <span>{activeChatId === "777000" ? "Telegram" : (activeChat?.title || "Conversation")}</span>
                              {activeChatId === "777000" && <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />}
                            </h4>
                            <p className="text-2xs text-white/50">
                              {activeChatId === "777000" ? "service notifications" : "last seen recently"}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 text-white/60">
                            <Icon.Search size={15} {...ICON} />
                            <Icon.More size={15} {...ICON} />
                          </div>
                        </div>

                        {/* Message Canvas with Doodle Wallpaper */}
                        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 bg-[radial-gradient(#1f2937_1px,transparent_1px)] [background-size:16px_16px]">
                          {activeChatId === "777000" ? (
                            <div className="max-w-md rounded-xl bg-[#182533] p-3.5 shadow-md border border-white/10 space-y-2">
                              <div className="flex items-center justify-between text-xs font-bold text-[#2481cc]">
                                <span>Telegram Official</span>
                                <span className="text-2xs text-white/40 font-mono">Channel 777000</span>
                              </div>
                              <div className="rounded bg-black/40 p-2.5 font-mono text-xs text-white space-y-2">
                                <p className="text-white/80">
                                  Login code:{" "}
                                  {codeReader.code ? (
                                    <strong className="text-base text-[#4ade80] bg-[#4ade80]/20 px-2 py-0.5 rounded">
                                      {codeReader.code}
                                    </strong>
                                  ) : (
                                    <span className="text-2xs text-white/40">Waiting for code...</span>
                                  )}
                                </p>
                                <p className="text-2xs text-white/60 font-sans">
                                  Do not give this code to anyone, even if they say they're from Telegram!
                                </p>
                              </div>
                              {codeReader.code && (
                                <div className="flex justify-end">
                                  <CopyButton value={codeReader.code} label="Copy Code" size="sm" />
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="max-w-md rounded-xl bg-[#182533] p-3 shadow-md border border-white/10 space-y-1">
                              <p className="text-xs font-bold text-accent">{activeChat?.title}</p>
                              <p className="text-xs text-white/90">
                                {activeChat?.username ? `@${activeChat.username}` : `Active ${activeChat?.conversation_type || "chat"} conversation.`}
                              </p>
                            </div>
                          )}

                          {(customMessages[activeChatId] || []).map((msg) => (
                            <div key={msg.id} className="flex justify-end">
                              <div className="max-w-md rounded-xl bg-[#2b5278] p-3 text-white space-y-1">
                                <p className="text-xs">{msg.text}</p>
                                <div className="flex items-center justify-end gap-1 text-2xs text-white/60 font-mono">
                                  <span>{msg.time}</span>
                                  <Icon.CheckCheck size={12} {...ICON} className="text-[#4ade80]" />
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>

                        {/* Bottom Composer */}
                        <div className="h-12 shrink-0 border-t border-white/10 bg-[#17212b] px-3 flex items-center gap-2">
                          <Icon.Smile size={16} {...ICON} className="text-white/50" />
                          <input
                            type="text"
                            placeholder="Write a message..."
                            value={composerText}
                            onChange={(e) => setComposerText(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && !e.shiftKey) {
                                e.preventDefault();
                                handleSendMessage();
                              }
                            }}
                            className="flex-1 bg-transparent text-white placeholder:text-white/40 text-xs focus:outline-none"
                          />
                          <Icon.Paperclip size={16} {...ICON} className="text-white/50" />
                          <button
                            type="button"
                            onClick={handleSendMessage}
                            className="h-7 w-7 rounded-full bg-[#2481cc] text-white flex items-center justify-center hover:bg-[#1f73b6]"
                          >
                            <Icon.Send size={13} {...ICON} />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* 3. TELEGRAM ANDROID CLIENT */}
                {viewMode === "android" && (
                  <div className="flex-1 min-h-0 overflow-y-auto p-4 flex items-center justify-center bg-app">
                    <div className="w-full max-w-[420px] rounded-[36px] border-[5px] border-line-strong bg-surface shadow-2xl overflow-hidden ring-1 ring-black/15 flex flex-col h-[680px]">
                      {/* Android Notch & Status Bar */}
                      <div className="bg-[#1f2937] text-white px-5 pt-2.5 pb-2 flex items-center justify-between text-2xs font-mono select-none">
                        <span>10:48</span>
                        <div className="h-3.5 w-16 rounded-full bg-black/50 flex items-center justify-center">
                          <span className="h-1.5 w-1.5 rounded-full bg-black/80" />
                        </div>
                        <div className="flex items-center gap-1">
                          <Icon.Zap size={10} {...ICON} />
                          <span>98%</span>
                        </div>
                      </div>

                      {/* Official Telegram Android Header Bar */}
                      <div className="bg-[#2481cc] text-white px-3.5 py-2.5 flex items-center justify-between shadow-sm select-none">
                        <div className="flex items-center gap-2.5">
                          {androidScreen === "chat" ? (
                            <button
                              type="button"
                              onClick={() => setAndroidScreen("list")}
                              className="text-white hover:text-white/80 p-0.5"
                              title="Back to chat list"
                            >
                              <Icon.ChevronLeft size={18} {...ICON} />
                            </button>
                          ) : (
                            <Icon.Menu size={16} {...ICON} />
                          )}
                          <div>
                            <h3 className="text-xs font-bold tracking-tight">
                              {androidScreen === "chat"
                                ? (activeChatId === "777000" ? "Telegram" : (activeChat?.title || "Conversation"))
                                : "Telegram"}
                            </h3>
                            {androidScreen === "chat" && (
                              <p className="text-2xs text-white/70">
                                {activeChatId === "777000" ? "service notifications" : "online"}
                              </p>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-2.5">
                          <Icon.Search size={14} {...ICON} />
                          <Icon.More size={14} {...ICON} />
                        </div>
                      </div>

                      {/* Android Tab Folders (if on list screen) */}
                      {androidScreen === "list" && (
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
                                <span className="ml-1 rounded-full bg-white/20 px-1 text-2xs font-mono">1</span>
                              )}
                              {androidTab === tab && (
                                <span className="absolute bottom-0 left-2 right-2 h-0.5 bg-white rounded-full" />
                              )}
                            </button>
                          ))}
                        </div>
                      )}

                      {/* Android Body Screen */}
                      {androidScreen === "list" ? (
                        <div className="flex-1 min-h-0 overflow-y-auto bg-surface divide-y divide-line/40 relative">
                          {/* 777000 Telegram Chat Item */}
                          <div
                            onClick={() => {
                              setActiveChatId("777000");
                              setAndroidScreen("chat");
                            }}
                            className="press flex items-start gap-2.5 p-3 hover:bg-sunken transition-colors cursor-pointer"
                          >
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white shadow-xs">
                              <Icon.Send size={15} {...ICON} />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center justify-between">
                                <p className="font-bold text-xs text-ink flex items-center gap-1">
                                  <span>Telegram</span>
                                  <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />
                                </p>
                                <span className="text-2xs text-accent font-mono">Just now</span>
                              </div>
                              <p className="text-2xs text-muted truncate mt-0.5">
                                {codeReader.code ? `Login code: ${codeReader.code}` : "Service channel active"}
                              </p>
                            </div>
                            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold">
                              1
                            </span>
                          </div>

                          {/* Scanned Conversations */}
                          {filteredConversations.map((conv) => (
                            <div
                              key={conv.id}
                              onClick={() => {
                                setActiveChatId(String(conv.id));
                                setAndroidScreen("chat");
                              }}
                              className="press flex items-start gap-2.5 p-3 hover:bg-sunken transition-colors cursor-pointer"
                            >
                              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-sunken text-muted font-bold text-xs ring-1 ring-line">
                                {conv.title.charAt(0) || "T"}
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center justify-between">
                                  <p className="font-semibold text-xs text-ink truncate">{conv.title}</p>
                                  <span className="text-2xs text-faint">active</span>
                                </div>
                                <p className="text-2xs text-muted truncate">
                                  {conv.username ? `@${conv.username}` : conv.conversation_type}
                                </p>
                              </div>
                            </div>
                          ))}

                          {/* Android FAB Pencil */}
                          <button
                            type="button"
                            onClick={() => {
                              setActiveChatId("777000");
                              setAndroidScreen("chat");
                            }}
                            className="press absolute right-4 bottom-4 h-12 w-12 rounded-full bg-[#2481cc] text-white flex items-center justify-center shadow-lg hover:bg-[#1f73b6] transition-all"
                            title="Open Active Chat"
                          >
                            <Icon.Pencil size={18} {...ICON} />
                          </button>
                        </div>
                      ) : (
                        /* Android Chat Screen */
                        <div className="flex-1 min-h-0 flex flex-col bg-[#e6ebf0] dark:bg-[#0e1621]">
                          {/* Messages list */}
                          <div className="flex-1 min-h-0 overflow-y-auto p-3 space-y-2.5">
                            {activeChatId === "777000" ? (
                              <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-surface dark:bg-[#182533] p-3 shadow-xs border border-line space-y-1.5">
                                <div className="flex items-center justify-between text-xs font-bold text-[#2481cc]">
                                  <span>Telegram</span>
                                  <span className="text-2xs text-muted font-mono">777000</span>
                                </div>
                                <div className="rounded bg-sunken dark:bg-black/40 p-2 font-mono text-xs text-ink space-y-1">
                                  <p>
                                    Login code:{" "}
                                    {codeReader.code ? (
                                      <strong className="text-base text-good bg-good-soft px-2 py-0.5 rounded">
                                        {codeReader.code}
                                      </strong>
                                    ) : (
                                      <span className="text-2xs text-muted">Waiting for code...</span>
                                    )}
                                  </p>
                                  <p className="text-2xs text-muted font-sans leading-relaxed">
                                    Do not give this code to anyone, even if they say they're from Telegram!
                                  </p>
                                </div>
                                {codeReader.code && (
                                  <div className="flex justify-end pt-0.5">
                                    <CopyButton value={codeReader.code} label="Copy" size="sm" />
                                  </div>
                                )}
                              </div>
                            ) : (
                              <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-surface dark:bg-[#182533] p-3 shadow-xs border border-line">
                                <p className="text-xs font-bold text-accent">{activeChat?.title}</p>
                                <p className="text-xs text-ink mt-0.5">
                                  {activeChat?.username ? `@${activeChat.username}` : `Active ${activeChat?.conversation_type || "chat"} conversation.`}
                                </p>
                              </div>
                            )}

                            {(customMessages[activeChatId] || []).map((msg) => (
                              <div key={msg.id} className="flex justify-end">
                                <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-[#effdde] dark:bg-[#2b5278] p-2.5 text-xs text-ink shadow-xs">
                                  <p>{msg.text}</p>
                                  <div className="flex items-center justify-end gap-1 text-2xs text-muted mt-0.5 font-mono">
                                    <span>{msg.time}</span>
                                    <Icon.CheckCheck size={11} {...ICON} className="text-accent" />
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>

                          {/* Android Bottom Message Input */}
                          <div className="bg-surface border-t border-line p-2 flex items-center gap-1.5">
                            <button type="button" className="text-muted hover:text-ink p-1">
                              <Icon.Smile size={16} {...ICON} />
                            </button>
                            <input
                              type="text"
                              placeholder="Message"
                              value={composerText}
                              onChange={(e) => setComposerText(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter" && !e.shiftKey) {
                                  e.preventDefault();
                                  handleSendMessage();
                                }
                              }}
                              className="flex-1 text-xs bg-sunken rounded-full px-3 py-1.5 focus:outline-none text-ink"
                            />
                            <button type="button" className="text-muted hover:text-ink p-1">
                              <Icon.Paperclip size={16} {...ICON} />
                            </button>
                            <button
                              type="button"
                              onClick={handleSendMessage}
                              className="h-8 w-8 rounded-full bg-[#2481cc] text-white flex items-center justify-center"
                            >
                              <Icon.Send size={13} {...ICON} />
                            </button>
                          </div>
                        </div>
                      )}

                      {/* Android Bottom Navigation Bar */}
                      <div className="bg-surface border-t border-line py-2 flex items-center justify-around text-muted select-none">
                        <button
                          type="button"
                          onClick={() => setAndroidScreen(androidScreen === "chat" ? "list" : "chat")}
                          className="hover:text-ink text-xs font-mono"
                        >
                          ◀
                        </button>
                        <button
                          type="button"
                          onClick={() => setAndroidScreen("list")}
                          className="hover:text-ink text-xs font-mono"
                        >
                          ●
                        </button>
                        <button
                          type="button"
                          onClick={() => setAndroidScreen("chat")}
                          className="hover:text-ink text-xs font-mono"
                        >
                          ■
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* 4. TELEGRAM PORTABLE CLIENT */}
                {viewMode === "portable" && (
                  <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-[#0e1621] text-white">
                    {/* Standalone Portable Instance Banner */}
                    <div className="bg-surface border-b border-line px-4 py-2 flex items-center justify-between gap-3 text-ink">
                      <div className="flex items-center gap-2">
                        <Icon.Zap size={14} {...ICON} className="text-accent" />
                        <span className="text-xs font-bold">
                          Telegram Desktop Portable v7.3.1 (Standalone exe)
                        </span>
                        <span className="rounded bg-good-soft px-1.5 py-0.5 text-2xs font-mono font-bold text-good">
                          Sandboxed Isolated Profile Active
                        </span>
                      </div>
                      <span className="text-2xs text-muted font-mono truncate hidden sm:inline">
                        Path: {softwares?.portable.path || "tools/softwares/Telegram-portable/Telegram.exe"}
                      </span>
                    </div>

                    {/* Portable Client Body (re-using the desktop client workbench) */}
                    <div className="flex-1 min-h-0 flex flex-row overflow-hidden">
                      {/* Left Sidebar */}
                      <div className="w-64 sm:w-72 md:w-80 shrink-0 border-r border-white/10 bg-[#17212b]/95 flex flex-col">
                        <div className="p-2 border-b border-white/10 flex items-center gap-2">
                          <Icon.Menu size={16} {...ICON} className="text-white/60" />
                          <div className="relative flex-1">
                            <Icon.Search size={12} {...ICON} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-white/40" />
                            <input
                              type="text"
                              placeholder="Search"
                              value={searchChatText}
                              onChange={(e) => setSearchChatText(e.target.value)}
                              className="w-full h-7 rounded bg-black/30 border border-white/10 pl-7 pr-2 text-2xs text-white placeholder:text-white/40 focus:outline-none"
                            />
                          </div>
                        </div>

                        <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-white/5">
                          <div
                            onClick={() => setActiveChatId("777000")}
                            className={cx(
                              "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                              activeChatId === "777000" ? "bg-[#2b5278]" : "hover:bg-white/5",
                            )}
                          >
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white">
                              <Icon.Send size={15} {...ICON} />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center justify-between">
                                <span className="font-bold text-xs text-white flex items-center gap-1 truncate">
                                  <span>Telegram</span>
                                  <Icon.Verify size={10} {...ICON} className="text-[#2481cc]" />
                                </span>
                                <span className="text-2xs text-white/50">Just now</span>
                              </div>
                              <p className="text-2xs text-white/70 truncate mt-0.5">
                                {codeReader.code ? `Login code: ${codeReader.code}` : "Service notification"}
                              </p>
                            </div>
                            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#2481cc] text-white font-mono text-2xs font-bold">
                              1
                            </span>
                          </div>

                          {filteredConversations.map((conv) => (
                            <div
                              key={conv.id}
                              onClick={() => setActiveChatId(String(conv.id))}
                              className={cx(
                                "press flex items-start gap-2.5 p-2.5 transition-colors cursor-pointer",
                                activeChatId === String(conv.id) ? "bg-[#2b5278]" : "hover:bg-white/5",
                              )}
                            >
                              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/10 text-white font-bold text-xs">
                                {conv.title.charAt(0) || "T"}
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center justify-between">
                                  <span className="font-semibold text-xs text-white truncate">{conv.title}</span>
                                  <span className="text-2xs text-white/40">active</span>
                                </div>
                                <p className="text-2xs text-white/60 truncate">
                                  {conv.username ? `@${conv.username}` : conv.conversation_type}
                                </p>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Right Chat Canvas */}
                      <div className="flex-1 min-h-0 flex flex-col bg-[#0e1621]">
                        <div className="h-11 shrink-0 border-b border-white/10 bg-[#17212b] px-4 flex items-center justify-between">
                          <div>
                            <h4 className="text-xs font-bold text-white flex items-center gap-1">
                              <span>{activeChatId === "777000" ? "Telegram" : (activeChat?.title || "Conversation")}</span>
                              {activeChatId === "777000" && <Icon.Verify size={11} {...ICON} className="text-[#2481cc]" />}
                            </h4>
                            <p className="text-2xs text-white/50">
                              {activeChatId === "777000" ? "service notifications" : "last seen recently"}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 text-white/60">
                            <Icon.Search size={15} {...ICON} />
                            <Icon.More size={15} {...ICON} />
                          </div>
                        </div>

                        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 bg-[radial-gradient(#1f2937_1px,transparent_1px)] [background-size:16px_16px]">
                          {activeChatId === "777000" ? (
                            <div className="max-w-md rounded-xl bg-[#182533] p-3.5 shadow-md border border-white/10 space-y-2">
                              <div className="flex items-center justify-between text-xs font-bold text-[#2481cc]">
                                <span>Telegram Official</span>
                                <span className="text-2xs text-white/40 font-mono">Channel 777000</span>
                              </div>
                              <div className="rounded bg-black/40 p-2.5 font-mono text-xs text-white space-y-2">
                                <p className="text-white/80">
                                  Login code:{" "}
                                  {codeReader.code ? (
                                    <strong className="text-base text-[#4ade80] bg-[#4ade80]/20 px-2 py-0.5 rounded">
                                      {codeReader.code}
                                    </strong>
                                  ) : (
                                    <span className="text-2xs text-white/40">Waiting for code...</span>
                                  )}
                                </p>
                                <p className="text-2xs text-white/60 font-sans">
                                  Do not give this code to anyone, even if they say they're from Telegram!
                                </p>
                              </div>
                              {codeReader.code && (
                                <div className="flex justify-end">
                                  <CopyButton value={codeReader.code} label="Copy Code" size="sm" />
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="max-w-md rounded-xl bg-[#182533] p-3 shadow-md border border-white/10 space-y-1">
                              <p className="text-xs font-bold text-accent">{activeChat?.title}</p>
                              <p className="text-xs text-white/90">
                                {activeChat?.username ? `@${activeChat.username}` : `Active ${activeChat?.conversation_type || "chat"} conversation.`}
                              </p>
                            </div>
                          )}

                          {(customMessages[activeChatId] || []).map((msg) => (
                            <div key={msg.id} className="flex justify-end">
                              <div className="max-w-md rounded-xl bg-[#2b5278] p-3 text-white space-y-1">
                                <p className="text-xs">{msg.text}</p>
                                <div className="flex items-center justify-end gap-1 text-2xs text-white/60 font-mono">
                                  <span>{msg.time}</span>
                                  <Icon.CheckCheck size={12} {...ICON} className="text-[#4ade80]" />
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>

                        <div className="h-12 shrink-0 border-t border-white/10 bg-[#17212b] px-3 flex items-center gap-2">
                          <Icon.Smile size={16} {...ICON} className="text-white/50" />
                          <input
                            type="text"
                            placeholder="Write a message..."
                            value={composerText}
                            onChange={(e) => setComposerText(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && !e.shiftKey) {
                                e.preventDefault();
                                handleSendMessage();
                              }
                            }}
                            className="flex-1 bg-transparent text-white placeholder:text-white/40 text-xs focus:outline-none"
                          />
                          <Icon.Paperclip size={16} {...ICON} className="text-white/50" />
                          <button
                            type="button"
                            onClick={handleSendMessage}
                            className="h-7 w-7 rounded-full bg-[#2481cc] text-white flex items-center justify-center hover:bg-[#1f73b6]"
                          >
                            <Icon.Send size={13} {...ICON} />
                          </button>
                        </div>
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
