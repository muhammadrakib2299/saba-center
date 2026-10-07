/**
 * Connects → Proxy — the exits imported accounts dial Telegram through, and new ones typed in.
 *
 * **It moved here from Activity on 2026-10-07 (todo.md §5), at the operator's request**, beside
 * the operator's own Telegram accounts: *Connects* is everything the app connects through. It
 * had moved once before, from Settings to Activity on 2026-09-11 (§219); both old links follow
 * it here rather than landing somewhere plausible but wrong.
 *
 * Two panels. **Add a proxy** takes an exit a provider handed over — type, host, port, username,
 * password — tests it by dialling Telegram through it, and saves it. A saved proxy is a pool
 * entry for imported accounts: offered by name in *Change proxy*, checked every hour like every
 * other exit, and never retired for carrying no account, because waiting for one is what it is
 * for. The operator's own connected accounts never use it — they connect from this machine's
 * own address, as they always have. **Proxies** is the list of every exit in service, saved ones
 * marked, with *Check now*.
 *
 * Self-contained: each panel owns its queries and its buttons, so the page hosting them needs to
 * know nothing but where to put them.
 *
 * One line per endpoint is deliberate, and older than this file — a provider that varies only
 * the password (kookeey puts the country there) would otherwise draw seven identical rows for
 * one outage.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ExitKind, ProxyInput, ProxyRow, ProxyTest } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Field,
  Panel,
  Pill,
  RelativeTime,
  cx,
  inputClass,
  problemOf,
  selectClass,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { readProxyLine } from "./proxyLine";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
  tcp_only: "credentials not tested",
};

/** How many exits are not answering. Read by Connects for the Proxy tab's badge. */
export function useDeadExits(): number {
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  return (proxies.data ?? []).filter((row) => row.health === "dead").length;
}

/** The whole tab: a new proxy on top, every exit in service below. */
export function ProxyTab() {
  return (
    <div className="flex flex-col gap-3">
      <AddProxyPanel />
      <ExitsPanel />
    </div>
  );
}

type Draft = { kind: ExitKind; host: string; port: string; username: string; password: string };

const BLANK: Draft = { kind: "socks5", host: "", port: "", username: "", password: "" };

/**
 * *Add a proxy* — box by box, because a password may hold a colon and a line cannot say where it
 * ends. Pasting a provider's whole line into *Host* fills every box (`readProxyLine`).
 *
 * *Test* dials Telegram through it and writes nothing. *Save* tests it again and keeps it — and
 * refuses, with what the exit answered, when Telegram cannot be reached through it: a saved
 * proxy is one the operator will hand to accounts later without looking again.
 */
function AddProxyPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(BLANK);
  const [answer, setAnswer] = useState<ProxyTest | null>(null);

  // Any edit makes the last answer about a different exit, so it goes.
  const edit = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
    setAnswer(null);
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

  const test = useMutation({
    mutationFn: () => api.testProxy(typed()),
    onSuccess: setAnswer,
    onError: (error) => toast.error("Couldn't test it", problemOf(error)?.detail),
  });

  const save = useMutation({
    mutationFn: () => api.saveProxy(typed()),
    onSuccess: (row) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      toast.success(
        "Proxy saved",
        `${row.kind}://${row.host}:${row.port} is ready for imported accounts — pick it in Change proxy.`,
      );
      setDraft(BLANK);
      setAnswer(null);
    },
    onError: (error) => toast.error("Not saved", problemOf(error)?.detail),
  });

  const busy = test.isPending || save.isPending;

  return (
    <Panel
      title="Add a proxy"
      icon={<Icon.Plus size={13} {...ICON} />}
      hint="tested by dialling Telegram through it, then kept for imported accounts"
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready && !busy) save.mutate();
        }}
      >
        <div className="grid grid-cols-[110px_minmax(180px,2fr)_96px_minmax(120px,1fr)_minmax(120px,1fr)] gap-2">
          <Field label="Type">
            <select
              className={selectClass}
              value={draft.kind}
              onChange={(event) => edit({ kind: event.target.value as ExitKind })}
            >
              <option value="socks5">socks5</option>
              <option value="http">http</option>
              <option value="socks4">socks4</option>
            </select>
          </Field>
          <Field label="Host" hint="or paste the whole line here">
            <input
              className={cx(inputClass, "font-mono")}
              placeholder="gate.example.net"
              value={draft.host}
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => edit({ host: event.target.value })}
              onPaste={(event) => {
                const line = readProxyLine(event.clipboardData.getData("text"));
                if (!line) return; // not a line: it lands in the box as typed
                event.preventDefault();
                edit({
                  kind: line.kind ?? draft.kind,
                  host: line.host,
                  port: String(line.port),
                  username: line.username ?? "",
                  password: line.password ?? "",
                });
              }}
            />
          </Field>
          <Field label="Port">
            <input
              className={cx(inputClass, "font-mono")}
              placeholder="1080"
              inputMode="numeric"
              value={draft.port}
              autoComplete="off"
              onChange={(event) => edit({ port: event.target.value })}
            />
          </Field>
          <Field label="Username">
            <input
              className={cx(inputClass, "font-mono")}
              placeholder="optional"
              value={draft.username}
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => edit({ username: event.target.value })}
            />
          </Field>
          <Field label="Password">
            <input
              type="password"
              className={cx(inputClass, "font-mono")}
              placeholder="optional"
              value={draft.password}
              autoComplete="new-password"
              onChange={(event) => edit({ password: event.target.value })}
            />
          </Field>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            disabled={!ready || busy}
            loading={test.isPending}
            onClick={() => test.mutate()}
          >
            <Icon.Refresh size={11} {...ICON} />
            Test
          </Button>
          <Button type="submit" variant="primary" disabled={!ready || busy} loading={save.isPending}>
            <Icon.Plus size={11} {...ICON} />
            Save
          </Button>
          {answer && (
            <span className={cx("text-sm", answer.ok ? "text-good" : "text-bad")}>
              {answer.ok
                ? `Reached Telegram through it in ${answer.ms} ms.`
                : `${EXIT_REASON[answer.code] ?? answer.code}: ${answer.detail}`}
            </span>
          )}
          <span className="ml-auto text-xs text-faint">
            The password is sealed in the vault and never shown again. Your own connected
            accounts never use these.
          </span>
        </div>
      </form>
    </Panel>
  );
}

/** Every exit in service — imported accounts' own and the saved ones — and whether it answers. */
export function ExitsPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];
  const [removing, setRemoving] = useState<ProxyRow | null>(null);

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      else toast.success("Exits checked", `${checked.length} answered.`);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const remove = useMutation({
    mutationFn: (id: number) => api.removeProxy(id),
    onSuccess: (row) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setRemoving(null);
      toast.success("Proxy removed", `${row.kind}://${row.host}:${row.port} is off the list.`);
    },
    onError: (error) => {
      setRemoving(null);
      toast.error("Not removed", problemOf(error)?.detail);
    },
  });

  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => (
        <span className="flex items-center gap-1.5">
          <span className="font-mono text-sm">
            {row.kind}://{row.host}:{row.port}
            {row.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
          </span>
          {row.saved && (
            <Tooltip tip="Saved on this tab: offered in Change proxy, and kept while it carries no account.">
              <span>
                <Pill value="saved" kind="plain" tone="accent" />
              </span>
            </Tooltip>
          )}
        </span>
      ),
    },
    {
      key: "health",
      header: "Health",
      width: "210px",
      filter: "select",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? undefined}>
          <span className="flex items-center gap-1.5">
            <Pill
              value={row.health}
              kind="plain"
              dot
              tone={
                row.health === "ok"
                  ? "good"
                  : row.health === "degraded"
                    ? "warn"
                    : row.health === "dead"
                      ? "bad"
                      : "neutral"
              }
            />
            {/* Why, not just whether. A lapsed subscription and a vanished host both read
                "dead", and they need completely different fixes. */}
            {row.last_code && row.last_code !== "reachable" && (
              <span className="text-xs text-bad">{EXIT_REASON[row.last_code] ?? row.last_code}</span>
            )}
            {row.fail_count > 0 && (
              <span className="text-xs text-muted">{row.fail_count} fails</span>
            )}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "accounts",
      header: "Accounts",
      width: "84px",
      align: "right",
      sortable: true,
      value: (row) => row.accounts,
    },
    {
      key: "checked",
      header: "Checked",
      width: "110px",
      sortable: true,
      value: (row) => row.last_check_at ?? "",
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.last_check_at} />
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      width: "92px",
      align: "right",
      value: () => "",
      render: (row) =>
        row.saved ? (
          <Button size="sm" variant="ghost" onClick={() => setRemoving(row)}>
            <Icon.Delete size={11} {...ICON} />
            Remove
          </Button>
        ) : null,
    },
  ];

  return (
    <>
      <Panel
        title="Proxies"
        icon={<Icon.Globe size={13} {...ICON} />}
        hint="every imported account dials Telegram through one of these"
        bodyClassName="p-0"
        actions={
          <Button size="sm" loading={check.isPending} onClick={() => check.mutate()}>
            <Icon.Refresh size={11} {...ICON} />
            Check now
          </Button>
        }
        footer={
          single
            ? "One exit serves every account: if it fails, every offer fails at once."
            : undefined
        }
      >
        <DataTable
          id="exits"
          rows={rows}
          columns={columns}
          getKey={(row) => row.id}
          loading={proxies.isLoading}
          error={proxies.error}
          onRetry={() => proxies.refetch()}
          rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
          dense
          empty={
            <EmptyState
              title="No proxies yet"
              hint="Imported accounts carry their own exit in the sidecar file. Add one above to keep it for accounts that need another."
              icon={<Icon.Globe size={16} {...ICON} />}
              compact
            />
          }
        />
      </Panel>

      {removing && (
        <ConfirmDialog
          title="Remove this proxy?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              <span className="font-mono">
                {removing.kind}://{removing.host}:{removing.port}
              </span>{" "}
              leaves the list and is no longer offered in Change proxy.
              <span className="mt-2 block text-muted">
                It is retired, not deleted: its sealed credential stays, and saving the same
                proxy again brings it back. While an account still dials through it, it cannot
                be removed — move those accounts first.
              </span>
            </>
          }
          confirmLabel="Remove"
          cancelLabel="Keep it"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(removing.id)}
          onCancel={() => setRemoving(null)}
        />
      )}
    </>
  );
}
