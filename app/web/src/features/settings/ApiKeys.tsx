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

function generateFriendScript(serverUrl: string, apiKey: string, isTunnel: boolean = false): string {
  const methodDesc = isTunnel
    ? "over the Internet via secure Cloudflare HTTPS tunnel"
    : "over local WiFi";
  const reachabilityNote = isTunnel
    ? `Ensure your computer has Internet access and ${serverUrl} is reachable.`
    : `Ensure you are connected to the same WiFi and ${serverUrl} is reachable.`;

  return `"""
TG Sell Automations - Account Importer Script
Use this script to upload Telegram accounts (.session + .json pairs) directly to TG Sell Automations ${methodDesc}.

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

def upload_folder(folder_path: str, note: str = "Friend Delivery"):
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
        print(f"${reachabilityNote}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        folder = input("Enter path to Telegram accounts folder: ").strip().strip('"')
    else:
        folder = sys.argv[1].strip('"')
    custom_note = input("Enter a short note for the operator (e.g. 50 accounts from friend): ").strip()
    upload_folder(folder, note=custom_note if custom_note else "Delivery from friend")
`;
}

function downloadScript(serverUrl: string, apiKey: string, isTunnel: boolean = false) {
  const content = generateFriendScript(serverUrl, apiKey, isTunnel);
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

  // Tunnel configuration state
  const [tunnelEditing, setTunnelEditing] = useState(false);
  const [tunnelUrlInput, setTunnelUrlInput] = useState("");
  const [tunnelGuideTab, setTunnelGuideTab] = useState<"cloudflare" | "ngrok">("cloudflare");
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string; reachable?: boolean } | null>(null);

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api.apiKeys(true) });
  const netInfo = useQuery({ queryKey: ["network-info"], queryFn: api.networkInfo });

  const saveTunnel = useMutation({
    mutationFn: ({ url, kind }: { url: string; kind?: string }) => api.setTunnelConfig(url, kind),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["network-info"] });
      toast.success("Tunnel Configured", `Traffic routing via ${data.tunnel_url}`);
      setTunnelEditing(false);
      setTestResult(null);
    },
    onError: (error) => toast.error("Could not save tunnel", problemOf(error)?.detail),
  });

  const clearTunnel = useMutation({
    mutationFn: () => api.clearTunnelConfig(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["network-info"] });
      setTestResult(null);
      setTunnelUrlInput("");
      toast.success("Tunnel Cleared", "Reverted to local WiFi access");
    },
    onError: (error) => toast.error("Could not clear tunnel", problemOf(error)?.detail),
  });

  const testTunnel = useMutation({
    mutationFn: (targetUrl?: string) => api.testTunnel(targetUrl),
    onSuccess: (res) => {
      setTestResult(res);
      if (res.ok) {
        toast.success("Tunnel Reachable!", res.message);
      } else {
        toast.info("Tunnel Notice", res.message);
      }
    },
    onError: (error) => {
      const msg = problemOf(error)?.detail || "Reachability check failed";
      setTestResult({ ok: false, message: msg, reachable: false });
      toast.error("Test Failed", msg);
    },
  });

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
  const tunnelUrl = netInfo.data?.tunnel_url || null;
  const isTunnelActive = Boolean(tunnelUrl);
  const effectiveUrl = netInfo.data?.public_url || tunnelUrl || lanUrl;
  const localUrl = netInfo.data?.local_url || "http://127.0.0.1:8765";
  const detectedTunnel = netInfo.data?.detected_tunnel_url || null;
  const tunnelFromEnv = netInfo.data?.tunnel_source === "environment";
  const uploadPortalUrl = `${effectiveUrl}/upload`;

  return (
    <div className="flex flex-col gap-3">
      <Panel
        title="API keys"
        icon={<Icon.Vault size={13} {...ICON} />}
        hint="for another program or friend device — accounts import, prices, live feed"
        bodyClassName={rows.length ? "p-0" : undefined}
        actions={
          <div className="flex items-center gap-2">
            {isTunnelActive ? (
              <div className="flex items-center gap-1.5 rounded-full border border-good/40 bg-good/10 px-2.5 py-1 text-xs text-good font-medium">
                <span className="h-2 w-2 rounded-full bg-good animate-pulse" />
                <Icon.Globe size={12} {...ICON} />
                <span className="font-mono text-xs max-w-[200px] truncate" title={tunnelUrl!}>
                  {netInfo.data?.tunnel_kind === "cloudflare" ? "Cloudflare" : netInfo.data?.tunnel_kind === "ngrok" ? "ngrok" : "Tunnel"}: {tunnelUrl}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(tunnelUrl!);
                    toast.success("Copied Tunnel Address", tunnelUrl!);
                  }}
                  className="press ml-0.5 text-good hover:text-ink"
                  title="Copy Tunnel address"
                >
                  <Icon.Copy size={11} {...ICON} />
                </button>
              </div>
            ) : netInfo.data?.wifi_connected ? (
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
            ) : null}
            <Button size="sm" onClick={() => setCreating(true)}>
              <Icon.Plus size={12} {...ICON} />
              New key
            </Button>
          </div>
        }
        footer={
          rows.length
            ? `${live.length} live ${plural(live.length, "key")}. Keys support ${
                isTunnelActive
                  ? `global remote delivery via ${netInfo.data?.tunnel_kind === "cloudflare" ? "Cloudflare Tunnel" : "public tunnel"} (${tunnelUrl}) as well as local network (${lanIp}).`
                  : `local tools and devices connected to your local WiFi network (${lanIp}).`
              }`
            : undefined
        }
      >
        {rows.length === 0 ? (
          <EmptyState
            icon={<Icon.Vault size={18} {...ICON} />}
            title="No keys yet"
            hint="Mint one to let your friend import accounts remotely or over WiFi, or let another project read prices and inventory."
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
                                const text = `TG Sell Automations - Account Delivery Portal${isTunnelActive ? " (Remote Access)" : " (WiFi Access)"}
--------------------------------------------------
• Browser Upload URL: ${uploadPortalUrl}
• Server Address: ${effectiveUrl}
• Access Mode: ${isTunnelActive ? `${netInfo.data?.tunnel_kind === "cloudflare" ? "Cloudflare Secure Tunnel" : "Public Tunnel"} (Reachable Worldwide)` : `Local WiFi (${lanIp})`}
• Key Prefix: tgs_${row.prefix}_…

Open the Browser Upload URL in Chrome, Edge, Safari, or on Mobile to drag & drop accounts and add a note!`;
                                navigator.clipboard.writeText(text);
                                toast.success("Copied upload portal link & connection info", `${uploadPortalUrl}`);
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
                                window.open(uploadPortalUrl, "_blank");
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

      {/* Public Reverse Tunnel Section (Cloudflare / ngrok) */}
      <Panel
        title="Public Tunnel & Remote Delivery (Cloudflare / ngrok)"
        icon={<Icon.Globe size={13} {...ICON} />}
        hint="expose the account upload portal to friends and remote partners over HTTPS without port forwarding"
        actions={
          <div className="flex items-center gap-2">
            {isTunnelActive ? (
              <span className="flex items-center gap-1.5 rounded-full border border-good/40 bg-good/10 px-2 py-0.5 text-xs font-medium text-good">
                <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                {netInfo.data?.tunnel_kind === "cloudflare"
                  ? "Cloudflare Active"
                  : netInfo.data?.tunnel_kind === "ngrok"
                    ? "ngrok Active"
                    : "Tunnel Active"}
              </span>
            ) : (
              <span className="flex items-center gap-1.5 rounded-full border border-warn/40 bg-warn/10 px-2 py-0.5 text-xs font-medium text-warn">
                Local WiFi Only
              </span>
            )}
            <Button
              size="sm"
              variant={tunnelEditing ? "ghost" : isTunnelActive ? "default" : "primary"}
              onClick={() => {
                if (!tunnelEditing) {
                  setTunnelUrlInput(tunnelUrl || "");
                  setTunnelGuideTab(netInfo.data?.tunnel_kind === "ngrok" ? "ngrok" : "cloudflare");
                }
                setTunnelEditing(!tunnelEditing);
              }}
            >
              <Icon.Settings size={12} {...ICON} />
              {tunnelEditing ? "Close Setup" : isTunnelActive ? "Configure / Change Tunnel" : "Enable Remote Tunnel"}
            </Button>
          </div>
        }
      >
        <div className="flex flex-col gap-3">
          {/* Active Tunnel Status Banner */}
          {isTunnelActive ? (
            <div className="rounded-[8px] border border-good/30 bg-good/5 p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-good/20 text-good shadow-sm">
                    <Icon.Globe size={16} {...ICON} />
                  </span>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-ink text-sm">Public HTTPS Tunnel Active</span>
                      <Pill
                        kind="plain"
                        value={
                          netInfo.data?.tunnel_kind === "cloudflare"
                            ? "Cloudflare 🏆"
                            : netInfo.data?.tunnel_kind === "ngrok"
                              ? "ngrok"
                              : "Custom"
                        }
                        tone="good"
                        size="sm"
                      />
                      {tunnelFromEnv && (
                        <span className="text-2xs text-faint font-normal bg-sunken px-1.5 py-0.5 rounded">
                          Set by TGSELL_TUNNEL_URL
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-muted mt-0.5">
                      Remote partners worldwide can import accounts directly into your system using their API key.
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => window.open(uploadPortalUrl, "_blank")}
                    className="text-good hover:bg-good/10"
                    title="Open live browser upload portal"
                  >
                    <Icon.Upload size={12} {...ICON} />
                    Open Portal
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      navigator.clipboard.writeText(uploadPortalUrl);
                      toast.success("Copied Portal Link", uploadPortalUrl);
                    }}
                    title="Copy 1-click browser portal link"
                  >
                    <Icon.Copy size={12} {...ICON} />
                    Copy Link
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={testTunnel.isPending}
                    onClick={() => testTunnel.mutate(tunnelUrl || undefined)}
                    className="text-accent hover:bg-accent/10"
                    title="Verify tunnel reachability over public Internet"
                  >
                    <Icon.Activity size={12} {...ICON} />
                    Test Reachability
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={clearTunnel.isPending}
                    disabled={tunnelFromEnv}
                    onClick={() => clearTunnel.mutate()}
                    className="text-faint hover:text-bad hover:bg-bad/10"
                    title={
                      tunnelFromEnv
                        ? "Set by TGSELL_TUNNEL_URL — remove it there"
                        : "Disconnect tunnel and revert to local WiFi"
                    }
                  >
                    <Icon.Delete size={12} {...ICON} />
                    Disconnect
                  </Button>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-good/20 text-xs">
                <div className="flex items-center gap-1.5">
                  <span className="text-muted font-medium">Public Upload Endpoint:</span>
                  <code className="rounded bg-surface px-2 py-0.5 font-mono text-xs font-semibold text-good">
                    {uploadPortalUrl}
                  </code>
                </div>
                <div className="text-faint text-2xs">
                  Local WiFi fallback: <code className="font-mono">{lanUrl}/upload</code>
                </div>
              </div>
            </div>
          ) : !tunnelEditing ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[8px] border border-line bg-sunken/40 p-3">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent/15 text-accent">
                  <Icon.Wifi size={15} {...ICON} />
                </span>
                <div>
                  <span className="text-sm font-medium text-ink">Currently on Local WiFi Only ({lanUrl})</span>
                  <p className="text-xs text-muted">
                    Remote friends outside your WiFi network cannot access the import portal yet. Launch Cloudflare Tunnel (Recommended) or ngrok to enable global delivery.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {detectedTunnel && (
                  <Button
                    size="sm"
                    loading={saveTunnel.isPending}
                    onClick={() => saveTunnel.mutate({ url: detectedTunnel, kind: "ngrok" })}
                    title={`ngrok is running at ${detectedTunnel}. This app answers on it only once you save it.`}
                  >
                    <Icon.Globe size={12} {...ICON} />
                    Use running ngrok
                  </Button>
                )}
                <Button size="sm" variant="primary" onClick={() => setTunnelEditing(true)} className="gap-1.5">
                  <Icon.Globe size={12} {...ICON} />
                  Setup Public Tunnel
                </Button>
              </div>
            </div>
          ) : null}

          {/* Test Reachability Result Notice */}
          {testResult && (
            <div
              className={cx(
                "rounded-[8px] border p-2.5 text-xs flex items-center justify-between gap-2",
                testResult.ok
                  ? "border-good/40 bg-good/10 text-good"
                  : "border-warn/40 bg-warn/10 text-warn",
              )}
            >
              <div className="flex items-center gap-2">
                <span
                  className={cx(
                    "flex h-5 w-5 items-center justify-center rounded-full font-bold",
                    testResult.ok ? "bg-good/20 text-good" : "bg-warn/20 text-warn",
                  )}
                >
                  {testResult.ok ? <Icon.Check size={11} {...ICON} /> : <Icon.Alert size={11} {...ICON} />}
                </span>
                <span>{testResult.message}</span>
              </div>
              <button
                type="button"
                onClick={() => setTestResult(null)}
                className="text-faint hover:text-ink text-xs px-1"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* Setup / Configuration Form */}
          {tunnelEditing && (
            <div className="flex flex-col gap-3 rounded-[8px] border border-accent/30 bg-surface p-3.5 shadow-sm">
              <div className="flex items-center justify-between border-b border-line pb-2.5">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-ink text-sm">Configure Reverse Tunnel</span>
                  <span className="text-xs text-muted">Choose your tunnel provider:</span>
                </div>
                <div className="flex items-center gap-1 rounded bg-sunken p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => {
                      setTunnelGuideTab("cloudflare");
                      if (tunnelUrlInput.includes("ngrok")) setTunnelUrlInput("");
                    }}
                    className={cx(
                      "rounded px-2 py-1 font-medium transition-colors flex items-center gap-1.5",
                      tunnelGuideTab === "cloudflare"
                        ? "bg-surface text-ink shadow-sm font-semibold"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    <span>Cloudflare Tunnel</span>
                    <span className="rounded bg-accent/20 px-1 text-2xs text-accent">Recommended</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setTunnelGuideTab("ngrok");
                      if (tunnelUrlInput.includes("cloudflare")) setTunnelUrlInput("");
                    }}
                    className={cx(
                      "rounded px-2 py-1 font-medium transition-colors",
                      tunnelGuideTab === "ngrok"
                        ? "bg-surface text-ink shadow-sm font-semibold"
                        : "text-muted hover:text-ink",
                    )}
                  >
                    ngrok
                  </button>
                </div>
              </div>

              {tunnelGuideTab === "cloudflare" ? (
                <div className="space-y-2.5 text-xs">
                  <div className="rounded-[6px] bg-accent/5 border border-accent/20 p-2.5 space-y-1">
                    <div className="flex items-center gap-1.5 text-accent font-semibold">
                      <Icon.Sparkles size={12} {...ICON} />
                      Why Cloudflare is the best choice:
                    </div>
                    <p className="text-muted leading-relaxed">
                      100% Free · Unlimited bandwidth · No browser warning screen for friends · No signup required for quick tunnels.
                    </p>
                  </div>

                  <div className="space-y-1">
                    <p className="font-medium text-ink">
                      Step 1: Open PowerShell / Command Prompt on this computer and run:
                    </p>
                    <div className="flex items-center justify-between rounded bg-sunken p-2 font-mono text-ink">
                      <span>cloudflared tunnel --url http://127.0.0.1:8765</span>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          navigator.clipboard.writeText("cloudflared tunnel --url http://127.0.0.1:8765");
                          toast.success("Copied command!", "Paste into your terminal and press Enter.");
                        }}
                        className="text-xs h-6 px-1.5"
                      >
                        <Icon.Copy size={11} {...ICON} />
                        Copy
                      </Button>
                    </div>
                    <p className="text-2xs text-faint">
                      Don't have cloudflared yet? Install in 5 seconds via:{" "}
                      <code className="font-mono bg-sunken px-1 rounded">winget install Cloudflare.cloudflared</code>{" "}
                      or download <a href="https://github.com/cloudflare/cloudflared/releases" target="_blank" rel="noreferrer" className="text-accent underline">cloudflared.exe</a>.
                    </p>
                  </div>

                  <div className="space-y-1">
                    <p className="font-medium text-ink">
                      Step 2: Copy the generated <code className="text-accent">https://...trycloudflare.com</code> link from terminal and paste below:
                    </p>
                    <div className="flex items-center gap-2">
                      <input
                        className={cx(inputClass, "font-mono text-xs")}
                        value={tunnelUrlInput}
                        onChange={(e) => setTunnelUrlInput(e.target.value)}
                        placeholder="e.g. https://xxxx-xxxx.trycloudflare.com (or your custom domain)"
                        autoFocus
                      />
                      <Button
                        variant="primary"
                        loading={saveTunnel.isPending}
                        disabled={!tunnelUrlInput.trim()}
                        onClick={() =>
                          saveTunnel.mutate({
                            url: tunnelUrlInput.trim(),
                            kind: "cloudflare",
                          })
                        }
                      >
                        Save &amp; Activate
                      </Button>
                      <Button
                        variant="default"
                        loading={testTunnel.isPending}
                        disabled={!tunnelUrlInput.trim()}
                        onClick={() => testTunnel.mutate(tunnelUrlInput.trim())}
                      >
                        Test URL
                      </Button>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="space-y-2.5 text-xs">
                  <div className="rounded-[6px] bg-sunken p-2.5 space-y-1 text-muted">
                    <p className="text-ink font-medium">ngrok Notes:</p>
                    <p>Requires an ngrok account and auth token. Free tier has a 1GB monthly bandwidth quota and shows an interstitial warning screen to visitors.</p>
                  </div>

                  <div className="space-y-1">
                    <p className="font-medium text-ink">
                      Step 1: Open PowerShell / Command Prompt and run:
                    </p>
                    <div className="flex items-center justify-between rounded bg-sunken p-2 font-mono text-ink">
                      <span>ngrok http 8765</span>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          navigator.clipboard.writeText("ngrok http 8765");
                          toast.success("Copied ngrok command", "Paste into terminal and press Enter.");
                        }}
                        className="text-xs h-6 px-1.5"
                      >
                        <Icon.Copy size={11} {...ICON} />
                        Copy
                      </Button>
                    </div>
                    <p className="text-2xs text-faint">
                      💡 Tip: TG-Sell automatically detects ngrok when running locally! If ngrok is running, you don't even need to paste the link manually.
                    </p>
                  </div>

                  <div className="space-y-1">
                    <p className="font-medium text-ink">
                      Step 2: Paste your ngrok URL below if not auto-detected:
                    </p>
                    <div className="flex items-center gap-2">
                      <input
                        className={cx(inputClass, "font-mono text-xs")}
                        value={tunnelUrlInput}
                        onChange={(e) => setTunnelUrlInput(e.target.value)}
                        placeholder="e.g. https://xxxx.ngrok-free.app"
                      />
                      <Button
                        variant="primary"
                        loading={saveTunnel.isPending}
                        disabled={!tunnelUrlInput.trim()}
                        onClick={() =>
                          saveTunnel.mutate({
                            url: tunnelUrlInput.trim(),
                            kind: "ngrok",
                          })
                        }
                      >
                        Save &amp; Activate
                      </Button>
                      <Button
                        variant="default"
                        loading={testTunnel.isPending}
                        disabled={!tunnelUrlInput.trim()}
                        onClick={() => testTunnel.mutate(tunnelUrlInput.trim())}
                      >
                        Test URL
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-line text-xs">
                <Button size="sm" variant="ghost" onClick={() => setTunnelEditing(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
        </div>
      </Panel>

      <Panel
        title="Integration & Remote Delivery guide"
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
              Account Import (Web &amp; API)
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
                      {isTunnelActive ? <Icon.Globe size={13} {...ICON} /> : <Icon.Wifi size={13} {...ICON} />}
                    </span>
                    <span className="font-semibold text-ink">Browser Upload Portal:</span>
                    <code className="rounded bg-surface px-1.5 py-0.5 font-mono text-xs font-bold text-accent">
                      {uploadPortalUrl}
                    </code>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        window.open(uploadPortalUrl, "_blank");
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
                        navigator.clipboard.writeText(uploadPortalUrl);
                        toast.success("Copied Upload Endpoint", uploadPortalUrl);
                      }}
                    >
                      <Icon.Copy size={11} {...ICON} />
                      Copy Link
                    </Button>
                  </div>
                </div>
                <p className="mt-1 text-xs text-muted">
                  {isTunnelActive
                    ? "Remote partners worldwide can simply open this link in any web browser (Chrome, Edge, Safari, Mobile) to upload accounts and attach a note! Routed securely via HTTPS tunnel."
                    : "Your friend can simply open this link in any web browser to upload accounts and attach a note! Must be connected to the same WiFi (or enable Cloudflare Tunnel above for worldwide access)."}
                </p>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">1. Open Directly in Web Browser (No coding or scripts needed!):</p>
                <div className="rounded bg-sunken p-2.5 text-xs text-muted space-y-1">
                  <p>Send your friend the 1-Click Upload URL generated when minting a key: <code className="font-mono text-accent">{uploadPortalUrl}#key=YOUR_API_KEY</code></p>
                  <p>When they open it in Chrome/Edge/Safari/Mobile, they can enter or verify their API key, write a note, drag &amp; drop their ZIP or .session/.json files, and hit Upload.</p>
                </div>
              </div>

              <div className="rounded-[8px] border border-good-soft bg-good-soft/30 p-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                  <Icon.Check size={13} {...ICON} className="text-good" />
                  Import delivery contract
                </div>
                <div className="mt-2 grid gap-1.5 text-xs text-muted sm:grid-cols-2">
                  <p>
                    <span className="font-medium text-ink">Endpoint:</span>{" "}
                    <code className="font-mono text-accent">POST {effectiveUrl}/api/v1/imports/upload</code>
                  </p>
                  <p>
                    <span className="font-medium text-ink">Note:</span> optional, up to 500 characters
                  </p>
                  <p>
                    <span className="font-medium text-ink">Files:</span> one ZIP or repeated .session/.json parts
                  </p>
                  <p>
                    <span className="font-medium text-ink">Response:</span> staged as <code className="font-mono">pending_acceptance</code>
                  </p>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-muted">
                  Uploading never starts an import immediately. The operator reviews the note and
                  delivery summary under <strong className="text-ink">Imports → Incoming deliveries</strong>,
                  then clicks <strong className="text-ink">Accept &amp; Import</strong> before extraction,
                  verification, proxy checks, and reporting begin.
                </p>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">2. Upload a ZIP of .session and .json files (cURL):</p>
                <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`curl -X POST \\
  -H "X-API-Key: $TGSELL_KEY" \\
  -F "file=@accounts.zip" \\
  -F "note=Sent by partner batch #1" \\
  ${effectiveUrl}/api/v1/imports/upload`}
                </pre>
              </div>

              <div className="space-y-1.5">
                <p className="font-medium text-ink">3. Upload directly via Python (requests):</p>
                <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`import requests

url = "${effectiveUrl}/api/v1/imports/upload"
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
                No CSRF header is needed. These answer on this machine only — another device
                can deliver accounts and nothing else.
              </p>
              <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`# who pays most for each country, right now
curl -H "X-API-Key: $TGSELL_KEY" ${localUrl}/api/v1/prices/best

# the stock, by country and state
curl -H "X-API-Key: $TGSELL_KEY" ${localUrl}/api/v1/accounts/stats

# the live feed: prices, sales and accounts as they change
curl -N -H "X-API-Key: $TGSELL_KEY" ${localUrl}/api/v1/events`}
              </pre>
            </>
          )}
          <p className="text-xs text-faint">
            OpenAPI spec is available at{" "}
            <code className="rounded bg-sunken px-1 font-mono">{localUrl}/api/openapi.json</code>, and
            interactive documentation at <code className="rounded bg-sunken px-1 font-mono">{localUrl}/api/docs</code>.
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
                  ? `It has made ${revoking.calls} ${plural(revoking.calls, "call")}` +
                    (revoking.last_used_at
                      ? `, most recently ${new Date(revoking.last_used_at).toLocaleString()}`
                      : "") +
                    " — so something is using it. Point that program at a new key first."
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

  const isTunnelActive = Boolean(netInfo?.tunnel_url);

  const applyFriendPreset = () => {
    setName(isTunnelActive ? "Remote Partner (Cloudflare Importer)" : "Friend Device (WiFi Importer)");
    setScopes(["imports.run"]);
    toast.success("Applied preset", "Configured for accounts import");
  };

  return (
    <Modal
      title="New API key"
      subtitle={isTunnelActive ? "Credential for remote partner (via Cloudflare tunnel) or local network" : "A credential for another program or device on the same WiFi"}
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
        {/* Quick preset for Friend / Partner Importer */}
        <div className="flex flex-col gap-2 rounded-[8px] border border-accent/40 bg-accent/5 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-accent">
              <Icon.Sparkles size={13} {...ICON} />
              {isTunnelActive ? "Remote Partner Importer Preset" : "Friend WiFi Importer Preset"}
            </span>
            <Button size="sm" variant="primary" onClick={applyFriendPreset}>
              Apply Preset
            </Button>
          </div>
          <p className="text-xs text-muted leading-relaxed">
            One-click setup: Automatically sets name and grants <code className="font-mono text-ink">imports.run</code> so your friend or remote partner can deliver accounts directly into your system.
          </p>
        </div>

        <Field label="What is it for?" hint="This is the name in the audit log against everything the key does.">
          <input
            className={inputClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Remote Partner (Batch Importer)"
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
  const tunnelUrl = netInfo?.tunnel_url || null;
  const isTunnelActive = Boolean(tunnelUrl);
  const effectiveUrl = netInfo?.public_url || tunnelUrl || lanUrl;
  const uploadUrl = `${effectiveUrl}/api/v1/imports/upload`;
  const uploadPortal = `${effectiveUrl}/upload`;
  const isImportKey = minted.key.scopes.includes("imports.run");
  // `#key=`, not `?key=`: the fragment never leaves the browser, so the key is not in
  // the tunnel provider's logs, this app's access log or anyone's Referer.
  const portalUrlWithKey = `${uploadPortal}#key=${minted.token}`;

  const copyFullUrlAndKey = () => {
    const text = `TG Sell Automations - Account Delivery${isTunnelActive ? " (Remote Access)" : ""}
--------------------------------------------------
• Browser Upload Portal (1-Click): ${portalUrlWithKey}
• Server Address: ${effectiveUrl}
• Network Mode: ${isTunnelActive ? `${netInfo?.tunnel_kind === "cloudflare" ? "Cloudflare Secure Tunnel" : "Public Tunnel"} (Reachable Worldwide)` : `Local WiFi (${netInfo?.lan_ip ?? "192.168.x.x"})`}
• Full Upload URL: ${uploadUrl}
• API Key: ${minted.token}

👉 Open the Browser Upload Portal link above to drag & drop accounts and add a note in your browser!

Quick cURL command to send accounts:
curl -X POST -H "X-API-Key: ${minted.token}" -F "file=@accounts.zip" -F "note=My batch from friend" "${uploadUrl}"
`;
    navigator.clipboard.writeText(text);
    toast.success("Copied Portal Link & Key!", "Ready to share with your partner on chat.");
  };

  const copySharePackage = () => {
    const text = `🔑 TG Sell Automations - Account Delivery Access${isTunnelActive ? " (Global Remote Access)" : ""}
--------------------------------------------------
• 🌐 Browser Upload Portal (1-Click Link):
  ${portalUrlWithKey}

• Server URL: ${effectiveUrl}
• Network Mode: ${isTunnelActive ? `${netInfo?.tunnel_kind === "cloudflare" ? "Cloudflare Secure Tunnel" : "Public Tunnel"} (Worldwide Access)` : `Local WiFi (${netInfo?.lan_ip ?? "192.168.x.x"})`}
• API Key: ${minted.token}

How to upload Telegram accounts from your computer${isTunnelActive ? " (Anywhere via Internet)" : " (Same WiFi)"}:

1. Easiest: Open the Browser Portal in Chrome/Edge/Safari:
   ${portalUrlWithKey}
   (Drag & drop your ZIP or .session/.json files, enter a note, and hit Upload)

2. Using cURL (ZIP archive with short note):
   curl -X POST -H "X-API-Key: ${minted.token}" -F "file=@accounts.zip" -F "note=Batch from friend" "${uploadUrl}"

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
                {isTunnelActive
                  ? `Ready for remote partner to upload accounts worldwide (${netInfo?.tunnel_kind === "cloudflare" ? "Cloudflare Tunnel" : "Public Tunnel"})`
                  : `Ready for friend to upload accounts over WiFi (${netInfo?.lan_ip ?? "192.168.x.x"})`}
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

        <Row label={isTunnelActive ? "Public Tunnel URL" : "WiFi Server URL"}>
          <CopyValue value={effectiveUrl} />
        </Row>

        {isImportKey && (
          <Row label="Browser Upload Portal (1-Click)">
            <CopyValue value={portalUrlWithKey} />
          </Row>
        )}

        {isTunnelActive && (
          <Row label="Local WiFi Fallback">
            <CopyValue value={`${lanUrl}/upload#key=${minted.token}`} />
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
                Share With Your Remote Partner
              </span>
              <span className="text-xs text-muted">
                {isTunnelActive
                  ? `${netInfo?.tunnel_kind === "cloudflare" ? "Cloudflare Tunnel" : "Public Tunnel"} Active`
                  : `Same WiFi (${netInfo?.lan_ip ?? "192.168.x.x"})`}
              </span>
            </div>
            <p className="text-xs text-muted leading-relaxed">
              When your partner sends accounts, their ZIP file and note will appear on your Imports page for acceptance before extracting.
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
                  downloadScript(effectiveUrl, minted.token, isTunnelActive);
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
