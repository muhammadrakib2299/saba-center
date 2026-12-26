/**
 * Connecting one of the operator's own Telegram accounts.
 *
 * One screen at a time, because a login that shows you every field at once is a login you
 * get wrong:
 *
 *   phone → code → (cloud password, only if the account has one) → first sync → connected
 *
 * The sync phase is not decoration. Signing in leaves an account that knows none of its own
 * chats and none of its buyers' prices, and the old flow ended there — the operator had to
 * find a Sync button to make the account useful. Now the tasks that do that are queued
 * automatically and reported by id as they run, one line each.
 *
 * The code arrives in the operator's own Telegram app, is typed here, and is used once.
 * It is not stored, not logged and never written to the database — the backend holds it
 * for the moment it takes Telegram to accept it and then forgets it (**I7**). Same for the
 * cloud password.
 *
 * The last phase is not a dead end: it lists every bot, channel and group the account can
 * already reach, so a new buyer is added by picking it out of a list rather than by hunting
 * for a peer id.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import QRCode from "qrcode";

import { api, ApiError } from "../../api/client";
import type { BuyerSummary, Dialog, SellerLogin } from "../../api/client";
import { useCan, useOnAServer } from "../account/session";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  ConfirmDialog,
  Button,
  Callout,
  EmptyState,
  Field,
  Loading,
  Modal,
  Pill,
  Progress,
  SearchInput,
  SecretInput,
  Segmented,
  cx,
  inputClass,
  problemOf,
  selectClass,
} from "../../components/ui";
import { FlowModal } from "../../components/flowModal";
import { Tooltip } from "../../components/tooltip";
import {
  asksBeforeClosing,
  codeHelp,
  connectSteps,
  dismissibleAt,
  stepOf,
  type Phase,
} from "./connectFlow";
import {
  afterRetry,
  allEnded,
  firstSyncLine,
  firstSyncView,
  isSlow,
  noBuyerYet,
  retryKinds,
  type FirstSyncView,
  type Stage,
  type StageStatus,
} from "./firstSync";

const CODE_LENGTH = 5; // what Telegram sends

export function ConnectAccountModal({
  onClose,
  initialPhone,
}: {
  onClose: () => void;
  /** Prefilled when reconnecting a known number, so the operator does not retype a number
   *  the app is showing two inches away. */
  initialPhone?: string;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const onAServer = useOnAServer();
  const mayRun = useCan().can("sellers.manage");

  const [phase, setPhase] = useState<Phase>(() => (onAServer && !initialPhone ? "qr" : "phone"));
  const [phone, setPhone] = useState(initialPhone ?? "");
  const [loginId, setLoginId] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [codeLength, setCodeLength] = useState<number>(CODE_LENGTH);
  const [codeVia, setCodeVia] = useState<string | null>(null);
  const [nextCodeVia, setNextCodeVia] = useState<string | null>(null);
  const [deliveryDetail, setDeliveryDetail] = useState<string | null>(null);
  const [resendAt, setResendAt] = useState<number | null>(null);
  const [password, setPassword] = useState("");
  const [hint, setHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [qrUrl, setQrUrl] = useState<string | null>(null);
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const [qrExpiresAt, setQrExpiresAt] = useState<number | null>(null);
  const [qrExpired, setQrExpired] = useState(false);
  const [connected, setConnected] = useState<SellerLogin | null>(null);
  const userPickedMode = useRef(false);
  const qrAutoStarted = useRef(false);

  // Signing in is not the end of the job. An account that is authorised but never synced
  // knows none of its chats and none of its buyers' prices — so the flow goes on to do that
  // itself rather than leaving a Sync button for the operator to discover.
  const finish = (result: SellerLogin) => {
    setConnected(result);
    setError(null);
    queryClient.invalidateQueries({ queryKey: ["sellers"] });
    setPhase("syncing");
  };

  const fail = (err: unknown) => {
    const problem = problemOf(err);
    setError(problem?.detail ?? (err as ApiError)?.message ?? "That did not work.");
  };

  const qrStart = useMutation({
    mutationFn: async () => {
      if (loginId) {
        await api.sellerCancel(loginId).catch(() => undefined);
        setLoginId(null);
      }
      return api.sellerQrStart();
    },
    onSuccess: (result) => {
      setError(null);
      if (result.status === "connected" || result.status === "already_authorized") {
        finish(result);
        return;
      }
      setLoginId(result.login_id);
      setQrUrl(result.qr_url);
      setQrExpired(false);
      setQrExpiresAt(result.expires_in_s ? Date.now() + result.expires_in_s * 1000 : null);
      setDeliveryDetail(result.delivery_detail ?? null);
    },
    onError: fail,
  });

  useEffect(() => {
    if (
      onAServer &&
      !initialPhone &&
      !userPickedMode.current &&
      phase === "phone" &&
      !loginId &&
      !phone
    ) {
      setPhase("qr");
    }
  }, [onAServer, initialPhone, phase, loginId, phone]);

  useEffect(() => {
    if (phase === "qr" && !loginId && !qrExpired && !qrAutoStarted.current && !qrStart.isPending) {
      qrAutoStarted.current = true;
      qrStart.mutate();
    }
  }, [phase, loginId, qrExpired, qrStart]);

  useEffect(() => {
    if (!qrUrl) {
      setQrDataUrl(null);
      return;
    }
    let active = true;
    QRCode.toDataURL(qrUrl, { errorCorrectionLevel: "M", margin: 2, width: 220 })
      .then((url) => {
        if (active) setQrDataUrl(url);
      })
      .catch(() => {
        if (active) setQrDataUrl(null);
      });
    return () => {
      active = false;
    };
  }, [qrUrl]);

  const qrPoll = useQuery({
    queryKey: ["seller-qr-poll", loginId],
    queryFn: () => api.sellerQrStatus(loginId!),
    enabled: phase === "qr" && !!loginId && !qrExpired,
    refetchInterval: 1500,
    retry: false,
  });

  useEffect(() => {
    const data = qrPoll.data;
    if (!data) return;
    if (data.status === "connected" || data.status === "already_authorized") {
      finish(data);
      return;
    }
    if (data.status === "password_needed") {
      setError(null);
      setHint(data.hint ?? null);
      setPassword("");
      setPhase("password");
      return;
    }
    if (data.status === "qr_expired") {
      setQrExpired(true);
      setQrUrl(null);
      setQrExpiresAt(null);
      setLoginId(null);
      setDeliveryDetail(data.delivery_detail ?? "That QR code expired before it was scanned.");
    }
  }, [qrPoll.data]);

  useEffect(() => {
    if (!qrPoll.error) return;
    const problem = problemOf(qrPoll.error);
    if (problem?.code === "seller.login_expired") {
      setQrExpired(true);
      setQrUrl(null);
      setQrExpiresAt(null);
      setLoginId(null);
      setDeliveryDetail(problem.detail);
      return;
    }
    fail(qrPoll.error);
  }, [qrPoll.error]);

  const applyCodeStep = (result: SellerLogin) => {
    setLoginId(result.login_id);
    setPhone(result.phone ?? phone);
    setExpiresAt(result.expires_in_s ? Date.now() + result.expires_in_s * 1000 : null);
    setCodeLength(result.code_length ?? CODE_LENGTH);
    setCodeVia(result.code_via ?? null);
    setNextCodeVia(result.next_code_via ?? null);
    setDeliveryDetail(result.delivery_detail ?? null);
    setResendAt(result.resend_after_s ? Date.now() + result.resend_after_s * 1000 : null);
    setCode("");
    setPhase("code");
  };

  const start = useMutation({
    mutationFn: async () => {
      if (loginId) {
        await api.sellerCancel(loginId).catch(() => undefined);
        setLoginId(null);
      }
      return api.sellerStart(phone);
    },
    onSuccess: (result) => {
      setError(null);
      if (result.status === "connected" || result.status === "already_authorized") {
        finish(result);
        return;
      }
      applyCodeStep(result);
    },
    onError: fail,
  });

  const resend = useMutation({
    mutationFn: () => api.sellerResend(loginId!),
    onSuccess: (result) => {
      setError(null);
      if (result.status === "connected" || result.status === "already_authorized") {
        finish(result);
        return;
      }
      applyCodeStep(result);
    },
    onError: fail,
  });

  const submitCode = useMutation({
    mutationFn: () => api.sellerCode(loginId!, code),
    onSuccess: (result) => {
      setError(null);
      if (result.status === "password_needed") {
        setHint(result.hint ?? null);
        setPassword("");
        setPhase("password");
        return;
      }
      finish(result);
    },
    onError: (err) => {
      setCode("");
      fail(err);
    },
  });

  const submitPassword = useMutation({
    mutationFn: () => api.sellerPassword(loginId!, password),
    onSuccess: (result) => {
      setError(null);
      finish(result);
    },
    onError: fail,
  });

  const switchMode = (next: "qr" | "phone") => {
    userPickedMode.current = true;
    setError(null);
    if (loginId) {
      api.sellerCancel(loginId).catch(() => undefined);
      setLoginId(null);
    }
    setQrUrl(null);
    setQrExpiresAt(null);
    setQrExpired(false);
    setDeliveryDetail(null);
    if (next === "qr") {
      qrAutoStarted.current = false;
    }
    setPhase(next);
  };

  // The first sync starts when the sign-in lands and is kept through the last step, which says
  // whether it did all its work.
  const syncName = connected?.name || connected?.username || connected?.phone || phone;
  const sync = useFirstSync(
    phase === "syncing" || phase === "done" ? (connected?.phone ?? phone) : null,
    syncName,
    () => setPhase("done"),
  );

  const [leaving, setLeaving] = useState(false);
  const cancel = () => {
    // The code Telegram sent is of no use after this, so it is asked once (§27).
    if (loginId && asksBeforeClosing(phase) && !leaving) {
      setLeaving(true);
      return;
    }
    const activeId = loginId;
    setLoginId(null);
    if (activeId && phase !== "done" && phase !== "syncing") {
      api.sellerCancel(activeId).catch(() => undefined);
    }
    // Closing never stopped the sync, since the worker owns its tasks, but it used to hide it for
    // good without a word (the setup review's S4). It leaves a line now, wherever the account is
    // shown, and the close says so.
    if (phase === "syncing" && !sync.view.settled) {
      toast.info("The first sync goes on", `${syncName}: its First sync line opens it again.`);
    }
    onClose();
  };

  const codeSubtitle =
    codeVia === "email"
      ? "Telegram sent a verification code to your configured login email."
      : codeVia === "email_setup_required"
        ? "Telegram requires email setup on a phone before sending phone codes."
        : codeLength
          ? `Telegram reported a ${codeLength}-digit code (${codeVia ?? "code"}) for ${phone}.`
          : `Enter the verification code Telegram requested for ${phone}.`;

  const titles: Record<Phase, { title: string; subtitle: string; icon: React.ReactNode }> = {
    qr: {
      title: "Connect a Telegram account",
      subtitle: "Scan with Telegram on your phone to link instantly — no SMS or login code needed.",
      icon: <Icon.Secure size={17} {...ICON} />,
    },
    phone: {
      title: "Connect a Telegram account",
      subtitle: "Sign in with the Telegram account you sell from.",
      icon: <Icon.Phone size={17} {...ICON} />,
    },
    code: {
      title: "Enter your code",
      subtitle: codeSubtitle,
      icon: <Icon.Vault size={17} {...ICON} />,
    },
    password: {
      title: "Two-step verification",
      subtitle: "This account has a password; enter it to finish",
      icon: <Icon.Secure size={17} {...ICON} />,
    },
    syncing: {
      title: "Setting up your account",
      subtitle: "Finding your buyers and getting their latest prices.",
      icon: <Icon.Refresh size={17} {...ICON} />,
    },
    done: {
      title: "Account connected",
      subtitle: "Choose which bots and channels this account should work with.",
      icon: <Icon.Check size={17} {...ICON} />,
    },
  };

  const current = titles[phase];

  return (
    <>
      <FlowModal
        title={current.title}
        subtitle={current.subtitle}
        icon={current.icon}
        onClose={cancel}
        dismissible={dismissibleAt(phase)}
        width={phase === "done" ? "lg" : "md"}
        steps={connectSteps(phase)}
        current={stepOf(phase, sync.view.succeeded)}
        error={error}
        footer={
          phase === "qr" ? (
            <>
              <Button onClick={cancel}>Cancel</Button>
              {qrExpired || qrStart.isError ? (
                <>
                  <Button onClick={() => switchMode("phone")}>Use phone number</Button>
                  <Button
                    variant="primary"
                    loading={qrStart.isPending}
                    onClick={() => {
                      setQrExpired(false);
                      setError(null);
                      qrAutoStarted.current = true;
                      qrStart.mutate();
                    }}
                  >
                    <Icon.Refresh size={13} {...ICON} />
                    Refresh QR code
                  </Button>
                </>
              ) : (
                <Button onClick={() => switchMode("phone")}>Use phone number</Button>
              )}
            </>
          ) : phase === "phone" ? (
            <>
              <Button onClick={cancel}>Cancel</Button>
              <Button
                variant="primary"
                loading={start.isPending}
                disabled={phone.replace(/\D/g, "").length < 7}
                onClick={() => start.mutate()}
              >
                <Icon.Sell size={13} {...ICON} />
                Send code
              </Button>
            </>
          ) : phase === "code" ? (
            <>
              <Button onClick={() => switchMode("phone")} disabled={submitCode.isPending}>
                Change number
              </Button>
              {codeVia === "email_setup_required" ? (
                <Button variant="primary" onClick={() => switchMode("qr")}>
                  <Icon.Secure size={13} {...ICON} />
                  Scan QR code
                </Button>
              ) : (
                <Button
                  variant="primary"
                  loading={submitCode.isPending}
                  disabled={code.length < codeLength}
                  onClick={() => submitCode.mutate()}
                >
                  <Icon.Check size={13} {...ICON} />
                  Sign in
                </Button>
              )}
            </>
          ) : phase === "password" ? (
            <>
              <Button onClick={cancel}>Cancel</Button>
              <Button
                variant="primary"
                loading={submitPassword.isPending}
                disabled={password.length < 1}
                onClick={() => submitPassword.mutate()}
              >
                <Icon.Secure size={13} {...ICON} />
                Sign in
              </Button>
            </>
          ) : phase === "syncing" ? (
            sync.view.settled && !sync.view.succeeded ? (
              // Settled with steps that did not do their work: the screen stays and says which (S7).
              <>
                {mayRun && (
                  <Button loading={sync.retry.isPending} onClick={() => sync.retry.mutate()}>
                    <Icon.Refresh size={13} {...ICON} />
                    Try again
                  </Button>
                )}
                <Button variant="primary" onClick={() => setPhase("done")}>
                  Continue
                </Button>
              </>
            ) : (
              // No cancel: the tasks are already queued and the worker owns them. Closing does not
              // stop them, and says so: the sync leaves a line that opens it again (S4).
              <>
                <Button onClick={cancel}>Continue in the background</Button>
                <Button variant="primary" disabled loading>
                  Setting up
                </Button>
              </>
            )
          ) : (
            <Button variant="primary" onClick={onClose}>
              Done
            </Button>
          )
        }
      >
        {(phase === "qr" || phase === "phone") && (
          <div className="mb-4 flex justify-center">
            <Segmented
              ariaLabel="Sign-in method"
              size="sm"
              value={phase}
              onChange={(next) => switchMode(next)}
              options={[
                { value: "qr", label: "QR code" },
                { value: "phone", label: "Phone number" },
              ]}
            />
          </div>
        )}

        {phase === "qr" && (
          <div className="flex flex-col items-center gap-3 text-center">
            {qrExpired || (qrStart.isError && !qrStart.isPending && !qrDataUrl) ? (
              <div className="flex h-[220px] w-[220px] flex-col items-center justify-center gap-2 rounded-control border border-line bg-sunken px-4">
                <Icon.Alert size={22} {...ICON} className="text-warn" />
                <p className="text-sm text-muted">
                  {error ?? deliveryDetail ?? "That QR code could not be loaded."}
                </p>
              </div>
            ) : qrDataUrl ? (
              <img
                src={qrDataUrl}
                alt="Telegram QR sign-in code"
                className="h-[220px] w-[220px] rounded-control border border-line bg-surface p-2"
              />
            ) : (
              <div className="flex h-[220px] w-[220px] items-center justify-center rounded-control border border-line bg-sunken">
                <Loading label="Generating QR code" />
              </div>
            )}

            {!qrExpired && !qrStart.isError && <QrCountdown expiresAt={qrExpiresAt} />}

            <ol className="max-w-sm space-y-1 text-left text-sm text-muted">
              <li>1. Open Telegram on your phone.</li>
              <li>2. Go to Settings &rarr; Devices &rarr; Link Desktop Device.</li>
              <li>3. Point your phone at this QR code.</li>
            </ol>
          </div>
        )}

        {phase === "phone" && (
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              if (phone.replace(/\D/g, "").length >= 7) start.mutate();
            }}
          >
            <Field
              label="Telegram number"
              hint="With the country code; spaces and dashes are fine"
            >
              <input
                autoFocus
                type="tel"
                inputMode="tel"
                placeholder="+44 7700 900123"
                className={cx(inputClass, "h-[38px] font-mono text-lg tracking-wide")}
                value={phone}
                onChange={(event) => setPhone(event.target.value)}
              />
            </Field>

            <p className="text-sm text-muted">{codeHelp(onAServer)}</p>
          </form>
        )}

        {phase === "code" && (
          <div className="space-y-4">
            {deliveryDetail && (
              <Callout
                compact
                tone={codeVia === "email_setup_required" || codeVia === "email" ? "warn" : "info"}
                title={codeVia ? `Delivery: ${codeVia.replaceAll("_", " ")}` : "Code delivery"}
                action={
                  <Button size="sm" onClick={() => switchMode("qr")}>
                    Scan QR instead
                  </Button>
                }
              >
                {deliveryDetail}
              </Callout>
            )}
            {codeVia !== "email_setup_required" && (
              <>
                <CodeInput
                  length={codeLength}
                  value={code}
                  onChange={setCode}
                  onComplete={() => !submitCode.isPending && submitCode.mutate()}
                  disabled={submitCode.isPending}
                />
                <Countdown
                  expiresAt={expiresAt}
                  resendAt={resendAt}
                  nextCodeVia={nextCodeVia}
                  onResend={() => resend.mutate()}
                  resending={resend.isPending}
                />
              </>
            )}
          </div>
        )}

        {phase === "password" && (
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              if (password) submitPassword.mutate();
            }}
          >
            {/* The app's own secret field — typed blind before, then a toggle of its own here;
                one control now, so the label, the hint and Caps Lock all reach it (§253). */}
            <Field label="Cloud password" hint={hint ? `Hint: ${hint}` : undefined}>
              <SecretInput autoFocus autoComplete="off" capsHint className="h-[38px]" value={password} onChange={setPassword} />
            </Field>
            <p className="text-sm text-muted">Checked by Telegram; never saved</p>
          </form>
        )}

        {phase === "syncing" && <FirstSyncProgress name={syncName} view={sync.view} startError={sync.startError} pollError={sync.pollError} slow={sync.slow} />}

        {phase === "done" && connected && (
          <ConnectedSummary login={connected} phone={connected.phone ?? phone} synced={sync.view.succeeded} />
        )}
      </FlowModal>
      {leaving && (
        <ConfirmDialog
          title="Stop signing in?"
          body={`Telegram has already sent the code for ${phone}. Closing cancels this sign-in, and the next one needs a new code.`}
          confirmLabel="Stop signing in"
          cancelLabel="Go on"
          onConfirm={cancel}
          onCancel={() => setLeaving(false)}
        />
      )}
    </>
  );
}

/* ================================================================== first sync */

/* The stages, and how the tasks map onto them, are `firstSync.ts`'s, where the node tests hold
   them. */

/**
 * The first synchronisation, run for the operator instead of left as a button to find: started
 * once when `phone` is set, polled by the ids the start returned, and run again on *Try again*.
 *
 * Every line on its screen is a real task in the worker's queue. Nothing advances on a timer: a
 * stage that says "done" has a task that did its work, and a stage that did not says so rather
 * than completing quietly — which matters, because the whole point of the screen is to be
 * believed.
 */
function useFirstSync(
  phone: string | null,
  name: string,
  onSucceeded: () => void,
  /** The tasks of a sync already started, to follow rather than start one: a sync opened again
   *  from its line. */
  follow?: number[],
) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [ids, setIds] = useState<number[] | null>(follow ?? null);
  const [startError, setStartError] = useState<string | null>(null);
  const kicked = useRef(follow !== undefined);
  // When this screen began to follow the sync: after two minutes it says the sync can be left to
  // run (S5).
  const [since, setSince] = useState<number | null>(follow !== undefined ? Date.now() : null);
  // Every line that opens this account's sync again reads it afresh once it starts, again, and
  // ends.
  const refreshLines = () => queryClient.invalidateQueries({ queryKey: ["first-sync-latest", phone] });
  const announced = useRef(false);

  useEffect(() => {
    if (phone === null || kicked.current) return; // StrictMode double-invokes effects; two syncs is not a retry
    kicked.current = true;
    api
      .startFirstSync(phone)
      .then((result) => {
        setIds(result.tasks.map((task) => task.id));
        setSince(Date.now());
        void refreshLines();
      })
      .catch((error) => {
        setStartError(problemOf(error)?.detail ?? "The sync could not be started.");
        setIds([]);
      });
  }, [phone]);

  const status = useQuery({
    queryKey: ["first-sync", phone, ids],
    queryFn: () => api.firstSyncStatus(phone ?? "", ids ?? []),
    enabled: phone !== null && !!ids && ids.length > 0,
    refetchInterval: (query) => {
      const tasks = query.state.data?.tasks;
      // An answer with no tasks at all means the ids are unknown to the server (pruned, or
      // another installation's): there is nothing to wait for. A failed poll slows down
      // rather than asking every second for as long as the modal is open.
      if (tasks && tasks.length === 0) return false;
      if (tasks && allEnded(tasks)) return false;
      return query.state.status === "error" ? 5000 : 1000;
    },
  });

  const view = firstSyncView({
    ids,
    tasks: status.data?.tasks ?? [],
    answered: status.data !== undefined,
    startError,
  });

  useEffect(() => {
    if (!view.settled || announced.current) return;
    announced.current = true;

    // Everything the sync could have changed, refreshed at once. Prices and Buyers are the
    // two screens the operator is most likely to open next, and a page that still shows the
    // pre-sync world is worse than one that says it is loading.
    for (const key of [
      ["sellers"],
      ["buyers"],
      ["prices"],
      ["price-alerts"],
      ["sell-overview"],
      ["dashboard"],
      ["onboarding"],
      ["notifications"],
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }
    void refreshLines();

    // Only a sync whose every step did its work moves on. One that did not stays on screen and
    // says which steps, with *Try again* and *Continue* (the setup review's S7): it used to move
    // on after 650 ms to a green "Signed in; prices are read through this account from now on",
    // leaving a toast that pointed at the card's *Sync now* — the account check alone.
    if (!view.succeeded) return;
    // Every stage did its work: the chats were read, the history and the prices were read with
    // no problem, and the books were mirrored (S2).
    toast.success(
      "Account connected successfully",
      `${name}: chats read, 90 days of buyer history on record, prices and balances current`,
    );
    const timer = setTimeout(onSucceeded, 650); // let the last tick land before the screen changes
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view.settled]);

  const retry = useMutation({
    // A sync that never started is started whole; otherwise the steps that did not do their
    // work, with the scan when a step after it is among them (`retryKinds`).
    mutationFn: () => api.startFirstSync(phone ?? "", startError ? undefined : retryKinds(view.stages)),
    onSuccess: (result) => {
      // A scan already running for the account (the hourly pass) comes back as the step's task,
      // and is followed like one queued now (S9).
      announced.current = false;
      setIds(startError ? result.tasks.map((task) => task.id) : afterRetry(status.data?.tasks ?? [], result.tasks));
      setSince(Date.now());
      setStartError(null);
      void refreshLines();
    },
    onError: (error) => toast.error("Could not run it again", problemOf(error)?.detail),
  });

  // A poll that fails is said, over what the screen last heard: it spun on without a word,
  // asking every five seconds, for as long as the server did not answer (the setup review's S6).
  const pollError = status.isError ? (problemOf(status.error)?.detail ?? "The app did not answer.") : null;

  // A tick while a sync is followed and not over, so the two minutes are noticed while nothing
  // else on the screen changes; none while the person is still signing in.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (since === null || view.settled) return;
    const timer = setInterval(() => setTick((value) => value + 1), 5_000);
    return () => clearInterval(timer);
  }, [since, view.settled]);

  return { view, startError, retry, pollError, slow: isSlow(view, since, Date.now()) };
}

/** What the first sync's screen draws, from `useFirstSync`. */
function FirstSyncProgress({
  name,
  view,
  startError,
  pollError,
  slow,
}: {
  name: string;
  view: FirstSyncView;
  startError: string | null;
  /** Why the last poll for its progress failed, while it goes on asking. */
  pollError: string | null;
  /** It has run for a couple of minutes: say that it can be left to run. */
  slow: boolean;
}) {
  const { stages, settled, succeeded, incomplete, percentage } = view;
  // The server refuses the start to anybody else, so *Try again* is not offered to them.
  const mayRun = useCan().can("sellers.manage");
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 rounded-control bg-sunken px-4 py-3">
        <span
          className={cx(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-full",
            settled && !succeeded ? "bg-warn text-warn-ink" : "bg-accent text-accent-ink",
          )}
        >
          {!settled ? (
            <Icon.Refresh size={17} {...ICON} className="animate-spin" />
          ) : succeeded ? (
            <Icon.Check size={18} {...ICON} />
          ) : (
            <Icon.Alert size={17} {...ICON} />
          )}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-base font-semibold text-ink">{name}</p>
          <p className="text-sm text-muted">
            {!settled
              ? "Signed in; setting the account up"
              : succeeded
                ? "Setup complete"
                : startError
                  ? "Signed in; the sync did not start"
                  : `Signed in; ${incomplete.length} ${incomplete.length === 1 ? "step needs" : "steps need"} a look`}
          </p>
        </div>
      </div>

      {/* One bar, a stage at a time, so "how much longer" has an answer at a glance. */}
      {!startError && <Progress value={Math.max(percentage, 4)} max={100} />}

      <ul className="space-y-px overflow-hidden rounded-control border border-line">
        {stages.map((stage) => (
          <li key={stage.kind} className="flex items-start gap-2.5 border-b border-line bg-surface px-3.5 py-2.5 last:border-0">
            <StageMark state={stage.status} />
            <span className="min-w-0 flex-1">
              <span className={cx("block text-base", stage.status === "waiting" ? "text-faint" : "text-ink")}>
                {stage.label}
              </span>
              {/* What the task said: why it was skipped or failed, its first problem, or what it
                  found that the steps after it depend on. In its own words, cut to two lines. */}
              {stage.note && (
                <Tooltip tip={stage.note} whenClipped>
                  <span className={cx("mt-0.5 line-clamp-2 break-words text-sm", stage.status === "failed" ? "text-bad" : "text-muted")}>
                    {stage.note}
                  </span>
                </Tooltip>
              )}
            </span>
            <span className={cx("shrink-0 text-sm", STATUS_TONE[stage.status])}>{statusWords(stage)}</span>
          </li>
        ))}
      </ul>

      {/* A step can take minutes: a bot that does not answer is given 45 s, one that answers with a
          menu first about 135 s. After two minutes the screen says that it can be left to run, and
          how to come back to it (S5). */}
      {slow && (
        <p className="text-sm text-muted">
          This can take a few minutes. <strong className="font-semibold text-ink">Continue in the background</strong>{" "}
          leaves it running; its First sync line opens it again.
        </p>
      )}

      {pollError && !settled && (
        <Callout tone="warn" icon={<Icon.Alert size={14} {...ICON} />}>
          Could not read how far the sync has got: {pollError} Asking again every few seconds; the sync itself goes on.
        </Callout>
      )}

      {/* What to do about it, in place. The account is connected either way, and every one of
          these steps is also the scheduler's, so continuing loses nothing. */}
      {settled && !succeeded && (
        <Callout tone={startError ? "bad" : "warn"} icon={<Icon.Alert size={14} {...ICON} />}>
          {startError ? `${startError} ` : ""}
          {noBuyerYet(stages) &&
            "A buyer's bot can be read through this account only once they have chatted: open each buyer's bot in Telegram, press Start, then try again. "}
          The account is connected.{" "}
          {mayRun && (
            <>
              <strong className="font-semibold">Try again</strong> runs {startError ? "the sync" : "these steps"} now;{" "}
            </>
          )}
          {mayRun ? "the" : "The"} app {mayRun ? "also " : ""}runs {startError ? "it" : "them"} on its own schedule.
        </Callout>
      )}
    </div>
  );
}

/**
 * The line a first sync leaves where its account is shown — the journey's next steps, the
 * account's card, its page — while it runs, and for a day after if it did not go through.
 * *View* opens its screen again (the setup review's S4): the dialog that started it was the only
 * way to see it, and closing that lost it for good while the worker carried on.
 */
export function FirstSyncLine({ phone, name, className }: { phone: string; name: string; className?: string }) {
  const [open, setOpen] = useState(false);
  const latest = useQuery({
    queryKey: ["first-sync-latest", phone],
    queryFn: () => api.latestFirstSync(phone),
    refetchInterval: (query) => (firstSyncLine(query.state.data, Date.now())?.running ? 3000 : false),
  });
  const line = firstSyncLine(latest.data, Date.now());
  return (
    <>
      {line && (
        <div className={cx("flex min-w-0 items-center gap-2 text-sm", className)}>
          {line.running ? (
            <Icon.Spinner size={13} {...ICON} className="shrink-0 animate-spin text-accent" />
          ) : (
            <Icon.Alert size={13} {...ICON} className="shrink-0 text-warn" />
          )}
          <span className="min-w-0 flex-1 truncate text-muted">{line.text}</span>
          <Button size="sm" variant="link" onClick={() => setOpen(true)}>
            View
          </Button>
        </div>
      )}
      {open && latest.data && (
        <FirstSyncModal
          phone={phone}
          name={name}
          ids={latest.data.tasks.map((task) => task.id)}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

/** A first sync opened again from its line: the same screen, following the tasks it has, with
 *  *Try again* for the steps that did not go through. Closing it loses nothing; the line stays. */
function FirstSyncModal({
  phone,
  name,
  ids,
  onClose,
}: {
  phone: string;
  name: string;
  ids: number[];
  onClose: () => void;
}) {
  const sync = useFirstSync(phone, name, () => undefined, ids);
  const { settled, succeeded } = sync.view;
  const mayRun = useCan().can("sellers.manage");
  return (
    <Modal
      title="Setting up your account"
      subtitle="Finding your buyers and getting their latest prices."
      icon={<Icon.Refresh size={17} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          {settled && !succeeded && mayRun && (
            <Button loading={sync.retry.isPending} onClick={() => sync.retry.mutate()}>
              <Icon.Refresh size={13} {...ICON} />
              Try again
            </Button>
          )}
          <Button variant="primary" onClick={onClose}>
            {settled ? "Close" : "Continue in the background"}
          </Button>
        </>
      }
    >
      <FirstSyncProgress name={name} view={sync.view} startError={sync.startError} pollError={sync.pollError} slow={sync.slow} />
    </Modal>
  );
}

/* Full literal class strings — Tailwind only emits what it sees written out. */
const STATUS_TONE: Record<StageStatus, string> = {
  waiting: "text-faint",
  running: "text-faint",
  done: "text-faint",
  partial: "text-warn",
  skipped: "text-warn",
  failed: "text-bad",
};

function statusWords(stage: Stage): string {
  switch (stage.status) {
    case "done":
      return "Done";
    case "partial": {
      const count = Math.max(1, stage.problems);
      return `Done · ${count} ${count === 1 ? "problem" : "problems"}`;
    }
    case "skipped":
      return "Skipped";
    case "failed":
      return "Failed";
    case "running":
      return "Working…";
    default:
      return "Waiting";
  }
}

function StageMark({ state }: { state: StageStatus }) {
  if (state === "done") {
    return (
      <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-good text-good-ink">
        <Icon.Check size={11} {...ICON} />
      </span>
    );
  }
  if (state === "partial" || state === "skipped") {
    return (
      <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-warn text-warn-ink">
        {state === "partial" ? <Icon.Alert size={11} {...ICON} /> : <Icon.Minus size={11} {...ICON} />}
      </span>
    );
  }
  if (state === "failed") {
    return (
      <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-bad text-bad-ink">
        <Icon.Alert size={11} {...ICON} />
      </span>
    );
  }
  if (state === "running") {
    return <Icon.Spinner size={16} {...ICON} className="shrink-0 animate-spin text-accent" />;
  }
  return <span className="h-[18px] w-[18px] shrink-0 rounded-full border border-dashed border-line-strong" />;
}

/* ================================================================== code input */

/** One box per digit. Paste fills every box, backspace walks back, and only digits get in
 *  — a code field that lets you type a letter is a code field that wastes an attempt. */
function CodeInput({
  length = CODE_LENGTH,
  value,
  onChange,
  onComplete,
  disabled,
}: {
  length?: number;
  value: string;
  onChange: (next: string) => void;
  onComplete: () => void;
  disabled?: boolean;
}) {
  const count = Math.max(3, Math.min(8, length));
  const refs = useRef<(HTMLInputElement | null)[]>([]);

  useEffect(() => {
    refs.current[Math.min(value.length, count - 1)]?.focus();
  }, [value.length, count]);

  const set = (next: string) => {
    const digits = next.replace(/\D/g, "").slice(0, count);
    onChange(digits);
    if (digits.length === count) onComplete();
  };

  return (
    <div role="group" aria-label="Login code" className="flex justify-center gap-2.5" onPaste={(event) => {
      event.preventDefault();
      set(event.clipboardData.getData("text"));
    }}>
      {Array.from({ length: count }).map((_, index) => (
        <input
          key={index}
          ref={(element) => {
            refs.current[index] = element;
          }}
          aria-label={`Digit ${index + 1} of ${count}`}
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={1}
          disabled={disabled}
          value={value[index] ?? ""}
          onChange={(event) => {
            const digit = event.target.value.replace(/\D/g, "").slice(-1);
            if (!digit) return;
            set(value.slice(0, index) + digit + value.slice(index + 1));
          }}
          onKeyDown={(event) => {
            if (event.key === "Backspace") {
              event.preventDefault();
              set(value.slice(0, Math.max(0, value.length - 1)));
            }
          }}
          className={cx(
            "h-[52px] w-[46px] rounded-control border text-center font-mono text-2xl font-semibold text-ink outline-none transition-colors",
            "bg-surface disabled:opacity-60",
            value[index] ? "border-accent" : "border-line-strong",
            // A filled box has the accent border, so focus is a mark of its own: the focus ring,
            // which is never red (D246).
            "focus:border-focus focus:shadow-[0_0_0_1px_var(--c-focus)]",
          )}
        />
      ))}
    </div>
  );
}

function QrCountdown({ expiresAt }: { expiresAt: number | null }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const left = expiresAt ? Math.max(0, Math.round((expiresAt - now) / 1000)) : null;
  return (
    <p className="flex items-center justify-center gap-1.5 text-sm text-muted">
      <Icon.Clock size={13} {...ICON} className="text-faint" />
      {left === null ? "Waiting for scan…" : `QR valid for ${left}s · awaiting confirmation`}
    </p>
  );
}

function Countdown({
  expiresAt,
  resendAt,
  nextCodeVia,
  onResend,
  resending,
}: {
  expiresAt: number | null;
  resendAt: number | null;
  nextCodeVia: string | null;
  onResend: () => void;
  resending: boolean;
}) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const left = expiresAt ? Math.max(0, Math.round((expiresAt - now) / 1000)) : null;
  const resendLeft = resendAt ? Math.max(0, Math.round((resendAt - now) / 1000)) : null;
  const expired = left !== null && left === 0;
  const nextLabel = nextCodeVia ? ` via ${nextCodeVia.replaceAll("_", " ")}` : "";

  return (
    <p className="flex flex-wrap items-center justify-center gap-2 text-sm text-muted">
      {expired ? (
        <>
          <Icon.Alert size={13} {...ICON} className="text-warn" />
          That code has expired.
        </>
      ) : (
        <>
          <Icon.Clock size={13} {...ICON} className="text-faint" />
          {left === null
            ? "Waiting for the code"
            : `Expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}
        </>
      )}
      <button
        type="button"
        onClick={onResend}
        disabled={resending || (resendLeft !== null && resendLeft > 0)}
        className="font-medium text-accent hover:underline disabled:opacity-50"
      >
        {resending
          ? "Sending…"
          : resendLeft !== null && resendLeft > 0
            ? `Resend${nextLabel} in ${resendLeft}s`
            : `Send a new one${nextLabel}`}
      </button>
    </p>
  );
}

/* ============================================================ connected summary */

function ConnectedSummary({
  login,
  phone,
  synced,
}: {
  login: SellerLogin;
  phone: string;
  /** Whether every step of the first sync did its work. A person who chose *Continue* over
   *  steps that did not was shown the same green line as one whose sync went through (S7). */
  synced: boolean;
}) {
  return (
    <div className="space-y-4">
      <div className={cx("flex items-center gap-3 rounded-control px-4 py-3", synced ? "bg-good-soft" : "bg-sunken")}>
        <span
          className={cx(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-full",
            synced ? "bg-good text-good-ink" : "bg-warn text-warn-ink",
          )}
        >
          {synced ? <Icon.Check size={18} {...ICON} /> : <Icon.Alert size={17} {...ICON} />}
        </span>
        <div className="min-w-0">
          <p className={cx("truncate text-base font-semibold", synced ? "text-good" : "text-ink")}>
            {login.name || login.phone || phone}
            {login.username && <span className="ml-1.5 font-normal">@{login.username}</span>}
          </p>
          <p className={cx("text-sm", synced ? "text-good" : "text-muted")}>
            {synced
              ? "Signed in; prices are read through this account from now on"
              : "Signed in; the steps of its first sync that did not finish run again on the app's schedule"}
          </p>
        </div>
      </div>

      <DialogPicker phone={login.phone ?? phone} initial={login.dialogs} />
    </div>
  );
}

/* ================================================================ dialog picker */

/* --------------------------------------------------------- recognising buyers */

type Recognition = { buyerKey: string; buyerName: string; strength: "exact" | "likely" };

const handleRoot = (handle: string | null | undefined): string =>
  (handle ?? "").replace(/^@/, "").toLowerCase().trim();

/**
 * Does this reachable chat look like one of our own buyers, so we can pre-select it?
 *
 * A bot is matched *exactly* — same pinned peer id, or same @handle — because there is no
 * guessing involved and the match is safe to act on. A channel or group is only ever
 * "likely": we accept it when the buyer's whole display name sits inside the chat title, or
 * the buyer's handle survives inside the chat's @username/title once punctuation is stripped.
 * We keep that deliberately strict — a wrong channel would feed the wrong prices in — and we
 * still leave the final click to the operator, with the guessed buyer shown pre-filled.
 */
function recognizeBuyer(dialog: Dialog, buyers: BuyerSummary[]): Recognition | null {
  const uname = handleRoot(dialog.username);
  if (dialog.kind === "bot") {
    for (const buyer of buyers) {
      const root = handleRoot(buyer.bot_handle);
      if ((buyer.peer_id && buyer.peer_id === dialog.peer_id) || (root && uname && root === uname))
        return { buyerKey: buyer.key, buyerName: buyer.display_name, strength: "exact" };
    }
    return null;
  }
  const title = dialog.title.toLowerCase();
  const titleAlnum = title.replace(/[^a-z0-9]/g, "");
  for (const buyer of buyers) {
    const name = buyer.display_name.toLowerCase().trim();
    const root = handleRoot(buyer.bot_handle);
    const nameHit = name.length >= 4 && title.includes(name);
    const handleHit = root.length >= 4 && (uname.includes(root) || titleAlnum.includes(root));
    if (nameHit || handleHit)
      return { buyerKey: buyer.key, buyerName: buyer.display_name, strength: "likely" };
  }
  return null;
}

/**
 * Everything the account can already reach. A bot becomes a buyer; a channel becomes a
 * price feed for one. Both start switched off — nothing added here can sell anything until
 * someone reviews a transcript and turns it on.
 */
export function DialogPicker({
  phone,
  initial,
  source = "live",
  bounded = true,
  onReconnect,
}: {
  phone: string;
  initial?: Dialog[];
  /**
   * Where the list comes from before anyone asks for anything.
   *
   * `"live"` dials the account and enumerates up to 500 conversations — the most
   * flood-wait-prone call in the app. That is the right thing during a connect, where there
   * is no scan yet, and it is the wrong thing on a tab: clicking *Bots & channels* was
   * spending that call to redraw a list the hourly scan had already written down, and the
   * Conversations tab beside it was already drawing from the record.
   *
   * `"stored"` reads the scan. A *Read from Telegram* button is still there for the operator
   * who has just joined a channel and does not want to wait an hour for it.
   */
  source?: "live" | "stored";
  /** Cap the list at 360px and scroll it internally — right in a modal, wrong in a panel
   *  on a page that scrolls perfectly well by itself. */
  bounded?: boolean;
  /** Called from the dead-session error state, so the operator can fix it in place. */
  onReconnect?: (phone: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<"all" | "bot" | "channel" | "group">("all");
  const [buyerFor, setBuyerFor] = useState<Record<number, string>>({});
  const [live, setLive] = useState(source === "live");

  const dialogs = useQuery({
    queryKey: live ? ["seller-dialogs", phone] : ["seller-reachable", phone],
    queryFn: () => (live ? api.sellerDialogs(phone) : api.sellerReachable(phone)),
    initialData: live ? initial : undefined,
    staleTime: 60_000,
  });
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers(false) });

  // Which reachable chats look like our own buyers. Computed once from both reads and reused
  // for the pre-fill, the ordering and the row badges below.
  const recognitionOf = useMemo(() => {
    const map = new Map<number, Recognition>();
    const known = buyers.data ?? [];
    for (const dialog of dialogs.data ?? []) {
      const match = recognizeBuyer(dialog, known);
      if (match) map.set(dialog.peer_id, match);
    }
    return map;
  }, [dialogs.data, buyers.data]);

  const attach = useMutation({
    mutationFn: ({ dialog, buyerKey }: { dialog: Dialog; buyerKey?: string }) =>
      api.sellerAttach(phone, {
        peer_id: dialog.peer_id,
        kind: dialog.kind,
        title: dialog.title,
        username: dialog.username,
        buyer_key: buyerKey ?? null,
      }),
    onSuccess: (result, variables) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      const messages: Record<string, string> = {
        buyer_added: `${variables.dialog.title} is now a buyer — inactive, with live runs off.`,
        already_a_buyer: `${variables.dialog.title} was already a buyer.`,
        channel_attached: `${variables.dialog.title} will be read for prices.`,
        already_attached: `${variables.dialog.title} was already attached.`,
      };
      toast.success("Added", messages[result.status] ?? result.status);
    },
    onError: (error) =>
      toast.error("Could not add that", problemOf(error)?.detail ?? (error as Error).message),
  });

  const filtered = useMemo(() => {
    const rows = dialogs.data ?? [];
    const needle = query.trim().toLowerCase();
    const rank = (row: Dialog) => {
      const match = recognitionOf.get(row.peer_id);
      if (!match) return 2;
      return match.strength === "exact" ? 0 : 1;
    };
    return rows
      .filter(
        (row) =>
          (kind === "all" || row.kind === kind) &&
          (!needle ||
            row.title.toLowerCase().includes(needle) ||
            (row.username ?? "").toLowerCase().includes(needle)),
      )
      .sort((a, b) => rank(a) - rank(b));
  }, [dialogs.data, query, kind, recognitionOf]);

  const counts = useMemo(() => {
    const rows = dialogs.data ?? [];
    return {
      all: rows.length,
      bot: rows.filter((row) => row.kind === "bot").length,
      channel: rows.filter((row) => row.kind === "channel").length,
      group: rows.filter((row) => row.kind === "group").length,
    };
  }, [dialogs.data]);

  const knownPeers = useMemo(
    () => new Set((buyers.data ?? []).map((buyer) => buyer.peer_id).filter(Boolean) as number[]),
    [buyers.data],
  );

  // Price channels already attached to a buyer, by channel id: a followed channel the scan
  // linked on its own shows as the feed it is, rather than being offered for attaching again.
  const feedFor = useMemo(() => {
    const map = new Map<number, string>();
    for (const buyer of buyers.data ?? [])
      for (const channel of buyer.channels ?? [])
        if (channel.peer_id) map.set(channel.peer_id, buyer.display_name);
    return map;
  }, [buyers.data]);

  // The recognised chats we have not already added — what the banner offers to add in one go.
  const recognized = useMemo(
    () =>
      (dialogs.data ?? [])
        .map((dialog) => ({ dialog, match: recognitionOf.get(dialog.peer_id) }))
        .filter((row): row is { dialog: Dialog; match: Recognition } => {
          return (
            Boolean(row.match) &&
            !knownPeers.has(row.dialog.peer_id) &&
            !feedFor.has(row.dialog.peer_id)
          );
        }),
    [dialogs.data, recognitionOf, knownPeers, feedFor],
  );

  // Pre-select the guessed buyer for each recognised channel, once, without ever overwriting a
  // choice the operator has since made.
  const prefilled = useRef(false);
  useEffect(() => {
    if (prefilled.current || !dialogs.data || !buyers.data) return;
    prefilled.current = true;
    const seed: Record<number, string> = {};
    for (const { dialog, match } of recognized)
      if (dialog.kind !== "bot") seed[dialog.peer_id] = match.buyerKey;
    if (Object.keys(seed).length) setBuyerFor((current) => ({ ...seed, ...current }));
  }, [dialogs.data, buyers.data, recognized]);

  const [addingAll, setAddingAll] = useState(false);
  const addAllRecognized = async () => {
    setAddingAll(true);
    let added = 0;
    try {
      for (const { dialog, match } of recognized) {
        const needsBuyer = dialog.kind !== "bot";
        const buyerKey = needsBuyer ? (buyerFor[dialog.peer_id] ?? match.buyerKey) : null;
        if (needsBuyer && !buyerKey) continue; // operator cleared the guess - leave it for them
        await api.sellerAttach(phone, {
          peer_id: dialog.peer_id,
          kind: dialog.kind,
          title: dialog.title,
          username: dialog.username,
          buyer_key: buyerKey,
        });
        added += 1;
      }
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      if (added)
        toast.success(
          "Added",
          `${added} recognised ${added === 1 ? "chat" : "chats"} added - all inactive, with live runs off.`,
        );
    } catch (error) {
      toast.error("Could not add them all", problemOf(error)?.detail ?? (error as Error).message);
    } finally {
      setAddingAll(false);
    }
  };

  if (dialogs.isLoading) return <Loading label="Reading this account's chats" />;
  // A dead session answers 409, not an empty list. Drawing "Nothing matches" for that read as
  // "this account has no bots" — the error state says what actually happened, and offers a
  // reconnect, which is the only thing that fixes it.
  if (dialogs.isError) {
    const problem = problemOf(dialogs.error);
    const gone = problem?.code === "resource.conflict";
    return (
      <div className="space-y-3">
        <Callout tone={gone ? "warn" : "bad"} icon={<Icon.Alert size={14} {...ICON} />}>
          {gone
            ? (problem?.detail ??
              "This account is no longer authorised; reconnect it to read its chats")
            : (problem?.detail ?? "This account's chats could not be read.")}
        </Callout>
        <div className="flex gap-2">
          <Button onClick={() => dialogs.refetch()} loading={dialogs.isFetching}>
            <Icon.Refresh size={13} {...ICON} />
            Try again
          </Button>
          {gone && onReconnect && (
            <Button variant="primary" onClick={() => onReconnect(phone)}>
              <Icon.Refresh size={13} {...ICON} />
              Reconnect this account
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={query} onChange={setQuery} placeholder="Find a bot or channel" className="w-56" />
        <Segmented
          size="sm"
          ariaLabel="Which chats"
          value={kind}
          onChange={setKind}
          options={(["all", "bot", "channel", "group"] as const).map((option) => ({
            value: option,
            label: option === "all" ? "All" : `${option[0].toUpperCase()}${option.slice(1)}s`,
            count: counts[option],
          }))}
        />
        <Button
          variant="ghost"
          className="ml-auto"
          onClick={() => (live ? dialogs.refetch() : setLive(true))}
          loading={dialogs.isFetching}
          title={
            live
              ? "Ask Telegram for this account's chat list again"
              : "Ask Telegram now — the record catches up within the hour anyway"
          }
        >
          <Icon.Refresh size={13} {...ICON} />
          {live ? "Refresh" : "Read from Telegram"}
        </Button>
      </div>

      {!live && (
        <p className="text-xs text-faint">From the chat list on record, re-read hourly</p>
      )}

      {recognized.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-control border border-accent-line bg-accent-soft px-3 py-2">
          <Icon.Check size={15} {...ICON} className="shrink-0 text-accent" />
          <p className="text-sm text-ink">
            Recognised <strong className="font-semibold">{recognized.length}</strong> from your
            buyers
            {(() => {
              const bots = recognized.filter((row) => row.dialog.kind === "bot").length;
              const feeds = recognized.length - bots;
              const bits = [
                bots ? `${bots} bot${bots === 1 ? "" : "s"}` : null,
                feeds ? `${feeds} price feed${feeds === 1 ? "" : "s"}` : null,
              ].filter(Boolean);
              return bits.length ? ` \u2014 ${bits.join(" and ")}, pre-selected below.` : ".";
            })()}
          </p>
          <Button
            variant="primary"
            className="ml-auto"
            loading={addingAll}
            onClick={addAllRecognized}
          >
            <Icon.Plus size={13} {...ICON} />
            Add all recognised
          </Button>
        </div>
      )}

      <div className={cx("rounded-control border border-line", bounded && "max-h-[360px] overflow-auto")}>
        {filtered.length === 0 ? (
          <EmptyState
            title={counts.all === 0 && !live ? "This account's chats have not been read yet" : "Nothing matches"}
            hint={
              counts.all === 0 && !live
                ? "Read every hour on its own, or read from Telegram now"
                : "Only bots, channels and groups are listed — private chats are skipped."
            }
            icon={<Icon.Search size={18} {...ICON} />}
            compact
            action={
              counts.all === 0 && !live ? (
                <Button variant="primary" onClick={() => setLive(true)}>
                  <Icon.Refresh size={13} {...ICON} />
                  Read from Telegram
                </Button>
              ) : undefined
            }
          />
        ) : (
          <ul>
            {filtered.map((dialog) => {
              const feed = feedFor.get(dialog.peer_id);
              const already = knownPeers.has(dialog.peer_id) || !!feed;
              const needsBuyer = dialog.kind !== "bot";
              const chosen = buyerFor[dialog.peer_id] ?? "";
              return (
                <li
                  key={dialog.peer_id}
                  className="row-hover flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0"
                >
                  <span className="shrink-0 text-faint">
                    {dialog.kind === "bot" ? (
                      <Icon.Buyers size={15} {...ICON} />
                    ) : dialog.kind === "channel" ? (
                      <Icon.Megaphone size={15} {...ICON} />
                    ) : (
                      <Icon.Users size={15} {...ICON} />
                    )}
                  </span>

                  <div className="min-w-0 flex-1">
                    <p className="truncate text-base font-medium text-ink">
                      {dialog.title}
                      {dialog.verified && (
                        <Icon.Check size={11} {...ICON} className="ml-1 inline text-accent" />
                      )}
                    </p>
                    <p className="truncate text-xs text-faint">
                      {dialog.username ? `@${dialog.username}` : `id ${dialog.peer_id}`}
                      {dialog.participants ? ` · ${dialog.participants.toLocaleString()} members` : ""}
                    </p>
                  </div>

                  {feed ? (
                    <Pill value={`prices for ${feed}`} kind="plain" tone="info" />
                  ) : already ? (
                    <Pill value="known" kind="plain" tone="info" />
                  ) : null}
                  {!already &&
                    (() => {
                      const match = recognitionOf.get(dialog.peer_id);
                      if (!match) return null;
                      return match.strength === "exact" ? (
                        <Pill value="recognised" kind="plain" tone="good" />
                      ) : (
                        <Pill value="suggested" kind="plain" tone="warn" />
                      );
                    })()}

                  {/* The select is boxed rather than given a width class: `selectClass`
                      already carries `w-full`, and a second width utility on the same
                      element is a coin toss over which one the stylesheet emits last. */}
                  {needsBuyer && !already && (
                    <div className="w-[160px] shrink-0">
                      <select
                        aria-label={`The buyer behind ${dialog.title || "this chat"}`}
                        value={chosen}
                        onChange={(event) =>
                          setBuyerFor((current) => ({
                            ...current,
                            [dialog.peer_id]: event.target.value,
                          }))
                        }
                        className={selectClass}
                      >
                        <option value="">Prices for…</option>
                        {(buyers.data ?? []).map((buyer) => (
                          <option key={buyer.key} value={buyer.key}>
                            {buyer.display_name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {/* `already` covers a peer that is a buyer as well as one that is a feed.
                      Only `feed` used to suppress this, so the four buyers this account
                      talks to every day each carried a **known** pill and a live *Add
                      buyer* beside it — the most prominent control on the tab, on four rows
                      where pressing it can only answer *already a buyer*. */}
                  {!already && (
                    <Button
                      variant={needsBuyer ? "secondary" : "primary"}
                      className="shrink-0"
                      disabled={needsBuyer && !chosen}
                      loading={
                        attach.isPending && attach.variables?.dialog.peer_id === dialog.peer_id
                      }
                      onClick={() =>
                        attach.mutate({ dialog, buyerKey: needsBuyer ? chosen : undefined })
                      }
                    >
                      <Icon.Plus size={13} {...ICON} />
                      {dialog.kind === "bot" ? "Add buyer" : "Attach"}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <p className="text-sm text-muted">Known buyers link on their own; one added here starts inactive</p>
    </div>
  );
}
