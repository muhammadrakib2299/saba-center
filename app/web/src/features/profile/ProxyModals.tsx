/**
 * Connects → Proxy's connect flow, built from the same pieces as *Connect a Telegram account*
 * (the shared `FlowModal`): one screen at a time, a step strip that never changes length, the
 * error said above the step, and a last step that reports what really happened.
 *
 *   The proxy account   Account → Test → Exits → Done    (ConnectProviderModal)
 *
 * Asked by the operator on 2026-10-07 ("connect proxy account profile dynamically like telegram
 * account connection", todo.md §7) and again on 2026-11-09 ("like telegram account workflows,
 * use reusable components"): the dialog, the step strip and the error line are now literally the
 * Telegram flow's, the vendor choice is the app's `Segmented`, and the exits summary is the
 * cards' `StatGrid`. Every line of copy is one line. NodeMaven has no protocol to choose since
 * 2026-11-09 ("our system must be capable both ports"): the server dials both of its doors,
 * SOCKS5 1080 and HTTP 8080, and uses the one that answers.
 *
 * Nothing secret comes back from the server. A secret is sent once, and the field that held it
 * is emptied as soon as it is kept.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type {
  ProviderInput,
  ProviderReverify,
  ProxyCheckQueued,
  ProxyProvider,
  ProxyRow,
  ProxyTest,
} from "../../api/client";
import { StatGrid } from "../../components/connectionCard";
import { FlowModal } from "../../components/flowModal";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Field,
  Loading,
  SecretInput,
  Segmented,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { checkSaid } from "./exitList";
import { VENDOR_NAME, recheckedWords, waitingWords } from "./providerCardState";

/** What a failed dial means, in the words the operator acts on. */
const REASON: Record<string, string> = {
  no_telegram: "The exit does not carry Telegram",
  auth_failed: "The credentials were refused",
  refused: "The exit refused the connection",
  unreachable: "The exit is not answering",
  dns_failed: "The host will not resolve",
  unsupported: "That type cannot be dialled",
  no_proxy: "There is no exit to dial",
  tcp_only: "Only reachability could be tested",
  not_connected: "Its proxy account is not connected here",
  quota_exhausted: "Data quota exhausted or negative",
};

/** One answer panel: an icon, a headline, the provider's own words under it. */
function Answer({ tone, icon, title, children }: { tone: "good" | "warn" | "bad"; icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div
      className={cx(
        "flex items-start gap-3 rounded-control px-3.5 py-3",
        tone === "good" ? "bg-good-soft text-good" : tone === "warn" ? "bg-warn-soft text-warn" : "bg-bad-soft text-bad",
      )}
    >
      <span className="mt-0.5 shrink-0 [&_svg]:size-4">{icon}</span>
      <div className="min-w-0">
        <p className="text-base font-semibold">{title}</p>
        {children}
      </div>
    </div>
  );
}

/** What the far side answered, as the test step shows it. */
function TestAnswer({ answer, through, vendor }: { answer: ProxyTest; through: string; vendor: string }) {
  if (answer.code === "quota_exhausted") {
    return (
      <Answer tone="warn" icon={<Icon.Alert {...ICON} />} title={`${vendor} signed in · no traffic left`}>
        <p className="mt-0.5 text-sm">{answer.detail}</p>
      </Answer>
    );
  }
  if (answer.code === "api_only") {
    // The key is good and connecting is allowed; the gateway itself did not answer the test dial.
    return (
      <Answer tone="warn" icon={<Icon.Alert {...ICON} />} title={`${vendor} signed in · gateway not reached`}>
        <p className="mt-0.5 text-sm">{answer.detail}</p>
      </Answer>
    );
  }
  return answer.ok ? (
    <Answer tone="good" icon={<Icon.Check {...ICON} />} title={`${vendor} gateway answered`}>
      <p className="mt-0.5 truncate font-mono text-sm">
        {through} · {answer.ms} ms
      </p>
      {answer.detail && <p className="mt-1 text-xs opacity-90">{answer.detail}</p>}
    </Answer>
  ) : (
    <Answer tone="bad" icon={<Icon.Alert {...ICON} />} title={REASON[answer.code] ?? "It did not get through"}>
      <p className="mt-0.5 text-sm">{answer.detail}</p>
    </Answer>
  );
}

function problem(err: unknown): string {
  const p = problemOf(err) as { detail?: string; errors?: { field?: string; code?: string; message?: string }[] } | undefined;
  if (p?.errors && Array.isArray(p.errors) && p.errors.length > 0) {
    return p.errors.map((e) => `${e.field ? e.field + ": " : ""}${e.message || e.code}`).join("; ");
  }
  return p?.detail ?? (err as ApiError)?.message ?? "That did not work.";
}

/** A titled group of fields inside a step — the same block for each provider. */
function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="space-y-3 rounded-panel border border-line bg-surface p-3.5">
      <p className="flex items-center gap-1.5 text-xs font-medium text-muted">
        <span className="[&_svg]:size-3">{icon}</span>
        {title}
      </p>
      {children}
    </section>
  );
}

/* ======================================================================= the proxy account */

type ProviderPhase = "account" | "tested" | "exits" | "done";

const PROVIDER_STEPS = ["Account", "Test", "Exits", "Done"];
const PROVIDER_INDEX: Record<ProviderPhase, number> = { account: 0, tested: 1, exits: 2, done: 4 };

/**
 * *Connect a proxy account* — kookeey's or NodeMaven's credentials, typed in, tested against
 * the gateway, kept sealed, and put to work: the last two steps dial every exit with it and offer
 * to verify the accounts it had left unreachable.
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

  // kookeey
  const [name, setName] = useState("");
  const [pass, setPass] = useState("");
  const [developer, setDeveloper] = useState(provider?.developer_id ?? "");
  const [developerToken, setDeveloperToken] = useState("");

  // NodeMaven
  const [nmKey, setNmKey] = useState("");
  const [nmUser, setNmUser] = useState("");
  const [nmPass, setNmPass] = useState("");

  const [answer, setAnswer] = useState<ProxyTest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState<ProxyRow[]>([]);
  /** With more exits than one request can dial, the last step's check is queued (D264). */
  const [checkQueued, setCheckQueued] = useState<ProxyCheckQueued | null>(null);
  // What the connect itself asked again: the accounts this vendor's exits had left unreachable.
  const [reverified, setReverified] = useState<ProviderReverify | null>(null);

  useEffect(() => {
    if (provider?.developer_id) setDeveloper((typed) => typed || provider.developer_id || "");
  }, [provider]);

  const kookeeyIdentity = (): ProviderInput => ({
    security_name: name.trim(),
    security_pass: pass.trim(),
    developer_id: developer.trim() || null,
    developer_token: developerToken.trim() || null,
  });
  const nodemavenInput = () => ({
    api_key: nmKey.trim(),
    proxy_username: nmUser.trim() || undefined,
    proxy_password: nmPass.trim() || undefined,
  });

  const ready = vendor === "kookeey" ? name.trim().length > 0 && pass.trim().length > 0 : nmKey.trim().length > 0;
  const through = vendor === "kookeey" ? (provider?.gateway ?? "gate.kookeey.info:1000") : "gate.nodemaven.com · SOCKS5 1080 · HTTP 8080";
  const vendorLabel = vendor === "nodemaven" ? "NodeMaven" : "Kookeey";

  const test = useMutation({
    mutationFn: () =>
      vendor === "nodemaven" ? api.testNodeMavenProvider(nodemavenInput()) : api.testProxyProvider(kookeeyIdentity()),
    onSuccess: (result) => {
      setError(null);
      setAnswer(result);
      setPhase("tested");
    },
    onError: (err) => setError(problem(err)),
  });

  const connect = useMutation({
    mutationFn: () =>
      vendor === "nodemaven" ? api.connectNodeMavenProvider(nodemavenInput()) : api.connectProxyProvider(kookeeyIdentity()),
    onSuccess: (result) => {
      setError(null);
      setReverified(result.reverified ?? null);
      setPass("");
      setDeveloperToken("");
      setNmKey("");
      setNmUser("");
      setNmPass("");
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider-accounts"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setPhase("exits");
    },
    onError: (err) => {
      setPhase("account");
      setError(problem(err));
    },
  });

  const replacing = vendor === "kookeey" ? provider?.source === "app" : Boolean(provider?.providers?.find((p) => p.id === "nodemaven")?.connected);
  const titles: Record<ProviderPhase, { title: string; subtitle: string; icon: ReactNode }> = {
    account: {
      title: `${replacing ? "Update" : "Connect"} ${vendorLabel}`,
      subtitle: vendor === "nodemaven" ? "API key and gateway login" : "Proxy login and developer API",
      icon: <Icon.Globe size={17} {...ICON} />,
    },
    tested: {
      title: answer?.ok ? "The gateway let it through" : "The gateway turned it away",
      subtitle: answer?.ok ? "Connect to use it from the next dial" : "Nothing was kept",
      icon: answer?.ok ? <Icon.Check size={17} {...ICON} /> : <Icon.Alert size={17} {...ICON} />,
    },
    exits: {
      title: "Checking the exits",
      subtitle: `Every exit in the pool, dialled with ${vendorLabel}`,
      icon: <Icon.Refresh size={17} {...ICON} />,
    },
    done: {
      title: `${vendorLabel} connected`,
      subtitle: "Sealed in the vault · in use from the next dial",
      icon: <Icon.Check size={17} {...ICON} />,
    },
  };
  const current = titles[phase];

  return (
    <FlowModal
      title={current.title}
      subtitle={current.subtitle}
      icon={current.icon}
      onClose={onClose}
      steps={PROVIDER_STEPS}
      current={PROVIDER_INDEX[phase]}
      error={error}
      footer={
        phase === "account" ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" loading={test.isPending} disabled={!ready} onClick={() => test.mutate()}>
              <Icon.Refresh size={13} {...ICON} />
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
                <Icon.Check size={13} {...ICON} />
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
      {phase === "account" && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (ready && !test.isPending) test.mutate();
          }}
        >
          <Segmented
            ariaLabel="Provider"
            value={vendor}
            onChange={setVendor}
            options={[
              { value: "kookeey", label: "Kookeey" },
              { value: "nodemaven", label: "NodeMaven" },
            ]}
          />

          {vendor === "kookeey" ? (
            <>
              <Section icon={<Icon.Globe {...ICON} />} title="Proxy login · Residential → Proxy Generator → Security">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Field label="Security name">
                    <input
                      autoFocus
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={name}
                      placeholder="6–16 letters or digits"
                      spellCheck={false}
                      autoComplete="off"
                      onChange={(event) => setName(event.target.value)}
                    />
                  </Field>
                  <Field label="Security pass">
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono"
                      placeholder="8–24 letters or digits"
                      value={pass}
                      onChange={setPass}
                    />
                  </Field>
                </div>
              </Section>

              <Section icon={<Icon.Badge {...ICON} />} title="Developer API · reads the balance · Account Setting">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Field label="Developer ID">
                    <input
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={developer}
                      placeholder="8851089"
                      inputMode="numeric"
                      autoComplete="off"
                      onChange={(event) => setDeveloper(event.target.value)}
                    />
                  </Field>
                  <Field label="Developer token">
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono text-xs"
                      placeholder={provider?.developer_token_hint ? `kept · ${provider.developer_token_hint}` : "optional"}
                      value={developerToken}
                      onChange={setDeveloperToken}
                    />
                  </Field>
                </div>
              </Section>
            </>
          ) : (
            <>
              <Section icon={<Icon.Badge {...ICON} />} title="API key · Dashboard → Profile → API Key">
                <Field label="API key">
                  <SecretInput
                    autoFocus
                    autoComplete="new-password"
                    capsHint
                    className="h-[38px] font-mono text-xs"
                    placeholder="x-api-key token"
                    value={nmKey}
                    onChange={setNmKey}
                  />
                </Field>
              </Section>

              <Section icon={<Icon.Globe {...ICON} />} title="Gateway login · blank reads it from the account">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Field label="Proxy username">
                    <input
                      className={cx(inputClass, "h-[38px] font-mono")}
                      value={nmUser}
                      // The hint is masked (`si…om`), so it can only ever be a placeholder: put in
                      // the field, Connect sealed those six characters as the real username.
                      placeholder={provider?.providers?.find((p) => p.id === "nodemaven")?.proxy_username_hint ?? "optional"}
                      spellCheck={false}
                      autoComplete="off"
                      onChange={(event) => setNmUser(event.target.value)}
                    />
                  </Field>
                  <Field label="Proxy password">
                    <SecretInput
                      autoComplete="new-password"
                      capsHint
                      className="h-[38px] font-mono"
                      placeholder="optional"
                      value={nmPass}
                      onChange={setNmPass}
                    />
                  </Field>
                </div>
              </Section>
            </>
          )}
        </form>
      )}

      {phase === "tested" && answer && <TestAnswer answer={answer} through={through} vendor={vendorLabel} />}

      {phase === "exits" && (
        <ExitCheck
          onFinished={(answer) => {
            if (Array.isArray(answer)) setChecked(answer);
            else setCheckQueued(answer);
            setPhase("done");
          }}
        />
      )}

      {phase === "done" && (
        <ProviderConnected rows={checked} checkQueued={checkQueued} vendor={vendor} reverified={reverified} />
      )}
    </FlowModal>
  );
}

/** The exits step: one real dial of every exit in service, through the endpoint *Check now*
 *  uses. Nothing advances on a timer — the step ends when the server has answered: with the
 *  rows it dialled, or, with more exits than one request can dial, that the check is queued. */
function ExitCheck({ onFinished }: { onFinished: (answer: ProxyRow[] | ProxyCheckQueued) => void }) {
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

/** The last step: how the exits answered, and the accounts they had left unreachable — this
 *  vendor's own. The connect has already asked them again when its gateway carried a dial
 *  (`reverified`); otherwise *Verify them now* asks, for this vendor (bugs.md, 2026-11-18: the
 *  count and the button were Kookeey's whichever vendor was connected). */
function ProviderConnected({
  rows,
  checkQueued = null,
  vendor = "kookeey",
  reverified = null,
}: {
  rows: ProxyRow[];
  /** The check was queued, not answered (D264): the figures are then the server's own counts
   *  of this vendor's exits as they stand, and they move as the queued check goes. */
  checkQueued?: ProxyCheckQueued | null;
  vendor?: "kookeey" | "nodemaven";
  reverified?: ProviderReverify | null;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const [queued, setQueued] = useState<ProviderReverify | null>(reverified);

  const matched = rows.filter((row) => row.host.toLowerCase().includes(vendor === "nodemaven" ? "nodemaven" : "kookeey"));
  const card = provider.data?.providers?.find((one) => one.id === vendor);
  const exits = checkQueued ? (card?.exits.total ?? 0) : matched.length;
  const answering = checkQueued ? (card?.exits.ok ?? 0) : matched.filter((row) => row.health === "ok").length;
  const failing = checkQueued ? (card?.exits.dead ?? 0) + (card?.exits.degraded ?? 0) : exits - answering;
  const waiting = card?.unreachable_accounts ?? 0;

  const reverify = useMutation({
    mutationFn: () => api.reverifyProxyProvider(vendor),
    onSuccess: (result) => {
      setQueued(result);
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
    },
    onError: (err) => toast.error("Could not queue them", problem(err)),
  });

  return (
    <div className="space-y-3">
      <StatGrid
        className="rounded-panel border border-line px-3 py-2"
        items={[
          { label: "Exits", value: exits },
          { label: "Answering", value: answering, tone: answering ? "good" : "neutral" },
          { label: "Failing", value: failing, tone: failing ? "bad" : "neutral" },
          { label: "Waiting", value: waiting, tone: waiting ? "warn" : "neutral" },
        ]}
      />
      {checkQueued && (
        <p className="text-sm text-muted">
          {checkSaid(checkQueued).title} — the check is queued, and these figures move as it goes
        </p>
      )}

      {queued !== null ? (
        <p className="flex items-start gap-2 rounded-control bg-good-soft px-3 py-2 text-sm text-good">
          <Icon.Check size={13} {...ICON} className="mt-0.5 shrink-0" />
          <span>{recheckedWords(vendor, queued.queued, queued.skipped.length)}</span>
        </p>
      ) : waiting > 0 ? (
        <div className="flex items-center gap-3 rounded-control bg-sunken px-3.5 py-3">
          <Icon.Inventory size={15} {...ICON} className="shrink-0 text-faint" />
          <p className="min-w-0 flex-1 text-sm text-muted">{waitingWords(vendor, waiting)}</p>
          <Button size="sm" variant="primary" loading={reverify.isPending} onClick={() => reverify.mutate()}>
            Verify {waiting === 1 ? "it" : "them"} now
          </Button>
        </div>
      ) : (
        <p className="text-sm text-muted">
          {exits ? `No ${VENDOR_NAME[vendor]} account is waiting on these exits` : "No exit in the pool yet · imports add them"}
        </p>
      )}
    </div>
  );
}
