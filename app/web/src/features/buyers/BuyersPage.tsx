/**
 * Buyers — configuration, profiles, and the marker tester.
 *
 * Professional buyer dashboard with guided add-buyer workflow,
 * real-time connection diagnostics, operational policy controls,
 * and safe ledger-protected deletion.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type BuyerCreateInput,
  type BuyerSummary,
  type BuyerTemplate,
  type MarkerRow,
  type MarkerTestResult,
} from "../../api/client";
import { STATE_WORD, accountName, effectiveDefault } from "../profile/accounts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  Drawer,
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
  Segmented,
  SkeletonText,
  cx,
  humanWindow,
  inputClass,
  problemOf,
  selectClass,
  useTicker,
} from "../../components/ui";
import { Stepper } from "../../components/stepper";
import { Tooltip } from "../../components/tooltip";
import { BuyerCard } from "./BuyerCard";
import { byReach, isKnownBot, presetsFor } from "./buyerWords";
import { invalidateBuyerEcosystem } from "./ecosystem";

const KINDS = ["sold", "duplicate", "failed", "rejected", "blocked", "needs_2fa", "country_full"];

export function BuyersPage() {
  useTicker(60_000);
  const queryClient = useQueryClient();

  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });

  // Dialog and drawer states
  const [markerBuyerKey, setMarkerBuyerKey] = useState<string | null>(null);
  const [detailsBuyer, setDetailsBuyer] = useState<BuyerSummary | null>(null);
  const [healthBuyer, setHealthBuyer] = useState<BuyerSummary | null>(null);
  const [editBuyer, setEditBuyer] = useState<BuyerSummary | null>(null);
  const [deleteBuyerCandidate, setDeleteBuyerCandidate] = useState<BuyerSummary | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);

  // Account filter
  const [pickedAccount, setPickedAccount] = useState<string | null>(null);
  const accounts = sellers.data ?? [];
  const defaultAccount = effectiveDefault(accounts);
  const fromAccount = pickedAccount ?? defaultAccount?.phone ?? "";
  const setFromAccount = setPickedAccount;

  const all = buyers.data ?? [];
  const { reached, others } = useMemo(
    () => byReach(buyers.data ?? [], fromAccount),
    [buyers.data, fromAccount],
  );
  const account = accounts.find((row) => row.phone === fromAccount);

  const cards = (list: BuyerSummary[]) => (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-2 2xl:grid-cols-3">
      {list.map((buyer) => (
        <BuyerCard
          key={buyer.key}
          buyer={buyer}
          selectedAccount={fromAccount}
          onMarkers={() => setMarkerBuyerKey(buyer.key)}
          onDetails={() => setDetailsBuyer(buyer)}
          onHealth={() => setHealthBuyer(buyer)}
          onEdit={() => setEditBuyer(buyer)}
          onDelete={() => setDeleteBuyerCandidate(buyer)}
        />
      ))}
    </div>
  );

  return (
    <Page>
      <PageHeader
        title="Buyers"
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="primary"
              onClick={() => setAddModalOpen(true)}
              data-tour="add-buyer-button"
            >
              <Icon.Plus size={13} {...ICON} />
              Add buyer
            </Button>
            <Button onClick={() => buyers.refetch()} loading={buyers.isFetching}>
              <Icon.Refresh size={12} {...ICON} />
              Refresh
            </Button>
          </div>
        }
        tools={
          accounts.length > 1 ? (
            <span className="w-[240px] shrink-0">
              <select
                className={selectClass}
                aria-label="Show the trading of"
                value={fromAccount}
                onChange={(event) => setFromAccount(event.target.value)}
              >
                {accounts.map((row) => (
                  <option key={row.phone} value={row.phone}>
                    {accountName(row)} · {STATE_WORD[row.state]}
                    {row.authorized && row.is_default ? " · default" : ""}
                  </option>
                ))}
                <option value="">Any account</option>
              </select>
            </span>
          ) : null
        }
      />

      <PageFill flush className="scroll-area flex-1 flex flex-col">
        {buyers.isLoading ? (
          <div className="p-3 sm:p-4">
            <Grid cols={2}>
              {[1, 2].map((index) => (
                <Panel key={index} title="Loading" loading skeleton={<SkeletonText lines={6} />}>
                  <span />
                </Panel>
              ))}
            </Grid>
          </div>
        ) : buyers.isError ? (
          <div className="p-3 sm:p-4">
            <Panel
              title="Could not load buyers"
              error={buyers.error}
              onRetry={() => buyers.refetch()}
            >
              <span />
            </Panel>
          </div>
        ) : all.length === 0 ? (
          <div className="p-3 sm:p-4">
            <EmptyState
              title="No buyers configured"
              hint="Add your first buyer bot"
              icon={<Icon.Buyers size={22} {...ICON} />}
              action={
                <Button variant="primary" onClick={() => setAddModalOpen(true)}>
                  <Icon.Plus size={13} {...ICON} />
                  Add buyer
                </Button>
              }
            />
          </div>
        ) : (
          <div data-tour="buyers-grid" className="flex flex-col flex-1 min-h-0">
            <div className="flex-1 space-y-3 p-3 sm:space-y-4 sm:p-4">
              {reached.length > 0 && cards(reached)}
              {others.length > 0 && (
                <section aria-labelledby="buyers-not-reached" className="space-y-3">
                  <div>
                    <h2 id="buyers-not-reached" className="text-sm font-medium text-ink">
                      Not reached through {account ? accountName(account) : "this account"}
                    </h2>
                    <p className="text-sm text-muted">
                      Open the bot in that Telegram account and press Start, then sync the account under Connects
                    </p>
                  </div>
                  {cards(others)}
                </section>
              )}
            </div>
          </div>
        )}
      </PageFill>

      {/* Guided Add Buyer Wizard */}
      {addModalOpen && (
        <AddBuyerModal
          buyers={all}
          onClose={() => setAddModalOpen(false)}
          onCreated={() => {
            invalidateBuyerEcosystem(queryClient);
            setAddModalOpen(false);
          }}
        />
      )}

      {/* Edit Buyer Configuration */}
      {editBuyer && (
        <EditBuyerModal
          buyer={editBuyer}
          onClose={() => setEditBuyer(null)}
          onSaved={() => {
            invalidateBuyerEcosystem(queryClient);
            setEditBuyer(null);
          }}
        />
      )}

      {/* Live Health Diagnostics */}
      {healthBuyer && (
        <HealthCheckModal buyer={healthBuyer} onClose={() => setHealthBuyer(null)} />
      )}

      {/* Technical Details & Prose Notes Drawer */}
      {detailsBuyer && (
        <BuyerDetailsDrawer buyer={detailsBuyer} onClose={() => setDetailsBuyer(null)} />
      )}

      {/* Delete / Deactivate Guard Dialog */}
      {deleteBuyerCandidate && (
        <DeleteBuyerDialog
          buyer={deleteBuyerCandidate}
          onClose={() => setDeleteBuyerCandidate(null)}
          onDeleted={() => {
            invalidateBuyerEcosystem(queryClient);
            setDeleteBuyerCandidate(null);
          }}
        />
      )}

      {/* Markers Panel & Safe Tester */}
      {markerBuyerKey && (
        <MarkerPanel buyerKey={markerBuyerKey} onClose={() => setMarkerBuyerKey(null)} />
      )}
    </Page>
  );
}

// ======================================================================
// AddBuyerModal Component (Guided 4-Step Wizard)
// ======================================================================

function AddBuyerModal({
  buyers,
  onClose,
  onCreated,
}: {
  buyers: BuyerSummary[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const toast = useToast();
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);

  const templatesQuery = useQuery({
    queryKey: ["buyerTemplates"],
    queryFn: () => api.buyerTemplates(),
  });

  const [form, setForm] = useState<BuyerCreateInput>({
    key: "",
    display_name: "",
    bot_handle: "",
    short_name: "",
    transport: "bot_chat",
    template_key: "tglion",
    requires_sign_out: true,
    requires_2fa_password: false,
    verification_seconds: null,
    channel: "",
    notes: "",
    active: true,
  });

  const createMutation = useMutation({
    mutationFn: () => api.createBuyer(form),
    onSuccess: (created) => {
      toast.success("Buyer added", `Added ${created.display_name} (${created.bot_handle}).`);
      onCreated();
    },
    onError: (err) => {
      toast.error("Could not create buyer", problemOf(err)?.detail);
    },
  });

  const templates = templatesQuery.data ?? [];

  // Only the names: the server knows these bots by their handle and sets them up itself.
  const presets = presetsFor(buyers);
  const known = isKnownBot(form.bot_handle);

  const selectTemplate = (tmpl: BuyerTemplate) => {
    setForm((prev) => ({
      ...prev,
      template_key: tmpl.key,
      transport: tmpl.transport as "bot_chat" | "mini_app",
      requires_sign_out: tmpl.requires_sign_out,
      verification_seconds: tmpl.verification_seconds,
    }));
    setStep(2);
  };

  const handleNext = () => {
    if (step === 2) {
      if (!form.key.trim() || !form.display_name.trim() || !form.bot_handle.trim()) {
        toast.error("Missing fields", "Key, display name and bot handle are required");
        return;
      }
      setStep(known ? 4 : 3);
    } else if (step === 3) {
      setStep(4);
    }
  };

  return (
    <Modal
      width="lg"
      title="Add buyer"
      icon={<Icon.Plus size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <div className="flex items-center justify-between w-full">
          <div>
            {step > 1 && (
              <Button
                variant="ghost"
                onClick={() => setStep((s) => (known && s === 4 ? 2 : s - 1) as 1 | 2 | 3 | 4)}
                disabled={createMutation.isPending}
              >
                <Icon.ChevronLeft size={12} {...ICON} />
                Back
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onClose} disabled={createMutation.isPending}>
              Cancel
            </Button>
            {step < 4 ? (
              <Button variant="primary" onClick={handleNext}>
                Next
                <Icon.ChevronRight size={12} {...ICON} />
              </Button>
            ) : (
              <Button
                variant="primary"
                onClick={() => createMutation.mutate()}
                loading={createMutation.isPending}
              >
                Add buyer
              </Button>
            )}
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        <Stepper
          steps={[{ label: "Template" }, { label: "Identity" }, { label: "Policies" }, { label: "Review" }]}
          current={step - 1}
        />
        {/* Step 1: Select Template */}
        {step === 1 && (
          <div className="space-y-3">
            {presets.length > 0 && (
              <div>
                <p className="mb-2 text-sm font-medium text-muted">Known bots that are not in the list</p>
                <div className="grid grid-cols-3 gap-2">
                  {presets.map((preset) => (
                    <button
                      key={preset.key}
                      type="button"
                      onClick={() => {
                        setForm((prev) => ({ ...prev, ...preset }));
                        setStep(2);
                      }}
                      className="press motion-fast flex flex-col items-start rounded-control border border-line bg-surface p-2.5 text-left hover:border-accent hover:bg-accent-soft"
                    >
                      <span className="font-semibold text-xs text-ink">{preset.display_name}</span>
                      <span className="mt-0.5 font-mono text-2xs text-muted">{preset.bot_handle}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className={cx(presets.length > 0 && "border-t border-line pt-2")}>
              <p className="text-sm font-medium text-muted">Every protocol</p>
              <div className="grid gap-2 mt-2">
                {templates.map((tmpl) => (
                  <button
                    type="button"
                    key={tmpl.key}
                    onClick={() => selectTemplate(tmpl)}
                    aria-pressed={form.template_key === tmpl.key}
                    className={cx(
                      "press motion-fast flex w-full items-center justify-between rounded-control border p-3 text-left",
                      form.template_key === tmpl.key
                        ? "border-accent bg-accent-soft"
                        : "border-line bg-surface hover:border-line-strong hover:bg-sunken",
                    )}
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-sm text-ink">{tmpl.name}</span>
                        <span className="rounded-sm bg-sunken px-1.5 py-px text-2xs text-muted">
                          {tmpl.transport}
                        </span>
                      </div>
                      <p className="text-xs text-muted mt-0.5">{tmpl.description}</p>
                    </div>
                    <Icon.ChevronRight size={14} className="text-faint shrink-0" {...ICON} />
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Step 2: Identity & Telegram Details */}
        {step === 2 && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Buyer Identifier (Slug Key)" hint="Lowercase identifier, e.g. tg_cheetah">
                <input
                  className={inputClass}
                  placeholder="e.g. tg_cheetah"
                  value={form.key}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      key: e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, ""),
                    })
                  }
                  required
                />
              </Field>

              <Field label="Display Name" hint="Full readable name">
                <input
                  className={inputClass}
                  placeholder="e.g. TG Cheetah API"
                  value={form.display_name}
                  onChange={(e) => setForm({ ...form, display_name: e.target.value })}
                  required
                />
              </Field>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Telegram Bot Handle" hint="Must include @ prefix">
                <input
                  className={inputClass}
                  placeholder="@BotHandle"
                  value={form.bot_handle}
                  onChange={(e) => {
                    let val = e.target.value.trim();
                    if (val && !val.startsWith("@")) val = `@${val}`;
                    setForm({ ...form, bot_handle: val });
                  }}
                  required
                />
              </Field>

              <Field label="Short Name (Optional)" hint="For narrow tables (max 40 chars)">
                <input
                  className={inputClass}
                  placeholder="e.g. Cheetah"
                  maxLength={40}
                  value={form.short_name ?? ""}
                  onChange={(e) => setForm({ ...form, short_name: e.target.value })}
                />
              </Field>
            </div>

            <Field label="Price Channel / Feed Handle (Optional)" hint="e.g. @cheetah_announcements">
              <input
                className={inputClass}
                placeholder="@channel_handle"
                value={form.channel ?? ""}
                onChange={(e) => setForm({ ...form, channel: e.target.value })}
              />
            </Field>
          </div>
        )}

        {/* Step 3: Operational Policies */}
        {step === 3 && (
          <div className="space-y-3.5">
            <Field label="Verification Window" hint="How long buyer has to credit the account">
              <Segmented
                size="sm"
                ariaLabel="Verification window"
                value={String(form.verification_seconds ?? 0)}
                onChange={(next) => setForm({ ...form, verification_seconds: next === "0" ? null : Number(next) })}
                options={[
                  { value: "0", label: "Not said" },
                  ...[3600, 21600, form.verification_seconds ?? 0]
                    // The template's own window beside the two common ones: 18 hours for TG-LioN's.
                    .filter((seconds, index, list) => seconds > 0 && list.indexOf(seconds) === index)
                    .map((seconds) => ({ value: String(seconds), label: humanWindow(seconds) })),
                ]}
              />
            </Field>

            <div className="space-y-2 rounded-control border border-line bg-sunken p-3">
              <Checkbox
                checked={Boolean(form.requires_sign_out)}
                onChange={(checked) => setForm({ ...form, requires_sign_out: checked })}
                label="Requires a sign-out before it pays"
              />

              <Checkbox
                checked={Boolean(form.requires_2fa_password)}
                onChange={(checked) => setForm({ ...form, requires_2fa_password: checked })}
                label="Asks for the 2FA password at hand-over"
              />
            </div>

            <Field label="Notes">
              <textarea
                className={cx(inputClass, "h-20 text-xs leading-relaxed resize-none")}
                placeholder="Anything about this buyer's payout or flow"
                value={form.notes ?? ""}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
              />
            </Field>

            <Callout tone="info">Live runs start off; turn them on from the card</Callout>
          </div>
        )}

        {/* Step 4: Review & Deploy */}
        {step === 4 && (
          <div className="space-y-3">
            <div className="space-y-2.5 rounded-control border border-line bg-sunken p-3.5">
              <div className="flex items-center justify-between pb-2 border-b border-line">
                <div>
                  <h4 className="font-semibold text-sm text-ink">{form.display_name}</h4>
                  <span className="font-mono text-xs text-muted">{form.bot_handle}</span>
                </div>
                <Pill value="new" kind="plain" tone="accent" />
              </div>

              <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                <div>
                  <span className="text-faint">System Key:</span>{" "}
                  <span className="font-mono text-ink">{form.key}</span>
                </div>
                <div>
                  <span className="text-faint">Short Name:</span>{" "}
                  <span className="text-ink">{form.short_name || "None"}</span>
                </div>
                {known ? (
                  <p className="col-span-2 text-muted">
                    The app knows this bot: its script, its waiting time and its sign-out are set for it. Change them
                    later under Configure.
                  </p>
                ) : (
                  <>
                    <div>
                      <span className="text-faint">Transport:</span>{" "}
                      <span className="text-ink">{form.transport}</span>
                    </div>
                    <div>
                      <span className="text-faint">Template:</span>{" "}
                      <span className="text-ink">{form.template_key}</span>
                    </div>
                    <div>
                      <span className="text-faint">Sign-out required:</span>{" "}
                      <span className="text-ink">{form.requires_sign_out ? "Yes" : "No"}</span>
                    </div>
                    <div>
                      <span className="text-faint">Verification:</span>{" "}
                      <span className="text-ink">
                        {form.verification_seconds ? humanWindow(form.verification_seconds) : "Not said"}
                      </span>
                    </div>
                  </>
                )}
              </div>

              {form.channel && (
                <div className="text-xs pt-1 border-t border-line">
                  <span className="text-faint">Price Feed:</span>{" "}
                  <span className="font-mono text-ink">{form.channel}</span>
                </div>
              )}
            </div>

            <p className="text-xs text-muted">
              {known ? "Its markers are added with it" : "The template's markers are added with it"}
            </p>
          </div>
        )}
      </div>
    </Modal>
  );
}

// ======================================================================
// EditBuyerModal Component
// ======================================================================

function EditBuyerModal({
  buyer,
  onClose,
  onSaved,
}: {
  buyer: BuyerSummary;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState({
    display_name: buyer.display_name,
    bot_handle: buyer.bot_handle,
    short_name: buyer.short_name ?? "",
    verification_seconds: buyer.verification_seconds,
    requires_sign_out: buyer.requires_sign_out,
    requires_2fa_password: buyer.requires_2fa_password,
    notes: buyer.notes ?? "",
  });

  const saveMutation = useMutation({
    mutationFn: () =>
      api.patchBuyer(buyer.key, {
        display_name: form.display_name.trim(),
        bot_handle: form.bot_handle.trim(),
        short_name: form.short_name.trim(),
        verification_seconds: form.verification_seconds,
        requires_sign_out: form.requires_sign_out,
        requires_2fa_password: form.requires_2fa_password,
        notes: form.notes,
      }),
    onSuccess: () => {
      toast.success("Buyer saved", `Saved changes to ${form.display_name}.`);
      onSaved();
    },
    onError: (err) => toast.error("Could not update buyer", problemOf(err)?.detail),
  });

  return (
    <Modal
      width="md"
      title={`Configure ${buyer.display_name}`}
      subtitle={`Editing buyer profile: ${buyer.key}`}
      icon={<Icon.SlidersHorizontal size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <div className="flex items-center justify-end gap-2 w-full">
          <Button variant="ghost" onClick={onClose} disabled={saveMutation.isPending}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => saveMutation.mutate()}
            loading={saveMutation.isPending}
          >
            Save Changes
          </Button>
        </div>
      }
    >
      <div className="space-y-3">
        <Field label="Display Name">
          <input
            className={inputClass}
            value={form.display_name}
            onChange={(e) => setForm({ ...form, display_name: e.target.value })}
            required
          />
        </Field>

        <Field label="Bot Handle">
          <input
            className={inputClass}
            value={form.bot_handle}
            onChange={(e) => setForm({ ...form, bot_handle: e.target.value })}
            required
          />
        </Field>

        <Field label="Short Name (Inventory column)">
          <input
            className={inputClass}
            maxLength={40}
            placeholder={form.display_name}
            value={form.short_name}
            onChange={(e) => setForm({ ...form, short_name: e.target.value })}
          />
        </Field>

        <div className="space-y-2 rounded-panel border border-line bg-sunken p-3">
          <Checkbox
            checked={form.requires_sign_out}
            onChange={(checked) => setForm({ ...form, requires_sign_out: checked })}
            label="Requires Telegram Session Sign-Out"
            description="The bot refuses credit while an active seller session remains connected."
          />

          <Checkbox
            checked={form.requires_2fa_password}
            onChange={(checked) => setForm({ ...form, requires_2fa_password: checked })}
            label="Requires 2FA Cloud Password"
            description="The bot asks for cloud password during authentication."
          />
        </div>

        <Field label="Integration Notes">
          <textarea
            className={cx(inputClass, "h-24 text-xs leading-relaxed resize-none")}
            value={form.notes}
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
          />
        </Field>
      </div>
    </Modal>
  );
}

// ======================================================================
// HealthCheckModal Component (Real-Time Diagnostics)
// ======================================================================

function HealthCheckModal({
  buyer,
  onClose,
}: {
  buyer: BuyerSummary;
  onClose: () => void;
}) {
  const healthQuery = useQuery({
    queryKey: ["buyerHealth", buyer.key],
    queryFn: () => api.checkBuyerHealth(buyer.key),
    refetchInterval: 15_000,
  });

  const data = healthQuery.data;

  return (
    <Modal
      width="md"
      title={`Health & Connection Diagnostics: ${buyer.display_name}`}
      subtitle={`Checking live MTProto routes and message freshness for ${buyer.bot_handle}`}
      icon={<Icon.Activity size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="space-y-3.5">
        {healthQuery.isLoading ? (
          <div className="p-4 text-center">
            <SkeletonText lines={4} />
          </div>
        ) : healthQuery.isError ? (
          <Callout tone="bad" icon={<Icon.Alert size={14} {...ICON} />}>
            Could not retrieve diagnostic status for {buyer.display_name}.
          </Callout>
        ) : (
          data && (
            <>
              {/* Verdict banner */}
              <div
                className={cx(
                  "p-3 rounded-panel border flex items-start gap-2.5",
                  data.status === "healthy"
                    ? "bg-good-soft border-good-line text-good"
                    : data.status === "unpinned"
                    ? "bg-warn-soft border-warn-line text-warn"
                    : "bg-bad-soft border-bad-line text-bad",
                )}
              >
                {data.status === "healthy" ? (
                  <Icon.Ok size={16} className="shrink-0 mt-0.5" {...ICON} />
                ) : (
                  <Icon.Alert size={16} className="shrink-0 mt-0.5" {...ICON} />
                )}
                <div>
                  <h4 className="font-semibold text-xs capitalize">{data.status} Status</h4>
                  <p className="text-xs mt-0.5 leading-relaxed">{data.message}</p>
                </div>
              </div>

              {/* Diagnostic detail tiles */}
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-panel border border-line bg-sunken p-2.5">
                  <span className="text-xs text-muted">Pinned peer</span>
                  <div className="mt-1 font-mono font-semibold text-ink">
                    {data.peer_id ? `#${data.peer_id}` : "Not Pinned"}
                  </div>
                  <div className="text-2xs text-muted mt-0.5">
                    {data.peer_pinned_at ? (
                      <>Confirmed <RelativeTime value={data.peer_pinned_at} /></>
                    ) : (
                      "Unconfirmed peer"
                    )}
                  </div>
                </div>

                <div className="rounded-panel border border-line bg-sunken p-2.5">
                  <span className="text-xs text-muted">Reachable through</span>
                  <div className="mt-1 font-semibold text-ink">
                    {data.reachable_accounts_count} account(s)
                  </div>
                  <div className="text-2xs text-muted mt-0.5">
                    {data.reachable_accounts_count > 0 ? "Route proven" : "No open chat in list"}
                  </div>
                </div>

                <div className="rounded-panel border border-line bg-sunken p-2.5">
                  <span className="text-xs text-muted">Last bot message</span>
                  <div className="mt-1 font-semibold text-ink">
                    {data.last_message_at ? <RelativeTime value={data.last_message_at} /> : "None on record"}
                  </div>
                </div>

                <div className="rounded-panel border border-line bg-sunken p-2.5">
                  <span className="text-xs text-muted">Last price sync</span>
                  <div className="mt-1 font-semibold text-ink">
                    {data.last_price_update_at ? <RelativeTime value={data.last_price_update_at} /> : "None read yet"}
                  </div>
                </div>
              </div>

              {data.reachable_accounts.length > 0 && (
                <div className="rounded-panel border border-line p-2.5">
                  <span className="text-xs font-medium text-muted">
                    Reachable Through Connected Seller Phones
                  </span>
                  <div className="flex flex-wrap gap-1.5 mt-1.5">
                    {data.reachable_accounts.map((phone) => (
                      <span
                        key={phone}
                        className="rounded bg-sunken px-2 py-0.5 font-mono text-2xs text-ink border border-line"
                      >
                        {phone}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </>
          )
        )}
      </div>
    </Modal>
  );
}

// ======================================================================
// BuyerDetailsDrawer Component
// ======================================================================

function BuyerDetailsDrawer({
  buyer,
  onClose,
}: {
  buyer: BuyerSummary;
  onClose: () => void;
}) {
  return (
    <Drawer width="md" title={buyer.display_name} subtitle="Details" icon={<Icon.Info {...ICON} />} onClose={onClose}>
      <div className="space-y-4">
        {/* Full Integration Prose Notes */}
        <div>
          <h4 className="mb-1.5 text-sm font-medium text-muted">
            Notes
          </h4>
          <div className="rounded-panel border border-line bg-sunken p-3 max-h-48 overflow-y-auto">
            {buyer.notes ? (
              <p className="whitespace-pre-line text-xs leading-relaxed text-ink select-text">
                {buyer.notes}
              </p>
            ) : (
              <p className="text-xs text-faint">No notes</p>
            )}
          </div>
        </div>

        {/* Pinned Peer Identity Management */}
        <div>
          <h4 className="mb-1.5 text-sm font-medium text-muted">
            Peer Identity Guard
          </h4>
          <div className="rounded-panel border border-line p-3 bg-surface">
            <PinnedPeer buyer={buyer} />
          </div>
        </div>

        {/* Command Dictionary */}
        <div>
          <h4 className="mb-1.5 text-sm font-medium text-muted">
            Registered Bot Commands
          </h4>
          <div className="rounded-panel border border-line p-2.5 bg-sunken">
            {Object.keys(buyer.commands ?? {}).length > 0 ? (
              <div className="grid grid-cols-3 gap-2">
                {Object.entries(buyer.commands).map(([action, cmd]) => (
                  <div key={action} className="text-xs">
                    <span className="text-faint capitalize">{action}:</span>{" "}
                    <code className="font-mono text-ink rounded bg-surface px-1 py-0.5 border border-line">
                      {cmd}
                    </code>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-faint">No specific commands registered.</p>
            )}
          </div>
        </div>

        {/* All-time Accounting Breakdown */}
        <div>
          <h4 className="mb-1.5 text-sm font-medium text-muted">
            Lifetime Accounting Ledger
          </h4>
          <div className="grid grid-cols-3 gap-2 text-xs">
            <div className="rounded-panel border border-line p-2.5 bg-sunken">
              <span className="text-faint">Total Sales:</span>{" "}
              <span className="font-semibold text-ink tabular-nums">{buyer.sales_count}</span>
            </div>
            <div className="rounded-panel border border-line p-2.5 bg-sunken">
              <span className="text-faint">Total Revenue:</span>{" "}
              <span className="font-semibold text-ink tabular-nums">{buyer.revenue_display}</span>
            </div>
            <div className="rounded-panel border border-line p-2.5 bg-sunken">
              <span className="text-faint">By Current App:</span>{" "}
              <span className="font-semibold text-ink tabular-nums">{buyer.sales_count_here}</span>
            </div>
          </div>
        </div>
      </div>
    </Drawer>
  );
}

// ======================================================================
// DeleteBuyerDialog Component (Ledger Protection Guard)
// ======================================================================

function DeleteBuyerDialog({
  buyer,
  onClose,
  onDeleted,
}: {
  buyer: BuyerSummary;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();

  const hasLedgers = buyer.sales_count > 0 || buyer.offers_count > 0;

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteBuyer(buyer.key),
    onSuccess: () => {
      toast.success("Buyer deleted", `Deleted ${buyer.display_name} configuration.`);
      onDeleted();
    },
    onError: (err) => toast.error("Could not delete", problemOf(err)?.detail),
  });

  const deactivateMutation = useMutation({
    mutationFn: () => api.patchBuyer(buyer.key, { active: false }),
    onSuccess: () => {
      invalidateBuyerEcosystem(queryClient);
      toast.success("Buyer deactivated", `${buyer.display_name} is now inactive.`);
      onClose();
    },
    onError: (err) => toast.error("Could not deactivate", problemOf(err)?.detail),
  });

  if (hasLedgers) {
    return (
      <Modal
        width="md"
        title={`Cannot Delete ${buyer.display_name}`}
        icon={<Icon.Alert size={16} {...ICON} />}
        onClose={onClose}
        tone="danger"
        footer={
          <div className="flex items-center justify-end gap-2 w-full">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            {buyer.active && (
              <Button
                variant="primary"
                onClick={() => deactivateMutation.mutate()}
                loading={deactivateMutation.isPending}
              >
                Deactivate Buyer Instead
              </Button>
            )}
          </div>
        }
      >
        <div className="space-y-3 text-xs leading-relaxed">
          <Callout tone="warn" icon={<Icon.Alert size={14} {...ICON} />}>
            Financial Records Guarded: This buyer has {buyer.sales_count} sale(s) and{" "}
            {buyer.offers_count} offer(s) on the permanent accounting ledger.
          </Callout>
          <p className="text-muted">
            Under database foreign-key constraints, deleting a buyer that holds historical sales
            would corrupt audit history and financial reporting.
          </p>
          <p className="text-ink font-medium">
            To stop this buyer from participating in any automated or manual runs, simply deactivate
            the buyer instead.
          </p>
        </div>
      </Modal>
    );
  }

  return (
    <ConfirmDialog
      tone="danger"
      title={`Delete ${buyer.display_name}?`}
      confirmLabel="Permanently Delete Buyer"
      phrase={buyer.key}
      loading={deleteMutation.isPending}
      onCancel={onClose}
      onConfirm={() => deleteMutation.mutate()}
      body={
        <div className="space-y-2 text-xs leading-relaxed text-muted">
          <p>
            Are you sure you want to permanently delete{" "}
            <span className="font-semibold text-ink">{buyer.display_name}</span>?
          </p>
          <p>
            This buyer has 0 sales and offers on record. Its configuration and seeded regex markers
            will be removed completely.
          </p>
        </div>
      }
    />
  );
}

// ======================================================================
// MarkerPanel Component (Rules & Safe Tester)
// ======================================================================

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
        "Kept for past verdicts; live runs are off until a dry run is reviewed",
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
      render: (row) => <span className="font-mono text-xs">{row.pattern}</span>,
    },
    {
      key: "match",
      header: "Match",
      width: "64px",
      value: (row) => (row.is_regex ? "regex" : "text"),
      render: (row) => (
        <span className="text-xs text-faint">{row.is_regex ? "regex" : "text"}</span>
      ),
    },
    {
      key: "source",
      header: "Source",
      width: "84px",
      filter: "select",
      value: (row) => row.source,
      render: (row) => <span className="text-xs text-faint">{row.source}</span>,
    },
    {
      key: "retire",
      header: "",
      width: "78px",
      render: (row) =>
        row.retired_at ? (
          <span className="text-xs text-faint">retired</span>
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
      subtitle="Evaluation order: duplicate → blocked → needs 2FA → country full → failed → rejected → sold."
      icon={<Icon.Filter size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="max-h-[240px] overflow-hidden rounded-control border border-line">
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
              hint="Every reply will classify as unknown — safe, and sells nothing."
              icon={<Icon.Filter size={16} {...ICON} />}
              compact
            />
          }
        />
      </div>

      <section className="mt-3 rounded-control border border-line p-3">
        <h3 className="text-base font-semibold text-ink">Add a marker</h3>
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
              className={cx(inputClass, "font-mono text-xs")}
              value={pattern}
              onChange={(event) => {
                setPattern(event.target.value);
                setDanger(null);
              }}
            />
          </Field>
          <div className="flex items-end gap-2">
            <Checkbox checked={isRegex} onChange={setIsRegex} label="Regex" />
            <Button
              size="sm"
              loading={test.isPending}
              disabled={!pattern.trim()}
              onClick={() => test.mutate()}
            >
              Test
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={save.isPending}
              disabled={!pattern.trim() || !danger}
              onClick={() => save.mutate()}
            >
              Save
            </Button>
          </div>
        </div>

        {danger && (
          <div className="mt-3 rounded border border-line p-2 text-xs">
            {danger.is_dangerous ? (
              <span className="text-bad font-semibold">
                ⚠️ Danger: this marker would alter {danger.newly_destructive} past outcomes.
              </span>
            ) : (
              <span className="text-good font-medium">
                ✓ Safe: matches {danger.total_checked} stored messages with 0 dangerous flips ({danger.changed.length} changed).
              </span>
            )}
          </div>
        )}
      </section>

      {retiring && (
        <ConfirmDialog
          tone="danger"
          title={`Retire marker ${retiring.pattern}?`}
          confirmLabel="Retire Marker"
          loading={retire.isPending}
          onCancel={() => setRetiring(null)}
          onConfirm={() => {
            retire.mutate(retiring.id);
            setRetiring(null);
          }}
          body="Retiring a marker preserves past transaction tracing while turning off live runs until re-tested."
        />
      )}
    </Modal>
  );
}

// ======================================================================
// PinnedPeer
// ======================================================================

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
          aria-label={`Peer id for ${buyer.display_name}`}
          className={cx(inputClass, "h-[24px] w-[150px] font-mono text-xs")}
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
    <span className="flex items-center gap-1.5 text-xs text-muted">
      {buyer.peer_id ? (
        <>
          Pinned to Telegram Peer <span className="font-mono font-medium text-ink">#{buyer.peer_id}</span>
          {!buyer.peer_pinned_at && <span className="text-warn">(unconfirmed)</span>}
        </>
      ) : (
        <span className="text-warn font-medium">
          Not pinned to a peer ID — messages cannot be sent safely until pinned.
        </span>
      )}
      <Tooltip tip="Only after confirming out of band. A handle that resolves elsewhere may be credential theft.">
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="text-2xs text-accent underline-offset-2 hover:underline ml-1"
        >
          change
        </button>
      </Tooltip>
    </span>
  );
}
