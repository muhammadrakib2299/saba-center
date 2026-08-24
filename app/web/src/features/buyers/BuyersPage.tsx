/**
 * Buyers — configuration, and the marker tester.
 *
 * Every buyer is different: one wants a button pressed, one wants a bare forward, one pays
 * only once the account is signed out. All of that is configuration, not code, so adding the
 * fourth buyer costs a row in a table rather than a release (**B13**).
 *
 * The marker tester is the safety feature. Before a phrase is saved it is replayed against
 * every stored transcript, and the danger report says how many past replies it would newly
 * turn into a sale — those are accounts that would have been signed out. Saving a dangerous
 * marker turns live runs off for that buyer until someone reviews a dry run.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type MarkerRow, type MarkerTestResult } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Checkbox,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SearchInput,
  SkeletonText,
  cx,
  inputClass,
  money,
  problemOf,
  selectClass,
  useTicker,
} from "../../components/ui";

const KINDS = ["sold", "duplicate", "failed", "rejected", "blocked", "needs_2fa", "country_full"];

export function BuyersPage() {
  useTicker(60_000);
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const [open, setOpen] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [onlyActive, setOnlyActive] = useState(false);

  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (buyers.data ?? []).filter(
      (buyer) =>
        (!onlyActive || buyer.active) &&
        (!needle ||
          buyer.display_name.toLowerCase().includes(needle) ||
          buyer.key.toLowerCase().includes(needle) ||
          buyer.bot_handle.toLowerCase().includes(needle)),
    );
  }, [buyers.data, query, onlyActive]);

  const live = (buyers.data ?? []).filter((buyer) => buyer.live_runs_enabled).length;
  const active = (buyers.data ?? []).filter((buyer) => buyer.active).length;

  return (
    <Page>
      <PageHeader
        title="Buyers"
        icon={<Icon.Buyers size={17} {...ICON} />}
        subtitle={
          buyers.data
            ? `${buyers.data.length} configured · ${active} active · ${live} allowed to sell live`
            : "Loading buyers"
        }
        actions={
          <Button onClick={() => buyers.refetch()} loading={buyers.isFetching}>
            <Icon.Refresh size={12} {...ICON} />
            Refresh
          </Button>
        }
        tools={
          <>
            <SearchInput
              className="w-52"
              value={query}
              onChange={setQuery}
              placeholder="Name or handle"
            />
            <Checkbox checked={onlyActive} onChange={setOnlyActive} label="active only" />
            <span className="ml-auto text-[11px] text-faint">
              Configuration, not code — each is pinned by peer id, because a handle is not an
              identity
            </span>
          </>
        }
      />

      <PageFill className="scroll-area">
        {buyers.isLoading ? (
          <Grid cols={2}>
            {[1, 2].map((index) => (
              <Panel key={index} title="Loading" loading skeleton={<SkeletonText lines={6} />}>
                <span />
              </Panel>
            ))}
          </Grid>
        ) : buyers.isError ? (
          <Panel
            title="Could not load buyers"
            error={buyers.error}
            onRetry={() => buyers.refetch()}
          >
            <span />
          </Panel>
        ) : rows.length === 0 ? (
          <EmptyState
            title={query || onlyActive ? "No buyer matches" : "No buyers configured"}
            hint={
              query || onlyActive
                ? "Clear the filter to see them all."
                : "Connect a Telegram account in Settings, then pick a bot out of its chat list."
            }
            icon={<Icon.Buyers size={18} {...ICON} />}
          />
        ) : (
          <div data-tour="buyers-grid">
            <Grid cols={2}>
              {rows.map((buyer, index) => (
                <BuyerCard
                  key={buyer.key}
                  buyer={buyer}
                  rise={((index % 4) + 1) as 1 | 2 | 3 | 4}
                  onMarkers={() => setOpen(buyer.key)}
                />
              ))}
            </Grid>
          </div>
        )}
      </PageFill>

      {open && <MarkerPanel buyerKey={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

function BuyerCard({
  buyer,
  onMarkers,
  rise,
}: {
  buyer: BuyerSummary;
  onMarkers: () => void;
  rise: 1 | 2 | 3 | 4;
}) {
  return (
    <Panel
      title={buyer.display_name}
      icon={<Icon.Buyers size={13} {...ICON} />}
      hint={buyer.bot_handle}
      rise={rise}
      className={cx(!buyer.active && "opacity-70")}
      actions={
        <>
          <Pill
            value={buyer.active ? "active" : "inactive"}
            kind="plain"
            dot
            tone={buyer.active ? "good" : "neutral"}
          />
          <Pill
            value={buyer.live_runs_enabled ? "live" : "dry only"}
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
          ? `Pinned to peer ${buyer.peer_id}${buyer.peer_pinned_at ? "" : " (never confirmed)"}`
          : "Not pinned to a peer id — it cannot be talked to safely until it is."
      }
    >
      <div className="grid grid-cols-2 gap-x-4">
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
            <code className="rounded bg-sunken px-1 font-mono text-[11px]">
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
                <span className="ml-1 text-[10.5px] text-faint">
                  <RelativeTime value={buyer.their_balance_at} />
                </span>
              )}
            </>
          ) : (
            <span className="text-faint">not read</span>
          )}
        </Row>
      </div>

      <div className="mt-2.5 flex flex-wrap gap-1">
        {buyer.requires_sign_out && (
          <Tag tone="warn">will not credit until the account is signed out</Tag>
        )}
        {buyer.requires_2fa_password && <Tag tone="warn">asks for the 2FA password</Tag>}
        {!buyer.supports_automated_settlement && <Tag tone="neutral">settles manually</Tag>}
      </div>

      {buyer.notes && (
        <p className="mt-2.5 line-clamp-4 whitespace-pre-line break-words text-[11px] leading-relaxed text-muted">
          {buyer.notes}
        </p>
      )}

      <Button size="sm" className="mt-2.5" onClick={onMarkers}>
        <Icon.Filter size={11} {...ICON} />
        Markers
      </Button>
    </Panel>
  );
}

function Tag({ tone, children }: { tone: "warn" | "neutral"; children: React.ReactNode }) {
  return (
    <span
      className={cx(
        "rounded px-1.5 py-0.5 text-[10.5px] font-medium",
        tone === "warn" ? "bg-warn-soft text-warn" : "bg-neutral-soft text-neutral",
      )}
    >
      {children}
    </span>
  );
}

/* ====================================================================== markers */

function MarkerPanel({ buyerKey, onClose }: { buyerKey: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();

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

  const columns: Column<MarkerRow>[] = [
    {
      key: "kind",
      header: "Kind",
      width: "112px",
      filter: "select",
      value: (row) => row.kind,
      render: (row) => (
        <Pill
          value={row.kind}
          kind="plain"
          tone={row.kind === "sold" ? "good" : row.kind === "duplicate" ? "info" : "neutral"}
        />
      ),
    },
    {
      key: "pattern",
      header: "Pattern",
      filter: "text",
      value: (row) => row.pattern,
      render: (row) => <span className="font-mono text-[11px]">{row.pattern}</span>,
    },
    {
      key: "match",
      header: "Match",
      width: "64px",
      value: (row) => (row.is_regex ? "regex" : "text"),
      render: (row) => (
        <span className="text-[11px] text-faint">{row.is_regex ? "regex" : "text"}</span>
      ),
    },
    {
      key: "source",
      header: "Source",
      width: "84px",
      filter: "select",
      value: (row) => row.source,
      render: (row) => <span className="text-[11px] text-faint">{row.source}</span>,
    },
  ];

  return (
    <Modal
      width="lg"
      title={`Markers — ${buyerKey}`}
      subtitle="Evaluation order is fixed: duplicate → blocked → needs 2FA → country full → failed → rejected → sold. A reply that matches nothing is unknown, and unknown never destroys anything."
      icon={<Icon.Filter size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="max-h-[240px] overflow-hidden rounded-[8px] border border-line">
        <DataTable
          rows={markers.data ?? []}
          columns={columns}
          getKey={(row) => row.id}
          loading={markers.isLoading}
          sl={false}
          controls={false}
          dense
          empty={
            <EmptyState
              title="No markers yet"
              hint="Every reply will classify as unknown — which is safe, and sells nothing."
              icon={<Icon.Filter size={16} {...ICON} />}
              compact
            />
          }
        />
      </div>

      <section className="mt-3 rounded-[8px] border border-line p-3">
        <h3 className="text-[12.5px] font-semibold text-ink">Add a marker</h3>
        <div className="mt-2 grid gap-2.5 sm:grid-cols-[144px_1fr_auto]">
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
          <div className="flex items-end pb-[2px]">
            <label className="inline-flex h-[28px] cursor-pointer items-center gap-1.5 text-[11.5px] text-muted">
              <Checkbox
                checked={isRegex}
                onChange={(next) => {
                  setIsRegex(next);
                  setDanger(null);
                }}
              />
              regex
            </label>
          </div>
        </div>

        <div className="mt-2.5 flex items-center gap-2">
          <Button loading={test.isPending} disabled={!pattern.trim()} onClick={() => test.mutate()}>
            <Icon.Secure size={12} {...ICON} />
            Test against every transcript
          </Button>
          <Button
            variant="primary"
            loading={save.isPending}
            disabled={!danger}
            onClick={() => save.mutate()}
            title={danger ? undefined : "Test it first — that is the point of the tester"}
          >
            <Icon.Check size={12} {...ICON} />
            Save
          </Button>
        </div>

        {danger && (
          <div
            className={cx(
              "mt-2.5 rounded-[8px] p-2.5",
              danger.is_dangerous ? "bg-bad-soft" : "bg-sunken",
            )}
          >
            <p
              className={cx(
                "flex items-start gap-1.5 text-[12px] leading-relaxed",
                danger.is_dangerous ? "font-medium text-bad" : "text-muted",
              )}
            >
              {danger.is_dangerous ? (
                <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
              ) : (
                <Icon.Check size={13} {...ICON} className="mt-px shrink-0 text-good" />
              )}
              {danger.is_dangerous
                ? `${danger.newly_destructive} past repl${danger.newly_destructive === 1 ? "y" : "ies"} would newly become a sale — those accounts would have been signed out.`
                : `Checked ${danger.total_checked} transcript(s); nothing would newly become a sale.`}
            </p>
            {danger.changed.length > 0 && (
              <ul className="mt-1.5 space-y-0.5 font-mono text-[11px] text-muted">
                {danger.changed.slice(0, 6).map((change) => (
                  <li key={change.offer_id as number} className="truncate">
                    #{String(change.offer_id)} {String(change.before)} → {String(change.after)}:{" "}
                    {String(change.excerpt)}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-1.5 text-[11px] text-muted">
              Saving turns live runs off for this buyer until a dry run is reviewed again.
            </p>
          </div>
        )}
      </section>
    </Modal>
  );
}
