/**
 * Buyers — configuration, and the marker tester.
 *
 * The tester is the safety feature: before a marker is saved it is replayed against every
 * stored transcript, and the danger report says how many past replies it would newly turn
 * into a sale. Those are accounts that would have been signed out.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type MarkerTestResult } from "../../api/client";
import {
  Button,
  ErrorState,
  Field,
  Modal,
  RelativeTime,
  Skeleton,
  cx,
  inputClass,
  money,
} from "../../components/ui";

const KINDS = ["sold", "duplicate", "failed", "rejected", "blocked", "needs_2fa", "country_full"];

export function BuyersPage() {
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const [open, setOpen] = useState<string | null>(null);

  if (buyers.isLoading) return <Skeleton rows={6} />;
  if (buyers.isError) return <ErrorState error={buyers.error} onRetry={() => buyers.refetch()} />;

  return (
    <div className="h-full overflow-auto p-5">
      <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Buyers</h1>
      <p className="mt-1 text-sm text-slate-500">
        Configuration, not code. Each is pinned by peer id — a handle is not an identity.
      </p>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        {buyers.data?.map((buyer) => (
          <BuyerCard key={buyer.key} buyer={buyer} onMarkers={() => setOpen(buyer.key)} />
        ))}
      </div>

      {open && <MarkerPanel buyerKey={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function BuyerCard({ buyer, onMarkers }: { buyer: BuyerSummary; onMarkers: () => void }) {
  return (
    <section
      className={cx(
        "rounded border p-4",
        buyer.active
          ? "border-slate-200 dark:border-slate-800"
          : "border-dashed border-slate-300 opacity-70 dark:border-slate-700",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            {buyer.display_name}
          </h2>
          <p className="font-mono text-xs text-slate-500">
            {buyer.bot_handle} · peer {buyer.peer_id ?? "not pinned"}
          </p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <Badge ok={buyer.active} yes="active" no="inactive" />
          <Badge
            ok={buyer.live_runs_enabled}
            yes="live runs on"
            no="dry-run only"
            neutralWhenFalse
          />
        </div>
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
        <Row label="Transport">{buyer.transport.replace("_", " ")}</Row>
        <Row label="Sales">
          {buyer.sales_count} · {buyer.revenue_display}
        </Row>
        <Row label="Offers">{buyer.offers_count}</Row>
        <Row label="Verification">
          {buyer.verification_seconds ? `${buyer.verification_seconds}s` : "immediate"}
        </Row>
        {buyer.their_balance_cents !== null && (
          <Row label="Their books">
            {money(buyer.their_balance_cents)}
            {buyer.their_balance_at && (
              <span className="ml-1 text-xs text-slate-400">
                <RelativeTime value={buyer.their_balance_at} />
              </span>
            )}
          </Row>
        )}
      </dl>

      <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
        {buyer.requires_sign_out && (
          <Tag tone="amber">will not credit until the account is signed out</Tag>
        )}
        {buyer.requires_2fa_password && <Tag tone="amber">asks for the 2FA password</Tag>}
        {!buyer.supports_automated_settlement && <Tag tone="slate">settles manually (v1)</Tag>}
      </div>

      {buyer.notes && (
        <p className="mt-3 whitespace-pre-line text-xs leading-5 text-slate-500">{buyer.notes}</p>
      )}

      <Button className="mt-3" onClick={onMarkers}>
        Markers
      </Button>
    </section>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-slate-800 dark:text-slate-200">{children}</dd>
    </>
  );
}

function Badge({
  ok,
  yes,
  no,
  neutralWhenFalse,
}: {
  ok: boolean;
  yes: string;
  no: string;
  neutralWhenFalse?: boolean;
}) {
  return (
    <span
      className={cx(
        "rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset",
        ok
          ? "bg-emerald-500/10 text-emerald-700 ring-emerald-500/25 dark:text-emerald-300"
          : neutralWhenFalse
            ? "bg-slate-500/10 text-slate-600 ring-slate-500/25 dark:text-slate-300"
            : "bg-rose-500/10 text-rose-700 ring-rose-500/25 dark:text-rose-300",
      )}
    >
      {ok ? yes : no}
    </span>
  );
}

function Tag({ tone, children }: { tone: "amber" | "slate"; children: React.ReactNode }) {
  return (
    <span
      className={cx(
        "rounded px-1.5 py-0.5 ring-1 ring-inset",
        tone === "amber"
          ? "bg-amber-500/10 text-amber-700 ring-amber-500/25 dark:text-amber-300"
          : "bg-slate-500/10 text-slate-600 ring-slate-500/25 dark:text-slate-300",
      )}
    >
      {children}
    </span>
  );
}

function MarkerPanel({ buyerKey, onClose }: { buyerKey: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState("sold");
  const [pattern, setPattern] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [danger, setDanger] = useState<MarkerTestResult | null>(null);

  const markers = useQuery({
    queryKey: ["markers", buyerKey],
    queryFn: () => api.markers(buyerKey),
  });

  const test = useMutation({
    mutationFn: () => api.testMarker(buyerKey, { kind, pattern, is_regex: isRegex }),
    onSuccess: setDanger,
  });

  const save = useMutation({
    mutationFn: () => api.addMarker(buyerKey, { kind, pattern, is_regex: isRegex }),
    onSuccess: () => {
      setPattern("");
      setDanger(null);
      queryClient.invalidateQueries({ queryKey: ["markers", buyerKey] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
    },
  });

  return (
    <Modal wide title={`Markers — ${buyerKey}`} onClose={onClose}>
      <p className="text-sm text-slate-500">
        Evaluation order is fixed: duplicate → blocked → needs 2FA → country full → failed →
        rejected → sold. A reply that matches nothing is <strong>unknown</strong>, and unknown
        never destroys anything.
      </p>

      <table className="mt-4 w-full text-sm">
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {markers.data?.map((marker) => (
            <tr key={marker.id} className="h-8">
              <td className="w-28 text-slate-500">{marker.kind}</td>
              <td className="font-mono text-xs text-slate-700 dark:text-slate-200">
                {marker.pattern}
              </td>
              <td className="w-16 text-xs text-slate-400">{marker.is_regex ? "regex" : "text"}</td>
              <td className="w-20 text-xs text-slate-400">{marker.source}</td>
            </tr>
          ))}
          {markers.data?.length === 0 && (
            <tr>
              <td colSpan={4} className="py-3 text-slate-500">
                No markers. Every reply will classify as unknown — which is safe, and sells
                nothing.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <div className="mt-5 rounded border border-slate-200 p-3 dark:border-slate-800">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Add a marker</h3>
        <div className="mt-2 grid gap-3 sm:grid-cols-[140px_1fr_auto]">
          <Field label="Kind">
            <select className={inputClass} value={kind} onChange={(e) => setKind(e.target.value)}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Pattern">
            <input
              className={inputClass}
              value={pattern}
              onChange={(event) => {
                setPattern(event.target.value);
                setDanger(null);
              }}
              placeholder="congrats .* add"
            />
          </Field>
          <div className="flex items-end pb-1">
            <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={isRegex}
                onChange={(event) => setIsRegex(event.target.checked)}
              />
              regex
            </label>
          </div>
        </div>

        <div className="mt-3 flex items-center gap-2">
          <Button disabled={!pattern.trim() || test.isPending} onClick={() => test.mutate()}>
            {test.isPending ? "Replaying…" : "Test against every transcript"}
          </Button>
          <Button
            variant="primary"
            disabled={!danger || save.isPending}
            onClick={() => save.mutate()}
            title={danger ? undefined : "Test it first"}
          >
            Save
          </Button>
        </div>

        {danger && (
          <div
            className={cx(
              "mt-3 rounded border p-3 text-sm",
              danger.is_dangerous
                ? "border-rose-300 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/40"
                : "border-slate-200 dark:border-slate-800",
            )}
          >
            <p
              className={cx(
                danger.is_dangerous
                  ? "font-medium text-rose-800 dark:text-rose-200"
                  : "text-slate-600 dark:text-slate-300",
              )}
            >
              {danger.is_dangerous
                ? `${danger.newly_destructive} past repl${danger.newly_destructive === 1 ? "y" : "ies"} would newly become a sale — those accounts would have been signed out.`
                : `Checked ${danger.total_checked} transcript(s); nothing would newly become a sale.`}
            </p>
            {danger.changed.length > 0 && (
              <ul className="mt-2 space-y-1 font-mono text-xs text-slate-600 dark:text-slate-300">
                {danger.changed.slice(0, 6).map((change) => (
                  <li key={change.offer_id as number}>
                    #{String(change.offer_id)} {String(change.before)} → {String(change.after)}:{" "}
                    {String(change.excerpt)}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs text-slate-500">
              Saving turns live runs off for this buyer until a dry run is reviewed again.
            </p>
          </div>
        )}
      </div>
    </Modal>
  );
}
