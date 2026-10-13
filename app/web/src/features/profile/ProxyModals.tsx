/**
 * Connects → Proxy's connect flow, built the way *Connect a Telegram account* is built: one
 * screen at a time, a step strip that never changes length, the error said above the form, and
 * a last step that reports what really happened rather than a timer.
 *
 *   The proxy account   account → test → exits → done    (ConnectProviderModal)
 *
 * Asked by the operator on 2026-10-07 — "connect proxy account profile dynamically like
 * telegram account connection" (todo.md §7). The proxy account is kookeey's security identity:
 * every imported account's exit is built from it, so connecting it here puts it to work on the
 * very next dial, with no file to edit and no restart.
 *
 * A second flow lived here until 2026-10-08 — *Add a proxy*, details → test → saved, an exit a
 * provider handed over kept for imported accounts. It went with the **Saved proxies** panel when
 * the operator took that off the tab (todo.md §8).
 *
 * Nothing secret comes back from the server. The security pass is sent once, and the field that
 * held it is emptied as soon as it is kept.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type { ProviderInput, ProxyProvider, ProxyRow, ProxyTest } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Field,
  Loading,
  Modal,
  SecretInput,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";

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
  initialVendor = "kookeey",
  onClose,
}: {
  provider: ProxyProvider | undefined;
  initialVendor?: "kookeey" | "nodemaven";
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [vendor, setVendor] = useState<"kookeey" | "nodemaven">(initialVendor);
  const [phase, setPhase] = useState<ProviderPhase>("account");

  // Kookeey state
  const [name, setName] = useState("");
  const [pass, setPass] = useState("");
  const [developer, setDeveloper] = useState(provider?.developer_id ?? "");
  const [developerToken, setDeveloperToken] = useState("");

  // NodeMaven state
  const [nmKey, setNmKey] = useState("");
  const [nmUser, setNmUser] = useState("");
  const [nmPass, setNmPass] = useState("");
  const [nmHost, setNmHost] = useState("gate.nodemaven.com");
  const [nmPort, setNmPort] = useState(1080);
  const [nmScheme, setNmScheme] = useState("socks5");
  const [nmType, setNmType] = useState("residential");
  const [nmFilter, setNmFilter] = useState("medium");

  const [answer, setAnswer] = useState<ProxyTest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState<ProxyRow[]>([]);

  useEffect(() => {
    if (provider?.developer_id) setDeveloper((typed) => typed || provider.developer_id || "");
  }, [provider?.developer_id]);

  const kookeeyIdentity = (): ProviderInput => ({
    security_name: name.trim(),
    security_pass: pass.trim(),
    developer_id: developer.trim() || null,
    developer_token: developerToken.trim() || null,
  });

  const ready =
    vendor === "kookeey"
      ? name.trim().length > 0 && pass.trim().length > 0
      : nmKey.trim().length > 0;

  const through =
    vendor === "kookeey"
      ? provider?.gateway ?? "gate.kookeey.info:1000"
      : `${nmHost || "gate.nodemaven.com"}:${nmPort || 1080}`;

  const test = useMutation({
    mutationFn: () => {
      if (vendor === "nodemaven") {
        return api.testNodeMavenProvider({
          api_key: nmKey.trim(),
          proxy_username: nmUser.trim() || null,
          proxy_password: nmPass.trim() || null,
          gateway_host: nmHost.trim() || "gate.nodemaven.com",
          gateway_port: Number(nmPort) || 1080,
          gateway_scheme: nmScheme,
          ip_type: nmType,
          filter: nmFilter,
        });
      }
      return api.testProxyProvider(kookeeyIdentity());
    },
    onSuccess: (result) => {
      setError(null);
      setAnswer(result);
      setPhase("tested");
    },
    onError: (err) => setError(problem(err)),
  });

  const connect = useMutation({
    mutationFn: () => {
      if (vendor === "nodemaven") {
        return api.connectNodeMavenProvider({
          api_key: nmKey.trim(),
          proxy_username: nmUser.trim() || null,
          proxy_password: nmPass.trim() || null,
          gateway_host: nmHost.trim() || "gate.nodemaven.com",
          gateway_port: Number(nmPort) || 1080,
          gateway_scheme: nmScheme,
          ip_type: nmType,
          filter: nmFilter,
        });
      }
      return api.connectProxyProvider(kookeeyIdentity());
    },
    onSuccess: () => {
      setError(null);
      setPass("");
      setDeveloperToken("");
      setNmPass("");
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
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
      title:
        vendor === "nodemaven"
          ? "Connect NodeMaven Proxy"
          : provider?.source === "app"
            ? "Replace Kookeey Account"
            : "Connect Kookeey Account",
      subtitle:
        vendor === "nodemaven"
          ? "NodeMaven residential dynamic proxy integration & gateway credentials."
          : "kookeey's security identity — every imported account's exit is built from it.",
      icon: vendor === "nodemaven" ? <Icon.Shield size={17} /> : <Icon.Globe size={17} />,
    },
    tested: {
      title: answer?.ok ? "The gateway let it through" : "The gateway turned it away",
      subtitle: answer?.ok
        ? "Connect it to use it from the very next dial."
        : vendor === "nodemaven"
          ? "Check your API key and proxy user credentials in the NodeMaven dashboard."
          : "Nothing was kept. Check the two values on kookeey's Security page.",
      icon: answer?.ok ? <Icon.Check size={17} /> : <Icon.Alert size={17} />,
    },
    exits: {
      title: "Checking the exits",
      subtitle: `Every exit in service, dialled with the ${vendor === "nodemaven" ? "NodeMaven" : "Kookeey"} identity.`,
      icon: <Icon.Refresh size={17} />,
    },
    done: {
      title: `${vendor === "nodemaven" ? "NodeMaven" : "Kookeey"} proxy connected`,
      subtitle: "In use from the very next dial — sealed in vault, no file to edit.",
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
          {/* Provider Vendor Switcher Tabs */}
          <div className="flex rounded-lg bg-sunken p-1 ring-1 ring-line">
            <button
              type="button"
              onClick={() => setVendor("kookeey")}
              className={cx(
                "flex flex-1 items-center justify-center gap-2 rounded-md py-1.5 text-xs font-semibold transition-all",
                vendor === "kookeey"
                  ? "bg-surface text-ink shadow-xs ring-1 ring-line"
                  : "text-muted hover:text-ink",
              )}
            >
              <Icon.Globe size={13} {...ICON} />
              Kookeey Residential
            </button>
            <button
              type="button"
              onClick={() => setVendor("nodemaven")}
              className={cx(
                "flex flex-1 items-center justify-center gap-2 rounded-md py-1.5 text-xs font-semibold transition-all",
                vendor === "nodemaven"
                  ? "bg-surface text-ink shadow-xs ring-1 ring-line"
                  : "text-muted hover:text-ink",
              )}
            >
              <Icon.Shield size={13} {...ICON} />
              NodeMaven Residential
            </button>
          </div>

          {vendor === "kookeey" ? (
            <>
              <div className="rounded-[8px] border border-line bg-surface/50 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-faint">
                  <Icon.Badge size={12} {...ICON} />
                  <span>Developer Account (kookeey.net)</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="Developer ID"
                    hint={
                      provider?.developer_id
                        ? "kookeey.net → Account Setting → Developer ID"
                        : "Number every proxy username starts with"
                    }
                  >
                    <input
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={developer}
                      placeholder="8851089"
                      inputMode="numeric"
                      autoComplete="off"
                      onChange={(event) => setDeveloper(event.target.value)}
                    />
                  </Field>
                  <Field
                    label="Developer Token"
                    hint="kookeey.net → Account Setting → Developer Token"
                  >
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono text-xs"
                      placeholder="MzUwNTAyc2lz..."
                      value={developerToken}
                      onChange={setDeveloperToken}
                    />
                  </Field>
                </div>
              </div>

              <div className="rounded-[8px] border border-line bg-surface/50 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-faint">
                  <Icon.Globe size={12} {...ICON} />
                  <span>Proxy Credentials (Residential Security)</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="Proxy Username (Security name)"
                    hint="kookeey.net → Residential → Proxy Generator → Security"
                  >
                    <input
                      autoFocus
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={name}
                      placeholder="45cd91858"
                      spellCheck={false}
                      autoComplete="off"
                      onChange={(event) => setName(event.target.value)}
                    />
                  </Field>
                  <Field
                    label="Proxy Password (Security pass)"
                    hint="Residential → Proxy Generator → Security"
                  >
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono"
                      placeholder="d74832cc10ic"
                      value={pass}
                      onChange={setPass}
                    />
                  </Field>
                </div>
              </div>
            </>
          ) : (
            <>
              {/* NodeMaven API Configuration */}
              <div className="rounded-[8px] border border-line bg-surface/50 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-faint">
                  <Icon.Badge size={12} {...ICON} />
                  <span>NodeMaven REST API Token</span>
                </div>
                <Field
                  label="NodeMaven API Key (Bearer Token)"
                  hint="nodemaven.com → Dashboard → Profile → API Key"
                >
                  <SecretInput
                    autoFocus
                    autoComplete="new-password"
                    capsHint
                    className="h-[38px] font-mono text-xs"
                    placeholder="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
                    value={nmKey}
                    onChange={setNmKey}
                  />
                </Field>
              </div>

              {/* NodeMaven Proxy Credentials */}
              <div className="rounded-[8px] border border-line bg-surface/50 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-faint">
                  <Icon.Secure size={12} {...ICON} />
                  <span>Proxy Dial Credentials</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="Proxy Username"
                    hint="nodemaven.com → Dashboard → Proxy Users (e.g. user123)"
                  >
                    <input
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={nmUser}
                      placeholder="user123"
                      spellCheck={false}
                      autoComplete="off"
                      onChange={(event) => setNmUser(event.target.value)}
                    />
                  </Field>
                  <Field
                    label="Proxy Password"
                    hint="nodemaven.com → Dashboard → Proxy Users"
                  >
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono"
                      placeholder="••••••••••••"
                      value={nmPass}
                      onChange={setNmPass}
                    />
                  </Field>
                </div>
              </div>

              {/* NodeMaven Gateway Configuration */}
              <div className="rounded-[8px] border border-line bg-surface/50 p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-faint">
                  <Icon.Globe size={12} {...ICON} />
                  <span>Gateway & Traffic Routing</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <Field label="Gateway Host" hint="Default GeoDNS">
                    <input
                      className={cx(inputClass, "h-[38px] font-mono text-xs")}
                      value={nmHost}
                      placeholder="gate.nodemaven.com"
                      onChange={(event) => setNmHost(event.target.value)}
                    />
                  </Field>
                  <Field label="Port" hint="SOCKS5: 1080 · HTTP: 8080">
                    <input
                      className={cx(inputClass, "h-[38px] font-mono text-xs")}
                      type="number"
                      value={nmPort}
                      onChange={(event) => setNmPort(Number(event.target.value))}
                    />
                  </Field>
                  <Field label="Protocol" hint="Recommended: SOCKS5">
                    <select
                      className={cx(inputClass, "h-[38px] font-mono text-xs")}
                      value={nmScheme}
                      onChange={(event) => setNmScheme(event.target.value)}
                    >
                      <option value="socks5">SOCKS5</option>
                      <option value="http">HTTP</option>
                    </select>
                  </Field>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <Field label="IP Type" hint="Residential or Mobile">
                    <select
                      className={cx(inputClass, "h-[38px] text-xs")}
                      value={nmType}
                      onChange={(event) => setNmType(event.target.value)}
                    >
                      <option value="residential">Residential</option>
                      <option value="mobile">Mobile</option>
                    </select>
                  </Field>
                  <Field label="Quality Filter" hint="Quality filtering strength">
                    <select
                      className={cx(inputClass, "h-[38px] text-xs")}
                      value={nmFilter}
                      onChange={(event) => setNmFilter(event.target.value)}
                    >
                      <option value="medium">Medium (Balanced)</option>
                      <option value="high">High (Cleanest IPs)</option>
                      <option value="low">Low (Maximum Pool)</option>
                    </select>
                  </Field>
                </div>
              </div>
            </>
          )}

          <Notes
            items={[
              {
                icon: <Icon.Secure size={13} {...ICON} />,
                text: "Sealed in hardware-grade vault at rest. Plaintext secrets are never stored or logged.",
              },
              {
                icon: <Icon.Refresh size={13} {...ICON} />,
                text: "Used dynamically from the very next dial — no server restart required.",
              },
              {
                icon: <Icon.Info size={13} {...ICON} />,
                text: "Your own operator Telegram accounts connect directly; only imported account exits use dynamic residential identities.",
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

      {phase === "done" && <ProviderConnected rows={checked} vendor={vendor} />}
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
function ProviderConnected({
  rows,
  vendor = "kookeey",
}: {
  rows: ProxyRow[];
  vendor?: "kookeey" | "nodemaven";
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const [queued, setQueued] = useState<number | null>(null);

  const matched = rows.filter((row) =>
    vendor === "nodemaven"
      ? row.host.toLowerCase().includes("nodemaven")
      : row.host.toLowerCase().includes("kookeey"),
  );
  const answering = matched.filter((row) => row.health === "ok").length;
  const waiting = provider.data?.unreachable_accounts ?? 0;
  const vendorLabel = vendor === "nodemaven" ? "NodeMaven" : "Kookeey";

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
        <Figure label={`${vendorLabel} exits`} value={matched.length} />
        <Figure label="Answering" value={answering} tone={answering ? "good" : undefined} />
        <Figure
          label="Failing"
          value={matched.length - answering}
          tone={matched.length - answering ? "bad" : undefined}
        />
      </div>

      {matched.length === 0 ? (
        <p className="text-sm text-muted">
          No {vendorLabel} exit is in service yet. Imported accounts will use this identity from
          their first dial.
        </p>
      ) : answering < matched.length ? (
        <p className="text-sm text-muted">
          An exit still failing was imported with an older identity, or its own line is wrong. The
          Proxies list below says which, and why.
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
