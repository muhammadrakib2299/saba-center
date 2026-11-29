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
import type { ApiKeyRow, ApiKeyMinted, KeyClient, NetworkInfo } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { ApprovalsPanel } from "./Approvals";
import { mintedLink } from "./mintedKey";
import { clientChoiceLabel, clientMissing, isClientId } from "./keyClients";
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
  selectClass,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

const STATE_TONE: Record<string, "good" | "neutral" | "warn"> = {
  live: "good",
  revoked: "neutral",
  expired: "warn",
};

/** What a key may do, in one line: its scopes, or "read only". */
function Scopes({ scopes }: { scopes: string[] }) {
  if (scopes.length === 0) return <span className="text-muted">read only</span>;
  return <span className="font-mono text-xs text-muted">{scopes.join(" · ")}</span>;
}

export function ApiKeysTab() {
  const onAServer = useOnAServer();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [minted, setMinted] = useState<ApiKeyMinted | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const [deleting, setDeleting] = useState<ApiKeyRow | null>(null);
  // Full management (D213): edit narrows a live key; rotate gives it a new secret.
  const [editing, setEditing] = useState<ApiKeyRow | null>(null);
  const [rotating, setRotating] = useState<ApiKeyRow | null>(null);
  // A delivery key tied to nobody is given its client in one step (D252).
  const [settingClient, setSettingClient] = useState<ApiKeyRow | null>(null);

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api.apiKeys(true) });
  const netInfo = useQuery({ queryKey: ["network-info"], queryFn: api.networkInfo });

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
  // Delivery keys every upload refuses until they are given their client (D234, D252).
  const stranded = live.filter((row) => row.needs_client);
  const fallbackOrigin =
    onAServer && typeof window !== "undefined" && window.location?.origin
      ? window.location.origin
      : "http://127.0.0.1:8765";
  // Where a partner delivers: this site's public address (D219: a PC opens no door).
  const effectiveUrl = netInfo.data?.public_url || fallbackOrigin;
  const uploadPortalUrl = `${effectiveUrl}/upload`;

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
      render: (row) => (
        <span className="flex flex-col gap-0.5">
          <Scopes scopes={row.scopes} />
          {/* Whose files it sends (D234). A key that uploads and is tied to nobody is refused
              at /upload on the site, so the row offers to set it right where the key is (D252). */}
          {row.scopes.includes("imports.run") &&
            (row.client ? (
              <Tooltip tip={row.client}>
                <span className="text-xs text-muted">
                  for {row.client_label || `client ${row.client.slice(0, 8)}…`}
                </span>
              </Tooltip>
            ) : (
              row.needs_client && (
                <button
                  type="button"
                  className="self-start text-xs font-medium text-warn hover:underline"
                  onClick={() => setSettingClient(row)}
                >
                  No client: uploads refused · Set client
                </button>
              )
            ))}
        </span>
      ),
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
      {stranded.length > 0 && (
        <Callout
          tone="warn"
          icon={<Icon.Alert size={13} {...ICON} />}
          title={
            stranded.length === 1
              ? `${stranded[0].name} cannot deliver: it is tied to no client`
              : `${plural(stranded.length, "delivery key")} cannot deliver: tied to no client`
          }
          action={
            stranded.length === 1 ? (
              <Button size="sm" onClick={() => setSettingClient(stranded[0])}>
                Set client
              </Button>
            ) : undefined
          }
        >
          Files sent to /upload go on to the hub as one client's, so /upload refuses every file a key
          with no client sends.{" "}
          {stranded.length === 1
            ? "Set its client and the same key works at once: nothing to hand over again."
            : "Use Set client on each one below; the same keys work at once, nothing to hand over again."}
        </Callout>
      )}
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

      {creating && (
        <CreateKeyDialog
          netInfo={netInfo.data}
          onClose={() => setCreating(false)}
          onCreated={(result) => {
            setCreating(false);
            setMinted(result);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
            queryClient.invalidateQueries({ queryKey: ["api-key-clients"] });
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
            queryClient.invalidateQueries({ queryKey: ["api-key-clients"] });
            toast.success("Key updated", row.name);
          }}
        />
      )}

      {settingClient && (
        <SetClientDialog
          row={settingClient}
          onClose={() => setSettingClient(null)}
          onSaved={(row) => {
            setSettingClient(null);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
            queryClient.invalidateQueries({ queryKey: ["api-key-clients"] });
            toast.success("Client set: the key can deliver now", row.client_label || row.name);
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
  // Whose files a key that uploads will send (D234): the client's id, and what we call them.
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState("");
  const onAServer = useOnAServer();

  const available = useQuery({ queryKey: ["api-key-scopes"], queryFn: api.apiKeyScopes });
  // Where deliveries go on to the hub, a delivery key is made with its client or not at all
  // (D252): the server refuses one without, and Create says why before it is pressed.
  const clients = useQuery({ queryKey: ["api-key-clients"], queryFn: api.apiKeyClients, enabled: onAServer });
  const delivers = scopes.includes("imports.run");
  const missing = clientMissing({
    delivers,
    hubConnected: Boolean(clients.data?.connected),
    mayTie: clients.data?.may_tie ?? true,
    client,
  });

  const create = useMutation({
    mutationFn: () =>
      api.createApiKey({
        name: name.trim(),
        scopes,
        expires_in_days: expires ? Number(expires) : null,
        ...(delivers && client.trim()
          ? { client: client.trim(), client_label: clientLabel.trim() || null }
          : {}),
      }),
    onSuccess: onCreated,
    onError: (error) => toast.error("Could not create the key", problemOf(error)?.detail),
  });

  const toggle = (key: string) =>
    setScopes((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));

  const isTunnelActive = Boolean(netInfo?.tunnel_url);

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
          {missing && <span className="mr-auto text-xs text-warn">{missing}</span>}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => create.mutate()}
            loading={create.isPending}
            disabled={!name.trim() || Boolean(missing)}
          >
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

        {onAServer && delivers && (
          <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
        )}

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
        {minted.key.client && (
          <Row label="Delivers for">
            {minted.key.client_label || `client ${minted.key.client.slice(0, 8)}…`}
          </Row>
        )}
      </div>
    </Modal>
  );
}

/**
 * Whose account files a key sends (D234, D252). Files sent to this site's /upload go on into the
 * hub, where every file is some client's; a key is a string in somebody's configuration file,
 * and nothing about it says whose. So the team says whose, here, once.
 *
 * It used to be said by pasting the client's id, copied off the end of their page's address on
 * the website's Admin Portal — the step that was skipped, so a key went out that /upload refused
 * once its holder had chosen their files. Now the clients the hub knows are offered by name (the
 * name the team gave them on an earlier key), and pasting stays for a client the hub has not met.
 */
const PASTE = "__paste__";

function ClientPicker({
  client,
  label,
  onClient,
  onLabel,
}: {
  client: string;
  label: string;
  onClient: (value: string) => void;
  onLabel: (value: string) => void;
}) {
  const clients = useQuery({ queryKey: ["api-key-clients"], queryFn: api.apiKeyClients });
  const items: KeyClient[] = clients.data?.items ?? [];
  const listed = items.some((item) => item.tenant_id === client.trim().toLowerCase());
  const [pasting, setPasting] = useState(false);
  const paste = pasting || (!clients.isLoading && items.length === 0) || (client !== "" && !listed);

  if (clients.data && !clients.data.may_tie) {
    return (
      <Callout tone="warn" compact icon={<Icon.Alert size={13} {...ICON} />}>
        Tying a key to a client needs the permission to manage the hub. Ask an owner to set it.
      </Callout>
    );
  }

  const choose = (value: string) => {
    if (value === PASTE) {
      setPasting(true);
      onClient("");
      return;
    }
    const picked = items.find((item) => item.tenant_id === value);
    onClient(value);
    if (picked?.label) onLabel(picked.label);
  };

  const idError =
    client.trim() && !isClientId(client) ? "That is not a client's ID: 32 letters and digits, in five groups" : null;

  return (
    <>
      <Field
        label="Whose files will it send?"
        error={paste ? idError : null}
        hint={
          clients.isLoading
            ? "Reading the clients the hub knows…"
            : clients.data?.error
              ? `The hub's list could not be read (${clients.data.error}). Paste the client's ID from their page in the website's Admin Portal`
              : paste
                ? "Their ID: the last part of their page's address in the website's Admin Portal. Set once"
                : "Set once: this key's files are this client's from now on"
        }
        right={
          paste && items.length > 0 ? (
            <button
              type="button"
              className="text-xs text-accent hover:underline"
              onClick={() => {
                setPasting(false);
                onClient("");
              }}
            >
              Choose from the list
            </button>
          ) : undefined
        }
      >
        {paste ? (
          <input
            className={`${inputClass} font-mono`}
            value={client}
            onChange={(event) => onClient(event.target.value.trim())}
            placeholder="5f0c1d2e-0000-4000-8000-000000000000"
            maxLength={36}
            spellCheck={false}
            autoFocus={pasting}
          />
        ) : (
          <select className={selectClass} value={client} onChange={(event) => choose(event.target.value)}>
            <option value="">Choose a client…</option>
            {items.map((item) => (
              <option key={item.tenant_id} value={item.tenant_id} disabled={item.status === "suspended"}>
                {clientChoiceLabel(item)}
              </option>
            ))}
            <option value={PASTE}>Another client: paste their ID…</option>
          </select>
        )}
      </Field>
      <Field label="What do you call this client?" hint="A name for this list, and for the next key you make them">
        <input
          className={inputClass}
          value={label}
          onChange={(event) => onLabel(event.target.value)}
          maxLength={60}
          placeholder="e.g. Asha Rahman"
        />
      </Field>
    </>
  );
}

/**
 * Give a delivery key its client (D252): the one step between a key /upload refuses and one it
 * takes. The same secret keeps working — nothing is handed to the sender again.
 */
function SetClientDialog({
  row,
  onClose,
  onSaved,
}: {
  row: ApiKeyRow;
  onClose: () => void;
  onSaved: (row: ApiKeyRow) => void;
}) {
  const toast = useToast();
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState(row.client_label);
  const clients = useQuery({ queryKey: ["api-key-clients"], queryFn: api.apiKeyClients });
  const missing = clientMissing({
    delivers: true,
    hubConnected: true,
    mayTie: clients.data?.may_tie ?? true,
    client,
  });

  const save = useMutation({
    mutationFn: () =>
      api.updateApiKey(row.id, {
        client: client.trim(),
        ...(clientLabel.trim() ? { client_label: clientLabel.trim() } : {}),
      }),
    onSuccess: onSaved,
    onError: (error) => toast.error("Could not set the client", problemOf(error)?.detail),
  });

  return (
    <Modal
      title={`Set the client for ${row.name}`}
      subtitle={`tgs_${row.prefix}_…`}
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          {missing && <span className="mr-auto text-xs text-warn">{missing}</span>}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => save.mutate()} loading={save.isPending} disabled={Boolean(missing)}>
            Set client
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Callout tone="info" compact>
          {row.calls > 0
            ? "Its uploads are refused for want of a client. Once set, the same key works: whoever holds it sends again."
            : "Once set, the same key works: nothing to hand over again."}{" "}
          A key's client is not changed later; another client is another key.
        </Callout>
        <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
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
  // A key that has no client may be given one, once (D234). One that has is shown whose.
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState(row.client_label);
  const onAServer = useOnAServer();
  const uploads = row.scopes.includes("imports.run");

  const save = useMutation({
    mutationFn: () =>
      api.updateApiKey(row.id, {
        ...(name.trim() !== row.name ? { name: name.trim() } : {}),
        ...(scopes.length !== row.scopes.length ? { scopes } : {}),
        ...(days ? { expires_in_days: Number(days) } : {}),
        ...(!row.client && client.trim() ? { client: client.trim() } : {}),
        ...((row.client || client.trim()) && clientLabel.trim() !== row.client_label
          ? { client_label: clientLabel.trim() }
          : {}),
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
        {uploads && row.client && (
          <Field label="Whose files it sends" hint="Set when the key was made. It is not changed: another client is another key">
            <input className={inputClass} value={clientLabel} onChange={(event) => setClientLabel(event.target.value)} maxLength={60} placeholder="What you call this client" />
            <span className="mt-1 block font-mono text-xs text-muted">{row.client}</span>
          </Field>
        )}
        {uploads && !row.client && onAServer && (
          <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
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
