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
 *   pricing feed wants, so it is what the dialog opens on.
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
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  CopyValue,
  EmptyState,
  ErrorState,
  Field,
  Loading,
  Modal,
  Panel,
  Pill,
  RelativeTime,
  Row,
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

function generateFriendScript(serverUrl: string, apiKey: string): string {
  return `"""
TG Sell Automations - Account Importer Script
Use this script to upload Telegram accounts (.session + .json pairs) directly to TG Sell Automations over WiFi.

Usage:
    python import_to_tgsell.py "D:\\\\MyAccounts\\\\Batch01"
"""

import os
import sys
import io
import zipfile
import requests

SERVER_URL = "${serverUrl}"
API_KEY = "${apiKey}"
UPLOAD_URL = f"{SERVER_URL}/api/v1/imports/upload"

def upload_folder(folder_path: str, note: str = "Friend WiFi Delivery"):
    if not os.path.isdir(folder_path):
        print(f"Error: {folder_path} is not a valid directory.")
        sys.exit(1)

    print(f"Scanning {folder_path} for .session and .json pairs...")
    pairs_found = 0
    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(folder_path):
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                if ext in (".session", ".json") and not file.startswith("._"):
                    full_path = os.path.join(root, file)
                    zf.write(full_path, arcname=file)
                    pairs_found += 1

    if pairs_found == 0:
        print("No .session or .json files found in the specified folder.")
        sys.exit(1)

    print(f"Packed {pairs_found} files. Uploading to {UPLOAD_URL}...")
    zip_buffer.seek(0)

    try:
        response = requests.post(
            UPLOAD_URL,
            headers={"X-API-Key": API_KEY},
            files={"file": ("accounts.zip", zip_buffer, "application/zip")},
            data={"note": note},
            timeout=60,
        )
        if response.status_code in (200, 201, 202):
            data = response.json()
            print("✅ Upload successful!")
            print(f"Delivery ID: {data.get('delivery_id', data.get('id', 'N/A'))}")
            print(f"Note: {data.get('note', note)}")
            print("Status: Staged on server (Awaiting operator acceptance on Imports page)")
            print("The operator will see your delivery card on their Imports screen and click 'Accept & Import' to extract and verify.")
        else:
            print(f"❌ Upload failed with status {response.status_code}: {response.text}")
    except Exception as exc:
        print(f"❌ Connection error: {exc}")
        print(f"Ensure you are connected to the same WiFi and {SERVER_URL} is reachable.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        folder = input("Enter path to Telegram accounts folder: ").strip().strip('"')
    else:
        folder = sys.argv[1].strip('"')
    custom_note = input("Enter a short note for the operator (e.g. 50 accounts from friend): ").strip()
    upload_folder(folder, note=custom_note if custom_note else "WiFi delivery from friend")
`;
}

function downloadScript(serverUrl: string, apiKey: string) {
  const content = generateFriendScript(serverUrl, apiKey);
  const blob = new Blob([content], { type: "text/x-python" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "import_to_tgsell.py";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function ApiKeysTab() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [minted, setMinted] = useState<ApiKeyMinted | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const [deleting, setDeleting] = useState<ApiKeyRow | null>(null);
  const [activeTab, setActiveTab] = useState<"wifi" | "readonly">("wifi");

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api.apiKeys(true) });
  const netInfo = useQuery({ queryKey: ["network-info"], queryFn: api.networkInfo });

  const revoke = useMutation({
    mutationFn: (id: number) => api.revokeApiKey(id),
    onSuccess: (row) => {
      setRevoking(null);
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      toast.success("Key revoked", `${row.name} is refused from the next request it makes.`);
    },
    onError: (error) => toast.error("Could not revoke", problemOf(error)?.detail),
  });

  const deleteKey = useMutation({
    mutationFn: (id: number) => api.deleteApiKey(id),
    onSuccess: () => {
      setDeleting(null);
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      toast.success("Key deleted", "The API key was permanently removed.");
    },
    onError: (error) => toast.error("Could not delete", problemOf(error)?.detail),
  });

  if (keys.isLoading) return <Loading label="Reading the keys" />;
  if (keys.error) return <ErrorState error={keys.error} onRetry={() => keys.refetch()} />;

  const rows = keys.data ?? [];
  const live = rows.filter((row) => row.state === "live");
  const lanUrl = netInfo.data?.lan_url || "http://127.0.0.1:8765";
  const lanIp = netInfo.data?.lan_ip || "127.0.0.1";

  return (
    <div className="flex flex-col gap-3">
      <Panel
        title="API keys"
        icon={<Icon.Vault size={13} {...ICON} />}
        hint="for another program or friend device on the same WiFi — accounts import, prices, live feed"
        bodyClassName={rows.length ? "p-0" : undefined}
        actions={
          <div className="flex items-center gap-2">
            {netInfo.data?.wifi_connected && (
              <div className="flex items-center gap-1.5 rounded-full border border-accent/40 bg-accent/10 px-2.5 py-1 text-xs text-accent">
                <Icon.Wifi size={12} {...ICON} />
                <span className="font-mono font-medium">{netInfo.data.lan_url}</span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(netInfo.data!.lan_url);
                    toast.success("Copied WiFi Address", netInfo.data!.lan_url);
                  }}
                  className="press ml-0.5 text-accent hover:text-ink"
                  title="Copy WiFi address"
                >
                  <Icon.Copy size={11} {...ICON} />
                </button>
              </div>
            )}
            <Button size="sm" onClick={() => setCreating(true)}>
              <Icon.Plus size={12} {...ICON} />
              New key
            </Button>
          </div>
        }
        footer={
          rows.length
            ? `${live.length} live ${plural(live.length, "key")}. Keys support local tools and devices connected to your local WiFi network (${lanIp}).`
            : undefined
        }
      >
        {rows.length === 0 ? (
          <EmptyState
            icon={<Icon.Vault size={18} {...ICON} />}
            title="No keys yet"
            hint="Mint one to let your friend on the same WiFi import accounts, or let another project read prices and inventory."
            action={<Button onClick={() => setCreating(true)}>New key</Button>}
          />
        ) : (
          <div className="overflow-x-auto scroll-x">
            <table className="w-full min-w-[500px] border-collapse text-sm">
              <thead>
                <tr className="border-b border-line text-xs uppercase tracking-wide text-faint">
                  <th className="px-3 py-1.5 text-left font-medium">Key</th>
                  <th className="px-2 py-1.5 text-left font-medium">Can do</th>
                  <th className="w-[70px] px-2 py-1.5 text-right font-medium">Calls</th>
                  <th className="w-[110px] px-2 py-1.5 text-right font-medium">Last used</th>
                  <th className="w-[140px] px-3 py-1.5 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className="border-b border-line/60 align-top last:border-0">
                    <td className="px-3 py-2">
                      <div className="flex items-center gap-1.5">
                        <span className="font-medium text-ink">{row.name}</span>
                        <Pill kind="plain" value={row.state} tone={STATE_TONE[row.state]} size="sm" />
                      </div>
                      <div className="mt-0.5 font-mono text-xs text-faint">
                        tgs_{row.prefix}_…
                      </div>
                      {row.expires_at && row.state === "live" && (
                        <div className="mt-0.5 text-xs text-muted">
                          expires <RelativeTime value={row.expires_at} />
                        </div>
                      )}
                    </td>
                    <td className="px-2 py-2">
                      {row.scopes.length === 0 ? (
                        <span className="text-muted">
                          read only — prices, inventory, sales, the live feed
                        </span>
                      ) : (
                        <div className="flex flex-wrap items-center gap-1">
                          {row.scopes.map((s) => (
                            <span
                              key={s}
                              className={cx(
                                "rounded px-1.5 py-0.5 font-mono text-xs font-medium",
                                s === "imports.run"
                                  ? "bg-accent/15 text-accent font-semibold"
                                  : "bg-sunken text-muted",
                              )}
                            >
                              {s}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td
                      className={cx(
                        "px-2 py-2 text-right font-mono text-sm",
                        row.calls ? "text-ink" : "text-faint",
                      )}
                    >
                      {row.calls}
                    </td>
                    <td className="px-2 py-2 text-right text-xs text-muted">
                      {row.last_used_at ? <RelativeTime value={row.last_used_at} /> : "never"}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="flex items-center justify-end gap-1">
                        {row.state === "live" ? (
                          <>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                const uploadUrl = `${lanUrl}/api/v1/imports/upload`;
                                const text = `TG Sell Automations - Account Delivery Portal
--------------------------------------------------
• Browser Upload URL: ${uploadUrl}
• Server Address: ${lanUrl}
• Key Prefix: tgs_${row.prefix}_…

Open the Browser Upload URL in Chrome, Edge, Safari, or on Mobile to drag & drop accounts and add a note!`;
                                navigator.clipboard.writeText(text);
                                toast.success("Copied upload portal link & connection info", `${uploadUrl}`);
                              }}
                              className="text-faint hover:text-ink px-1.5"
                              title="Copy Browser Upload URL & connection info"
                            >
                              <Icon.Share size={12} {...ICON} />
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                window.open(`${lanUrl}/api/v1/imports/upload`, "_blank");
                              }}
                              className="text-faint hover:text-accent px-1.5"
                              title="Open Web Upload Portal in new browser tab"
                            >
                              <Icon.Upload size={12} {...ICON} />
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setRevoking(row)}
                              className="text-warn hover:bg-warn/10 text-xs px-2"
                              title="Revoke key (stops access, preserves audit history)"
                            >
                              Revoke
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setDeleting(row)}
                              className="text-faint hover:text-bad hover:bg-bad/10 px-1.5"
                              title="Permanently delete key"
                            >
                              <Icon.Delete size={13} {...ICON} />
                            </Button>
                          </>
                        ) : (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setDeleting(row)}
                            className="text-faint hover:text-bad hover:bg-bad/10 text-xs gap-1"
                            title="Permanently delete revoked key"
                          >
                            <Icon.Delete size={12} {...ICON} />
                            Delete
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel
        title="Integration & WiFi sharing guide"
        icon={<Icon.Guide size={13} {...ICON} />}
        actions={
          <div className="flex items-center gap-1 rounded bg-sunken p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setActiveTab("wifi")}
              className={cx(
                "rounded px-2 py-1 font-medium transition-colors",
                activeTab === "wifi" ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
              )}
            >
              WiFi Account Import
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("readonly")}
              className={cx(
                "rounded px-2 py-1 font-medium transition-colors",
                activeTab === "readonly" ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
              )}
            >
              Read-Only Queries
            </button>
          </div>
        }
      >
        <div className="flex flex-col gap-3 text-sm text-muted">
          {activeTab === "wifi" ? (
            <>
              <div className="rounded-[8px] border border-accent/30 bg-accent/5 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-6 w-6 items-center justify-center rounded-full bg-accent/20 text-accent">
                      <Icon.Wifi size={13} {...ICON} />
                    </span>
                    <span className="font-semibold text-ink">Browser Upload Portal:</span>
                    <code className="rounded bg-surface px-1.5 py-0.5 font-mono text-xs font-bold text-accent">
                      {lanUrl}/api/v1/imports/upload
                    </code>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        window.open(`${lanUrl}/api/v1/imports/upload`, "_blank");
                      }}
                      className="text-accent"
                    >
                      <Icon.Upload size={11} {...ICON} />
                      Open Portal
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        navigator.clipboard.writeText(`${lanUrl}/api/v1/imports/upload`);
                        toast.success("Copied Upload Endpoint", `${lanUrl}/api/v1/imports/upload`);
                      }}
                    >
                      <Icon.Copy size={11} {...ICON} />
                      Copy Link
                    </Button>
                  </div>
                </div>
                <p className="mt-1 text-xs text-muted">
                  Your friend can simply open this link in any web browser (Chrome, Edge, Safari, Mobile) to upload accounts and attach a note! Must be connected to the same WiFi.
                </p>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">1. Open Directly in Web Browser (No coding or scripts needed!):</p>
                <div className="rounded bg-sunken p-2.5 text-xs text-muted space-y-1">
                  <p>Send your friend the Upload URL: <code className="font-mono text-accent">{lanUrl}/api/v1/imports/upload</code></p>
                  <p>When they open it in Chrome/Edge/Safari, they can enter their API key, write a note, drag &amp; drop their ZIP or session files, and hit Upload.</p>
                </div>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">2. Upload a ZIP of .session and .json files (cURL):</p>
                <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`curl -X POST \\
  -H "X-API-Key: $TGSELL_KEY" \\
  -F "file=@accounts.zip" \\
  -F "note=Sent by friend via WiFi" \\
  ${lanUrl}/api/v1/imports/upload`}
                </pre>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">3. Upload directly via Python (requests):</p>
                <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`import requests

url = "${lanUrl}/api/v1/imports/upload"
headers = {"X-API-Key": "YOUR_API_KEY"}

with open("accounts.zip", "rb") as f:
    res = requests.post(url, headers=headers, files={"file": f}, data={"note": "Batch from friend"})

print(res.status_code, res.json())`}
                </pre>
              </div>
            </>
          ) : (
            <>
              <p>
                Send the key as <code className="rounded bg-sunken px-1 font-mono">Authorization:
                Bearer …</code> or <code className="rounded bg-sunken px-1 font-mono">X-API-Key: …</code>.
                No CSRF header is needed.
              </p>
              <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`# who pays most for each country, right now
curl -H "X-API-Key: $TGSELL_KEY" ${lanUrl}/api/v1/prices/best

# the stock, by country and state
curl -H "X-API-Key: $TGSELL_KEY" ${lanUrl}/api/v1/accounts/stats

# the live feed: prices, sales and accounts as they change
curl -N -H "X-API-Key: $TGSELL_KEY" ${lanUrl}/api/v1/events`}
              </pre>
            </>
          )}
          <p className="text-xs text-faint">
            OpenAPI spec is available at{" "}
            <code className="rounded bg-sunken px-1 font-mono">{lanUrl}/api/openapi.json</code>, and
            interactive documentation at <code className="rounded bg-sunken px-1 font-mono">{lanUrl}/api/docs</code>.
          </p>
        </div>
      </Panel>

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

      {minted && (
        <MintedDialog
          minted={minted}
          netInfo={netInfo.data}
          onClose={() => setMinted(null)}
        />
      )}

      {revoking && (
        <ConfirmDialog
          title={`Revoke ${revoking.name}?`}
          icon={<Icon.Alert size={16} {...ICON} />}
          tone="danger"
          body={
            <>
              The next request made with this key is refused and written down.
              <span className="mt-2 block text-muted">
                {revoking.calls > 0
                  ? `It has made ${revoking.calls} ${plural(revoking.calls, "call")}, most recently ` +
                    "— so something is using it. Point that program at a new key first."
                  : "It has never been used, so nothing is depending on it."}
              </span>
            </>
          }
          confirmLabel="Revoke"
          loading={revoke.isPending}
          onConfirm={() => revoke.mutate(revoking.id)}
          onCancel={() => setRevoking(null)}
        />
      )}

      {deleting && (
        <ConfirmDialog
          title={`Permanently delete ${deleting.name}?`}
          icon={<Icon.Alert size={16} {...ICON} />}
          tone="danger"
          body={
            <>
              This will permanently purge the key <strong>{deleting.name}</strong> (prefix <code className="font-mono text-ink">tgs_{deleting.prefix}_…</code>) from the database.
              <span className="mt-2 block text-muted">
                {deleting.calls > 0
                  ? `This key was used for ${deleting.calls} ${plural(deleting.calls, "call")}. Deleting it is permanent and cannot be undone.`
                  : "This key was never used. It will be removed from your keys list."}
              </span>
            </>
          }
          confirmLabel="Delete Permanently"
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
  const [expires, setExpires] = useState("");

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
    setScopes((current) =>
      current.includes(key) ? current.filter((k) => k !== key) : [...current, key],
    );

  const applyFriendPreset = () => {
    setName("Friend Device (WiFi Importer)");
    setScopes(["imports.run", "inventory.write"]);
    toast.success("Applied preset", "Configured for accounts import over WiFi");
  };

  return (
    <Modal
      title="New API key"
      subtitle="A credential for another program or device on the same WiFi"
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={() => create.mutate()}
            loading={create.isPending}
            disabled={!name.trim()}
          >
            Create
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {/* Quick preset for Friend WiFi Importer */}
        <div className="flex flex-col gap-2 rounded-[8px] border border-accent/40 bg-accent/5 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-accent">
              <Icon.Sparkles size={13} {...ICON} />
              Friend WiFi Importer Preset
            </span>
            <Button size="sm" variant="primary" onClick={applyFriendPreset}>
              Apply Preset
            </Button>
          </div>
          <p className="text-xs text-muted leading-relaxed">
            One-click setup: Automatically sets name and grants <code className="font-mono text-ink">imports.run</code> so your friend on the same WiFi ({netInfo?.lan_ip ?? "192.168.x.x"}) can send and import accounts.
          </p>
        </div>

        <Field label="What is it for?" hint="This is the name in the audit log against everything the key does.">
          <input
            className={inputClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Friend Device (WiFi Importer)"
            maxLength={60}
            autoFocus
          />
        </Field>

        <Field
          label="What may it do?"
          hint="Leave everything off for a read-only key — or check 'Import' for accounts import."
        >
          <div className="flex flex-col gap-1.5 max-h-[180px] overflow-y-auto scroll-area pr-1">
            {available.data?.map((scope) => (
              <Checkbox
                key={scope.key}
                checked={scopes.includes(scope.key)}
                onChange={() => toggle(scope.key)}
                label={
                  <span className="flex items-center gap-1.5">
                    {scope.label}
                    {scope.key === "imports.run" && (
                      <span className="rounded bg-accent/20 px-1 text-2xs font-semibold text-accent">
                        Required for Imports
                      </span>
                    )}
                  </span>
                }
                description={scope.description}
              />
            ))}
          </div>
        </Field>

        <Field label="Expires after" hint="Days. Leave empty and it never expires.">
          <input
            className={inputClass}
            value={expires}
            onChange={(event) => setExpires(event.target.value.replace(/\D/g, ""))}
            placeholder="never"
            inputMode="numeric"
          />
        </Field>

        {scopes.length > 0 && (
          <Callout tone="warn" icon={<Icon.Alert size={13} {...ICON} />}>
            This key will be able to change things, not only read them. A key lives in another
            program's configuration file, which is a place a person cannot be asked about it.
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
  const toast = useToast();
  const lanUrl = netInfo?.lan_url || "http://127.0.0.1:8765";
  const uploadUrl = `${lanUrl}/api/v1/imports/upload`;
  const isImportKey = minted.key.scopes.includes("imports.run");

  const portalUrlWithKey = `${uploadUrl}?key=${minted.token}`;

  const copyFullUrlAndKey = () => {
    const text = `TG Sell Automations - Account Delivery
--------------------------------------------------
• Browser Upload Portal (1-Click): ${portalUrlWithKey}
• Server Address: ${lanUrl}
• Full Upload URL: ${uploadUrl}
• API Key: ${minted.token}

👉 Open the Browser Upload Portal link above to drag & drop accounts and add a note in your browser!

Quick cURL command to send accounts:
curl -X POST -H "X-API-Key: ${minted.token}" -F "file=@accounts.zip" -F "note=My batch from friend" "${uploadUrl}"
`;
    navigator.clipboard.writeText(text);
    toast.success("Copied Portal Link & Key!", "Ready to share with your friend on chat.");
  };

  const copySharePackage = () => {
    const text = `🔑 TG Sell Automations - Account Delivery Access
--------------------------------------------------
• 🌐 Browser Upload Portal (1-Click Link):
  ${portalUrlWithKey}

• WiFi Server URL: ${lanUrl}
• API Key: ${minted.token}

How to upload Telegram accounts from your computer (Same WiFi):

1. Easiest: Open the Browser Portal in Chrome/Edge/Safari:
   ${portalUrlWithKey}
   (Drag & drop your ZIP or .session/.json files, enter a note, and hit Upload)

2. Using cURL (ZIP archive with short note):
   curl -X POST -H "X-API-Key: ${minted.token}" -F "file=@accounts.zip" -F "note=50 BD accounts" "${uploadUrl}"

3. Using Python:
   import requests
   with open("accounts.zip", "rb") as f:
       res = requests.post(
           "${uploadUrl}",
           headers={"X-API-Key": "${minted.token}"},
           files={"file": f},
           data={"note": "Batch from friend"}
       )
   print(res.json())

ℹ️ Note: When you upload your files, they arrive in the operator's Imports queue. The operator reviews your note and clicks "Accept & Import" before accounts are verified.
`;
    navigator.clipboard.writeText(text);
    toast.success("Share package copied!", "Paste this message directly to your friend.");
  };

  return (
    <Modal
      title="API Key Created"
      subtitle={minted.key.name}
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <div className="flex flex-wrap items-center justify-between gap-2 w-full">
          <Button variant="primary" onClick={copyFullUrlAndKey} className="gap-1.5 shadow-sm">
            <Icon.Copy size={13} {...ICON} />
            Copy with Full URL
          </Button>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={copySharePackage}>
              Copy Share Package
            </Button>
            <Button onClick={onClose}>Done</Button>
          </div>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        <Callout tone="warn" icon={<Icon.Alert size={13} {...ICON} />}>
          {minted.note}
        </Callout>

        {isImportKey && (
          <div className="rounded-[8px] border border-good-soft bg-good-soft/30 p-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-good/20 text-good">
                <Icon.Check size={11} {...ICON} />
              </span>
              <span className="text-xs text-ink font-medium">
                Ready for friend to upload accounts over WiFi ({netInfo?.lan_ip ?? "192.168.x.x"})
              </span>
            </div>
            <Button size="sm" variant="primary" onClick={copyFullUrlAndKey} className="text-xs">
              <Icon.Copy size={11} {...ICON} />
              Copy with Full URL
            </Button>
          </div>
        )}

        <Row label="API Key">
          <CopyValue value={minted.token} />
        </Row>

        <Row label="WiFi Server URL">
          <CopyValue value={lanUrl} />
        </Row>

        {isImportKey && (
          <Row label="Browser Upload Portal (1-Click)">
            <CopyValue value={portalUrlWithKey} />
          </Row>
        )}

        {isImportKey && (
          <Row label="Full Upload URL">
            <CopyValue value={uploadUrl} />
          </Row>
        )}

        <Row label="Can do">
          {minted.key.scopes.length === 0 ? (
            "read only"
          ) : (
            <div className="flex flex-wrap gap-1">
              {minted.key.scopes.map((s) => (
                <span
                  key={s}
                  className={cx(
                    "rounded px-1.5 py-0.2 font-mono text-xs",
                    s === "imports.run"
                      ? "bg-accent/20 text-accent font-semibold"
                      : "bg-sunken text-muted",
                  )}
                >
                  {s}
                </span>
              ))}
            </div>
          )}
        </Row>

        {isImportKey && (
          <div className="flex flex-col gap-2 rounded-[8px] border border-line bg-sunken/60 p-3 mt-1">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-ink">
                Share With Your Friend
              </span>
              <span className="text-xs text-muted">Same WiFi ({netInfo?.lan_ip ?? "192.168.x.x"})</span>
            </div>
            <p className="text-xs text-muted leading-relaxed">
              When your friend sends accounts, their ZIP file and note will appear on your Imports page for acceptance before extracting.
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button size="sm" variant="primary" onClick={copySharePackage}>
                <Icon.Copy size={11} {...ICON} />
                Copy Full Share Message
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  downloadScript(lanUrl, minted.token);
                  toast.success("Downloaded script", "Send import_to_tgsell.py to your friend.");
                }}
              >
                <Icon.Upload size={11} {...ICON} className="rotate-180" />
                Download Importer Script (.py)
              </Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
