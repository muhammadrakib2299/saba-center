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

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ApiKeyRow, ApiKeyMinted, KeyClient, NetworkInfo } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { ApprovalsPanel } from "./Approvals";
import { mintedLink } from "./mintedKey";
import {
  choosable,
  clientDetail,
  clientPageUrl,
  clientTitle,
  isClientId,
  newClientUrl,
  offeredScopes,
  searchable,
  sendByApi,
  whoseMissing,
  type Whose,
} from "./keyClients";
import { useCan, useOnAServer } from "../account/session";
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
          {/* Whose files it sends (D234, D254). A key that uploads and says nobody's is refused
              at /upload on the site, so the row offers to set it right where the key is (D252). */}
          {row.scopes.includes("imports.run") &&
            (row.delivers_for === "team" ? (
              <span className="text-xs text-muted">for our team's own stock</span>
            ) : row.client ? (
              <Tooltip tip={`Account ID ${row.client}`}>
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
                  Says nobody's accounts: uploads refused · Set whose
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
              ? `${stranded[0].name} cannot deliver: it does not say whose accounts it sends`
              : `${plural(stranded.length, "delivery key")} cannot deliver: they say nobody's accounts`
          }
          action={
            stranded.length === 1 ? (
              <Button size="sm" onClick={() => setSettingClient(stranded[0])}>
                Set whose
              </Button>
            ) : undefined
          }
        >
          Files sent to /upload go on to the hub as the team's own or as one client's, so /upload
          refuses every file a key that says nobody's sends.{" "}
          {stranded.length === 1
            ? "Set whose and the same key works at once: nothing to hand over again."
            : "Use Set whose on each one below; the same keys work at once, nothing to hand over again."}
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
            toast.success("Set: the key can deliver now", row.client_label || row.name);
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
  // Whose accounts a key that delivers sends (D234, D254): the team's own, or one client's.
  const [whose, setWhose] = useState<Whose>(null);
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState("");
  const onAServer = useOnAServer();

  const available = useQuery({ queryKey: ["api-key-scopes"], queryFn: api.apiKeyScopes });
  // Where deliveries go on to the hub, a delivery key says whose they are or is not made
  // (D252, D254): the server refuses one that does not, and Create says why before it is pressed.
  const clients = useQuery({
    queryKey: ["api-key-clients"],
    queryFn: () => api.apiKeyClients(),
    enabled: onAServer,
  });
  const delivers = scopes.includes("imports.run");
  const hubConnected = Boolean(clients.data?.connected);
  const asksWhose = onAServer && delivers && hubConnected;
  // Not asked any more -- delivery unticked -- or asked again: nothing chosen before is kept out
  // of sight to be sent with Create (review of D254).
  useEffect(() => {
    if (!asksWhose) {
      setWhose(null);
      setClient("");
      setClientLabel("");
    }
  }, [asksWhose]);
  const missing = whoseMissing({
    delivers,
    hubConnected,
    mayTie: clients.data?.may_tie ?? true,
    whose,
    client,
  });
  // On the site every caller is another machine (D211): only what a key can use there (D254).
  const offered = offeredScopes(available.data ?? [], onAServer);

  const create = useMutation({
    mutationFn: () =>
      api.createApiKey({
        name: name.trim(),
        scopes,
        expires_in_days: expires ? Number(expires) : null,
        ...(asksWhose && whose === "team" ? { delivers_for: "team" as const } : {}),
        ...(asksWhose && whose === "client" && client.trim()
          ? { delivers_for: "client" as const, client: client.trim(), client_label: clientLabel.trim() || null }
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
          ? "For a partner or a program delivering accounts, or one reading live prices"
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
                  setName(onAServer || isTunnelActive ? "Account importer" : "Friend device (importer)");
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
            placeholder="e.g. Account importer"
            maxLength={60}
            autoFocus
          />
        </Field>

        <Field
          label="What may it do?"
          hint={
            // From another device a key reaches delivery, real-time prices and the MCP's reads
            // only (`deps.REMOTE_ROUTES`); on a server every caller is another device, so only
            // those are offered there (D254).
            onAServer
              ? "Only what a key can use on this site: delivering accounts, live prices, the assistant's read-only tools. The rest work on a PC copy of Saba Center"
              : "Nothing ticked changes nothing: on this PC it reads prices, inventory and the books; from another device, nothing"
          }
        >
          {available.error ? (
            <ErrorState error={available.error} onRetry={() => available.refetch()} />
          ) : (
            <div className="scroll-area flex max-h-[180px] flex-col gap-1.5 overflow-y-auto pr-1">
              {offered.map((scope) => (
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

        {asksWhose && (
          <>
            <WhosePicker whose={whose} onWhose={(next) => chooseWhose(next, setWhose, setClient, setClientLabel)} />
            {whose === "client" && (
              <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
            )}
          </>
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

        {onAServer
          ? delivers && (
              <Callout tone="warn" compact icon={<Icon.Alert size={13} {...ICON} />}>
                {whose === "team"
                  ? "Whoever holds this key can add accounts to the team's own stock"
                  : "Whoever holds this key can deliver accounts in this client's name"}
              </Callout>
            )
          : scopes.some((s) => s !== "prices.read") && (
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
  const onAServer = useOnAServer();
  const isImportKey = minted.key.scopes.includes("imports.run");
  const isPricesKey = minted.key.scopes.includes("prices.read");
  const link = mintedLink(minted.token, isImportKey, netInfo, isPricesKey);
  // Where a program sends (D254's *Send by API*): this site's public address.
  const origin =
    netInfo?.public_url ||
    (onAServer && typeof window !== "undefined" && window.location?.origin ? window.location.origin : "http://127.0.0.1:8765");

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
        {minted.key.delivers_for === "team" && <Row label="Delivers for">our team's own stock</Row>}
        {minted.key.client && (
          <Row label="Delivers for">
            <span className="flex flex-col">
              <span>{minted.key.client_label || "a client"}</span>
              <span className="break-all font-mono text-xs text-muted">Account ID {minted.key.client}</span>
            </span>
          </Row>
        )}
        {isImportKey && (
          <div className="space-y-1.5">
            <p className="text-xs text-muted">Send by API — what a partner's program runs with this key</p>
            {sendByApi(origin, minted.token).map((step) => (
              <div key={step.label} className="space-y-1">
                <p className="text-xs text-faint">{step.label}</p>
                <p className="break-all rounded-control bg-sunken px-2.5 py-2 font-mono text-xs text-ink">{step.line}</p>
                <CopyButton value={step.line}>Copy</CopyButton>
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}

/** A new answer to *whose accounts*: anything but "A client" forgets the client chosen, so a
 *  choice no longer on screen is never sent (review of D254). */
function chooseWhose(
  next: Whose,
  setWhose: (value: Whose) => void,
  setClient: (value: string) => void,
  setClientLabel: (value: string) => void,
) {
  setWhose(next);
  if (next !== "client") {
    setClient("");
    setClientLabel("");
  }
}

/** A value that settles: what was typed, once nothing more has been typed for a moment. */
function useSettled(value: string, ms = 300): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

/**
 * Whose accounts a key that delivers sends (D254; the owner, 2026-11-30): the team's own stock
 * — the hub's house, where the desktop app's imports go — or one client's. Asked once; a key's
 * answer is not changed later, as its secret is in somebody's hands.
 */
function WhosePicker({ whose, onWhose }: { whose: Whose; onWhose: (next: Whose) => void }) {
  return (
    <Field
      label="Whose accounts will it deliver?"
      hint={
        whose === "team"
          ? "The team's own stock, where the desktop app's imports go. Set once"
          : whose === "client"
            ? "One client's: what it sends is theirs. Set once"
            : "Set once: the team's own, or one client's"
      }
    >
      <Segmented<string>
        size="sm"
        ariaLabel="Whose accounts this key delivers"
        value={whose ?? ""}
        onChange={(next) => onWhose(next === "team" || next === "client" ? next : null)}
        options={[
          { value: "team", label: "Our team", title: "The team's own stock: no client to choose" },
          { value: "client", label: "A client", title: "Find them by name or email on sabamobela.com" },
        ]}
      />
    </Field>
  );
}

/** The client chosen: who, their Account ID to copy, and their page in the Admin Portal. */
function ChosenClient({
  client,
  websiteUrl,
  onChange,
}: {
  client: KeyClient;
  websiteUrl: string | null;
  onChange: () => void;
}) {
  const page = clientPageUrl(websiteUrl, client.tenant_id);
  const detail = clientDetail(client);
  return (
    <div className="rounded-control border border-line bg-sunken px-2.5 py-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-ink">{clientTitle(client)}</p>
          {detail && <p className="truncate text-xs text-muted">{detail}</p>}
        </div>
        <Button size="sm" variant="ghost" onClick={onChange}>
          Change
        </Button>
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted">Account ID</span>
        <span className="break-all font-mono text-xs text-ink">{client.tenant_id}</span>
        <CopyButton value={client.tenant_id}>Copy</CopyButton>
        {page && (
          <a
            href={page}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
          >
            Open in Admin Portal
            <Icon.OpenExternal size={11} {...ICON} />
          </a>
        )}
      </div>
    </div>
  );
}

/**
 * Which client a key's files are (D234, D252, D254). Files sent to this site's /upload go on to
 * the hub, where every file is somebody's; a key is a string in somebody's configuration file,
 * and nothing about it says whose. So the team says whose, here, once.
 *
 * On 30 Nov 2026 the hub had met no client, the list here was empty, and the only way left was
 * an id copied off the end of a page's address — which no page showed. Clients are found by
 * name or email on sabamobela.com now, as the person signed in here; an Account ID pasted
 * instead is confirmed there as it is typed, and a client who does not exist is never tied.
 */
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
  const { session } = useCan();
  const websiteUrl = session?.website_url ?? null;
  const [term, setTerm] = useState("");
  const settled = useSettled(term);
  const [pasting, setPasting] = useState(false);
  const [chosen, setChosen] = useState<KeyClient | null>(null);
  // The name filled in from a choice, so that choosing someone else replaces it and Change
  // clears it -- one client's name never follows the key to another (review of D254). A name the
  // person typed themselves is theirs and stays.
  const [filled, setFilled] = useState<string | null>(null);
  const pasted = client.trim();

  const known = useQuery({ queryKey: ["api-key-clients"], queryFn: () => api.apiKeyClients() });
  // Keyed by what was searched, so an answer to an older search never stands for a newer one.
  const found = useQuery({
    queryKey: ["api-key-clients", settled.trim().toLowerCase()],
    queryFn: () => api.apiKeyClients(settled),
    enabled: !pasting && searchable(settled),
  });
  const confirmed = useQuery({
    queryKey: ["api-key-client", pasted.toLowerCase()],
    queryFn: () => api.apiKeyClient(pasted),
    enabled: pasting && isClientId(pasted),
    retry: false,
  });

  // Cleared by the dialog (a new choice of whose), the choice here goes with it.
  useEffect(() => {
    if (!client) setChosen(null);
  }, [client]);

  if (known.data && !known.data.may_tie) {
    return (
      <Callout tone="warn" compact icon={<Icon.Alert size={13} {...ICON} />}>
        Tying a key to a client needs the permission to manage the hub. Ask an owner to set it.
      </Callout>
    );
  }

  const pick = (item: KeyClient) => {
    setChosen(item);
    onClient(item.tenant_id);
    if (!label.trim() || label === filled) {
      const name = item.label || item.name || "";
      onLabel(name);
      setFilled(name);
    }
  };
  const reset = () => {
    setChosen(null);
    onClient("");
    if (filled !== null && label === filled) onLabel("");
    setFilled(null);
  };

  const labelField = (
    <Field label="What do you call this client?" hint="A name for the list of keys. Their name on sabamobela.com when left empty">
      <input
        className={inputClass}
        value={label}
        onChange={(event) => onLabel(event.target.value)}
        maxLength={60}
        placeholder="e.g. Asha Rahman"
      />
    </Field>
  );

  if (chosen) {
    return (
      <>
        <Field label="The client">
          <ChosenClient client={chosen} websiteUrl={websiteUrl} onChange={reset} />
        </Field>
        {labelField}
      </>
    );
  }

  if (pasting) {
    const shapeError = pasted && !isClientId(pasted) ? "That is not an Account ID: 32 letters and digits, in five groups" : null;
    const refusal = confirmed.error ? problemOf(confirmed.error)?.detail ?? "It could not be confirmed. Try again." : null;
    return (
      <>
        <Field
          label="Their Account ID"
          error={shapeError ?? refusal}
          hint={
            confirmed.isFetching
              ? "Asking sabamobela.com…"
              : confirmed.data
                ? `${clientTitle(confirmed.data)}${clientDetail(confirmed.data) ? ` · ${clientDetail(confirmed.data)}` : ""}`
                : "As shown on their page in the website's Admin Portal (Account ID, with a Copy button)"
          }
          right={
            <button
              type="button"
              className="text-xs text-accent hover:underline"
              onClick={() => {
                setPasting(false);
                onClient("");
                if (filled !== null && label === filled) onLabel("");
                setFilled(null);
              }}
            >
              Find by name instead
            </button>
          }
        >
          <input
            className={`${inputClass} font-mono`}
            value={client}
            onChange={(event) => onClient(event.target.value.trim())}
            placeholder="5f0c1d2e-0000-4000-8000-000000000000"
            maxLength={36}
            spellCheck={false}
            autoFocus
          />
        </Field>
        {confirmed.data && labelField}
      </>
    );
  }

  const searching = searchable(settled);
  const items = (searching ? found.data?.items : known.data?.items) ?? [];
  const problem = searching ? found.data?.error : known.data?.error;
  const addAt = newClientUrl(websiteUrl);
  return (
    <Field
      label="Find the client"
      hint={
        searching
          ? found.isFetching
            ? "Looking on sabamobela.com…"
            : problem ?? "Clients of sabamobela.com, with what the hub holds for them"
          : items.length
            ? "Their name or email on sabamobela.com — or one the hub already knows, below"
            : "Their name or email on sabamobela.com"
      }
      right={
        <button type="button" className="text-xs text-accent hover:underline" onClick={() => setPasting(true)}>
          Paste an Account ID
        </button>
      }
    >
      <input
        className={inputClass}
        value={term}
        onChange={(event) => setTerm(event.target.value)}
        placeholder="Name or email"
        aria-label="Find the client by name or email"
        maxLength={120}
        autoFocus
      />
      {items.length > 0 && (
        <ul className="mt-1.5 flex max-h-[180px] flex-col gap-1 overflow-y-auto" aria-label="Clients">
          {items.map((item) => {
            const may = choosable(item);
            return (
              <li key={item.tenant_id}>
                <button
                  type="button"
                  disabled={!may}
                  onClick={() => pick(item)}
                  className={cx(
                    "flex w-full flex-col items-start rounded-control border border-line px-2.5 py-1.5 text-left",
                    may ? "hover:bg-sunken" : "cursor-not-allowed opacity-60",
                  )}
                >
                  <span className="text-sm text-ink">{clientTitle(item)}</span>
                  <span className="text-xs text-muted">
                    {clientDetail(item) || `Account ID ${item.tenant_id.slice(0, 8)}…`}
                    {!may && " · cannot take deliveries"}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {searching && found.data && !found.isFetching && found.data.items.length === 0 && (
        <p className="mt-1.5 text-xs text-muted">
          No client with that name or email. A client needs a Saba MoBeLa account first: add one in the Admin Portal
          (Clients, New client), then search again.{" "}
          {addAt && (
            <a href={addAt} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">
              Open Clients
              <Icon.OpenExternal size={11} {...ICON} />
            </a>
          )}
        </p>
      )}
    </Field>
  );
}

/**
 * Say whose accounts a delivery key sends (D252, D254): the one step between a key /upload
 * refuses and one it takes. The same secret keeps working — nothing is handed to the sender again.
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
  const [whose, setWhose] = useState<Whose>(null);
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState(row.client_label);
  const clients = useQuery({ queryKey: ["api-key-clients"], queryFn: () => api.apiKeyClients() });
  const missing = whoseMissing({
    delivers: true,
    hubConnected: true,
    mayTie: clients.data?.may_tie ?? true,
    whose,
    client,
  });

  const save = useMutation({
    mutationFn: () =>
      api.updateApiKey(
        row.id,
        whose === "team"
          ? { delivers_for: "team" }
          : {
              delivers_for: "client",
              client: client.trim(),
              ...(clientLabel.trim() ? { client_label: clientLabel.trim() } : {}),
            },
      ),
    onSuccess: onSaved,
    onError: (error) => toast.error("Could not set whose accounts it delivers", problemOf(error)?.detail),
  });

  return (
    <Modal
      title={`Whose accounts ${row.name} delivers`}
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
            Set whose
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Callout tone="info" compact>
          {row.calls > 0
            ? "Its uploads are refused until it says whose accounts they are. Once set, the same key works: whoever holds it sends again."
            : "Once set, the same key works: nothing to hand over again."}{" "}
          It is not changed later; for someone else, make another key.
        </Callout>
        <WhosePicker whose={whose} onWhose={(next) => chooseWhose(next, setWhose, setClient, setClientLabel)} />
        {whose === "client" && (
          <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
        )}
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
  // A key that says nobody's accounts may be told whose, once (D234, D254): the team's own, or a
  // client. One that says is shown whose.
  const [whose, setWhose] = useState<Whose>(null);
  const [client, setClient] = useState("");
  const [clientLabel, setClientLabel] = useState(row.client_label);
  const onAServer = useOnAServer();
  const uploads = row.scopes.includes("imports.run");
  const saysNobody = !row.client && row.delivers_for !== "team";
  const whoseProblem =
    saysNobody && whose !== null
      ? whoseMissing({ delivers: true, hubConnected: true, mayTie: true, whose, client })
      : null;

  const save = useMutation({
    mutationFn: () =>
      api.updateApiKey(row.id, {
        ...(name.trim() !== row.name ? { name: name.trim() } : {}),
        ...(scopes.length !== row.scopes.length ? { scopes } : {}),
        ...(days ? { expires_in_days: Number(days) } : {}),
        ...(saysNobody && whose === "team" ? { delivers_for: "team" as const } : {}),
        ...(saysNobody && whose === "client" && client.trim()
          ? { delivers_for: "client" as const, client: client.trim() }
          : {}),
        ...((row.client || (whose === "client" && client.trim())) && clientLabel.trim() !== row.client_label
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
          {whoseProblem && <span className="mr-auto text-xs text-warn">{whoseProblem}</span>}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => save.mutate()}
            loading={save.isPending}
            disabled={!name.trim() || Boolean(whoseProblem)}
          >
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
        {uploads && row.delivers_for === "team" && (
          <Field label="Whose accounts it sends" hint="Set when the key was made. It is not changed: for a client, make another key">
            <span className="text-sm text-ink">Our team's own stock</span>
          </Field>
        )}
        {uploads && row.client && (
          <Field label="Whose accounts it sends" hint="Set when the key was made. It is not changed: another client is another key">
            <input className={inputClass} value={clientLabel} onChange={(event) => setClientLabel(event.target.value)} maxLength={60} placeholder="What you call this client" />
            <span className="mt-1 flex flex-wrap items-center gap-2">
              <span className="break-all font-mono text-xs text-muted">Account ID {row.client}</span>
              <CopyButton value={row.client}>Copy</CopyButton>
            </span>
          </Field>
        )}
        {uploads && saysNobody && onAServer && (
          <>
            <WhosePicker whose={whose} onWhose={(next) => chooseWhose(next, setWhose, setClient, setClientLabel)} />
            {whose === "client" && (
              <ClientPicker client={client} label={clientLabel} onClient={setClient} onLabel={setClientLabel} />
            )}
          </>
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
