/**
 * API keys — the door another program on this machine comes in through (**D75**).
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
import type { ApiKeyRow, ApiKeyMinted } from "../../api/client";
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

export function ApiKeysTab() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [minted, setMinted] = useState<ApiKeyMinted | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api.apiKeys(true) });

  const revoke = useMutation({
    mutationFn: (id: number) => api.revokeApiKey(id),
    onSuccess: (row) => {
      setRevoking(null);
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      toast.success("Key revoked", `${row.name} is refused from the next request it makes.`);
    },
    onError: (error) => toast.error("Could not revoke", problemOf(error)?.detail),
  });

  if (keys.isLoading) return <Loading label="Reading the keys" />;
  if (keys.error) return <ErrorState error={keys.error} onRetry={() => keys.refetch()} />;

  const rows = keys.data ?? [];
  const live = rows.filter((row) => row.state === "live");

  return (
    <div className="flex flex-col gap-3">
      <Panel
        title="API keys"
        icon={<Icon.Vault size={13} {...ICON} />}
        hint="for another program on this machine — prices, inventory, the live feed"
        bodyClassName={rows.length ? "p-0" : undefined}
        actions={
          <Button size="sm" onClick={() => setCreating(true)}>
            <Icon.Plus size={12} {...ICON} />
            New key
          </Button>
        }
        footer={
          rows.length
            ? `${live.length} live ${plural(live.length, "key")}. A key only works from this machine — the loopback guard applies to keys exactly as it does to the browser.`
            : undefined
        }
      >
        {rows.length === 0 ? (
          <EmptyState
            icon={<Icon.Vault size={18} {...ICON} />}
            title="No keys yet"
            hint="Mint one to let another project on this machine read prices, inventory and the live event stream."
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
                  <th className="w-[80px] px-3 py-1.5 text-right font-medium" />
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
                        <span className="font-mono text-xs text-muted">
                          {row.scopes.join(" · ")}
                        </span>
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
                      {row.state === "live" && (
                        <Button size="sm" variant="ghost" onClick={() => setRevoking(row)}>
                          Revoke
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="How another project calls this" icon={<Icon.Guide size={13} {...ICON} />}>
        <div className="flex flex-col gap-2 text-sm text-muted">
          <p>
            Send the key as <code className="rounded bg-sunken px-1 font-mono">Authorization:
            Bearer …</code> or <code className="rounded bg-sunken px-1 font-mono">X-API-Key: …</code>.
            No CSRF header is needed — a key is never sent by accident, which is the whole reason
            that header exists for the browser.
          </p>
          <pre className="overflow-x-auto rounded bg-sunken p-2 font-mono text-xs leading-relaxed text-ink">
{`# who pays most for each country, right now
curl -H "X-API-Key: $TGSELL_KEY" http://127.0.0.1:8765/api/v1/prices/best

# the stock, by country and state
curl -H "X-API-Key: $TGSELL_KEY" http://127.0.0.1:8765/api/v1/accounts/stats

# the live feed: prices, sales and accounts as they change
curl -N -H "X-API-Key: $TGSELL_KEY" http://127.0.0.1:8765/api/v1/events`}
          </pre>
          <p>
            Every endpoint is described at{" "}
            <code className="rounded bg-sunken px-1 font-mono">/api/openapi.json</code>, and
            browsable at <code className="rounded bg-sunken px-1 font-mono">/api/docs</code>.
          </p>
        </div>
      </Panel>

      {creating && (
        <CreateKeyDialog
          onClose={() => setCreating(false)}
          onCreated={(result) => {
            setCreating(false);
            setMinted(result);
            queryClient.invalidateQueries({ queryKey: ["api-keys"] });
          }}
        />
      )}

      {minted && <MintedDialog minted={minted} onClose={() => setMinted(null)} />}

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
    </div>
  );
}

function CreateKeyDialog({
  onClose,
  onCreated,
}: {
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

  return (
    <Modal
      title="New API key"
      subtitle="A credential for another program on this machine"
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
        <Field label="What is it for?" hint="This is the name in the audit log against everything the key does.">
          <input
            className={inputClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="pricing site"
            maxLength={60}
            autoFocus
          />
        </Field>

        <Field
          label="What may it do?"
          hint="Leave everything off for a read-only key — it can read prices, inventory, sales and the live feed, and change nothing."
        >
          <div className="flex flex-col gap-1.5">
            {available.data?.map((scope) => (
              <Checkbox
                key={scope.key}
                checked={scopes.includes(scope.key)}
                onChange={() => toggle(scope.key)}
                label={scope.label}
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

function MintedDialog({ minted, onClose }: { minted: ApiKeyMinted; onClose: () => void }) {
  return (
    <Modal
      title="Copy this now"
      subtitle={minted.key.name}
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Done</Button>}
    >
      <div className="flex flex-col gap-3">
        <Callout tone="warn" icon={<Icon.Alert size={13} {...ICON} />}>
          {minted.note}
        </Callout>
        <Row label="Key">
          <CopyValue value={minted.token} />
        </Row>
        <Row label="Can do">
          {minted.key.scopes.length === 0
            ? "read only"
            : minted.key.scopes.join(" · ")}
        </Row>
      </div>
    </Modal>
  );
}
