/**
 * TG Lab — open a real Telegram for one account, through that account's own exit.
 *
 * - The accounts on the left; the selected account's card with its phone, badges, *Live OTP*
 *   (the login code read from the account's own service chat) and its 2FA password.
 * - Two clients, both behind the account's loopback exit bridge: **Telegram Portable** (the
 *   account's own profile) and **Telegram Android** (an emulator or a device over ADB).
 * - *Close* ends this account's Telegram and its bridge — no other Telegram on the machine.
 *
 * **One click** (the TG Lab review, T5): *Open* starts the bridge, launches the client, puts the
 * number on the clipboard and starts listening for the login code — codes that arrive after the
 * click only. The bridge's port is the account's for good, so a profile that has the proxy is not
 * asked again; the light under the button is the bridge's own count of what it carries; the code
 * goes onto the clipboard through the server (a page in the background cannot write it), and on
 * Android can be typed into the app.
 *
 * Gone on 2026-10-20 (`docs/TODO.md`, the TG Lab review, T2/T3): the Telegram Web panel — a mock
 * sign-in that drew "Live Session Active" and a made-up user id, whose *Launch .exe* opened
 * Portable with no exit — the Desktop panel (the operator's own Telegram), Android's *open
 * blank*, and *Kill Telegram*, which ended every Telegram on the machine.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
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
  type TgLabBridgeState,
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
type TglabStatusFilter = "all" | "frozen" | "banned" | "twofa";

/** Accounts per page of the list; *Show more* asks for the next. */
const LIST_PAGE = 100;

/** How long *Open*'s listener waits for the code — time to type the number, and then some. */
const OTP_LISTEN_S = 300;

/** Remembered between visits: the client *Open* uses, and whether Android types the code. */
const CLIENT_KEY = "tglab.client";
const AUTOTYPE_KEY = "tglab.autotype";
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

/** Copy from a click — the page has focus, so the browser's own clipboard works; the server's
 *  is the fallback. Resolves to whether *either* wrote it: a toast that says "is on the
 *  clipboard" waits for this, since `set_clipboard` can answer no. */
function copyText(text: string): Promise<boolean> {
  return navigator.clipboard
    .writeText(text)
    .then(() => true)
    .catch(() => api.tglabClipboard(text).then((res) => res.ok).catch(() => false));
}

/** Copy when the page may be in the background (a login code arriving while the operator is in
 *  Telegram): the server first — the browser refuses a document without focus. */
function copyInBackground(text: string): Promise<boolean> {
  return api
    .tglabClipboard(text)
    .then((res) => res.ok)
    .catch(() => false)
    .then((ok) => ok || navigator.clipboard.writeText(text).then(() => true).catch(() => false));
}

/** Every availability but `sold`: a sold account's session is gone and the code listener
 *  refuses it, so the picker never offers one. The same list the server filters by. */
const LISTED_AVAILABILITY = ["unverified", "sellable", "held", "locked_2fa", "offered", "quarantined"];

function ago(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

/** The bridge's own word on what it carries — the *connected through the exit* light. */
function BridgeLight({ state, className }: { state?: TgLabBridgeState; className?: string }) {
  let tone: "good" | "warn" | "bad" | "idle" = "idle";
  let text = "Not open — Open starts this account's exit bridge";
  if (state?.running) {
    if (state.active > 0) {
      tone = "good";
      text = `Connected through the exit · ${state.active} connection${state.active === 1 ? "" : "s"}`;
    } else if (state.carried === 0 && state.refused > 0) {
      tone = "bad";
      text = `The exit refused: ${state.last_error ?? "no answer"}`;
    } else if (state.carried > 0) {
      tone = "warn";
      text = `Not connected now — last activity ${ago(state.idle_s)} ago`;
    } else {
      tone = "warn";
      text = state.proxy_confirmed
        ? "Waiting for Telegram to connect…"
        : "Waiting for Telegram — enable the proxy it offered";
    }
  }
  return (
    <div
      className={cx(
        "flex items-center gap-1.5 rounded-md border px-2 py-1 text-2xs font-semibold",
        tone === "good" && "border-good/40 bg-good-soft/30 text-good",
        tone === "warn" && "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400",
        tone === "bad" && "border-bad/40 bg-bad-soft text-bad",
        tone === "idle" && "border-line bg-surface/60 text-muted",
        className,
      )}
      title={
        state?.running
          ? `Port ${state.port} · ${state.carried} carried · ${state.refused} refused · ` +
            `${Math.round((state.bytes_up + state.bytes_down) / 1024)} KB`
          : undefined
      }
    >
      <span
        className={cx(
          "h-1.5 w-1.5 shrink-0 rounded-full",
          tone === "good" && "bg-good animate-pulse",
          tone === "warn" && "bg-amber-500",
          tone === "bad" && "bg-bad",
          tone === "idle" && "bg-muted",
        )}
      />
      <span className="truncate">{text}</span>
    </div>
  );
}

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
      {prepared.apk && prepared.apk.action !== "none" && (
        <div className="text-2xs text-muted">
          Telegram {prepared.apk.version ?? ""} on the device:{" "}
          <strong className="text-ink">
            {prepared.apk.action === "kept"
              ? "already installed — left alone"
              : prepared.apk.action === "updated"
                ? "updated from an older version"
                : "installed"}
          </strong>
        </div>
      )}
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
  const [statusFilter, setStatusFilter] = useState<TglabStatusFilter>("all");
  const [batchSelectedPhones, setBatchSelectedPhones] = useState<string[]>([]);
  const [batchId, setBatchId] = useState<string | null>(() => stored(TWOFA_BATCH_KEY));
  const [batchConfirmArmed, setBatchConfirmArmed] = useState(false);

  // Selected account state — INITIALLY NULL (empty) per requirement. `?phone=` — *Open in TG
  // Lab* from the account drawer — selects it, and opens nothing.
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

  // Active client view mode — INITIALLY NULL (does NOT auto-select app) per requirement
  const [selectedClient, setSelectedClient] = useState<ClientViewMode | null>(null);

  // The client *Open* uses — the last one chosen — and whether Android types the code itself.
  const [preferredClient, setPreferredClient] = useState<ClientViewMode>(() =>
    stored(CLIENT_KEY) === "android" ? "android" : "portable",
  );
  const [autoType, setAutoType] = useState(() => stored(AUTOTYPE_KEY) === "1");
  const choosePreferred = useCallback((mode: ClientViewMode) => {
    setPreferredClient(mode);
    store(CLIENT_KEY, mode);
  }, []);

  // Inspector & 2FA State
  const [drawerPhone, setDrawerPhone] = useState<string | null>(null);
  const [revealed2fa, setRevealed2fa] = useState<{ phone: string; value: string } | null>(null);
  const [copiedPhoneFeedback, setCopiedPhoneFeedback] = useState(false);
  const [copiedCodeFeedback, setCopiedCodeFeedback] = useState(false);
  const [copied2faFeedback, setCopied2faFeedback] = useState(false);
  const selected2faPassword =
    revealed2fa?.phone === selectedPhone ? revealed2fa.value : null;
  const selectAccount = useCallback((phone: string | null) => {
    selectedRef.current = phone;
    setSelectedPhone(phone);
    setRevealed2fa(null);
    setCopied2faFeedback(false);
  }, []);

  const [adbAddress, setAdbAddress] = useState("127.0.0.1:5555");

  // The latest "prepared real client" result (exit routed, account details, steps).
  const [prepared, setPrepared] = useState<TgLabPrepared | null>(null);
  // A prepared client belongs to the account it was prepared for; drop it when the account changes.
  useEffect(() => {
    setPrepared(null);
    setRevealed2fa(null);
    setCopied2faFeedback(false);
  }, [selectedPhone]);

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
      toast.success("Preview ready", `${res.eligible_count} eligible · ${res.already_active_count} already waiting · ${res.blocked_count} blocked.`);
    },
    onError: (err) => toast.error("Could not preview recovery", problemOf(err)?.detail ?? "The 2FA recovery preview failed."),
  });

  const batchConfirmMutation = useMutation({
    mutationFn: (id: string) => api.confirmTwofaRecoveryBatch(id),
    onSuccess: (res: TwofaRecoveryBatch) => {
      queryClient.setQueryData(["twofa-recovery-batch", res.batch_id], res);
      setBatchConfirmArmed(false);
      queryClient.invalidateQueries({ queryKey: ["tglab-accounts"] });
      toast.success("Recovery batch queued", `${res.queued_count} tasks queued; blocked or stale rows were skipped safely.`);
    },
    onError: (err) => toast.error("Could not queue recovery", problemOf(err)?.detail ?? "The 2FA recovery batch was not queued."),
  });

  // Selected account details
  const accountQuery = useQuery({
    queryKey: ["account-detail", selectedPhone],
    queryFn: () => (selectedPhone ? api.account(selectedPhone) : null),
    enabled: Boolean(selectedPhone),
  });
  const accountDetail: AccountDetail | null = accountQuery.data ?? null;

  // What is installed and attached. Asked once — and every 5 s only while the Android panel is
  // open, for its devices. It ran `tasklist` and `adb devices` every 4 s for as long as the page
  // was open; whether an account's Telegram runs is its bridge's to say (below).
  const softwaresQuery = useQuery({
    queryKey: ["tglab-softwares"],
    queryFn: api.tglabSoftwares,
    // Every 2 s while *Download and install LDPlayer 9* is running, for its progress.
    refetchInterval: (query) => {
      const state = query.state.data?.android?.emulator?.state;
      if (state === "downloading" || state === "installing") return 2000;
      return selectedClient === "android" ? 5000 : false;
    },
  });
  const softwares = softwaresQuery.data;
  const emulator = softwares?.android?.emulator;
  const emulatorBusy = emulator?.state === "downloading" || emulator?.state === "installing";
  const emulatorButtonLabel =
    emulator?.state === "downloading"
      ? "Downloading LDPlayer 9…"
      : emulator?.state === "installing"
        ? "Installing LDPlayer 9…"
        : softwares?.android?.emulator_installer_available
          ? "Install LDPlayer 9 (installer in tools/softwares)"
          : emulator?.state === "failed"
            ? `Retry — download and install LDPlayer 9 (${emulator.download_mb} MB)`
            : `Download and install LDPlayer 9 (${emulator?.download_mb ?? 809} MB)`;

  // The selected account's Telegram, from its bridges — in memory on the server, so cheap.
  const clientQuery = useQuery({
    queryKey: ["tglab-client", selectedPhone],
    queryFn: () => api.tglabClient(selectedPhone as string),
    enabled: Boolean(selectedPhone),
    refetchInterval: 2000,
  });
  const live = clientQuery.data?.phone === selectedPhone ? clientQuery.data : undefined;

  // Telegram OTP Code Reader for selected account
  const codeReader = useLoginCode(selectedPhone || "");

  // Ref to avoid stale closures in effects
  const prevCodeRef = useRef<string | null>(null);

  // A code belongs to the account it was read for: another account starts with none on screen.
  const resetCode = codeReader.reset;
  useEffect(() => {
    resetCode();
    prevCodeRef.current = null;
  }, [selectedPhone, resetCode]);

  // The code arrives while the operator is in the Telegram window: a chime, the server puts it
  // on the clipboard (the page, in the background, cannot), and on Android — when asked to — it
  // is typed straight into the app's code field.
  const androidSerial = live?.android.serial ?? null;
  const typeCodeRef = useRef<(code: string, serial: string) => void>(() => {});
  useEffect(() => {
    if (codeReader.phase === "found" && codeReader.code && codeReader.code !== prevCodeRef.current) {
      const code = codeReader.code;
      prevCodeRef.current = code;
      playOtpChime();
      const typeIt = autoType && selectedClient === "android" && androidSerial;
      if (typeIt) typeCodeRef.current(code, androidSerial); // its own toast says whether it took
      // The toast waits for the clipboard's answer: the server can refuse to write it.
      void copyInBackground(code).then((copied) => {
        if (typeIt) {
          toast.success("Login code received", `Code ${code} — typing it into Telegram on ${androidSerial}.`);
        } else if (copied) {
          toast.success("Login code received", `Code ${code} is on the clipboard — paste it into Telegram.`);
        } else {
          toast.error("Login code received — type it in", `Code ${code}. The clipboard could not be written.`);
        }
      });
    }
  }, [codeReader.phase, codeReader.code, toast, autoType, selectedClient, androidSerial]);

  // Reveal 2FA Cloud Password Mutation
  const reveal2faMutation = useMutation({
    mutationFn: (phone: string) => api.revealSecret(phone, "twofa_password"),
    onSuccess: (res, phone) => {
      if (!pageActiveRef.current || selectedRef.current !== phone) return;
      setRevealed2fa({ phone, value: res.value });
      void copyText(res.value).then((copied) =>
        toast.success(
          "2FA Cloud Password Revealed",
          copied ? "Password copied to clipboard." : "Shown below — the clipboard could not be written.",
        ),
      );
    },
    onError: (err, phone) => {
      if (!pageActiveRef.current || selectedRef.current !== phone) return;
      toast.error("Could not reveal 2FA", problemOf(err)?.detail ?? "Failed to read 2FA password.");
    },
  });

  // *Open*: the bridge, the client pointed at it, the account's details and steps — and, unless
  // the account is signed in there already, the listener for its code. The number went onto the
  // clipboard at the click, while the page still had the focus.
  const openMutation = useMutation({
    mutationFn: (v: {
      phone: string;
      client: ClientViewMode;
      resendProxy?: boolean;
      /** Whether the number reached the clipboard at the click — awaited before the toast
       *  says so. */
      copied: Promise<boolean>;
    }) =>
      v.client === "android"
        ? api.tglabPrepareAndroid(v.phone)
        : api.tglabPreparePortable(v.phone, { resendProxy: v.resendProxy }),
    onSuccess: async (res, v) => {
      queryClient.invalidateQueries({ queryKey: ["tglab-client", v.phone] });
      if (selectedRef.current !== v.phone) return; // the operator has moved on
      setPrepared(res);
      setSelectedClient(v.client);
      if (!res.signed_in_here && !v.resendProxy) {
        codeReader.requestFresh(OTP_LISTEN_S);
      }
      const copied = await v.copied;
      const number = copied
        ? "the number is on the clipboard"
        : `type the number, +${v.phone} — the clipboard could not be written`;
      toast.success(
        v.resendProxy
          ? "Proxy sent again"
          : v.client === "android"
            ? `Telegram ready on ${res.serial}`
            : res.relaunched
              ? "Telegram Portable reopened"
              : "Telegram Portable opened",
        res.signed_in_here
          ? "Signed in here already — nothing to sign in."
          : res.proxy_handed
            ? `Enable the proxy it offers, then sign in — ${number}.`
            : `It has this account's proxy already — sign in; ${number}.`,
      );
    },
    onError: (err) =>
      toast.error("Could not open", problemOf(err)?.detail ?? "Failed to open Telegram."),
  });

  const openAccount = (client: ClientViewMode, resendProxy = false) => {
    if (!selectedPhone) return;
    choosePreferred(client);
    const wantsNumber = !resendProxy && !(client === "portable" && live?.portable.signed_in_here);
    const copied = wantsNumber ? copyText(`+${selectedPhone}`) : Promise.resolve(false);
    openMutation.mutate({ phone: selectedPhone, client, resendProxy, copied });
  };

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
      // `ok` is adb's exit code: the request can come back fine with the text not taken.
      if (res.ok) toast.success("Sent to Device", `Typed: "${res.text}" into active Android field.`);
      else toast.error("Input Failed", res.message);
    },
    onError: (err) => {
      toast.error("Input Failed", problemOf(err)?.detail ?? "Failed to inject text into device.");
    },
  });
  typeCodeRef.current = (code, serial) => injectTextMutation.mutate({ text: code, serial });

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

  // *Download and install LDPlayer 9*: the server downloads LDPlayer's own installer and runs
  // it silently in the background; `softwares.android.emulator` carries the progress.
  const installEmulatorMutation = useMutation({
    mutationFn: () => api.tglabInstallEmulator(),
    onSuccess: (res) => {
      toast.success("LDPlayer 9", res.message);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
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
    onSuccess: (res, phone) => {
      setPrepared(null);
      codeReader.reset();
      toast.success("Closed", res.message);
      queryClient.invalidateQueries({ queryKey: ["tglab-client", phone] });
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
    void copyText(clean).then((copied) => {
      if (!copied) return toast.error("Could not copy", `${clean} — the clipboard could not be written.`);
      setCopiedPhoneFeedback(true);
      setTimeout(() => setCopiedPhoneFeedback(false), 2000);
      toast.success("Phone Number Copied", `${clean} ready to paste.`);
    });
  }, [selectedPhone, toast]);

  // Quick Copy Code Helper
  const handleCopyCode = useCallback(() => {
    if (!codeReader.code) return;
    const code = codeReader.code;
    void copyText(code).then((copied) => {
      if (!copied) return toast.error("Could not copy", `${code} — the clipboard could not be written.`);
      setCopiedCodeFeedback(true);
      setTimeout(() => setCopiedCodeFeedback(false), 2000);
      toast.success("Login Code Copied", `${code} ready to paste.`);
    });
  }, [codeReader.code, toast]);

  // Quick Copy 2FA Helper
  const handleCopy2fa = useCallback(() => {
    if (!selected2faPassword) return;
    void copyText(selected2faPassword).then((copied) => {
      if (!copied) return toast.error("Could not copy", "The clipboard could not be written.");
      setCopied2faFeedback(true);
      setTimeout(() => setCopied2faFeedback(false), 2000);
      toast.success("2FA Password Copied", "Ready to paste.");
    });
  }, [selected2faPassword, toast]);

  // Current selected account summary
  const selectedAccount = useMemo(() => {
    if (!selectedPhone) return null;
    return accounts.find((a) => a.phone === selectedPhone) ?? accountDetail ?? null;
  }, [selectedPhone, accounts, accountDetail]);

  // Show a client's panel without opening anything.
  const handleSelectClient = (mode: ClientViewMode) => {
    setSelectedClient(mode);
    choosePreferred(mode);
  };
  // Its bridge is up and nothing is on it: Telegram is not using the proxy (never enabled, or
  // switched off since) — or is not running.
  const portableWaiting =
    live?.portable.running && live.portable.active === 0 && live.portable.idle_s >= 10;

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
            <div className="mt-2 flex flex-wrap gap-1" role="group" aria-label="Filter accounts by status">
              {([
                ["all", "All"],
                ["frozen", "Frozen"],
                ["banned", "Banned"],
                ["twofa", "2FA Waiting"],
              ] as const).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={statusFilter === value}
                  onClick={() => setStatusFilter(value)}
                  className={cx(
                    "press rounded-md border px-2 py-1 text-2xs font-semibold transition-colors",
                    statusFilter === value
                      ? "border-accent/50 bg-accent-soft text-accent"
                      : "border-line bg-surface text-muted hover:bg-sunken hover:text-ink",
                  )}
                >
                  {label}
                </button>
              ))}
              <span className="ml-auto self-center text-2xs tabular-nums text-muted" aria-live="polite">
                {accountsTotal.toLocaleString()} {statusFilter === "all" ? "accounts" : "matches"}
              </span>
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
                    selectAccount(null);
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

                {(selectedAccount.disposition === "frozen" ||
                  selectedAccount.disposition === "banned" ||
                  selectedAccount.liveness === "banned" ||
                  selectedAccount.availability === "locked_2fa") && (
                  <div
                    className={cx(
                      "rounded-lg border p-2.5 text-2xs leading-relaxed",
                      selectedAccount.disposition === "banned" || selectedAccount.liveness === "banned"
                        ? "border-bad/30 bg-bad-soft/40 text-ink"
                        : "border-amber-500/30 bg-amber-500/5 text-ink",
                    )}
                  >
                    <div className="font-bold">
                      {selectedAccount.disposition === "frozen"
                        ? "Frozen · inspect before release"
                        : selectedAccount.disposition === "banned" || selectedAccount.liveness === "banned"
                          ? "Banned · official appeal only"
                          : "2FA Waiting · choose the matching recovery path"}
                    </div>
                    <p className="mt-1 text-muted">
                      {selectedAccount.disposition === "frozen"
                        ? "Open Telegram to inspect the restriction. A session recheck does not clear it; keep quarantined until Telegram confirms it is lifted."
                        : selectedAccount.disposition === "banned" || selectedAccount.liveness === "banned"
                          ? "Inspect the client response and use Telegram's official appeal process. TG Lab cannot bypass or clear a ban."
                          : selectedAccount.twofa_wall
                            ? "This session never signed in at the password wall. A cloud-password reset cannot be requested from it."
                            : selectedAccount.twofa_password_stored
                              ? "A saved cloud password is available to reveal after operator confirmation."
                              : "If this is a verified, signed-in session with a missing password, select it under 2FA Waiting and use the guarded preview-and-confirm recovery workflow."}
                    </p>
                  </div>
                )}

                {/* Open — one click: the bridge, the client, the number, the code listener */}
                <div className="space-y-2 pt-1 border-t border-line/50">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => openAccount(preferredClient)}
                      disabled={openMutation.isPending}
                      className="press flex-1 flex items-center justify-center gap-1.5 h-9 px-3 rounded-lg bg-accent text-white text-xs font-bold shadow-xs hover:bg-accent/90 transition-all disabled:opacity-60"
                      title="Start this account's exit bridge, open Telegram on it, copy the number and listen for the code"
                    >
                      {openMutation.isPending ? (
                        <Icon.Spinner size={13} {...ICON} className="animate-spin" />
                      ) : (
                        <Icon.Play size={13} {...ICON} />
                      )}
                      <span>{preferredClient === "android" ? "Open on Android" : "Open in Portable"}</span>
                    </button>
                    <div className="flex h-9 overflow-hidden rounded-lg border border-line bg-surface">
                      {(["portable", "android"] as const).map((mode) => (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => choosePreferred(mode)}
                          className={cx(
                            "press flex w-9 items-center justify-center transition-colors",
                            preferredClient === mode
                              ? "bg-accent-soft text-accent"
                              : "text-muted hover:bg-sunken hover:text-ink",
                          )}
                          title={mode === "android" ? "Open on Android" : "Open in Telegram Portable"}
                        >
                          {mode === "android" ? (
                            <Icon.Mobile size={14} {...ICON} />
                          ) : (
                            <Icon.Zap size={14} {...ICON} />
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                  <BridgeLight state={live?.[preferredClient]} />
                  {live?.portable.signed_in_here && (
                    <p className="flex items-center gap-1 text-2xs text-good">
                      <Icon.Check size={11} {...ICON} />
                      <span>Signed in in its Portable profile — Open reopens it, no sign-in.</span>
                    </p>
                  )}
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
                        Type the number into Telegram — it is on the clipboard. (
                        {codeReader.waitedSeconds}s)
                      </p>
                    </div>
                  ) : (
                    /* STATE C: IDLE */
                    <div className="rounded-lg border border-line bg-surface/50 p-2 space-y-1 text-2xs text-muted">
                      <div className="flex items-center justify-between">
                        <span className="flex items-center gap-1">
                          <Icon.Clock size={11} {...ICON} />
                          <span>
                            {codeReader.phase === "none" || codeReader.phase === "failed"
                              ? "No code came"
                              : "Not listening for a code"}
                          </span>
                        </span>
                        <button
                          type="button"
                          onClick={() => codeReader.requestFresh(OTP_LISTEN_S)}
                          className="press text-accent hover:underline font-semibold"
                          title="Listen for a code that arrives from now on — Open does this by itself"
                        >
                          Listen for a code
                        </button>
                      </div>
                      {(codeReader.phase === "none" || codeReader.phase === "failed") &&
                        codeReader.note && <p className="text-muted">{codeReader.note}</p>}
                    </div>
                  )}

                  {/* 2FA Cloud Password Bar */}
                  {selectedAccount.twofa_present && (
                    <div className="rounded-lg border border-line bg-surface/70 p-2 flex items-center justify-between gap-2 text-2xs">
                      <span className="flex items-center gap-1 text-muted">
                        <Icon.Lock size={10} {...ICON} className="text-accent" />
                        <span>2FA Password:</span>
                      </span>
                      {selected2faPassword ? (
                        <div className="flex items-center gap-1">
                          <span className="font-mono font-bold text-good bg-sunken px-1.5 py-0.5 rounded border border-line">
                            {selected2faPassword}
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

          {statusFilter === "twofa" && (
            <section className="max-h-[300px] shrink-0 overflow-y-auto border-b border-line bg-surface p-3" aria-label="2FA batch recovery">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-xs font-bold text-ink">2FA recovery batch</h3>
                  <p className="mt-0.5 text-2xs leading-relaxed text-muted">
                    Select up to 500 accounts. Preview checks each account; only Telegram's official reset can be queued.
                  </p>
                </div>
                <span className="shrink-0 rounded-md border border-line px-1.5 py-1 text-2xs tabular-nums text-muted">
                  {batchSelectedPhones.length}/500 selected
                </span>
              </div>

              <div className="mt-2 flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setBatchSelectedPhones((current) => Array.from(new Set([...current, ...accounts.map((account) => account.phone)])).slice(0, 500))}
                  disabled={!accounts.length}
                  className="press rounded-md border border-line bg-sunken px-2 py-1.5 text-2xs font-semibold text-ink hover:bg-surface disabled:opacity-50"
                >
                  Select loaded
                </button>
                <button
                  type="button"
                  onClick={() => setBatchSelectedPhones([])}
                  disabled={!batchSelectedPhones.length}
                  className="press rounded-md border border-line px-2 py-1.5 text-2xs font-semibold text-muted hover:bg-sunken disabled:opacity-50"
                >
                  Clear selection
                </button>
                <button
                  type="button"
                  onClick={() => batchPreviewMutation.mutate(batchSelectedPhones)}
                  disabled={!batchSelectedPhones.length || batchPreviewMutation.isPending}
                  className="press rounded-md bg-accent px-2.5 py-1.5 text-2xs font-bold text-white hover:bg-accent/90 disabled:opacity-50"
                >
                  {batchPreviewMutation.isPending ? "Checking…" : "Preview selected"}
                </button>
                {batchId && (
                  <button
                    type="button"
                    onClick={() => {
                      setBatchId(null);
                      store(TWOFA_BATCH_KEY, "");
                      setBatchConfirmArmed(false);
                    }}
                    className="ml-auto rounded-md px-2 py-1.5 text-2xs text-muted hover:bg-sunken hover:text-ink"
                  >
                    Hide batch
                  </button>
                )}
              </div>

              {batchId && (
                <div className="mt-2 rounded-lg border border-line bg-sunken/40 p-2.5">
                  {batchQuery.isLoading ? (
                    <p className="text-2xs text-muted">Loading saved batch…</p>
                  ) : batchQuery.isError ? (
                    <div className="flex items-center justify-between gap-2 text-2xs text-muted">
                      <span>Saved batch is unavailable. Start a new preview.</span>
                      <button type="button" onClick={() => batchQuery.refetch()} className="text-accent hover:underline">Retry</button>
                    </div>
                  ) : batch ? (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-2xs font-bold text-ink">
                          {batch.state === "preview" ? "Preview" : `Batch · ${batch.state.replace(/_/g, " ")}`}
                          <span className="ml-1.5 font-normal text-muted">{batch.total} accounts</span>
                        </p>
                        <p className="text-2xs tabular-nums text-muted">
                          {batch.eligible_count} eligible · {batch.already_active_count} active · {batch.blocked_count} blocked
                        </p>
                      </div>

                      {batch.state === "preview" && (
                        <div className="mt-2 rounded-md border border-amber-500/30 bg-amber-500/5 p-2">
                          <label className="flex items-start gap-2 text-2xs leading-relaxed text-ink">
                            <input
                              type="checkbox"
                              checked={batchConfirmArmed}
                              onChange={(event) => setBatchConfirmArmed(event.target.checked)}
                              className="mt-0.5 accent-accent"
                            />
                            <span>I am authorized to administer these accounts. Queue Telegram's official seven-day password-reset process only for the eligible rows shown.</span>
                          </label>
                          <button
                            type="button"
                            onClick={() => batchConfirmMutation.mutate(batch.batch_id)}
                            disabled={!batchConfirmArmed || batch.eligible_count === 0 || batchConfirmMutation.isPending}
                            className="press mt-2 w-full rounded-md bg-amber-600 px-2.5 py-2 text-2xs font-bold text-white hover:bg-amber-700 disabled:opacity-50"
                          >
                            {batchConfirmMutation.isPending ? "Queueing…" : `Confirm and queue ${batch.eligible_count} reset${batch.eligible_count === 1 ? "" : "s"}`}
                          </button>
                          <p className="mt-1 text-2xs text-muted">Preview expires at {new Date(batch.expires_at).toLocaleTimeString()}.</p>
                        </div>
                      )}

                      {batch.state === "expired" && (
                        <p className="mt-2 text-2xs font-semibold text-amber-700">Preview expired. Select the accounts again and create a fresh preview.</p>
                      )}

                      {(batch.queued_count + batch.running_count + batch.completed_count + batch.waiting_count + batch.restricted_count + batch.failed_count + batch.skipped_count > 0) && (
                        <p className="mt-2 text-2xs text-muted" aria-live="polite">
                          {batch.queued_count} queued · {batch.running_count} running · {batch.completed_count} complete · {batch.waiting_count} waiting · {batch.restricted_count} restricted · {batch.failed_count} need review · {batch.skipped_count} safely skipped
                        </p>
                      )}

                      <div className="mt-2 space-y-1 border-t border-line/70 pt-2">
                        {batch.items.map((item, index) => (
                          <div key={`${item.account_id ?? item.phone_masked}-${index}`} className="flex items-start justify-between gap-2 text-2xs">
                            <span className="font-mono text-muted">{item.phone_masked}</span>
                            <span className="text-right">
                              <span className={cx("font-semibold", item.status === "blocked" || item.status === "failed" || item.status === "skipped" ? "text-bad" : item.status === "completed" ? "text-good" : "text-ink")}>
                                {item.status.replace(/_/g, " ")}
                              </span>
                              {item.waiting_until && <span className="ml-1 text-muted">until {new Date(item.waiting_until).toLocaleString()}</span>}
                              {item.reason && <span className="ml-1 text-muted">· {item.reason}</span>}
                            </span>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : null}
                </div>
              )}
            </section>
          )}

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
                    <div key={acc.phone} className="flex items-stretch">
                      {statusFilter === "twofa" && (
                        <label className="flex shrink-0 items-center px-2" title="Select for a 2FA recovery preview">
                          <input
                            type="checkbox"
                            aria-label={`Select +${acc.phone} for 2FA recovery batch`}
                            checked={batchSelectedPhones.includes(acc.phone)}
                            onChange={(event) => {
                              const checked = event.target.checked;
                              setBatchSelectedPhones((current) => {
                                if (checked) return current.includes(acc.phone) || current.length >= 500 ? current : [...current, acc.phone];
                                return current.filter((phone) => phone !== acc.phone);
                              });
                            }}
                            className="accent-accent"
                          />
                        </label>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          selectAccount(acc.phone);
                          // Explicitly does NOT auto-select app or start workflows per requirement
                        }}
                        className={cx(
                          "press flex-1 flex items-center justify-between p-3 text-left transition-colors border-l-2",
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
                    </div>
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
                Choose an account on the left, then <strong>Open</strong>: Telegram Portable or
                Android starts behind that account's own exit, the number goes onto the clipboard,
                and the login code is read as it arrives.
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
                  One click opens it behind this account's own exit — or use <strong>Open</strong>{" "}
                  on the left.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5 text-left">
                {/* 2. Telegram Android */}
                <button
                  type="button"
                  onClick={() => openAccount("android")}
                  disabled={openMutation.isPending}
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
                      <p className="text-2xs text-muted">An emulator or a device over ADB</p>
                    </div>
                  </div>
                  <p className="text-xs text-muted">
                    The app on the device, its proxy switched to this account's exit; the APK only
                    when it is missing or older.
                  </p>
                  <span className="text-2xs font-bold text-accent flex items-center gap-1">
                    <span>Open on Android</span>
                    <span>→</span>
                  </span>
                </button>

                {/* 3. Telegram Portable */}
                <button
                  type="button"
                  onClick={() => openAccount("portable")}
                  disabled={openMutation.isPending}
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
                    Telegram Desktop in this account's own profile folder, connected only through
                    its exit.
                  </p>
                  <span className="text-2xs font-bold text-accent flex items-center gap-1">
                    <span>Open in Portable</span>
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
                <div className="flex overflow-hidden rounded-lg border border-line bg-surface text-2xs font-semibold">
                  {(["portable", "android"] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => handleSelectClient(mode)}
                      className={cx(
                        "press px-3 py-1.5 transition-colors",
                        selectedClient === mode
                          ? "bg-accent-soft text-accent"
                          : "text-muted hover:bg-sunken hover:text-ink",
                      )}
                    >
                      {mode === "android" ? "Android" : "Portable"}
                    </button>
                  ))}
                </div>

                <span className="text-2xs font-mono text-muted bg-surface px-2.5 py-1 rounded-md border border-line">
                  Target: <strong className="text-ink">+{selectedPhone}</strong>
                </span>
              </div>
              <BridgeLight state={live?.[selectedClient]} className="mb-4 w-full max-w-xl" />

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
                            <span>Telegram on the device, through this account's exit</span>
                          </h4>
                          <p className="text-xs text-muted mt-0.5">
                            The proxy is switched to this account's exit on every open — Android's
                            Telegram keeps one for all its accounts. Telegram{" "}
                            {softwares?.android?.apk_version ?? ""} is installed only when the
                            device lacks it or has an older one.
                          </p>
                        </div>

                        <div className="flex shrink-0 flex-col gap-2">
                          <Button
                            size="lg"
                            variant="primary"
                            onClick={() => openAccount("android")}
                            disabled={openMutation.isPending || !selectedPhone}
                            className="font-bold shadow-md"
                            title="Set up Telegram on the emulator routed through this account's exit"
                          >
                            {openMutation.isPending ? (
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
                        <label className="flex items-center gap-1.5 text-2xs text-muted cursor-pointer">
                          <input
                            type="checkbox"
                            checked={autoType}
                            onChange={(e) => {
                              setAutoType(e.target.checked);
                              store(AUTOTYPE_KEY, e.target.checked ? "1" : "0");
                            }}
                          />
                          <span>Type the code into the app when it arrives</span>
                        </label>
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
                            onClick={() =>
                              injectTextMutation.mutate({
                                text: `+${selectedPhone}`,
                                serial: androidSerial ?? undefined,
                              })
                            }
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
                                ? "Listening for the code…"
                                : "Open starts listening; or Listen for a code on the left"}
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
                            onClick={() =>
                              codeReader.code &&
                              injectTextMutation.mutate({
                                text: codeReader.code,
                                serial: androidSerial ?? undefined,
                              })
                            }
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
                            {selected2faPassword ? (
                              <p className="font-mono text-sm font-bold text-accent">{selected2faPassword}</p>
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
                            {selected2faPassword && (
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
                              onClick={() =>
                                selected2faPassword &&
                                injectTextMutation.mutate({
                                  text: selected2faPassword,
                                  serial: androidSerial ?? undefined,
                                })
                              }
                              disabled={!selected2faPassword || injectTextMutation.isPending}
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
                          {softwares?.android?.adb_available ? "ADB ready" : "ADB not found"}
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
                            {emulator?.state !== "installed" && (
                              <Button
                                size="sm"
                                variant="default"
                                onClick={() => installEmulatorMutation.mutate()}
                                disabled={installEmulatorMutation.isPending || emulatorBusy}
                                title="Fetches LDPlayer's own installer, checks its signature and installs it silently — Windows asks once for its driver"
                              >
                                <Icon.Download size={12} {...ICON} />
                                <span>{emulatorButtonLabel}</span>
                              </Button>
                            )}
                            <CopyButton
                              value='adb install -r "tools/softwares/Telegram.apk"'
                              label="Copy Sideload Command"
                            />
                          </div>
                          {(emulatorBusy || emulator?.state === "failed") && (
                            <p className={cx("font-mono", emulator?.state === "failed" ? "text-bad" : "text-muted")}>
                              {emulator?.state === "failed"
                                ? `LDPlayer 9 was not set up: ${emulator.detail}`
                                : emulator?.detail}
                            </p>
                          )}
                          {emulator?.state === "installed" && (
                            <p className="font-mono text-muted">LDPlayer 9 is installed at {emulator.detail} — start it.</p>
                          )}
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
                      {live?.portable.signed_in_here && (
                        <span className="text-good font-semibold">Signed in here</span>
                      )}
                      {live?.portable.active ? (
                        <span className="text-good font-semibold">Connected</span>
                      ) : (
                        softwares?.portable?.version ?? "v7.3.1"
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
                        onClick={() => openAccount("portable")}
                        disabled={openMutation.isPending || !selectedPhone}
                        className="press flex flex-col items-center justify-center p-3.5 rounded-xl border border-accent bg-accent-soft/30 hover:bg-accent hover:text-white transition-all text-accent"
                      >
                        <Icon.Zap size={18} {...ICON} />
                        <span className="text-xs font-bold mt-1.5">
                          {openMutation.isPending ? "Opening…" : "Open through exit"}
                        </span>
                        <span className="text-[10px] opacity-80">Own profile · proxied</span>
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

                    {portableWaiting && (
                      <div className="mx-auto max-w-md rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-left text-2xs text-ink space-y-2">
                        <p>
                          Telegram has not connected through the exit yet. If it is open and does
                          not, its proxy may be switched off — hand it the proxy again.
                        </p>
                        <Button
                          size="sm"
                          variant="default"
                          onClick={() => openAccount("portable", true)}
                          disabled={openMutation.isPending}
                        >
                          <Icon.Refresh size={12} {...ICON} />
                          <span>Send the proxy again</span>
                        </Button>
                      </div>
                    )}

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
