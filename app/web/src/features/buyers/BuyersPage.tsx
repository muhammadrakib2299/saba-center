/**
 * Buyers — configuration, and the marker tester.
 *
 * Every buyer is different: one wants a button pressed, one wants a bare forward, one pays
 * only once the account is signed out. All of that is configuration, not code, so adding
 * the fourth buyer costs a row in a table rather than a release (**B13**).
 *
 * The marker tester is the safety feature. Before a phrase is saved it is replayed against
 * every stored transcript, and the danger report says how many past replies it would newly
 * turn into a sale — those are accounts that would have been signed out. Saving a dangerous
 * marker turns live runs off for that buyer until someone reviews a dry run.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type MarkerTestResult } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonText,
  Td,
  Th,
  cx,
  inputClass,
  money,
  problemOf,
  selectClass,
} from "../../components/ui";

const KINDS = ["sold", "duplicate", "failed", "rejected", "blocked", "needs_2fa", "country_full"];

export function BuyersPage() {
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const [open, setOpen] = useState<string | null>(null);

  const live = (buyers.data ?? []).filter((buyer) => buyer.live_runs_enabled).length;
  const active = (buyers.data ?? []).filter((buyer) => buyer.active).length;

  return (
    <Page>
      <PageHeader
        title="Buyers"
        icon={<Icon.Bot size={18} />}
        subtitle={
          buyers.data
            ? `${buyers.data.length} configured · ${active} active · ${live} allowed to sell live`
            : "Loading buyers"
        }
        actions={
          <Button onClick={() => buyers.refetch()} loading={buyers.isFetching}>
            <Icon.Refresh size={13} />
            Refresh
          </Button>
        }
      />

      <PageBody>
        {buyers.isLoading ? (
          <Grid cols={2}>
            <Panel loading skeleton={<SkeletonText lines={6} />} title="Loading">
              <span />
            </Panel>
            <Panel loading skeleton={<SkeletonText lines={6} />} title="Loading">
              <span />
            </Panel>
          </Grid>
        ) : buyers.isError ? (
          <Panel title="Could not load buyers" error={buyers.error} onRetry={() => buyers.refetch()}>
            <span />
          </Panel>
        ) : (buyers.data?.length ?? 0) === 0 ? (
          <EmptyState
            title="No buyers configured"
            hint="Connect a Telegram account in Settings, then pick a bot out of its chat list to add it as a buyer."
            icon={<Icon.Bot size={22} />}
          />
        ) : (
          <Grid cols={2}>
            {(buyers.data ?? []).map((buyer) => (
              <BuyerCard key={buyer.key} buyer={buyer} onMarkers={() => setOpen(buyer.key)} />
            ))}
          </Grid>
        )}
      </PageBody>

      {open && <MarkerPanel buyerKey={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

function BuyerCard({ buyer, onMarkers }: { buyer: BuyerSummary; onMarkers: () => void }) {
  return (
    <Panel
      title={buyer.display_name}
      icon={<Icon.Bot size={14} />}
      hint={buyer.bot_handle}
      className={cx(!buyer.active && "opacity-75")}
      actions={
        <>
          <Pill
            value={buyer.active ? "active" : "inactive"}
            kind="plain"
            tone={buyer.active ? "good" : "neutral"}
          />
          <Pill
            value={buyer.live_runs_enabled ? "live runs on" : "dry-run only"}
            kind="plain"
            tone={buyer.live_runs_enabled ? "warn" : "neutral"}
            title={
              buyer.live_runs_enabled
                ? "This buyer can sign accounts out."
                : "Runs against this buyer destroy nothing."
            }
          />
        </>
      }
      footer={
        buyer.peer_id
          ? `Pinned to peer ${buyer.peer_id}${buyer.peer_pinned_at ? "" : " (never confirmed)"} — a handle is not an identity.`
          : "Not pinned to a peer id. It cannot be talked to safely until it is."
      }
    >
      <div className="grid grid-cols-2 gap-x-5">
        <Row label="Transport">{buyer.transport.replace(/_/g, " ")}</Row>
        <Row label="Sales">
          {buyer.sales_count} · {buyer.revenue_display}
        </Row>
        <Row label="Offers">{buyer.offers_count}</Row>
        <Row label="Verification">
          {buyer.verification_seconds ? `${buyer.verification_seconds}s` : "immediate"}
        </Row>
        <Row label="Price command">
          {buyer.commands?.prices ? (
            <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[11.5px]">
              {buyer.commands.prices}
            </code>
          ) : (
            <span className="text-faint">none</span>
          )}
        </Row>
        <Row label="Their books">
          {buyer.their_balance_cents !== null ? (
            <>
              {money(buyer.their_balance_cents)}
              {buyer.their_balance_at && (
                <span className="ml-1.5 text-[11px] text-faint">
                  <RelativeTime value={buyer.their_balance_at} />
                </span>
              )}
            </>
          ) : (
            <span className="text-faint">not read</span>
          )}
        </Row>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {buyer.requires_sign_out && (
          <Tag tone="warn">will not credit until the account is signed out</Tag>
        )}
        {buyer.requires_2fa_password && <Tag tone="warn">asks for the 2FA password</Tag>}
        {!buyer.supports_automated_settlement && <Tag tone="neutral">settles manually</Tag>}
      </div>

      {buyer.notes && (
        <p className="mt-3 whitespace-pre-line break-words text-[11.5px] leading-relaxed text-muted">
          {buyer.notes}
        </p>
      )}

      <Button className="mt-3" onClick={onMarkers}>
        <Icon.Filter size={13} />
        Markers
      </Button>
    </Panel>
  );
}

function Tag({ tone, children }: { tone: "warn" | "neutral"; children: React.ReactNode }) {
  return (
    <span
      className={cx(
        "rounded px-1.5 py-0.5 text-[11px] font-medium",
        tone === "warn" ? "bg-warn-soft text-warn" : "bg-neutral-soft text-neutral",
      )}
    >
      {children}
    </span>
  );
}

function MarkerPanel({ buyerKey, onClose }: { buyerKey: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [kind, setKind] = useState("sold");
  const [pattern, setPattern] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [danger, setDanger] = useState<MarkerTestResult | null>(null);

  const markers = useQuery({ queryKey: ["markers", buyerKey], queryFn: () => api.markers(buyerKey) });

  const test = useMutation({
    mutationFn: () => api.testMarker(buyerKey, { kind, pattern, is_regex: isRegex }),
    onSuccess: setDanger,
    onError: (error) => toast.error("Could not test that", problemOf(error)?.detail),
  });

  const save = useMutation({
    mutationFn: () => api.addMarker(buyerKey, { kind, pattern, is_regex: isRegex }),
    onSuccess: () => {
      const wasDangerous = danger?.is_dangerous;
      setPattern("");
      setDanger(null);
      queryClient.invalidateQueries({ queryKey: ["markers", buyerKey] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Marker saved",
        wasDangerous
          ? "Live runs are off for this buyer until a dry run is reviewed."
          : `${buyerKey} will now recognise that reply.`,
      );
    },
    onError: (error) => toast.error("Could not save that", problemOf(error)?.detail),
  });

  return (
    <Modal
      width="lg"
      title={`Markers — ${buyerKey}`}
      subtitle="Evaluation order is fixed: duplicate → blocked → needs 2FA → country full → failed → rejected → sold. A reply that matches nothing is unknown, and unknown never destroys anything."
      icon={<Icon.Filter size={17} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="overflow-hidden rounded-[8px] border border-line">
        {markers.isLoading ? (
          <div className="p-3">
            <SkeletonText lines={4} />
          </div>
        ) : (markers.data?.length ?? 0) === 0 ? (
          <EmptyState
            title="No markers yet"
            hint="Every reply will classify as unknown — which is safe, and sells nothing."
            icon={<Icon.Filter size={18} />}
            compact
          />
        ) : (
          <table className="w-full border-collapse">
            <thead className="thead">
              <tr>
                <Th width="110px">Kind</Th>
                <Th>Pattern</Th>
                <Th width="70px">Match</Th>
                <Th width="90px">Source</Th>
              </tr>
            </thead>
            <tbody>
              {(markers.data ?? []).map((marker) => (
                <tr key={marker.id} className="row-hover">
                  <Td>
                    <Pill
                      value={marker.kind}
                      kind="plain"
                      tone={
                        marker.kind === "sold"
                          ? "good"
                          : marker.kind === "duplicate"
                            ? "info"
                            : "neutral"
                      }
                    />
                  </Td>
                  <Td className="font-mono text-[11.5px]">{marker.pattern}</Td>
                  <Td className="text-[11.5px] text-faint">{marker.is_regex ? "regex" : "text"}</Td>
                  <Td className="text-[11.5px] text-faint">{marker.source}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <section className="mt-4 rounded-[8px] border border-line p-3.5">
        <h3 className="text-[13px] font-semibold text-ink">Add a marker</h3>
        <div className="mt-2.5 grid gap-3 sm:grid-cols-[150px_1fr_auto]">
          <Field label="Kind">
            <select
              className={selectClass}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value);
                setDanger(null);
              }}
            >
              {KINDS.map((option) => (
                <option key={option} value={option}>
                  {option.replace(/_/g, " ")}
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
          <div className="flex items-end pb-[3px]">
            <label className="inline-flex h-[30px] cursor-pointer items-center gap-1.5 text-[12px] text-muted">
              <input
                type="checkbox"
                checked={isRegex}
                onChange={(event) => {
                  setIsRegex(event.target.checked);
                  setDanger(null);
                }}
                className="accent-[var(--c-accent)]"
              />
              regex
            </label>
          </div>
        </div>

        <div className="mt-3 flex items-center gap-2">
          <Button
            loading={test.isPending}
            disabled={!pattern.trim()}
            onClick={() => test.mutate()}
          >
            <Icon.Shield size={13} />
            Test against every transcript
          </Button>
          <Button
            variant="primary"
            loading={save.isPending}
            disabled={!danger}
            onClick={() => save.mutate()}
            title={danger ? undefined : "Test it first — that is the point of the tester"}
          >
            <Icon.Check size={13} />
            Save
          </Button>
        </div>

        {danger && (
          <div
            className={cx(
              "mt-3 rounded-[8px] p-3",
              danger.is_dangerous ? "bg-bad-soft" : "bg-sunken",
            )}
          >
            <p
              className={cx(
                "flex items-start gap-2 text-[12.5px] leading-relaxed",
                danger.is_dangerous ? "font-medium text-bad" : "text-muted",
              )}
            >
              {danger.is_dangerous ? (
                <Icon.Alert size={14} className="mt-0.5 shrink-0" />
              ) : (
                <Icon.Check size={14} className="mt-0.5 shrink-0 text-good" />
              )}
              {danger.is_dangerous
                ? `${danger.newly_destructive} past repl${danger.newly_destructive === 1 ? "y" : "ies"} would newly become a sale — those accounts would have been signed out.`
                : `Checked ${danger.total_checked} transcript(s); nothing would newly become a sale.`}
            </p>
            {danger.changed.length > 0 && (
              <ul className="mt-2 space-y-1 font-mono text-[11.5px] text-muted">
                {danger.changed.slice(0, 6).map((change) => (
                  <li key={change.offer_id as number} className="truncate">
                    #{String(change.offer_id)} {String(change.before)} → {String(change.after)}:{" "}
                    {String(change.excerpt)}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-[11.5px] text-muted">
              Saving turns live runs off for this buyer until a dry run is reviewed again.
            </p>
          </div>
        )}
      </section>
    </Modal>
  );
}
