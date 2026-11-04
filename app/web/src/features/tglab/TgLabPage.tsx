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
  Toggle,
  cx,
  inputClass,
  problemOf,
  type Tone,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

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

const LIGHT_TEXT: Record<Tone, string> = {
  good: "text-good",
  warn: "text-warn",
  bad: "text-bad",
  info: "text-info",
  accent: "text-accent",
  neutral: "text-muted",
};
const LIGHT_DOT: Record<Tone, string> = {
  good: "bg-good",
  warn: "bg-warn",
  bad: "bg-bad",
  info: "bg-info",
  accent: "bg-accent",
  neutral: "bg-line-strong",
};

/** The bridge's own word on what it carries — the *connected through the exit* light. */
function BridgeLight({ state, className }: { state?: TgLabBridgeState; className?: string }) {
  let tone: Tone = "neutral";
  let text = "Not open";
  if (state?.running) {
    if (state.active > 0) {
      tone = "good";
      text = `Connected through the exit · ${state.active}`;
    } else if (state.carried === 0 && state.refused > 0) {
      tone = "bad";
      text = `The exit refused: ${state.last_error ?? "no answer"}`;
    } else if (state.carried > 0) {
      tone = "warn";
      text = `Idle for ${ago(state.idle_s)}`;
    } else {
      tone = "warn";
      text = state.proxy_confirmed ? "Waiting for Telegram to connect" : "Waiting: enable the proxy it offered";
    }
  }
  const detail = state?.running
    ? `Port ${state.port} · ${state.carried} carried · ${state.refused} refused · ` +
      `${Math.round((state.bytes_up + state.bytes_down) / 1024)} KB`
    : "Open starts this account's exit bridge";
  return (
    <Tooltip tip={detail} focusable>
      <div
        className={cx(
          "flex items-center gap-1.5 rounded-control border border-line bg-surface px-2 py-1 text-xs",
          LIGHT_TEXT[tone],
          className,
        )}
      >
        <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", LIGHT_DOT[tone])} />
        <span className="truncate">{text}</span>
      </div>
    </Tooltip>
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

/** The account's state as Inventory stamps it: frozen, banned, alive, or what liveness says. */
function AccountStatusBadge({ account }: { account: AccountSummary | AccountDetail | null }) {
  if (!account) return null;
  if (account.disposition === "frozen") return <Pill value="frozen" kind="plain" size="sm" tone="info" />;
  if (account.disposition === "banned" || account.liveness === "banned") {
    return <Pill value="banned" kind="plain" size="sm" tone="bad" />;
  }
  return <Pill value={account.liveness || "unknown"} kind="liveness" size="sm" />;
}

/** The result of preparing a real client: it's routed through the account's exit, with the
 *  account's own details and the steps for the operator's hand sign-in. No exit credentials. */
function PreparedPanel({ prepared, onDone }: { prepared: TgLabPrepared; onDone: () => void }) {
  const a = prepared.account;
  return (
    <div className="mt-4 space-y-3 rounded-panel border border-line bg-surface p-4 text-left">
      <p className="flex items-center gap-2 text-sm font-semibold text-ink">
        <span className="h-2 w-2 rounded-full bg-good" />
        Routed through this account's exit ({prepared.bridge.exit_kind.toUpperCase()})
      </p>
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <div>
          <dt className="text-xs text-muted">Sign in with</dt>
          <dd className="font-mono text-ink">{a.phone}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Country</dt>
          <dd className="text-ink">{a.country_name || a.country_iso || "International"}</dd>
        </div>
        {a.device?.device && (
          <div className="col-span-2">
            <dt className="text-xs text-muted">Registered device</dt>
            <dd className="text-ink">{a.device.device}</dd>
          </div>
        )}
      </dl>
      {prepared.apk && prepared.apk.action !== "none" && (
        <p className="text-xs text-muted">
          Telegram {prepared.apk.version ?? ""}:{" "}
          <span className="text-ink">
            {prepared.apk.action === "kept" ? "already installed" : prepared.apk.action === "updated" ? "updated" : "installed"}
          </span>
        </p>
      )}
      <ol className="list-inside list-decimal space-y-1 text-sm text-muted">
        {prepared.steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>
      <Button size="sm" variant="ghost" className="text-bad hover:bg-bad-soft" onClick={onDone}>
        Done: close its Telegram and bridge
      </Button>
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
  const selected2faPassword =
    revealed2fa?.phone === selectedPhone ? revealed2fa.value : null;
  const selectAccount = useCallback((phone: string | null) => {
    selectedRef.current = phone;
    setSelectedPhone(phone);
    setRevealed2fa(null);
  }, []);

  const [adbAddress, setAdbAddress] = useState("127.0.0.1:5555");

  // The latest "prepared real client" result (exit routed, account details, steps).
  const [prepared, setPrepared] = useState<TgLabPrepared | null>(null);
  // A prepared client belongs to the account it was prepared for; drop it when the account changes.
  useEffect(() => {
    setPrepared(null);
    setRevealed2fa(null);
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
          toast.success(`Code ${code}`, `Typing it on ${androidSerial}`);
        } else if (copied) {
          toast.success(`Code ${code}`, "On the clipboard");
        } else {
          toast.error(`Code ${code}`, "Type it in: the clipboard refused it");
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
        toast.success(copied ? "2FA password copied" : "2FA password shown", copied ? undefined : "The clipboard refused it"),
      );
    },
    onError: (err, phone) => {
      if (!pageActiveRef.current || selectedRef.current !== phone) return;
      toast.error("Could not reveal 2FA", problemOf(err)?.detail);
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
      const number = copied ? "number copied" : `type +${v.phone}`;
      toast.success(
        v.resendProxy
          ? "Proxy sent again"
          : v.client === "android"
            ? `Telegram ready on ${res.serial}`
            : res.relaunched
              ? "Telegram Portable reopened"
              : "Telegram Portable opened",
        res.signed_in_here
          ? "Signed in already"
          : res.proxy_handed
            ? `Enable the proxy it offers, then sign in · ${number}`
            : `Sign in · ${number}`,
      );
    },
    onError: (err) =>
      toast.error("Could not open", problemOf(err)?.detail),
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
      toast.success("APK shown", res.message);
    },
    onError: (err) => {
      toast.error("APK not found", problemOf(err)?.detail);
    },
  });

  // Launch scrcpy Screen Mirror
  const launchScrcpyMutation = useMutation({
    mutationFn: (params?: { serial?: string; phone?: string }) =>
      api.tglabLaunchScrcpy(params),
    onSuccess: (res) => {
      toast.success("Mirroring", res.message);
    },
    onError: (err) => {
      toast.error("Could not mirror", problemOf(err)?.detail);
    },
  });

  // Sideload / Install APK to Device via ADB
  const installApkMutation = useMutation({
    mutationFn: (params?: { serial?: string }) =>
      api.tglabInstallApk(params),
    onSuccess: (res) => {
      if (res.ok) {
        toast.success("APK installed", res.message);
      } else {
        toast.error("Not installed", res.message);
      }
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Could not install", problemOf(err)?.detail);
    },
  });

  // Connect Wireless ADB / Emulator
  const connectAdbMutation = useMutation({
    mutationFn: (address: string) => api.tglabConnectAdb({ address }),
    onSuccess: (res) => {
      toast.success("ADB connected", res.output || undefined);
      queryClient.invalidateQueries({ queryKey: ["tglab-softwares"] });
    },
    onError: (err) => {
      toast.error("Could not connect", problemOf(err)?.detail);
    },
  });

  // Inject Text into Android App
  const injectTextMutation = useMutation({
    mutationFn: (payload: { text: string; serial?: string }) =>
      api.tglabInjectAdbText(payload),
    onSuccess: (res) => {
      // `ok` is adb's exit code: the request can come back fine with the text not taken.
      if (res.ok) toast.success("Typed", res.text);
      else toast.error("Not typed", res.message);
    },
    onError: (err) => {
      toast.error("Not typed", problemOf(err)?.detail);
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
      toast.error("Could not start it", problemOf(err)?.detail),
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
      toast.error("Could not set it up", problemOf(err)?.detail);
    },
  });

  // Open Isolated Profile Folder Mutation
  const openProfileFolderMutation = useMutation({
    mutationFn: (phone: string) => api.tglabOpenProfileFolder(phone),
    onSuccess: (res) => {
      toast.success("Folder opened", res.message);
    },
    onError: (err) => {
      toast.error("Could not open the folder", problemOf(err)?.detail);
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
      toast.error("Could not close", problemOf(err)?.detail);
    },
  });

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
  const typeIn = (text: string | null | undefined) =>
    text && injectTextMutation.mutate({ text, serial: androidSerial ?? undefined });
  const devices = softwares?.android?.devices ?? [];

  return (
    <Page>
      <PageHeader
        title="TG Lab"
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
                    <CopyButton value={`+${selectedPhone}`} size="sm" write={copyText} />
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
                  <IconButton
                    size="sm"
                    label="Deselect"
                    onClick={() => {
                      selectAccount(null);
                      setSelectedClient(null);
                    }}
                  >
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

              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <Button
                    variant="primary"
                    className="flex-1"
                    loading={openMutation.isPending}
                    onClick={() => openAccount(preferredClient)}
                    title="Starts its exit bridge, opens Telegram, copies the number and listens for the code"
                  >
                    <Icon.Play {...ICON} />
                    {preferredClient === "android" ? "Open on Android" : "Open in Portable"}
                  </Button>
                  <Segmented
                    size="sm"
                    ariaLabel="Client"
                    value={preferredClient}
                    onChange={handleSelectClient}
                    options={[
                      { value: "portable", label: "Portable" },
                      { value: "android", label: "Android" },
                    ]}
                  />
                </div>
                <BridgeLight state={live?.[preferredClient]} />
                {live?.portable.signed_in_here && (
                  <p className="flex items-center gap-1 text-xs text-good">
                    <Icon.Check size={11} {...ICON} />
                    Signed in in its Portable profile
                  </p>
                )}
              </div>

              {codeReader.phase === "found" && codeReader.code ? (
                <div className="rounded-control border border-line bg-sunken p-2.5">
                  <p className="flex items-center justify-between text-xs">
                    <span className="text-good">Login code</span>
                    <span className="font-mono text-muted">{codeReader.codeAgeSeconds}s ago</span>
                  </p>
                  <p className="mt-1 flex items-center justify-between gap-2">
                    <span className="font-mono text-2xl tracking-widest text-good">{codeReader.code}</span>
                    <CopyButton value={codeReader.code} label="Copy" size="sm" write={copyText} />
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
                    title="Read a code that arrives from now on; Open does this itself"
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
                      <CopyButton value={selected2faPassword} size="sm" write={copyText} />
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
                                <span className="ml-1 text-muted">until {new Date(item.waiting_until).toLocaleString()}</span>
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
              hint="Open starts Telegram behind its own exit, copies the number and reads the code"
              icon={<Icon.Phone size={16} {...ICON} />}
            />
          ) : !selectedClient ? (
            <div className="w-full max-w-2xl space-y-3">
              <p className="text-base text-ink">
                Open <span className="font-mono">+{selectedPhone}</span> in
              </p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {(
                  [
                    ["portable", <Icon.Zap key="p" size={16} {...ICON} />, "Telegram Portable", "Its own profile folder, only through its exit"],
                    ["android", <Icon.Mobile key="a" size={16} {...ICON} />, "Telegram Android", "An emulator or a device over ADB, proxy set to its exit"],
                  ] as const
                ).map(([mode, glyph, name, line]) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => openAccount(mode)}
                    disabled={openMutation.isPending}
                    className="flex flex-col gap-1.5 rounded-panel border border-line bg-surface p-4 text-left transition-colors hover:border-accent disabled:opacity-60"
                  >
                    <span className="flex items-center gap-2 text-md font-semibold text-ink">
                      <span className="text-accent">{glyph}</span>
                      {name}
                    </span>
                    <span className="text-sm text-muted">{line}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : selectedClient === "android" ? (
            <Panel
              className="w-full max-w-2xl"
              title="Telegram Android"
              icon={<Icon.Mobile {...ICON} />}
              meta={devices.length ? `${devices.length} device${devices.length === 1 ? "" : "s"}` : "no device"}
              actions={
                <Button
                  variant="primary"
                  loading={openMutation.isPending}
                  onClick={() => openAccount("android")}
                  title="Sets up Telegram on the device behind this account's exit"
                >
                  <Icon.Play {...ICON} />
                  Open through exit
                </Button>
              }
              bodyClassName="space-y-4 p-4"
            >
              <p className="text-sm text-muted">
                Its proxy is set to this account's exit on every open
                {softwares?.android?.apk_version ? ` · Telegram ${softwares.android.apk_version}` : ""}
              </p>

              {prepared?.client === "android" && selectedPhone === prepared.account.phone && (
                <PreparedPanel prepared={prepared} onDone={() => closeMutation.mutate(selectedPhone)} />
              )}

              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  loading={launchScrcpyMutation.isPending}
                  onClick={() => launchScrcpyMutation.mutate({ phone: selectedPhone })}
                >
                  <Icon.Desktop {...ICON} />
                  Mirror the screen
                </Button>
                <Button size="sm" loading={installApkMutation.isPending} onClick={() => installApkMutation.mutate()}>
                  <Icon.Download {...ICON} />
                  Sideload Telegram.apk
                </Button>
                <Button size="sm" variant="ghost" onClick={() => launchApkMutation.mutate()}>
                  <Icon.Document {...ICON} />
                  Show the APK
                </Button>
              </div>

              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink">Type into the app</h3>
                  <label className="flex items-center gap-1.5 text-xs text-muted">
                    <Toggle
                      size="sm"
                      checked={autoType}
                      onChange={(next) => {
                        setAutoType(next);
                        store(AUTOTYPE_KEY, next ? "1" : "0");
                      }}
                      label="Type the code into the app when it arrives"
                    />
                    The code, as it arrives
                  </label>
                </div>
                <ul className="divide-y divide-line rounded-control border border-line">
                  {(
                    [
                      ["Number", `+${selectedPhone}`, `+${selectedPhone}`],
                      [
                        "Code",
                        codeReader.code ?? (codeReader.phase === "waiting" ? "listening" : "none yet"),
                        codeReader.code,
                      ],
                      ...(selectedAccount?.twofa_present
                        ? [["2FA password", selected2faPassword ? "revealed" : "reveal it on the card", selected2faPassword] as const]
                        : []),
                    ] as const
                  ).map(([name, shown, value]) => (
                    <li key={name} className="flex items-center justify-between gap-3 px-3 py-2">
                      <span className="min-w-0">
                        <span className="block text-xs text-muted">{name}</span>
                        <span className={cx("block truncate text-sm", value ? "font-mono text-ink" : "text-faint")}>
                          {shown}
                        </span>
                      </span>
                      <Button size="sm" disabled={!value} loading={injectTextMutation.isPending} onClick={() => typeIn(value)}>
                        Type
                      </Button>
                    </li>
                  ))}
                </ul>
              </section>

              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink">ADB</h3>
                  <span className="font-mono text-xs text-muted">
                    {softwares?.android?.adb_available ? "ready" : "not found"}
                  </span>
                </div>
                {devices.length > 0 ? (
                  <ul className="divide-y divide-line rounded-control border border-line">
                    {devices.map((dev) => (
                      <li key={dev.serial} className="flex items-center justify-between px-3 py-2 text-sm">
                        <span className="flex items-center gap-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-good" />
                          <span className="font-mono text-ink">{dev.serial}</span>
                          {dev.model && <span className="text-muted">{dev.model}</span>}
                        </span>
                        <span className="text-xs text-good">{dev.state}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="space-y-2 rounded-control border border-dashed border-line p-3">
                    <p className="text-sm text-muted">No device or emulator attached</p>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        loading={startEmulatorMutation.isPending}
                        onClick={() => startEmulatorMutation.mutate()}
                      >
                        <Icon.Play {...ICON} />
                        Start the emulator
                      </Button>
                      {emulator?.state !== "installed" && (
                        <Button
                          size="sm"
                          disabled={emulatorBusy}
                          loading={installEmulatorMutation.isPending}
                          onClick={() => installEmulatorMutation.mutate()}
                          title="Fetches LDPlayer's own installer, checks its signature and installs it silently; Windows asks once for its driver"
                        >
                          <Icon.Download {...ICON} />
                          {emulatorButtonLabel}
                        </Button>
                      )}
                      <CopyButton value='adb install -r "tools/softwares/Telegram.apk"'>Copy the sideload command</CopyButton>
                    </div>
                    {(emulatorBusy || emulator?.state === "failed") && (
                      <p className={cx("font-mono text-xs", emulator?.state === "failed" ? "text-bad" : "text-muted")}>
                        {emulator?.state === "failed" ? `LDPlayer 9 was not set up: ${emulator.detail}` : emulator?.detail}
                      </p>
                    )}
                    {emulator?.state === "installed" && (
                      <p className="font-mono text-xs text-muted">LDPlayer 9 is at {emulator.detail}</p>
                    )}
                  </div>
                )}
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    aria-label="ADB address"
                    value={adbAddress}
                    onChange={(e) => setAdbAddress(e.target.value)}
                    placeholder="127.0.0.1:5555"
                    className={cx(inputClass, "font-mono")}
                  />
                  <Button
                    size="sm"
                    className="shrink-0"
                    loading={connectAdbMutation.isPending}
                    onClick={() => connectAdbMutation.mutate(adbAddress)}
                  >
                    Connect
                  </Button>
                </div>
              </section>
            </Panel>
          ) : (
            <Panel
              className="w-full max-w-2xl"
              title="Telegram Portable"
              icon={<Icon.Zap {...ICON} />}
              meta={
                live?.portable.signed_in_here
                  ? "signed in here"
                  : live?.portable.active
                    ? "connected"
                    : softwares?.portable?.version ?? undefined
              }
              actions={
                <Button variant="primary" loading={openMutation.isPending} onClick={() => openAccount("portable")}>
                  <Icon.Play {...ICON} />
                  Open through exit
                </Button>
              }
              bodyClassName="space-y-4 p-4"
            >
              <p className="text-sm text-muted">Its own profile folder for +{selectedPhone}, only through its exit</p>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  loading={openProfileFolderMutation.isPending}
                  onClick={() => openProfileFolderMutation.mutate(selectedPhone)}
                >
                  <Icon.Document {...ICON} />
                  Profile folder
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-bad hover:bg-bad-soft"
                  loading={closeMutation.isPending}
                  onClick={() => closeMutation.mutate(selectedPhone)}
                  title="Ends this account's Telegram and its exit bridge; no other Telegram is touched"
                >
                  <Icon.Close {...ICON} />
                  Close
                </Button>
              </div>

              {portableWaiting && (
                <Callout
                  tone="warn"
                  compact
                  action={
                    <Button size="sm" disabled={openMutation.isPending} onClick={() => openAccount("portable", true)}>
                      <Icon.Refresh {...ICON} />
                      Send the proxy again
                    </Button>
                  }
                >
                  Not connected through the exit yet; its proxy may be off
                </Callout>
              )}

              {prepared?.client === "portable" && selectedPhone === prepared.account.phone && (
                <PreparedPanel prepared={prepared} onDone={() => closeMutation.mutate(selectedPhone)} />
              )}
            </Panel>
          )}
        </main>
      </div>

      {drawerPhone && <AccountDrawer phone={drawerPhone} onClose={() => setDrawerPhone(null)} />}
    </Page>
  );
}
