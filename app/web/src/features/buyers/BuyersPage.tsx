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
  ConfirmDialog,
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
          <LiveRunsSwitch buyer={buyer} />
        </>
      }
      footer={<PinnedPeer buyer={buyer} />}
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
  const [retiring, setRetiring] = useState<MarkerRow | null>(null);

  const markers = useQuery({
    queryKey: ["markers", buyerKey],
    queryFn: () => api.markers(buyerKey),
  });

  const test = useMutation({
    // The result is tagged with the pattern it was for. Editing the pattern clears the
    // danger report — but an in-flight test for the *previous* pattern would then land and
    // set it again, re-enabling Save for something that had never been tested. This is the
    // mechanism guarding sign-out classification, so a stale pass is the wrong kind of bug.
    mutationFn: async () => {
      const asked = { kind, pattern, is_regex: isRegex };
      return { asked, result: await api.testMarker(buyerKey, asked) };
    },
    onSuccess: ({ asked, result }) => {
      if (asked.pattern === pattern && asked.kind === kind && asked.is_regex === isRegex) {
        setDanger(result);
      }
    },
    onError: (error) => toast.error("Could not test that", problemOf(error)?.detail),
  });

  const retire = useMutation({
    mutationFn: (id: number) => api.retireMarker(buyerKey, id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["markers", buyerKey] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Marker retired",
        "It is kept, not deleted, so past verdicts stay traceable. Live runs are off until a dry run is reviewed.",
      );
    },
    onError: (error) => toast.error("Could not retire that", problemOf(error)?.detail),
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
    {
      key: "retire",
      header: "",
      width: "78px",
      pin: "right",
      render: (row) =>
        row.retired_at ? (
          <span className="text-[11px] text-faint">retired</span>
        ) : (
          <Button
            size="sm"
            variant="ghost"
            loading={retire.isPending && retire.variables === row.id}
            onClick={() => setRetiring(row)}
          >
            Retire
          </Button>
        ),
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

      {retiring && (
        <ConfirmDialog
          tone="danger"
          title={`Retire this ${retiring.kind} marker?`}
          confirmLabel="Retire it"
          loading={retire.isPending}
          onCancel={() => setRetiring(null)}
          onConfirm={() => {
            retire.mutate(retiring.id);
            setRetiring(null);
          }}
          body={
            <div className="space-y-2 text-[12.5px] leading-relaxed">
              <p className="font-mono text-[11.5px] text-ink">{retiring.pattern}</p>
              <p className="text-muted">
                It is retired, not deleted, so every past verdict can still be traced to the
                rules that produced it (**N4**). Replies it used to match will classify as{" "}
                <span className="font-medium text-ink">unknown</span> from now on — which
                changes nothing and asks a person.
              </p>
              <p className="text-muted">
                Live runs for {buyerKey} turn off until a dry run is reviewed again.
              </p>
            </div>
          }
        />
      )}
    </Modal>
  );
}


/**
 * The switch that decides whether a run may sign accounts out.
 *
 * `live_runs_enabled` had no setter anywhere: the service function existed, no route called
 * it, and every other write set it to `False` (the seed, a marker edit, attaching a buyer).
 * It could only go False → False, so the whole automated selling path was unreachable —
 * three separate places refused a live run without it, and the Getting-Started step "Turn
 * live runs on" pointed at this page, which could only display it.
 *
 * Turning it **on** is the direction that costs something, so that is the direction that
 * asks. Turning it off is always safe and takes effect immediately.
 */
function LiveRunsSwitch({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);

  const set = useMutation({
    mutationFn: (enabled: boolean) => api.patchBuyer(buyer.key, { live_runs_enabled: enabled }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      toast.success(
        updated.live_runs_enabled ? "Live runs are on" : "Live runs are off",
        updated.live_runs_enabled
          ? `${buyer.display_name} runs can now sign accounts out. Safe mode still has to be off as well.`
          : `Runs against ${buyer.display_name} destroy nothing.`,
      );
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });

  return (
    <>
      <button
        type="button"
        disabled={set.isPending || !buyer.active}
        onClick={() => (buyer.live_runs_enabled ? set.mutate(false) : setConfirming(true))}
        title={
          buyer.active
            ? buyer.live_runs_enabled
              ? "This buyer can sign accounts out. Click to turn it off."
              : "Runs against this buyer destroy nothing. Click to allow live runs."
            : "An inactive buyer cannot have live runs."
        }
        className={cx(
          "rounded-full px-2 py-0.5 text-[10.5px] font-medium ring-1 transition-colors",
          buyer.live_runs_enabled
            ? "bg-warn-soft text-warn ring-warn-line"
            : "bg-sunken text-muted ring-line",
          !buyer.active && "cursor-not-allowed opacity-60",
        )}
      >
        {buyer.live_runs_enabled ? "live" : "dry only"}
      </button>

      {confirming && (
        <ConfirmDialog
          tone="danger"
          title={`Allow live runs to ${buyer.display_name}?`}
          confirmLabel="Allow live runs"
          phrase={buyer.display_name}
          loading={set.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            set.mutate(true);
          }}
          body={
            <div className="space-y-2 text-[12.5px] leading-relaxed">
              <p>
                A live run to {buyer.display_name} hands each account over and then{" "}
                <span className="text-bad">signs it out, deleting its session file
                permanently.</span>
              </p>
              <p className="text-muted">
                Do this only after a dry run whose transcripts you have read. Safe mode must
                also be off before a live run will start, and any marker or dialogue change
                turns this back off (**C1**).
              </p>
            </div>
          }
        />
      )}
    </>
  );
}


/**
 * The pinned peer id, and the deliberate act of changing it.
 *
 * A buyer is identified by its resolved id, never its handle (**B13**, **N1**): a deleted
 * bot's `@handle` can be re-registered by anyone, and this system hands login codes to
 * whatever answers. OPERATIONS §3 has a playbook entry for a handle that starts resolving
 * somewhere new — *"do not re-pin without checking. Confirm out of band, then re-pin
 * deliberately"* — and there was no way to re-pin at all.
 */
function PinnedPeer({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(String(buyer.peer_id ?? ""));

  const pin = useMutation({
    mutationFn: () => api.pinPeer(buyer.key, Number(value)),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      setEditing(false);
      toast.success("Peer pinned", `${updated.display_name} is now peer ${updated.peer_id}.`);
    },
    onError: (error) => toast.error("Could not pin that", problemOf(error)?.detail),
  });

  if (editing) {
    return (
      <span className="flex items-center gap-1.5">
        <input
          className={cx(inputClass, "h-[24px] w-[150px] font-mono text-[11px]")}
          value={value}
          autoFocus
          inputMode="numeric"
          onChange={(event) => setValue(event.target.value.replace(/[^0-9]/g, ""))}
        />
        <Button
          size="sm"
          loading={pin.isPending}
          disabled={!value || value === String(buyer.peer_id)}
          onClick={() => pin.mutate()}
        >
          Pin
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
          Cancel
        </Button>
      </span>
    );
  }

  return (
    <span className="flex items-center gap-1.5">
      {buyer.peer_id ? (
        <>
          Pinned to peer <span className="font-mono">{buyer.peer_id}</span>
          {!buyer.peer_pinned_at && <span className="text-warn">(never confirmed)</span>}
        </>
      ) : (
        <span className="text-warn">
          Not pinned to a peer id — it cannot be talked to safely until it is.
        </span>
      )}
      <button
        type="button"
        onClick={() => setEditing(true)}
        title="Only after confirming out of band. A handle that resolves somewhere new may be a theft in progress."
        className="text-[11px] text-accent underline-offset-2 hover:underline"
      >
        change
      </button>
    </span>
  );
}
