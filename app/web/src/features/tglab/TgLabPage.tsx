/**
 * TG Lab — Real Telegram Account Login, MTProto Session Sandbox & Live Dialogs Inspector.
 *
 * Allows operators to sign into real Telegram accounts via official Telegram MTProto auth:
 * phone → 5-digit verification code → 2FA cloud password → session established.
 * Provides live dialogs exploration and multi-session health monitoring.
 */

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Dialog, type SellerLogin } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  CopyButton,
  EmptyState,
  Field,
  IconButton,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Pill,
  RelativeTime,
  SearchInput,
  SecretInput,
  cx,
  inputClass,
  money,
  problemOf,
} from "../../components/ui";

type LoginPhase = "phone" | "code" | "password" | "success";

export function TgLabPage() {
  const queryClient = useQueryClient();
  const toast = useToast();

  // Active sellers list
  const sellersQuery = useQuery({
    queryKey: ["sellers"],
    queryFn: api.sellers,
  });
  const sellers = sellersQuery.data ?? [];

  // Live Login Form State
  const [phase, setPhase] = useState<LoginPhase>("phone");
  const [phone, setPhone] = useState("");
  const [loginId, setLoginId] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [passwordHint, setPasswordHint] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number>(0);
  const [connectedAccount, setConnectedAccount] = useState<SellerLogin | null>(null);

  // Inspector Dialogs State
  const [inspectingPhone, setInspectingPhone] = useState<string | null>(null);
  const [dialogSearch, setDialogSearch] = useState("");
  const [dialogFilter, setDialogFilter] = useState<"all" | "bot" | "channel" | "group">("all");

  // Disconnect confirmation
  const [disconnectingPhone, setDisconnectingPhone] = useState<string | null>(null);

  // Countdown timer for code expiration
  useEffect(() => {
    if (countdown <= 0) return;
    const timer = setInterval(() => {
      setCountdown((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [countdown]);

  // Login Mutations
  const startLoginMutation = useMutation({
    mutationFn: (p: string) => api.sellerStart(p.trim()),
    onSuccess: (res) => {
      setErrorMsg(null);
      if (res.status === "already_authorized") {
        setConnectedAccount(res);
        setPhase("success");
        queryClient.invalidateQueries({ queryKey: ["sellers"] });
        toast.success("Account already authorized", "This Telegram account is already active.");
        return;
      }
      setLoginId(res.login_id);
      setPhone(res.phone ?? phone);
      setCountdown(res.expires_in_s ?? 120);
      setCode("");
      setPhase("code");
      toast.success("Code Sent", "Official Telegram code sent to your Telegram app.");
    },
    onError: (err) => {
      const p = problemOf(err);
      setErrorMsg(p?.detail ?? "Could not send Telegram login code. Check the phone number.");
    },
  });

  const submitCodeMutation = useMutation({
    mutationFn: () => api.sellerCode(loginId!, code.trim()),
    onSuccess: (res) => {
      setErrorMsg(null);
      if (res.status === "password_needed") {
        setPasswordHint(res.hint ?? null);
        setPassword("");
        setPhase("password");
        toast.info("2FA Required", "Please enter your Telegram Cloud Password.");
        return;
      }
      setConnectedAccount(res);
      setPhase("success");
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Login Successful", `Connected Telegram account @${res.username ?? res.phone}`);
    },
    onError: (err) => {
      setCode("");
      const p = problemOf(err);
      setErrorMsg(p?.detail ?? "Invalid or expired verification code.");
    },
  });

  const submitPasswordMutation = useMutation({
    mutationFn: () => api.sellerPassword(loginId!, password.trim()),
    onSuccess: (res) => {
      setErrorMsg(null);
      setConnectedAccount(res);
      setPhase("success");
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Login Successful", `Connected Telegram account @${res.username ?? res.phone}`);
    },
    onError: (err) => {
      setPassword("");
      const p = problemOf(err);
      setErrorMsg(p?.detail ?? "Incorrect Telegram Cloud Password.");
    },
  });

  const disconnectMutation = useMutation({
    mutationFn: (p: string) => api.sellerDisconnect(p),
    onSuccess: () => {
      setDisconnectingPhone(null);
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Disconnected", "Telegram account session disconnected.");
    },
    onError: (err) => {
      setDisconnectingPhone(null);
      toast.error("Disconnect failed", problemOf(err)?.detail ?? "Failed to disconnect account.");
    },
  });

  const cancelLogin = () => {
    if (loginId) api.sellerCancel(loginId).catch(() => undefined);
    setLoginId(null);
    setCode("");
    setPassword("");
    setErrorMsg(null);
    setPhase("phone");
  };

  // Inspect Dialogs Query
  const dialogsQuery = useQuery({
    queryKey: ["seller-dialogs", inspectingPhone],
    queryFn: () => (inspectingPhone ? api.sellerDialogs(inspectingPhone) : Promise.resolve([])),
    enabled: Boolean(inspectingPhone),
  });

  const filteredDialogs = useMemo(() => {
    const list = dialogsQuery.data ?? [];
    return list.filter((d) => {
      if (dialogFilter !== "all" && d.kind !== dialogFilter) return false;
      if (dialogSearch.trim()) {
        const q = dialogSearch.toLowerCase();
        return (
          d.title.toLowerCase().includes(q) ||
          (d.username && d.username.toLowerCase().includes(q))
        );
      }
      return true;
    });
  }, [dialogsQuery.data, dialogFilter, dialogSearch]);

  // Aggregate stats
  const totalBalance = sellers.reduce((sum, s) => sum + (s.total_balance_cents ?? 0), 0);
  const totalBuyersReached = sellers.reduce((sum, s) => sum + (s.buyers_reached?.length ?? 0), 0);

  return (
    <Page>
      <PageHeader
        title="TG Lab"
        subtitle="Live Telegram MTProto login console, real account session manager, and dialogs sandbox."
        lead={
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
            <Icon.Lab size={18} {...ICON} />
          </span>
        }
        tools={
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="default"
              loading={sellersQuery.isFetching}
              onClick={() => sellersQuery.refetch()}
            >
              <Icon.Refresh size={12} {...ICON} />
              <span>Refresh Sessions</span>
            </Button>
            <Link
              to="/profile"
              className="press inline-flex h-[30px] items-center gap-1.5 rounded-[6px] border border-line bg-surface px-2.5 text-xs font-medium text-ink hover:bg-sunken transition-all shadow-xs"
            >
              <Icon.Phone size={12} {...ICON} />
              <span>Connects Profile</span>
            </Link>
          </div>
        }
      />

      <PageFill>
        <div className="scroll-area min-h-0 flex-1 p-3.5 sm:p-5 space-y-4">
          {/* Top Metrics Row */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="panel p-3.5 flex items-center justify-between shadow-2xs">
              <div>
                <p className="text-2xs uppercase tracking-wider font-semibold text-muted">Active TG Accounts</p>
                <p className="text-2xl font-bold font-mono text-ink mt-0.5">{sellers.length}</p>
                <p className="text-2xs text-good mt-0.5 flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                  <span>MTProto Authorized</span>
                </p>
              </div>
              <div className="h-10 w-10 rounded-xl bg-accent-soft text-accent flex items-center justify-center ring-1 ring-accent-line">
                <Icon.Phone size={18} {...ICON} />
              </div>
            </div>

            <div className="panel p-3.5 flex items-center justify-between shadow-2xs">
              <div>
                <p className="text-2xs uppercase tracking-wider font-semibold text-muted">Combined Balance</p>
                <p className="text-2xl font-bold font-mono text-good mt-0.5">{money(totalBalance)}</p>
                <p className="text-2xs text-muted mt-0.5">Credited by buyer bots</p>
              </div>
              <div className="h-10 w-10 rounded-xl bg-good-soft text-good flex items-center justify-center ring-1 ring-good/25">
                <Icon.Money size={18} {...ICON} />
              </div>
            </div>

            <div className="panel p-3.5 flex items-center justify-between shadow-2xs">
              <div>
                <p className="text-2xs uppercase tracking-wider font-semibold text-muted">Buyer Bot Routes</p>
                <p className="text-2xl font-bold font-mono text-ink mt-0.5">{totalBuyersReached}</p>
                <p className="text-2xs text-muted mt-0.5">Automated sell lanes</p>
              </div>
              <div className="h-10 w-10 rounded-xl bg-accent-soft text-accent flex items-center justify-center ring-1 ring-accent-line">
                <Icon.Bot size={18} {...ICON} />
              </div>
            </div>

            <div className="panel p-3.5 flex items-center justify-between shadow-2xs">
              <div>
                <p className="text-2xs uppercase tracking-wider font-semibold text-muted">Hardware Encryption</p>
                <p className="text-base font-semibold text-ink mt-1">AES-256-GCM</p>
                <p className="text-2xs text-good mt-0.5 flex items-center gap-1">
                  <Icon.Secure size={11} {...ICON} />
                  <span>Vault Sealed</span>
                </p>
              </div>
              <div className="h-10 w-10 rounded-xl bg-sunken text-muted flex items-center justify-center ring-1 ring-line">
                <Icon.Vault size={18} {...ICON} />
              </div>
            </div>
          </div>

          {/* Main 2-Column Split: Login Station & Connected Sessions */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
            {/* Left Column: Real Telegram Login Station */}
            <div className="lg:col-span-5 flex flex-col gap-3.5">
              <div className="panel overflow-hidden border border-line shadow-xs">
                {/* Station Header */}
                <div className="border-b border-line bg-surface/60 px-4 py-3.5 flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
                      <Icon.SignIn size={16} {...ICON} />
                    </span>
                    <div>
                      <h3 className="text-sm font-semibold text-ink">Telegram Live Login</h3>
                      <p className="text-2xs text-muted">Sign in with an official Telegram account via MTProto</p>
                    </div>
                  </div>
                  <Pill
                    size="sm"
                    kind="plain"
                    dot
                    tone={phase === "success" ? "good" : phase === "code" || phase === "password" ? "accent" : "neutral"}
                    value={
                      phase === "phone"
                        ? "step 1: phone"
                        : phase === "code"
                          ? "step 2: code"
                          : phase === "password"
                            ? "step 3: 2fa"
                            : "connected"
                    }
                  />
                </div>

                <div className="p-4 sm:p-5">
                  {errorMsg && (
                    <div className="mb-4 rounded-lg bg-bad-soft p-3 text-xs text-bad ring-1 ring-bad-line flex items-start gap-2">
                      <Icon.Alert size={14} {...ICON} className="mt-0.5 shrink-0" />
                      <div className="flex-1 leading-relaxed">{errorMsg}</div>
                    </div>
                  )}

                  {/* PHASE 1: PHONE NUMBER */}
                  {phase === "phone" && (
                    <form
                      className="space-y-4"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (phone.trim()) startLoginMutation.mutate(phone);
                      }}
                    >
                      <Field
                        label="Telegram Phone Number"
                        hint="Include country code (e.g. +1 234 567 8900, +880 1712 345678)"
                      >
                        <div className="relative flex items-center">
                          <Icon.Phone size={14} {...ICON} className="absolute left-3 text-faint" />
                          <input
                            type="tel"
                            placeholder="+1 234 567 8900"
                            value={phone}
                            onChange={(e) => setPhone(e.target.value)}
                            className={cx(inputClass, "w-full pl-9 font-mono text-sm tracking-wide")}
                            required
                            autoFocus
                          />
                        </div>
                      </Field>

                      <div className="rounded-lg bg-sunken/60 p-3 text-xs text-muted ring-1 ring-line space-y-1.5">
                        <p className="font-semibold text-ink flex items-center gap-1.5">
                          <Icon.Info size={12} {...ICON} className="text-accent" />
                          How Real Telegram Login Works
                        </p>
                        <p className="text-2xs leading-relaxed text-faint">
                          Our server establishes a direct MTProto handshake with Telegram Datacenters. Telegram will send an official 5-digit verification code to your Telegram app on another device or via SMS.
                        </p>
                      </div>

                      <Button
                        variant="primary"
                        type="submit"
                        loading={startLoginMutation.isPending}
                        disabled={!phone.trim()}
                        className="w-full justify-center h-9"
                      >
                        <Icon.Send size={13} {...ICON} />
                        <span>Send Telegram Login Code</span>
                      </Button>
                    </form>
                  )}

                  {/* PHASE 2: 5-DIGIT VERIFICATION CODE */}
                  {phase === "code" && (
                    <form
                      className="space-y-4"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (code.trim().length >= 4) submitCodeMutation.mutate();
                      }}
                    >
                      <div className="rounded-lg bg-accent-soft/50 p-3 text-xs text-accent ring-1 ring-accent-line flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <Icon.Check size={14} {...ICON} />
                          <span>Code dispatched to <strong className="font-mono text-ink">{phone}</strong></span>
                        </div>
                        {countdown > 0 && (
                          <span className="font-mono text-2xs font-bold text-accent">
                            {countdown}s
                          </span>
                        )}
                      </div>

                      <Field
                        label="Telegram 5-Digit Code"
                        hint="Check your official Telegram app or SMS messages"
                      >
                        <input
                          type="text"
                          placeholder="•••••"
                          maxLength={6}
                          value={code}
                          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                          className={cx(
                            inputClass,
                            "w-full text-center font-mono text-2xl tracking-[0.5em] font-bold h-12",
                          )}
                          required
                          autoFocus
                        />
                      </Field>

                      <div className="flex items-center gap-2">
                        <Button
                          variant="default"
                          type="button"
                          onClick={cancelLogin}
                          disabled={submitCodeMutation.isPending}
                          className="flex-1"
                        >
                          Cancel
                        </Button>
                        <Button
                          variant="primary"
                          type="submit"
                          loading={submitCodeMutation.isPending}
                          disabled={code.trim().length < 4}
                          className="flex-1 justify-center h-9"
                        >
                          <Icon.Check size={13} {...ICON} />
                          <span>Verify Code</span>
                        </Button>
                      </div>
                    </form>
                  )}

                  {/* PHASE 3: 2FA CLOUD PASSWORD */}
                  {phase === "password" && (
                    <form
                      className="space-y-4"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (password) submitPasswordMutation.mutate();
                      }}
                    >
                      <div className="rounded-lg bg-warn-soft p-3 text-xs text-warn-ink ring-1 ring-warn-line flex items-start gap-2">
                        <Icon.Lock size={14} {...ICON} className="mt-0.5 shrink-0" />
                        <div>
                          <p className="font-semibold">Two-Step Verification Active</p>
                          <p className="text-2xs mt-0.5 text-muted">
                            This Telegram account is protected with a Cloud 2FA Password.
                            {passwordHint && <span> Hint: <strong>{passwordHint}</strong></span>}
                          </p>
                        </div>
                      </div>

                      <Field label="Cloud Password">
                        <SecretInput
                          placeholder="Enter your 2FA password"
                          value={password}
                          onChange={setPassword}
                          className="w-full font-mono text-sm"
                          autoFocus
                        />
                      </Field>

                      <div className="flex items-center gap-2">
                        <Button
                          variant="default"
                          type="button"
                          onClick={cancelLogin}
                          disabled={submitPasswordMutation.isPending}
                          className="flex-1"
                        >
                          Cancel
                        </Button>
                        <Button
                          variant="primary"
                          type="submit"
                          loading={submitPasswordMutation.isPending}
                          disabled={!password}
                          className="flex-1 justify-center h-9"
                        >
                          <Icon.Check size={13} {...ICON} />
                          <span>Submit Password</span>
                        </Button>
                      </div>
                    </form>
                  )}

                  {/* PHASE 4: SUCCESS */}
                  {phase === "success" && (
                    <div className="text-center py-2 space-y-4">
                      <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-good-soft text-good ring-1 ring-good/25 shadow-sm">
                        <Icon.Check size={28} {...ICON} />
                      </div>

                      <div>
                        <h4 className="text-base font-bold text-ink">Account Connected!</h4>
                        <p className="text-xs text-muted mt-0.5">
                          {connectedAccount?.name || connectedAccount?.phone || phone} is now logged in.
                        </p>
                      </div>

                      <div className="rounded-lg bg-sunken p-3 text-xs text-muted ring-1 ring-line text-left space-y-1.5 font-mono">
                        <div className="flex justify-between">
                          <span className="text-faint">Phone:</span>
                          <span className="font-semibold text-ink">{connectedAccount?.phone || phone}</span>
                        </div>
                        {connectedAccount?.username && (
                          <div className="flex justify-between">
                            <span className="text-faint">Username:</span>
                            <span className="font-semibold text-accent">@{connectedAccount.username}</span>
                          </div>
                        )}
                        {connectedAccount?.telegram_user_id && (
                          <div className="flex justify-between">
                            <span className="text-faint">TG ID:</span>
                            <span className="text-ink">{connectedAccount.telegram_user_id}</span>
                          </div>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <Button
                          variant="default"
                          onClick={() => {
                            setPhone("");
                            setCode("");
                            setPassword("");
                            setConnectedAccount(null);
                            setPhase("phone");
                          }}
                          className="w-full justify-center"
                        >
                          <Icon.Plus size={12} {...ICON} />
                          <span>Login Another Account</span>
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Safety & Sandbox Guide */}
              <div className="rounded-lg border border-line bg-surface/40 p-3.5 text-xs shadow-xs space-y-2">
                <p className="font-semibold text-ink flex items-center gap-1.5">
                  <Icon.Shield size={13} {...ICON} className="text-good" />
                  <span>Session Security & Privacy</span>
                </p>
                <p className="text-2xs text-muted leading-relaxed">
                  Your MTProto sessions are stored in an encrypted local database using AES-256-GCM. Telegram login codes and passwords are used once in-memory and never written to logs or disk.
                </p>
              </div>
            </div>

            {/* Right Column: Active Telegram Sessions & Sandbox */}
            <div className="lg:col-span-7 flex flex-col gap-3.5">
              <div className="panel overflow-hidden border border-line shadow-xs">
                <div className="border-b border-line bg-surface/60 px-4 py-3.5 flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-semibold text-ink">Active Telegram Sessions</h3>
                    <p className="text-2xs text-muted">Authorized accounts currently participating in automated operations</p>
                  </div>
                  <span className="rounded-full bg-sunken px-2.5 py-0.5 text-xs font-mono font-medium text-muted ring-1 ring-line">
                    {sellers.length} active
                  </span>
                </div>

                <div className="p-3.5 sm:p-4">
                  {sellers.length === 0 ? (
                    <EmptyState
                      title="No Telegram Accounts Connected"
                      hint="Use the Telegram Live Login form on the left to sign into your first account."
                      icon={<Icon.Phone size={24} {...ICON} />}
                    />
                  ) : (
                    <div className="space-y-3">
                      {sellers.map((seller) => (
                        <div
                          key={seller.phone}
                          className="rounded-xl border border-line bg-surface p-3.5 shadow-2xs hover:border-line-strong transition-all flex flex-col gap-3"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex items-center gap-3 min-w-0">
                              <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent font-bold font-mono text-sm ring-1 ring-accent-line">
                                {(seller.label || seller.phone).charAt(0) || "T"}
                                <span className="absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full bg-surface ring-2 ring-surface flex items-center justify-center">
                                  <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                                </span>
                              </div>

                              <div className="min-w-0">
                                <div className="flex items-center gap-2">
                                  <p className="truncate text-sm font-semibold text-ink">
                                    {seller.label || seller.phone_masked}
                                  </p>
                                  <Pill size="sm" kind="plain" dot tone="good" value="authorized" />
                                </div>
                                <p className="text-xs text-muted font-mono mt-0.5 truncate">
                                  {seller.username ? `@${seller.username}` : "no username"} · {seller.phone_masked}
                                </p>
                              </div>
                            </div>

                            {/* Current Balance */}
                            <div className="text-right shrink-0">
                              <p className="text-2xs uppercase tracking-wider font-semibold text-faint">Balance</p>
                              <p className="font-mono text-sm font-bold text-good">
                                {money(seller.total_balance_cents ?? 0)}
                              </p>
                            </div>
                          </div>

                          {/* Stats Bar */}
                          <div className="grid grid-cols-3 gap-2 rounded-lg bg-sunken/60 p-2 text-2xs ring-1 ring-line">
                            <div>
                              <span className="text-faint">Reachable Bots:</span>{" "}
                              <strong className="text-ink font-mono">{seller.buyers_reached?.length ?? 0}</strong>
                            </div>
                            <div>
                              <span className="text-faint">Dialogs:</span>{" "}
                              <strong className="text-ink font-mono">{seller.conversations ?? 0}</strong>
                            </div>
                            <div>
                              <span className="text-faint">Channels:</span>{" "}
                              <strong className="text-ink font-mono">{seller.channels ?? 0}</strong>
                            </div>
                          </div>

                          {/* Action Toolbar */}
                          <div className="flex items-center justify-between gap-2 pt-1 border-t border-line/60">
                            <span className="text-2xs text-faint">
                              Connected <RelativeTime value={seller.created_at} />
                            </span>

                            <div className="flex items-center gap-1.5">
                              <Button
                                size="sm"
                                variant="default"
                                onClick={() => setInspectingPhone(seller.phone)}
                                title="Inspect live chats, channels and buyer bots"
                              >
                                <Icon.Search size={11} {...ICON} />
                                <span>Inspect Dialogs</span>
                              </Button>

                              <Link
                                to={`/profile/${encodeURIComponent(seller.phone)}`}
                                className="press inline-flex h-[26px] items-center gap-1 rounded-[6px] border border-line bg-surface px-2 text-xs font-medium text-ink hover:bg-sunken transition-all shadow-2xs"
                              >
                                <Icon.EditPerson size={11} {...ICON} />
                                <span>Manage</span>
                              </Link>

                              <IconButton
                                label="Disconnect session"
                                onClick={() => setDisconnectingPhone(seller.phone)}
                                className="text-bad hover:bg-bad-soft"
                              >
                                <Icon.Delete size={12} {...ICON} />
                              </IconButton>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </PageFill>

      {/* Live Dialogs Inspector Modal */}
      {inspectingPhone && (
        <Modal
          title={`Telegram Dialogs: ${inspectingPhone}`}
          subtitle="Real-time chats, bots, and channels enumerated directly from Telegram MTProto."
          icon={<Icon.MessageSquare size={18} {...ICON} />}
          width="xl"
          onClose={() => setInspectingPhone(null)}
          head={
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex items-center gap-1">
                {(["all", "bot", "channel", "group"] as const).map((kind) => (
                  <button
                    key={kind}
                    type="button"
                    onClick={() => setDialogFilter(kind)}
                    className={cx(
                      "press inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium capitalize transition-colors",
                      dialogFilter === kind
                        ? "bg-accent-soft text-accent ring-1 ring-accent-line"
                        : "text-muted hover:bg-sunken hover:text-ink",
                    )}
                  >
                    <span>{kind}</span>
                  </button>
                ))}
              </div>

              <div className="w-full sm:w-60">
                <SearchInput
                  placeholder="Search dialogs…"
                  value={dialogSearch}
                  onChange={setDialogSearch}
                />
              </div>
            </div>
          }
          footer={
            <Button variant="default" onClick={() => setInspectingPhone(null)}>
              Close
            </Button>
          }
        >
          {dialogsQuery.isLoading ? (
            <div className="py-12 text-center text-sm text-muted">
              <Icon.Refresh size={20} {...ICON} className="animate-spin mx-auto mb-2 text-accent" />
              <span>Dialing Telegram and reading dialogs...</span>
            </div>
          ) : dialogsQuery.isError ? (
            <div className="p-4 text-xs text-bad bg-bad-soft rounded-lg ring-1 ring-bad-line">
              Failed to load dialogs. The session might be cooling down or experiencing flood wait.
            </div>
          ) : filteredDialogs.length === 0 ? (
            <EmptyState
              title="No Dialogs Found"
              hint="No chats matched your search query or filter."
              compact
            />
          ) : (
            <div className="space-y-1.5 max-h-[50vh] overflow-y-auto pr-1">
              {filteredDialogs.map((d: Dialog) => (
                <div
                  key={d.peer_id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-line bg-surface p-2.5 text-xs shadow-2xs hover:border-line-strong transition-all"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-sunken text-muted ring-1 ring-line">
                      {d.kind === "bot" ? (
                        <Icon.Bot size={13} {...ICON} />
                      ) : d.kind === "channel" ? (
                        <Icon.Megaphone size={13} {...ICON} />
                      ) : (
                        <Icon.Users size={13} {...ICON} />
                      )}
                    </span>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <p className="font-semibold text-ink truncate">{d.title}</p>
                        {d.verified && (
                          <Icon.Verify size={12} {...ICON} className="text-accent shrink-0" />
                        )}
                      </div>
                      <p className="text-2xs text-faint font-mono truncate">
                        {d.username ? `@${d.username}` : `id: ${d.peer_id}`}
                        {d.participants ? ` · ${d.participants} members` : ""}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    <span className="rounded bg-sunken px-1.5 py-0.5 text-2xs font-mono uppercase text-muted ring-1 ring-line">
                      {d.kind}
                    </span>
                    <CopyButton value={d.username ? `@${d.username}` : String(d.peer_id)} size="sm" />
                  </div>
                </div>
              ))}
            </div>
          )}
        </Modal>
      )}

      {/* Disconnect Dialog */}
      {disconnectingPhone && (
        <ConfirmDialog
          title="Disconnect Telegram Session?"
          tone="danger"
          icon={<Icon.Phone size={16} {...ICON} />}
          body={
            <>
              This Telegram account session (<strong className="font-mono">{disconnectingPhone}</strong>) will be removed from memory.
              <span className="mt-2 block text-muted">
                You will need to sign in again with a verification code to re-enable automated operations for this account.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep Session"
          loading={disconnectMutation.isPending}
          onConfirm={() => disconnectMutation.mutate(disconnectingPhone)}
          onCancel={() => setDisconnectingPhone(null)}
        />
      )}
    </Page>
  );
}
