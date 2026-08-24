/**
 * Settings — proxies, scheduled work, reconciliation, and the backup button.
 *
 * Everything here answers a question the operator asks between runs. A job that has
 * silently stopped shows as an ageing timestamp rather than as an absence.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import { Button, ErrorState, RelativeTime, Skeleton, cx } from "../../components/ui";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const reconciliation = useQuery({ queryKey: ["reconciliation"], queryFn: api.reconciliation });

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["proxies"] }),
  });
  const backup = useMutation({ mutationFn: api.backup });

  return (
    <div className="h-full overflow-auto p-5">
      <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Settings</h1>

      <section className="mt-4">
        <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Safety</h2>
        <div className="rounded border border-slate-200 p-4 text-sm dark:border-slate-800">
          {health.data ? (
            <>
              <p
                className={cx(
                  "font-medium",
                  health.data.safe_mode
                    ? "text-emerald-700 dark:text-emerald-400"
                    : "text-rose-700 dark:text-rose-300",
                )}
              >
                Safe mode is {health.data.safe_mode ? "ON" : "OFF"}
              </p>
              <p className="mt-1 text-slate-500">
                {health.data.safe_mode
                  ? "No code path can sign an account out. Turn it off deliberately, per session, when you are ready to sell live."
                  : "Settlement can sign accounts out. Every sale is irreversible."}
              </p>
              <p className="mt-2 font-mono text-xs text-slate-400">
                v{health.data.version} · {health.data.data_dir}
              </p>
            </>
          ) : (
            <Skeleton rows={2} />
          )}
        </div>
      </section>

      <section className="mt-6">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Proxies</h2>
          <Button disabled={check.isPending} onClick={() => check.mutate()}>
            {check.isPending ? "Dialling…" : "Check now"}
          </Button>
        </div>
        {proxies.isLoading && <Skeleton rows={3} />}
        {proxies.isError && <ErrorState error={proxies.error} />}
        {proxies.data?.length === 0 && (
          <p className="text-sm text-slate-500">No proxies — imported accounts carry their own.</p>
        )}
        {!!proxies.data?.length && (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr className="border-b border-slate-200 dark:border-slate-800">
                <th className="py-2 font-medium">Exit</th>
                <th className="py-2 font-medium">Health</th>
                <th className="py-2 font-medium text-right">Accounts</th>
                <th className="py-2 font-medium">Checked</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {proxies.data.map((proxy) => (
                <tr key={proxy.id} className="h-9">
                  <td className="font-mono text-xs text-slate-700 dark:text-slate-200">
                    {proxy.kind}://{proxy.host}:{proxy.port}
                    {proxy.has_credentials && <span className="ml-1 text-slate-400">(auth)</span>}
                  </td>
                  <td
                    className={cx(
                      proxy.health === "ok" && "text-emerald-700 dark:text-emerald-400",
                      proxy.health === "degraded" && "text-amber-700 dark:text-amber-400",
                      proxy.health === "dead" && "text-rose-700 dark:text-rose-300",
                      proxy.health === "unknown" && "text-slate-500",
                    )}
                  >
                    {proxy.health}
                    {proxy.fail_count > 0 && <> · {proxy.fail_count} fails</>}
                  </td>
                  <td className="text-right tabular-nums">{proxy.accounts}</td>
                  <td className="text-slate-500">
                    <RelativeTime value={proxy.last_check_at} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {proxies.data && proxies.data.length === 1 && proxies.data[0].accounts > 1 && (
          <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
            One exit serves every account: if it fails, every offer fails at once.
          </p>
        )}
      </section>

      <section className="mt-6">
        <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Scheduled work
        </h2>
        <table className="w-full text-sm">
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {jobs.data?.map((job) => (
              <tr key={job.kind} className="h-9">
                <td className="w-40 font-mono text-xs text-slate-700 dark:text-slate-200">
                  {job.kind}
                </td>
                <td className="text-slate-500">{job.description}</td>
                <td className="w-32 text-right text-slate-500">
                  {job.last_run ? <RelativeTime value={job.last_run} /> : "never"}
                  {job.due && <span className="ml-1 text-amber-600 dark:text-amber-400">due</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="mt-6">
        <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Reconciliation
        </h2>
        {reconciliation.data && (
          <div className="rounded border border-slate-200 p-3 text-sm dark:border-slate-800">
            <Line
              label="Sold but not signed out"
              ids={reconciliation.data.sold_but_not_signed_out}
              hint="The money is recorded; the door can be re-entered."
            />
            <Line
              label="Signed out without a sale"
              ids={reconciliation.data.signed_out_without_a_sale}
              hint="This should always be empty."
              alarming
            />
            <Line label="Needs attention" ids={reconciliation.data.needs_attention} />
          </div>
        )}
      </section>

      <section className="mt-6">
        <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Backup</h2>
        <Button disabled={backup.isPending} onClick={() => backup.mutate()}>
          {backup.isPending ? "Queued…" : "Back up now"}
        </Button>
        <p className="mt-2 text-xs text-slate-500">
          Writes a consistent database snapshot and a vault archive into <code>data/backups</code>.
          Encrypt it or move it off this machine — it is a full copy of every credential.
        </p>
      </section>
    </div>
  );
}

function Line({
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
  return (
    <p className="flex items-baseline gap-2">
      <span className="text-slate-500">{label}</span>
      <span
        className={cx(
          "font-medium tabular-nums",
          ids.length === 0
            ? "text-slate-800 dark:text-slate-100"
            : alarming
              ? "text-rose-700 dark:text-rose-300"
              : "text-amber-700 dark:text-amber-400",
        )}
      >
        {ids.length}
      </span>
      {hint && ids.length > 0 && <span className="text-xs text-slate-400">{hint}</span>}
    </p>
  );
}
