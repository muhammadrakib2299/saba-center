/**
 * Connects → Proxy's two connect flows, built the way *Connect a Telegram account* is built: one
 * screen at a time, a step strip that never changes length, the error said above the form, and
 * a last step that reports what really happened rather than a timer.
 *
 *   The proxy account   account → test → exits → done    (ConnectProviderModal)
 *   A single proxy      details → test → saved            (AddProxyModal)
 *
 * Asked by the operator on 2026-10-07 — "connect proxy account profile dynamically like
 * telegram account connection" (todo.md §7). The proxy account is kookeey's security identity:
 * every imported account's exit is built from it, so connecting it here puts it to work on the
 * very next dial, with no file to edit and no restart. A single proxy is an exit a provider
 * handed over, kept for imported accounts and offered by name in *Change proxy*.
 *
 * Nothing secret comes back from the server. The security pass and a proxy password are sent
 * once, and the fields that held them are emptied as soon as they are kept.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type {
  ExitKind,
  ProviderInput,
  ProxyInput,
  ProxyProvider,
  ProxyRow,
  ProxyTest,
} from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Field,
  Loading,
  Modal,
  SecretInput,
  Segmented,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { readProxyLine } from "./proxyLine";

/** What a failed dial means, in the words the operator acts on. */
const REASON: Record<string, string> = {
  auth_failed: "The credentials were refused",
  refused: "The exit refused the connection",
  unreachable: "The exit is not answering",
  dns_failed: "The host will not resolve",
  unsupported: "That type cannot be dialled",
  no_proxy: "There is no exit to dial",
  tcp_only: "Only reachability could be tested",
};

/** The connect flows' step strip — the marks and spacing of *Connect a Telegram account*. */
export function StepStrip({ steps, index }: { steps: string[]; index: number }) {
  return (
    <ol className="mb-5 flex items-center gap-2">
      {steps.map((label, position) => {
        const done = position < index;
        const active = position === index;
        return (
          <li key={label} className="flex flex-1 items-center gap-2">
            <span
              className={cx(
                "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-xs font-bold",
                done
                  ? "bg-good text-good-ink"
                  : active
                    ? "bg-accent text-accent-ink"
                    : "bg-sunken text-faint",
              )}
            >
              {done ? <Icon.Check size={12} /> : position + 1}
            </span>
            <span
              className={cx(
                "text-sm font-medium",
                active ? "text-ink" : done ? "text-muted" : "text-faint",
              )}
            >
              {label}
            </span>
            {position < steps.length - 1 && (
              <span className={cx("h-px flex-1", done ? "bg-good" : "bg-line")} />
            )}
          </li>
        );
      })}
    </ol>
  );
}

function ErrorLine({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p className="mb-4 flex items-start gap-2 rounded-[6px] bg-bad-soft px-3 py-2 text-base text-bad">
      <Icon.Alert size={14} className="mt-px shrink-0" />
      <span>{message}</span>
    </p>
  );
}

/** The grey list of plain facts under a form — each item exactly two flex children (§ the
 *  Telegram flow's own note: a sentence split across children gets its words spaced apart). */
function Notes({ items }: { items: { icon: ReactNode; text: ReactNode }[] }) {
  return (
    <ul className="space-y-1.5 rounded-[6px] bg-sunken px-3.5 py-3 text-sm leading-relaxed text-muted">
      {items.map((item, index) => (
        <li key={index} className="flex gap-2">
          <span className="mt-0.5 shrink-0 text-faint">{item.icon}</span>
          <span>{item.text}</span>
        </li>
      ))}
    </ul>
  );
}

/** What the far side answered, as the test step shows it. */
function TestAnswer({ answer, through }: { answer: ProxyTest; through: string }) {
  return answer.ok ? (
    <div className="flex items-start gap-3 rounded-[6px] bg-good-soft px-3.5 py-3 text-good">
      <Icon.Check size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0">
        <p className="text-base font-semibold">Telegram answered through it</p>
        <p className="mt-0.5 truncate font-mono text-sm">
          {through} · {answer.ms} ms
        </p>
      </div>
    </div>
  ) : (
    <div className="flex items-start gap-3 rounded-[6px] bg-bad-soft px-3.5 py-3 text-bad">
      <Icon.Alert size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0">
        <p className="text-base font-semibold">{REASON[answer.code] ?? "It did not get through"}</p>
        <p className="mt-0.5 text-sm">{answer.detail}</p>
      </div>
    </div>
  );
}

function problem(err: unknown): string {
  return problemOf(err)?.detail ?? (err as ApiError)?.message ?? "That did not work.";
}

/* ======================================================================= the proxy account */

type ProviderPhase = "account" | "tested" | "exits" | "done";

const PROVIDER_STEPS = ["Account", "Test", "Exits", "Done"];
const PROVIDER_INDEX: Record<ProviderPhase, number> = { account: 0, tested: 1, exits: 2, done: 3 };

/**
 * *Connect the proxy account* — kookeey's security identity, typed in, tested against the
 * gateway, kept sealed, and put to work: the last two steps dial every exit with it and offer to
 * verify the accounts it had left unreachable, so the operator watches them come back.
 */
export function ConnectProviderModal({
  provider,
  onClose,
}: {
  provider: ProxyProvider | undefined;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<ProviderPhase>("account");
  const [name, setName] = useState("");
  const [pass, setPass] = useState("");
  const [developer, setDeveloper] = useState(provider?.developer_id ?? "");
  const [answer, setAnswer] = useState<ProxyTest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState<ProxyRow[]>([]);

  // Opened before the card has loaded (`?provider=1` straight from the palette), the box would
  // stay empty though the imported exits already know the id. Filled once, never over typing.
  useEffect(() => {
    if (provider?.developer_id) setDeveloper((typed) => typed || provider.developer_id || "");
  }, [provider?.developer_id]);

  const identity = (): ProviderInput => ({
    security_name: name.trim(),
    security_pass: pass.trim(),
    developer_id: developer.trim() || null,
  });
  const ready = name.trim().length > 0 && pass.trim().length > 0;
  const through = provider?.gateway ?? "the kookeey gateway";

  const test = useMutation({
    mutationFn: () => api.testProxyProvider(identity()),
    onSuccess: (result) => {
      setError(null);
      setAnswer(result);
      setPhase("tested");
    },
    onError: (err) => setError(problem(err)),
  });

  const connect = useMutation({
    mutationFn: () => api.connectProxyProvider(identity()),
    onSuccess: () => {
      setError(null);
      setPass(""); // kept and sealed now: it has no business staying in this page's memory
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setPhase("exits");
    },
    onError: (err) => {
      setPhase("account");
      setError(problem(err));
    },
  });

  const titles: Record<ProviderPhase, { title: string; subtitle: string; icon: ReactNode }> = {
    account: {
      title: provider?.source === "app" ? "Replace the proxy account" : "Connect the proxy account",
      subtitle: "kookeey's security identity — every imported account's exit is built from it.",
      icon: <Icon.Globe size={17} />,
    },
    tested: {
      title: answer?.ok ? "The gateway let it through" : "The gateway turned it away",
      subtitle: answer?.ok
        ? "Connect it to use it from the very next dial."
        : "Nothing was kept. Check the two values on kookeey's Security page.",
      icon: answer?.ok ? <Icon.Check size={17} /> : <Icon.Alert size={17} />,
    },
    exits: {
      title: "Checking the exits",
      subtitle: "Every exit in service, dialled with the identity you just connected.",
      icon: <Icon.Refresh size={17} />,
    },
    done: {
      title: "Proxy account connected",
      subtitle: "In use from the very next dial — no file to edit, no restart.",
      icon: <Icon.Check size={17} />,
    },
  };
  const current = titles[phase];

  return (
    <Modal
      title={current.title}
      subtitle={current.subtitle}
      icon={current.icon}
      onClose={onClose}
      footer={
        phase === "account" ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="primary"
              loading={test.isPending}
              disabled={!ready}
              onClick={() => test.mutate()}
            >
              <Icon.Refresh size={13} />
              Test connection
            </Button>
          </>
        ) : phase === "tested" ? (
          answer?.ok ? (
            <>
              <Button onClick={() => setPhase("account")} disabled={connect.isPending}>
                Back
              </Button>
              <Button variant="primary" loading={connect.isPending} onClick={() => connect.mutate()}>
                <Icon.Check size={13} />
                Connect
              </Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setPhase("account")}>
              Edit the values
            </Button>
          )
        ) : phase === "exits" ? (
          // No cancel: the check is already running server-side, and closing would only hide
          // its answer — the same call the Telegram flow makes about its first sync.
          <Button variant="primary" disabled loading>
            Checking
          </Button>
        ) : (
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        )
      }
    >
      <StepStrip steps={PROVIDER_STEPS} index={PROVIDER_INDEX[phase]} />
      <ErrorLine message={error} />

      {phase === "account" && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (ready && !test.isPending) test.mutate();
          }}
        >
          <Field
            label="Security name"
            hint="kookeey.net → Residential → Proxy Generator → Security · Proxy username"
          >
            <input
              autoFocus
              className={cx(inputClass, "h-[38px] font-mono")}
              value={name}
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
          <Field label="Security pass" hint="The same page · Proxy password">
            <SecretInput
              autoComplete="new-password"
              capsHint
              className="h-[38px] font-mono"
              value={pass}
              onChange={setPass}
            />
          </Field>
          <Field
            label="Developer ID"
            hint={
              provider?.developer_id
                ? "Read from your imported exits. Not a secret."
                : "The number every kookeey proxy username starts with. Not a secret."
            }
          >
            <input
              className={cx(inputClass, "h-[38px] font-mono")}
              value={developer}
              inputMode="numeric"
              autoComplete="off"
              onChange={(event) => setDeveloper(event.target.value)}
            />
          </Field>
          <Notes
            items={[
              {
                icon: <Icon.Secure size={13} {...ICON} />,
                text: "Sealed in the vault the moment it is kept. Never shown again, never logged.",
              },
              {
                icon: <Icon.Refresh size={13} {...ICON} />,
                text:
                  provider?.source === "env"
                    ? "It replaces the identity read from .env at startup, from the very next dial."
                    : "Used from the very next dial — no file to edit, no restart.",
              },
              {
                icon: <Icon.Info size={13} {...ICON} />,
                text: "Your own Telegram accounts never use it — only imported accounts' exits do.",
              },
            ]}
          />
        </form>
      )}

      {phase === "tested" && answer && <TestAnswer answer={answer} through={through} />}

      {phase === "exits" && (
        <ExitCheck
          onFinished={(rows) => {
            setChecked(rows);
            setPhase("done");
          }}
        />
      )}

      {phase === "done" && <ProviderConnected rows={checked} />}
    </Modal>
  );
}

/** The exits step: one real dial of every exit in service, through the endpoint *Check now*
 *  uses. Nothing advances on a timer — the step ends when the server has answered. */
function ExitCheck({ onFinished }: { onFinished: (rows: ProxyRow[]) => void }) {
  const queryClient = useQueryClient();
  const kicked = useRef(false);

  useEffect(() => {
    if (kicked.current) return; // StrictMode runs effects twice; two sweeps is not a retry
    kicked.current = true;
    api
      .checkProxies()
      .then((rows) => {
        queryClient.invalidateQueries({ queryKey: ["proxies"] });
        queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
        onFinished(rows);
      })
      .catch(() => onFinished([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <Loading label="Dialling Telegram through every exit" />;
}

/** The last step: how the exits answered, and the accounts they had left unreachable. */
function ProviderConnected({ rows }: { rows: ProxyRow[] }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const [queued, setQueued] = useState<number | null>(null);

  const kookeey = rows.filter((row) => row.host.toLowerCase().includes("kookeey"));
  const answering = kookeey.filter((row) => row.health === "ok").length;
  const waiting = provider.data?.unreachable_accounts ?? 0;

  const reverify = useMutation({
    mutationFn: api.reverifyProxyProvider,
    onSuccess: (result) => {
      setQueued(result.queued);
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
    },
    onError: (err) => toast.error("Could not queue them", problem(err)),
  });

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-px overflow-hidden rounded-[6px] bg-line ring-1 ring-line">
        <Figure label="kookeey exits" value={kookeey.length} />
        <Figure label="Answering" value={answering} tone={answering ? "good" : undefined} />
        <Figure
          label="Failing"
          value={kookeey.length - answering}
          tone={kookeey.length - answering ? "bad" : undefined}
        />
      </div>

      {kookeey.length === 0 ? (
        <p className="text-sm text-muted">
          No kookeey exit is in service yet. Imported accounts will use this identity from their
          first dial.
        </p>
      ) : answering < kookeey.length ? (
        <p className="text-sm text-muted">
          An exit still failing was imported with an older identity, or its own line is wrong.
          The Proxies list below says which, and why.
        </p>
      ) : null}

      {queued !== null ? (
        <p className="flex items-start gap-2 rounded-[6px] bg-good-soft px-3 py-2 text-sm text-good">
          <Icon.Check size={13} className="mt-0.5 shrink-0" />
          <span>
            {queued} verification{queued === 1 ? "" : "s"} queued. Inventory shows each verdict as
            it lands.
          </span>
        </p>
      ) : waiting > 0 ? (
        <div className="flex items-center gap-3 rounded-[6px] bg-sunken px-3.5 py-3">
          <Icon.Inventory size={15} className="shrink-0 text-faint" />
          <p className="min-w-0 flex-1 text-sm text-muted">
            <span className="font-medium text-ink">{waiting}</span> account
            {waiting === 1 ? " was" : "s were"} unreachable through these exits.
          </p>
          <Button size="sm" variant="primary" loading={reverify.isPending} onClick={() => reverify.mutate()}>
            Verify {waiting === 1 ? "it" : "them"} now
          </Button>
        </div>
      ) : (
        <p className="text-sm text-muted">No account is waiting on these exits.</p>
      )}
    </div>
  );
}

export function Figure({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone?: "good" | "bad";
}) {
  return (
    <div className="bg-surface px-2 py-2 text-center">
      <p
        className={cx(
          "font-mono text-lg font-medium tabular-nums",
          tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "text-ink",
        )}
      >
        {value}
      </p>
      <p className="text-2xs uppercase tracking-[0.05em] text-faint">{label}</p>
    </div>
  );
}

/* ========================================================================== a single proxy */

type ProxyPhase = "details" | "tested" | "saved";

const PROXY_STEPS = ["Details", "Test", "Saved"];
const PROXY_INDEX: Record<ProxyPhase, number> = { details: 0, tested: 1, saved: 2 };

type Draft = { kind: ExitKind; host: string; port: string; username: string; password: string };
const BLANK: Draft = { kind: "socks5", host: "", port: "", username: "", password: "" };

/**
 * *Add a proxy* — an exit a provider handed over, typed in box by box (a password may hold a
 * colon, and a line cannot say where it ends) or pasted as the provider's own line. Tested by
 * dialling Telegram through it, kept only if that worked, and offered by name in *Change proxy*.
 */
export function AddProxyModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<ProxyPhase>("details");
  const [draft, setDraft] = useState<Draft>(BLANK);
  const [line, setLine] = useState("");
  const [answer, setAnswer] = useState<ProxyTest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<ProxyRow | null>(null);

  const edit = (patch: Partial<Draft>) => {
    setDraft((was) => ({ ...was, ...patch }));
    setError(null);
  };

  const port = Number(draft.port.trim());
  const ready =
    draft.host.trim() !== "" && /^\d{1,5}$/.test(draft.port.trim()) && port >= 1 && port <= 65535;
  const typed = (): ProxyInput => ({
    kind: draft.kind,
    host: draft.host.trim(),
    port,
    username: draft.username.trim() || null,
    password: draft.password.trim() || null,
  });
  const address = `${draft.kind}://${draft.host.trim()}:${draft.port.trim()}`;

  const test = useMutation({
    mutationFn: () => api.testProxy(typed()),
    onSuccess: (result) => {
      setError(null);
      setAnswer(result);
      setPhase("tested");
    },
    onError: (err) => setError(problem(err)),
  });

  const save = useMutation({
    mutationFn: () => api.saveProxy(typed()),
    onSuccess: (row) => {
      setError(null);
      setSaved(row);
      setDraft(BLANK); // the password is sealed server-side now; the page forgets it
      setLine("");
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setPhase("saved");
    },
    onError: (err) => setError(problem(err)),
  });

  const again = () => {
    setSaved(null);
    setAnswer(null);
    setError(null);
    setPhase("details");
  };

  const titles: Record<ProxyPhase, { title: string; subtitle: string; icon: ReactNode }> = {
    details: {
      title: "Add a proxy",
      subtitle: "An exit your provider handed over, kept for imported accounts.",
      icon: <Icon.Plus size={17} />,
    },
    tested: {
      title: answer?.ok ? "It reached Telegram" : "It did not get through",
      subtitle: answer?.ok
        ? "Save it to offer it by name in Change proxy."
        : "Nothing was kept. Check the details your provider gave you.",
      icon: answer?.ok ? <Icon.Check size={17} /> : <Icon.Alert size={17} />,
    },
    saved: {
      title: "Proxy saved",
      subtitle: "Ready for imported accounts — checked every hour, kept while it waits.",
      icon: <Icon.Check size={17} />,
    },
  };
  const current = titles[phase];

  return (
    <Modal
      title={current.title}
      subtitle={current.subtitle}
      icon={current.icon}
      onClose={onClose}
      footer={
        phase === "details" ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="primary"
              loading={test.isPending}
              disabled={!ready}
              onClick={() => test.mutate()}
            >
              <Icon.Refresh size={13} />
              Test connection
            </Button>
          </>
        ) : phase === "tested" ? (
          answer?.ok ? (
            <>
              <Button onClick={() => setPhase("details")} disabled={save.isPending}>
                Back
              </Button>
              <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
                <Icon.Check size={13} />
                Save proxy
              </Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setPhase("details")}>
              Edit the details
            </Button>
          )
        ) : (
          <>
            <Button onClick={again}>
              <Icon.Plus size={13} />
              Add another
            </Button>
            <Button variant="primary" onClick={onClose}>
              Done
            </Button>
          </>
        )
      }
    >
      <StepStrip steps={PROXY_STEPS} index={PROXY_INDEX[phase]} />
      <ErrorLine message={error} />

      {phase === "details" && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (ready && !test.isPending) test.mutate();
          }}
        >
          <Field
            label="Paste the line"
            hint="Optional. host:port, host:port:user:pass, user:pass@host:port or socks5://… — fills the boxes below."
          >
            <input
              autoFocus
              className={cx(inputClass, "font-mono")}
              placeholder="gate.example.net:1080:user:pass"
              value={line}
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => {
                setLine(event.target.value);
                const read = readProxyLine(event.target.value);
                if (read)
                  edit({
                    kind: read.kind ?? draft.kind,
                    host: read.host,
                    port: String(read.port),
                    username: read.username ?? "",
                    password: read.password ?? "",
                  });
              }}
            />
          </Field>

          <Field label="Type">
            <Segmented
              ariaLabel="Proxy type"
              value={draft.kind}
              onChange={(kind) => edit({ kind })}
              options={[
                { value: "socks5", label: "SOCKS5" },
                { value: "http", label: "HTTP" },
                { value: "socks4", label: "SOCKS4" },
              ]}
            />
          </Field>

          <div className="grid grid-cols-[minmax(0,1fr)_110px] gap-3">
            <Field label="Host">
              <input
                className={cx(inputClass, "h-[38px] font-mono")}
                placeholder="gate.example.net"
                value={draft.host}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => edit({ host: event.target.value })}
              />
            </Field>
            <Field label="Port">
              <input
                className={cx(inputClass, "h-[38px] font-mono")}
                placeholder="1080"
                inputMode="numeric"
                value={draft.port}
                autoComplete="off"
                onChange={(event) => edit({ port: event.target.value })}
              />
            </Field>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Username" hint="Optional">
              <input
                className={cx(inputClass, "h-[38px] font-mono")}
                value={draft.username}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => edit({ username: event.target.value })}
              />
            </Field>
            <Field label="Password" hint="Optional — with the username or not at all">
              <SecretInput
                autoComplete="new-password"
                className="h-[38px] font-mono"
                value={draft.password}
                onChange={(password) => edit({ password })}
              />
            </Field>
          </div>

          <Notes
            items={[
              {
                icon: <Icon.Refresh size={13} {...ICON} />,
                text: "Tested by dialling Telegram through it — and kept only if that worked.",
              },
              {
                icon: <Icon.Secure size={13} {...ICON} />,
                text: "The password is sealed in the vault and never shown again.",
              },
              {
                icon: <Icon.Info size={13} {...ICON} />,
                text: "Offered by name in Change proxy, checked every hour, kept while it waits.",
              },
            ]}
          />
        </form>
      )}

      {phase === "tested" && answer && <TestAnswer answer={answer} through={address} />}

      {phase === "saved" && saved && (
        <div className="space-y-3">
          <div className="flex items-center gap-3 rounded-[6px] bg-sunken px-3.5 py-3">
            <Icon.Globe size={16} className="shrink-0 text-faint" />
            <p className="min-w-0 flex-1 truncate font-mono text-base text-ink">
              {saved.kind}://{saved.host}:{saved.port}
              {saved.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
            </p>
          </div>
          <p className="text-sm text-muted">
            Give it to an account from Inventory: <em>Change proxy</em> lists the saved proxies
            first, by name, and verifies the account through the one you pick.
          </p>
        </div>
      )}
    </Modal>
  );
}
