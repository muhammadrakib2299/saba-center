/**
 * Settings — the accounts you sell *from*, then safety, exits, scheduled work and backups.
 *
 * Connected accounts come first because nothing else works without one: prices are read
 * through the operator's own Telegram, and so is every offer.
 *
 * Everything else here answers a question asked between runs. A job that has quietly
 * stopped shows as an ageing timestamp rather than as an absence.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { SellerRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  EmptyState,
  Grid,
  IconButton,
  Modal,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonRows,
  SkeletonText,
  Td,
  Th,
  cx,
  problemOf,
} from "../../components/ui";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [connecting, setConnecting] = useState(false);
  const [browsing, setBrowsing] = useState<SellerRow | null>(null);
  const [disconnecting, setDisconnecting] = useState<SellerRow | null>(null);

  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, refetchInterval: 60_000 });
  const reconciliation = useQuery({ queryKey: ["reconciliation"], queryFn: api.reconciliation });

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (rows) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      const dead = rows.filter((row) => row.health === "dead").length;
      if (dead) toast.error("Exits are down", `${dead} of ${rows.length} did not answer.`);
      else toast.success("Exits checked", `${rows.length} answered.`);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const backup = useMutation({
    mutationFn: api.backup,
    onSuccess: () =>
      toast.success("Backup queued", "It will land in data/backups when the worker picks it up."),
    onError: (error) => toast.error("Backup failed", problemOf(error)?.detail),
  });

  const disconnect = useMutation({
    mutationFn: (phone: string) => api.sellerDisconnect(phone),
    onSuccess: (_result, phone) => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      setDisconnecting(null);
      toast.success("Forgotten locally", `${phone} is no longer used. Its Telegram session was not revoked.`);
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });

  const singleExit = proxies.data?.length === 1 && (proxies.data[0]?.accounts ?? 0) > 1;

  return (
    <Page>
      <PageHeader
        title="Settings"
        icon={<Icon.Sliders size={18} />}
        subtitle={
          health.data
            ? `v${health.data.version} · ${health.data.data_dir}`
            : "Reading machine status"
        }
        actions={
          <Button variant="primary" onClick={() => setConnecting(true)}>
            <Icon.Plus size={13} />
            Connect an account
          </Button>
        }
      />

      <PageBody className="space-y-4">
        {/* ------------------------------------------------ connected accounts */}
        <Panel
          title="Your Telegram accounts"
          icon={<Icon.Phone size={14} />}
          hint="prices and offers both go through these"
          loading={sellers.isLoading}
          busy={sellers.isFetching}
          error={sellers.error}
          onRetry={() => sellers.refetch()}
          skeleton={<SkeletonRows rows={2} cols={4} />}
          bodyClassName="p-0"
          actions={
            <Button onClick={() => setConnecting(true)}>
              <Icon.Plus size={13} />
              Connect
            </Button>
          }
          footer="Disconnecting forgets the account here. It does not sign it out of Telegram — that is reserved for inventory, where signing out is what completes a sale."
        >
          {(sellers.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="No account is connected"
              hint="The app reads live prices and sends offers through your own Telegram account. Connect one to start."
              icon={<Icon.Phone size={20} />}
              action={
                <Button variant="primary" onClick={() => setConnecting(true)}>
                  <Icon.Plus size={13} />
                  Connect an account
                </Button>
              }
            />
          ) : (
            <ul>
              {(sellers.data ?? []).map((seller) => (
                <li
                  key={seller.phone}
                  className="row-hover flex items-center gap-3 border-b border-line px-4 py-2.5 last:border-0"
                >
                  <span
                    className={cx(
                      "flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
                      seller.authorized ? "bg-good-soft text-good" : "bg-bad-soft text-bad",
                    )}
                  >
                    {seller.authorized ? <Icon.Check size={15} /> : <Icon.Alert size={15} />}
                  </span>

                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 truncate text-[13px] font-medium text-ink">
                      {seller.label || seller.phone_masked}
                      {seller.username && (
                        <span className="font-normal text-muted">@{seller.username}</span>
                      )}
                      {!seller.active && <Pill value="paused" kind="plain" tone="neutral" />}
                    </p>
                    <p className="truncate font-mono text-[11px] text-faint">
                      {seller.phone_masked}
                      {seller.telegram_user_id ? ` · id ${seller.telegram_user_id}` : ""}
                    </p>
                  </div>

                  <span className="hidden shrink-0 text-[11.5px] text-muted sm:block">
                    checked <RelativeTime value={seller.last_check_at} />
                  </span>

                  <Button onClick={() => setBrowsing(seller)}>
                    <Icon.Link size={13} />
                    Bots &amp; channels
                  </Button>
                  <IconButton
                    label="Disconnect"
                    onClick={() => setDisconnecting(seller)}
                    className="hover:text-bad"
                  >
                    <Icon.Trash size={14} />
                  </IconButton>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        {/* ------------------------------------------------------ safety + jobs */}
        <Grid cols={2}>
          <Panel
            title="Safety"
            icon={<Icon.Shield size={14} />}
            loading={health.isLoading}
            error={health.error}
            onRetry={() => health.refetch()}
            skeleton={<SkeletonText lines={3} />}
          >
            {health.data && (
              <>
                <div
                  className={cx(
                    "flex items-start gap-3 rounded-[8px] px-3.5 py-3",
                    health.data.safe_mode ? "bg-good-soft" : "bg-bad-soft",
                  )}
                >
                  <span className={health.data.safe_mode ? "text-good" : "text-bad"}>
                    {health.data.safe_mode ? <Icon.Shield size={16} /> : <Icon.Alert size={16} />}
                  </span>
                  <div>
                    <p
                      className={cx(
                        "text-[13px] font-semibold",
                        health.data.safe_mode ? "text-good" : "text-bad",
                      )}
                    >
                      Safe mode is {health.data.safe_mode ? "ON" : "OFF"}
                    </p>
                    <p
                      className={cx(
                        "mt-0.5 text-[12px] leading-relaxed",
                        health.data.safe_mode ? "text-good" : "text-bad",
                      )}
                    >
                      {health.data.safe_mode
                        ? "No code path can sign an account out. Turn it off deliberately, per session, when you are ready to sell live."
                        : "Settlement can sign accounts out. Every sale is irreversible."}
                    </p>
                  </div>
                </div>

                <div className="mt-3">
                  <Row label="Version">
                    <span className="font-mono">{health.data.version}</span>
                  </Row>
                  <Row label="Data directory">
                    <span className="font-mono text-[11.5px]">{health.data.data_dir}</span>
                  </Row>
                  <Row label="Accounts held">{health.data.accounts}</Row>
                  <Row label="Worker">
                    <span className={health.data.worker_running ? "text-good" : "text-bad"}>
                      {health.data.worker_running ? "running" : "stopped"}
                    </span>
                  </Row>
                  <Row label="Queue">{health.data.pending_tasks} pending</Row>
                </div>
              </>
            )}
          </Panel>

          <Panel
            title="Reconciliation"
            icon={<Icon.Activity size={14} />}
            hint="what the books and the accounts disagree about"
            loading={reconciliation.isLoading}
            error={reconciliation.error}
            onRetry={() => reconciliation.refetch()}
            skeleton={<SkeletonText lines={3} />}
          >
            {reconciliation.data && (
              <div className="space-y-2">
                <Discrepancy
                  label="Sold but not signed out"
                  ids={reconciliation.data.sold_but_not_signed_out}
                  hint="The money is recorded; the door can still be walked back through."
                />
                <Discrepancy
                  label="Signed out without a sale"
                  ids={reconciliation.data.signed_out_without_a_sale}
                  hint="This should always be empty. An account was destroyed and nothing was paid for it."
                  alarming
                />
                <Discrepancy
                  label="Needs attention"
                  ids={reconciliation.data.needs_attention}
                  hint="Flagged during a run and not yet resolved."
                />
              </div>
            )}
          </Panel>
        </Grid>

        {/* ------------------------------------------------------------ proxies */}
        <Panel
          title="Exits"
          icon={<Icon.Globe size={14} />}
          hint="every Telegram connection leaves through one of these"
          loading={proxies.isLoading}
          busy={proxies.isFetching}
          error={proxies.error}
          onRetry={() => proxies.refetch()}
          skeleton={<SkeletonRows rows={3} cols={4} />}
          bodyClassName="p-0"
          actions={
            <Button loading={check.isPending} onClick={() => check.mutate()}>
              <Icon.Refresh size={13} />
              Check now
            </Button>
          }
          footer={
            singleExit
              ? "One exit serves every account: if it fails, every offer fails at once."
              : undefined
          }
        >
          {(proxies.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="No proxies configured"
              hint="Imported accounts carry their own exit in the sidecar file."
              icon={<Icon.Globe size={20} />}
              compact
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th>Exit</Th>
                  <Th>Health</Th>
                  <Th align="right" width="90px">
                    Accounts
                  </Th>
                  <Th width="120px">Checked</Th>
                </tr>
              </thead>
              <tbody>
                {(proxies.data ?? []).map((proxy) => (
                  <tr key={proxy.id} className="row-hover">
                    <Td className="font-mono text-[12px]">
                      {proxy.kind}://{proxy.host}:{proxy.port}
                      {proxy.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
                    </Td>
                    <Td>
                      <Pill
                        value={proxy.health}
                        kind="plain"
                        tone={
                          proxy.health === "ok"
                            ? "good"
                            : proxy.health === "degraded"
                              ? "warn"
                              : proxy.health === "dead"
                                ? "bad"
                                : "neutral"
                        }
                      />
                      {proxy.fail_count > 0 && (
                        <span className="ml-2 text-[11.5px] text-muted">
                          {proxy.fail_count} fails
                        </span>
                      )}
                    </Td>
                    <Td align="right">{proxy.accounts}</Td>
                    <Td className="text-muted">
                      <RelativeTime value={proxy.last_check_at} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        {/* ----------------------------------------------------- scheduled work */}
        <Panel
          title="Scheduled work"
          icon={<Icon.Clock size={14} />}
          hint="the worker runs these on a timer"
          loading={jobs.isLoading}
          busy={jobs.isFetching}
          error={jobs.error}
          onRetry={() => jobs.refetch()}
          skeleton={<SkeletonRows rows={5} cols={3} />}
          bodyClassName="p-0"
        >
          <table className="w-full border-collapse">
            <thead className="thead">
              <tr>
                <Th width="190px">Job</Th>
                <Th>What it does</Th>
                <Th width="80px">Every</Th>
                <Th align="right" width="110px">
                  Last run
                </Th>
              </tr>
            </thead>
            <tbody>
              {(jobs.data ?? []).map((job) => (
                <tr key={job.kind} className="row-hover">
                  <Td className="font-mono text-[12px]">
                    <span
                      className={cx(
                        "mr-2 inline-block h-[6px] w-[6px] rounded-full align-middle",
                        job.due ? "bg-warn" : "bg-good",
                      )}
                    />
                    {job.kind}
                  </Td>
                  <Td className="text-muted">{job.description}</Td>
                  <Td className="text-muted">{formatEvery(job.every_seconds)}</Td>
                  <Td align="right">
                    {job.last_run ? (
                      <Age
                        seconds={job.age_seconds}
                        warnAfter={job.every_seconds}
                        badAfter={job.every_seconds * 3}
                      />
                    ) : (
                      <span className="text-faint">never</span>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>

        {/* ------------------------------------------------------------- backup */}
        <Panel title="Backup" icon={<Icon.Package size={14} />}>
          <div className="flex items-start justify-between gap-4">
            <p className="max-w-2xl text-[12.5px] leading-relaxed text-muted">
              Writes a consistent database snapshot and a vault archive into{" "}
              <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[11.5px]">
                data/backups
              </code>
              . Encrypt it or move it off this machine — it is a full copy of every credential
              you hold.
            </p>
            <Button variant="primary" loading={backup.isPending} onClick={() => backup.mutate()}>
              <Icon.Upload size={13} />
              Back up now
            </Button>
          </div>
        </Panel>
      </PageBody>

      {connecting && <ConnectAccountModal onClose={() => setConnecting(false)} />}

      {browsing && (
        <Modal
          title={browsing.label || browsing.phone_masked}
          subtitle="Bots, channels and groups this account can reach. Add a bot as a buyer, or attach a channel as a buyer's price feed."
          icon={<Icon.Link size={17} />}
          width="lg"
          onClose={() => setBrowsing(null)}
          footer={<Button onClick={() => setBrowsing(null)}>Close</Button>}
        >
          <DialogPicker phone={browsing.phone} />
        </Modal>
      )}

      {disconnecting && (
        <Modal
          title="Disconnect this account?"
          icon={<Icon.Alert size={17} />}
          width="sm"
          onClose={() => setDisconnecting(null)}
          footer={
            <>
              <Button onClick={() => setDisconnecting(null)}>Keep it</Button>
              <Button
                variant="danger"
                loading={disconnect.isPending}
                onClick={() => disconnect.mutate(disconnecting.phone)}
              >
                <Icon.Trash size={13} />
                Disconnect
              </Button>
            </>
          }
        >
          <p className="text-[13px] leading-relaxed text-ink">
            {disconnecting.label || disconnecting.phone_masked} will no longer be used to read
            prices or send offers.
          </p>
          <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
            The Telegram session is <strong className="font-semibold text-ink">not</strong> revoked.
            Signing an account out is what completes a sale, so it never happens by accident here —
            do it from Telegram itself if you want the session gone.
          </p>
        </Modal>
      )}
    </Page>
  );
}

function Discrepancy({
  label,
  ids,
  hint,
  alarming,
}: {
  label: string;
  ids: number[];
  hint?: string;
  alarming?: boolean;
}) {
  const tone = ids.length === 0 ? "good" : alarming ? "bad" : "warn";
  return (
    <div className="flex items-start gap-3">
      <span
        className={cx(
          "mt-1 h-[7px] w-[7px] shrink-0 rounded-full",
          tone === "good" ? "bg-good" : tone === "bad" ? "bg-bad" : "bg-warn",
        )}
      />
      <div className="min-w-0 flex-1">
        <p className="flex items-baseline justify-between gap-3 text-[12.5px]">
          <span className="text-ink">{label}</span>
          <span
            className={cx(
              "font-semibold tabular-nums",
              tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "text-warn",
            )}
          >
            {ids.length}
          </span>
        </p>
        {hint && ids.length > 0 && (
          <p className="mt-0.5 text-[11.5px] leading-snug text-muted">{hint}</p>
        )}
      </div>
    </div>
  );
}

function formatEvery(seconds: number): string {
  if (seconds % 86400 === 0) return `${seconds / 86400}d`;
  if (seconds % 3600 === 0) return `${seconds / 3600}h`;
  if (seconds % 60 === 0) return `${seconds / 60}m`;
  return `${seconds}s`;
}
