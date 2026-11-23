/**
 * API keys — the door another program on this machine or same WiFi comes in through (**D75**).
 *
 * Every other credential in this app belongs to a person and is carried by a browser. That is
 * a cookie, and a cookie is *ambient*: it goes on any request to this origin whether the code
 * meant it or not, which is why every mutating call also needs an `X-Requested-With` header.
 * A program has no browser and no cookie jar, so it needs a credential it sends deliberately.
 *
 * Two things on this screen are the design rather than decoration:
 *
 * * **The token is shown once.** Not because it would be hard to store it — because a key you
 *   can read back off a screen is a key that leaks through a screenshot, and *"can this be
 *   recovered?"* and *"has this leaked?"* are the same question. If it is lost, revoke and
 *   mint another; it costs a minute and it is the honest answer.
 * * **Scopes default to none, and none means read-only.** A key with no scopes can read the
 *   prices, the inventory and the books, and can start no run, sign nothing out and reveal no
 *   secret — because those routes name a permission and this key holds none. That is what a
 *   pricing feed wants, so it is what the dialog opens on. **On this machine only:** from
 *   another device a key reaches delivery and real-time prices, both of which need a tick, so
 *   an unticked key reaches nothing — and on a server every caller is another device (D211).
 *
 * The **Calls** column is what makes revoking possible. Nobody turns off a key they cannot
 * tell is unused, so the count and the last-used date are on the row rather than behind it.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ApiKeyRow, ApiKeyMinted, NetworkInfo } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { ApprovalsPanel } from "./Approvals";
import { mintedLink } from "./mintedKey";
import { offeredHere } from "../account/onAServer";
import { useOnAServer } from "../account/session";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  CopyButton,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  Loading,
  Modal,
  Panel,
  Pill,
  RelativeTime,
  Row,
  Segmented,
  cx,
  inputClass,
  plural,
  problemOf,
} from "../../components/ui";

const STATE_TONE: Record<string, "good" | "neutral" | "warn"> = {
  live: "good",
  revoked: "neutral",
  expired: "warn",
};

const TUNNEL_NAME: Record<string, string> = { cloudflare: "Cloudflare", ngrok: "ngrok" };

/** The command that starts a tunnel to this app, for the kind chosen. */
function tunnelCommand(kind: "cloudflare" | "ngrok", localUrl: string): string {
  if (kind === "cloudflare") return `cloudflared tunnel --url ${localUrl}`;
  let port = "8765";
  try {
    port = new URL(localUrl).port || port;
  } catch {
    // a malformed local address keeps the default port
  }
  return `ngrok http ${port}`;
}

/** What a key may do, in one line: its scopes, or "read only". */
function Scopes({ scopes }: { scopes: string[] }) {
  if (scopes.length === 0) return <span className="text-muted">read only</span>;
  return <span className="font-mono text-xs text-muted">{scopes.join(" · ")}</span>;
}

export function ApiKeysTab() {
  const onAServer = useOnAServer();
  const remoteAccess = offeredHere("remoteAccess", onAServer);
  const queryClient = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [minted, setMinted] = useState<ApiKeyMinted | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const [deleting, setDeleting] = useState<ApiKeyRow | null>(null);
  // Full management (D213): edit narrows a live key; rotate gives it a new secret.
  const [editing, setEditing] = useState<ApiKeyRow | null>(null);
  const [rotating, setRotating] = useState<ApiKeyRow | null>(null);

  const [tunnelEditing, setTunnelEditing] = useState(false);
  const [tunnelUrlInput, setTunnelUrlInput] = useState("");
  const [tunnelKind, setTunnelKind] = useState<"cloudflare" | "ngrok">("cloudflare");
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string; reachable?: boolean } | null>(null);

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api.apiKeys(true) });
  const netInfo = useQuery({ queryKey: ["network-info"], queryFn: api.networkInfo });

  const saveTunnel = useMutation({
    mutationFn: ({ url, kind }: { url: string; kind?: string }) => api.setTunnelConfig(url, kind),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["network-info"] });
      toast.success("Tunnel saved", data.tunnel_url ?? undefined);
      setTunnelEditing(false);
      setTestResult(null);
    },
    onError: (error) => toast.error("Could not save the tunnel", problemOf(error)?.detail),
  });

  const clearTunnel = useMutation({
    mutationFn: () => api.clearTunnelConfig(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["network-info"] });
      setTestResult(null);
      setTunnelUrlInput("");
      setTunnelEditing(false);
      toast.success("Tunnel removed", "WiFi only");
    },
    onError: (error) => toast.error("Could not remove the tunnel", problemOf(error)?.detail),
  });

  const testTunnel = useMutation({
    mutationFn: (targetUrl?: string) => api.testTunnel(targetUrl),
    onSuccess: (res) => setTestResult(res),
    onError: (error) => setTestResult({ ok: false, message: problemOf(error)?.detail || "Not reachable", reachable: false }),
  });

  const revoke = useMutation({
    mutationFn: (id: number) => api.revokeApiKey(id),
    onSuccess: (row) => {
      setRevoking(null);
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      toast.success("Key revoked", row.name);
    },
    onError: (error) => toast.error("Could not revoke", problemOf(error)?.detail),
  });

  const deleteKey = useMutation({
    mutationFn: (id: number) => api.deleteApiKey(id),
    onSuccess: () => {
      setDeleting(null);
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      toast.success("Key deleted");
    },
    onError: (error) => toast.error("Could not delete", problemOf(error)?.detail),
  });

  if (keys.isLoading) return <Loading label="Reading the keys" />;
  if (keys.error) return <ErrorState error={keys.error} onRetry={() => keys.refetch()} />;

  const rows = keys.data ?? [];
  const live = rows.filter((row) => row.state === "live");
  const fallbackOrigin =
    onAServer && typeof window !== "undefined" && window.location?.origin
      ? window.location.origin
      : "http://127.0.0.1:8765";
  const lanUrl = netInfo.data?.lan_url || fallbackOrigin;
  const tunnelUrl = netInfo.data?.tunnel_url || null;
  const isTunnelActive = Boolean(tunnelUrl);
  const effectiveUrl = netInfo.data?.public_url || tunnelUrl || lanUrl;
  const localUrl = netInfo.data?.local_url || fallbackOrigin;
  const detectedTunnel = netInfo.data?.detected_tunnel_url || null;
  const tunnelFromEnv = netInfo.data?.tunnel_source === "environment";
  const uploadPortalUrl = `${effectiveUrl}/upload`;
  const command = tunnelCommand(tunnelKind, localUrl);

  const columns: Column<ApiKeyRow>[] = [
    {
      key: "name",
      header: "Key",
      grow: true,
      value: (row) => row.name,
      render: (row) => (
        <span className="block min-w-0">
          <span className="flex items-center gap-1.5">
            <span className="truncate font-medium text-ink">{row.name}</span>
            <Pill kind="plain" value={row.state} tone={STATE_TONE[row.state]} size="sm" />
          </span>
          <span className="block font-mono text-xs text-faint">
            tgs_{row.prefix}_…
            {row.expires_at && row.state === "live" && (
              <span className="ml-2 font-sans text-muted">
                expires <RelativeTime value={row.expires_at} />
              </span>
            )}
          </span>
        </span>
      ),
    },
    {
      key: "scopes",
      header: "Can do",
      width: "220px",
      value: (row) => row.scopes.join(" "),
      render: (row) => <Scopes scopes={row.scopes} />,
    },
    {
      key: "calls",
      header: "Calls",
      width: "72px",
      align: "right",
      sortable: true,
      value: (row) => row.calls,
      render: (row) => <span className={cx("font-mono", row.calls ? "text-ink" : "text-faint")}>{row.calls}</span>,
    },
    {
      key: "used",
      header: "Last used",
      width: "110px",
      sortable: true,
      value: (row) => row.last_used_at ?? "",
      render: (row) => (
        <span className="text-xs text-muted">{row.last_used_at ? <RelativeTime value={row.last_used_at} /> : "never"}</span>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-3">
      {/* What a program asked for and cannot do itself: first, because somebody is waiting. */}
      <ApprovalsPanel />
      <Panel
        title="API keys"
        icon={<Icon.Vault size={13} {...ICON} />}
        hint="For another program or a partner: imports, prices, the live feed"
        flush
        bodyClassName="p-0"
        actions={
          <span className="flex items-center gap-2">
            <CopyButton value={uploadPortalUrl} size="sm">
              Copy upload link
            </CopyButton>
            <a
              href="/api/docs"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-sm text-accent hover:underline"
            >
              API reference
              <Icon.OpenExternal size={11} {...ICON} />
            </a>
            <Button size="sm" onClick={() => setCreating(true)}>
              <Icon.Plus {...ICON} />
              New key
            </Button>
          </span>
        }
        footer={rows.length ? `${plural(live.length, "live key")}` : undefined}
      >
        <DataTable
          id="api-keys"
          rows={rows}
          columns={columns}
          getKey={(row) => String(row.id)}
          dense
          searchable={false}
          actionsWidth="112px"
          actions={(row) => (
            <span className="flex items-center justify-end gap-1">
              {row.state === "live" && (
                <>
                  <IconButton size="sm" label="Edit" onClick={() => setEditing(row)}>
                    <Icon.Pencil {...ICON} />
                  </IconButton>
                  <IconButton size="sm" label="Rotate: a new secret" onClick={() => setRotating(row)}>
                    <Icon.Refresh {...ICON} />
                  </IconButton>
                  <IconButton size="sm" label="Revoke" onClick={() => setRevoking(row)}>
                    <Icon.Blocked {...ICON} />
                  </IconButton>
                </>
              )}
              {row.state !== "live" && (
                <IconButton size="sm" tone="danger" label="Delete" onClick={() => setDeleting(row)}>
                  <Icon.Delete {...ICON} />
                </IconButton>
              )}
            </span>
          )}
          empty={
            <EmptyState
              icon={<Icon.Vault size={16} {...ICON} />}
              title="No keys yet"
              hint="A key lets a partner import accounts, or a program read prices"
              action={<Button onClick={() => setCreating(true)}>New key</Button>}
            />
          }
        />
      </Panel>

      {/* A tunnel gives a PC an address outside its WiFi. The copy on a server has its own
          public address, and its server refuses a tunnel (`onAServer.ts`, 2026-11-19). */}
      {remoteAccess && (
      <Panel title="Remote access" icon={<Icon.Globe size={13} {...ICON} />} hint="A tunnel lets partners outside this WiFi reach the upload page">
        <div className="flex flex-wrap items-center gap-3">
          <Pill
            kind="plain"
            dot
            value={isTunnelActive ? `${TUNNEL_NAME[netInfo.data?.tunnel_kind ?? ""] ?? "custom"} tunnel` : "WiFi only"}
            tone={isTunnelActive ? "good" : "neutral"}
          />
          <span className="flex min-w-0 flex-1 items-center gap-1">
            <span className="truncate font-mono text-sm text-ink">{isTunnelActive ? tunnelUrl : lanUrl}</span>
            <CopyButton value={(isTunnelActive ? tunnelUrl : lanUrl) ?? lanUrl} size="sm" />
          </span>
          <Button
            size="sm"
            variant={tunnelEditing ? "ghost" : "secondary"}
            onClick={() => {
              if (!tunnelEditing) {
                setTunnelUrlInput(tunnelUrl || "");
                setTunnelKind(netInfo.data?.tunnel_kind === "ngrok" ? "ngrok" : "cloudflare");
              }
              setTunnelEditing(!tunnelEditing);
            }}
          >
            {tunnelEditing ? "Close" : isTunnelActive ? "Change" : "Set up a tunnel"}
          </Button>
        </div>

        {tunnelEditing && (
          <div className="mt-3 space-y-3 border-t border-line pt-3">
            <Segmented
              size="sm"
              ariaLabel="Tunnel"
              value={tunnelKind}
              onChange={setTunnelKind}
              options={[
                { value: "cloudflare", label: "Cloudflare", title: "Free, no sign-up, no warning page for visitors" },
                { value: "ngrok", label: "ngrok", title: "Needs an ngrok account; free visitors see a warning page" },
              ]}
            />
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-control bg-sunken px-2 py-1.5 font-mono text-sm text-ink">
                {command}
              </code>
              <CopyButton value={command} size="sm" />
            </div>
            <p className="text-xs text-muted">Run it on this machine, then paste the address it prints</p>
            <div className="flex items-center gap-2">
              <input
                aria-label="Tunnel address"
                className={cx(inputClass, "font-mono")}
                value={tunnelUrlInput}
                onChange={(e) => setTunnelUrlInput(e.target.value)}
                placeholder={tunnelKind === "cloudflare" ? "https://….trycloudflare.com" : "https://….ngrok-free.app"}
                autoFocus
              />
              <Button
                size="sm"
                className="shrink-0"
                loading={testTunnel.isPending}
                disabled={!tunnelUrlInput.trim()}
                onClick={() => testTunnel.mutate(tunnelUrlInput.trim())}
              >
                Test
              </Button>
              <Button
                size="sm"
                variant="primary"
                className="shrink-0"
                loading={saveTunnel.isPending}
                disabled={!tunnelUrlInput.trim()}
                onClick={() => saveTunnel.mutate({ url: tunnelUrlInput.trim(), kind: tunnelKind })}
              >
                Save
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {detectedTunnel && !isTunnelActive && (
                <Button
                  size="sm"
                  loading={saveTunnel.isPending}
                  onClick={() => saveTunnel.mutate({ url: detectedTunnel, kind: "ngrok" })}
                  title={`ngrok runs at ${detectedTunnel}`}
                >
                  Use the running ngrok
                </Button>
              )}
              {isTunnelActive && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-bad hover:bg-bad-soft"
                  loading={clearTunnel.isPending}
                  disabled={tunnelFromEnv}
                  onClick={() => clearTunnel.mutate()}
                  title={tunnelFromEnv ? "Set in the environment; remove it there" : undefined}
                >
                  Remove the tunnel
                </Button>
              )}
            </div>
          </div>
        )}

        {testResult && (
          <Callout
            tone={testResult.ok ? "good" : "warn"}
            compact
            className="mt-3"
            action={
              <Button size="sm" variant="ghost" onClick={() => setTestResult(null)}>
                Dismiss
              </Button>
            }
          >
            {testResult.message}
          </Callout>
        )}
      </Panel>
      )}

      {creating && (
        <CreateKeyDialog
          netInfo={netInfo.data}
          onClose={() => setCreating(false)}
          onCreated={(result) => {
            setCreating(false);
            setMinted(result);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
          }}
        />
      )}

      {minted && <MintedDialog minted={minted} netInfo={netInfo.data} onClose={() => setMinted(null)} />}

      {editing && (
        <EditKeyDialog
          row={editing}
          onClose={() => setEditing(null)}
          onSaved={(row) => {
            setEditing(null);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
            toast.success("Key updated", row.name);
          }}
        />
      )}

      {rotating && (
        <RotateKeyDialog
          row={rotating}
          onClose={() => setRotating(null)}
          onRotated={(result) => {
            setRotating(null);
            setMinted(result);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
          }}
        />
      )}

      {revoking && (
        <ConfirmDialog
          title={`Revoke ${revoking.name}?`}
          icon={<Icon.Alert size={16} {...ICON} />}
          tone="danger"
          body={
            revoking.calls > 0
              ? `Its next request is refused. It has made ${plural(revoking.calls, "call")}, so point that program at a new key first.`
              : "Its next request is refused. It has never been used."
          }
          confirmLabel="Revoke"
          loading={revoke.isPending}
          onConfirm={() => revoke.mutate(revoking.id)}
          onCancel={() => setRevoking(null)}
        />
      )}

      {deleting && (
        <ConfirmDialog
          title={`Delete ${deleting.name}?`}
          icon={<Icon.Alert size={16} {...ICON} />}
          tone="danger"
          body={`tgs_${deleting.prefix}_… is removed for good${deleting.calls > 0 ? ` after ${plural(deleting.calls, "call")}` : ""}.`}
          confirmLabel="Delete"
          loading={deleteKey.isPending}
          onConfirm={() => deleteKey.mutate(deleting.id)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </div>
  );
}

function CreateKeyDialog({
  netInfo,
  onClose,
  onCreated,
}: {
  netInfo?: NetworkInfo;
  onClose: () => void;
  onCreated: (minted: ApiKeyMinted) => void;
}) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>([]);
  // 90 days to start (decided with the owner, 2026-11-23): a key nobody remembers stops on its
  // own. Clearing the field is still a key that never expires — a choice, not a default.
  const [expires, setExpires] = useState("90");

  const available = useQuery({ queryKey: ["api-key-scopes"], queryFn: api.apiKeyScopes });

  const create = useMutation({
    mutationFn: () =>
      api.createApiKey({
        name: name.trim(),
        scopes,
        expires_in_days: expires ? Number(expires) : null,
      }),
    onSuccess: onCreated,
    onError: (error) => toast.error("Could not create the key", problemOf(error)?.detail),
  });

  const toggle = (key: string) =>
    setScopes((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));

  const isTunnelActive = Boolean(netInfo?.tunnel_url);
  const onAServer = useOnAServer();

  return (
    <Modal
      title="New API key"
      subtitle={
        onAServer
          ? "For a partner delivering accounts, or a program reading live prices"
          : "For another program, a partner, or a device on this WiFi"
      }
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => create.mutate()} loading={create.isPending} disabled={!name.trim()}>
            Create
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Callout
          tone="info"
          compact
          action={
            <span className="flex items-center gap-1.5">
              <Button
                size="sm"
                onClick={() => {
                  setName(
                    onAServer || isTunnelActive
                      ? "Remote partner (importer)"
                      : "Friend device (importer)",
                  );
                  setScopes(["imports.run"]);
                }}
              >
                Import preset
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setName("Price checker (read-only)");
                  setScopes(["prices.read"]);
                }}
              >
                Prices preset
              </Button>
            </span>
          }
        >
          Quick presets: account delivery (<code>imports.run</code>) or read-only real-time prices (<code>prices.read</code>)
        </Callout>

        <Field label="What is it for?" hint="The name the audit log gives everything it does">
          <input
            className={inputClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Remote partner (importer)"
            maxLength={60}
            autoFocus
          />
        </Field>

        <Field
          label="What may it do?"
          hint={
            // From another device a key reaches delivery and real-time prices only, and both
            // need a tick (`deps.REMOTE_ROUTES`); on a server every caller is another device.
            onAServer
              ? "Nothing ticked reaches nothing from another machine — tick what it is for"
              : "Nothing ticked changes nothing: on this PC it reads prices, inventory and the books; from another device, nothing"
          }
        >
          {available.error ? (
            <ErrorState error={available.error} onRetry={() => available.refetch()} />
          ) : (
            <div className="scroll-area flex max-h-[180px] flex-col gap-1.5 overflow-y-auto pr-1">
              {available.data?.map((scope) => (
                <Checkbox
                  key={scope.key}
                  checked={scopes.includes(scope.key)}
                  onChange={() => toggle(scope.key)}
                  label={
                    <span className="flex items-center gap-1.5">
                      {scope.label}
                      {scope.key === "imports.run" && <span className="text-xs text-accent">needed to import</span>}
                      {scope.key === "prices.read" && <span className="text-xs text-accent">read-only remote prices</span>}
                    </span>
                  }
                  description={scope.description}
                />
              ))}
            </div>
          )}
        </Field>

        <Field label="Expires after" hint="Days — 90 to start; clear it for a key that never expires">
          <input
            className={inputClass}
            value={expires}
            onChange={(event) => setExpires(event.target.value.replace(/\D/g, ""))}
            placeholder="never"
            inputMode="numeric"
          />
        </Field>

        {scopes.some((s) => s !== "prices.read") && (
          <Callout tone="warn" compact icon={<Icon.Alert size={13} {...ICON} />}>
            This key can change things, not only read them
          </Callout>
        )}
      </div>
    </Modal>
  );
}

function MintedDialog({
  minted,
  netInfo,
  onClose,
}: {
  minted: ApiKeyMinted;
  netInfo?: NetworkInfo;
  onClose: () => void;
}) {
  const isImportKey = minted.key.scopes.includes("imports.run");
  const isPricesKey = minted.key.scopes.includes("prices.read");
  const link = mintedLink(minted.token, isImportKey, netInfo, isPricesKey);

  return (
    <Modal
      title="Key created"
      subtitle={minted.key.name}
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <div className="flex flex-col gap-3">
        <Callout tone="warn" compact icon={<Icon.Alert size={13} {...ICON} />}>
          {minted.note}
        </Callout>
        {/* Shown once: printed whole, with a copy button that can be seen without hovering. */}
        <div className="space-y-1.5">
          <p className="text-xs text-muted">Key</p>
          <p className="break-all rounded-control bg-sunken px-2.5 py-2 font-mono text-sm text-ink">{minted.token}</p>
          <CopyButton value={minted.token}>Copy key</CopyButton>
        </div>
        <div className="space-y-1.5">
          <p className="text-xs text-muted">{link.label}</p>
          <p className="break-all rounded-control bg-sunken px-2.5 py-2 font-mono text-sm text-ink">{link.value}</p>
          <CopyButton value={link.value}>Copy link</CopyButton>
        </div>
        <Row label="Can do">
          <Scopes scopes={minted.key.scopes} />
        </Row>
      </div>
    </Modal>
  );
}

/**
 * Edit a live key (D213): its name, fewer permissions, an earlier end. Nothing here can give a
 * key more: its secret is in somebody else's file, so more is a new key, handed over on purpose.
 * The permissions offered are the ones it holds, ticked; unticking takes one off.
 */
function EditKeyDialog({
  row,
  onClose,
  onSaved,
}: {
  row: ApiKeyRow;
  onClose: () => void;
  onSaved: (row: ApiKeyRow) => void;
}) {
  const toast = useToast();
  const [name, setName] = useState(row.name);
  const [scopes, setScopes] = useState<string[]>(row.scopes);
  const [days, setDays] = useState("");

  const save = useMutation({
    mutationFn: () =>
      api.updateApiKey(row.id, {
        ...(name.trim() !== row.name ? { name: name.trim() } : {}),
        ...(scopes.length !== row.scopes.length ? { scopes } : {}),
        ...(days ? { expires_in_days: Number(days) } : {}),
      }),
    onSuccess: onSaved,
    onError: (error) => toast.error("Could not update the key", problemOf(error)?.detail),
  });

  const toggle = (key: string) =>
    setScopes((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));

  return (
    <Modal
      title={`Edit ${row.name}`}
      subtitle={`tgs_${row.prefix}_…`}
      icon={<Icon.Pencil size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => save.mutate()} loading={save.isPending} disabled={!name.trim()}>
            Save
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="What is it for?" hint="The name the audit log gives everything it does from now on">
          <input
            className={inputClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={60}
            autoFocus
          />
        </Field>
        {row.scopes.length > 0 && (
          <Field label="What may it do?" hint="Untick to take a permission off. Adding one is a new key">
            <div className="flex flex-col gap-1.5">
              {row.scopes.map((key) => (
                <Checkbox key={key} checked={scopes.includes(key)} onChange={() => toggle(key)} label={<code>{key}</code>} />
              ))}
            </div>
          </Field>
        )}
        <Field
          label="End it sooner"
          hint={
            row.expires_at
              ? "Days from now, before its current end. Leave empty to keep it"
              : "Days from now. It never expires today; leave empty to keep it so"
          }
        >
          <input
            className={inputClass}
            value={days}
            onChange={(event) => setDays(event.target.value.replace(/\D/g, ""))}
            placeholder="keep"
            inputMode="numeric"
          />
        </Field>
      </div>
    </Modal>
  );
}

/** How long the old key may keep working beside the new one: none, an hour, a day. */
const GRACES = [
  { value: "0", label: "Stop it now", title: "The old key is revoked at once" },
  { value: "60", label: "1 hour", title: "The old key keeps working for an hour, then expires" },
  { value: "1440", label: "1 day", title: "The old key keeps working for a day, then expires" },
] as const;

/**
 * Rotate a live key (D213): a new secret with the same name, permissions and length of life,
 * shown once in the same dialog a new key is. The old one stops now, or after a grace so the
 * program holding it can be given the new one first; its Calls then say when it moved.
 */
function RotateKeyDialog({
  row,
  onClose,
  onRotated,
}: {
  row: ApiKeyRow;
  onClose: () => void;
  onRotated: (minted: ApiKeyMinted) => void;
}) {
  const toast = useToast();
  const [grace, setGrace] = useState<(typeof GRACES)[number]["value"]>(row.calls > 0 ? "60" : "0");

  const rotate = useMutation({
    mutationFn: () => api.rotateApiKey(row.id, Number(grace)),
    onSuccess: onRotated,
    onError: (error) => toast.error("Could not rotate the key", problemOf(error)?.detail),
  });

  return (
    <Modal
      title={`Rotate ${row.name}?`}
      subtitle="A new secret, the same name and permissions"
      icon={<Icon.Refresh size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => rotate.mutate()} loading={rotate.isPending}>
            Rotate
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="The old key" hint="A grace lets the program keep working while it is given the new key">
          <Segmented size="sm" ariaLabel="When the old key stops" value={grace} onChange={setGrace} options={[...GRACES]} />
        </Field>
        <Callout tone={grace === "0" && row.calls > 0 ? "warn" : "info"} compact>
          {grace === "0"
            ? row.calls > 0
              ? `It has made ${plural(row.calls, "call")}: anything still using it is refused from now on.`
              : "It has never been used, so stopping it now breaks nothing."
            : "It stops by itself at the end of the grace and then shows as expired."}
        </Callout>
      </div>
    </Modal>
  );
}
