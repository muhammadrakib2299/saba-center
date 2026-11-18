/**
 * One sale, opened: the buyer's own words for it, and the way to correct it.
 *
 * Both halves were on the server with no screen (5c-3). `GET /sales/{id}/receipt` is the
 * exchange a sale was made in — what was offered, what the buyer answered, the line of the
 * price list it was priced from — and it is the evidence a disagreement with a buyer is settled
 * by. `POST /sales/{id}/adjust` is how a sale is corrected (**B19**): a signed row beside it,
 * never an edit, so the ledger keeps what the buyer said *and* what turned out to be true. The
 * permission *Adjust sales* has always promised "verify, unverify and correct"; the third had
 * no button.
 *
 * The words are drawn as text, with numbers masked the way the run console masks them.
 *
 * **Mark refused** (D142, the owner, 2026-11-18): a sale still waiting — inside its window, past
 * it, or blocked — that the buyer will not pay is marked refused here, behind a confirmation
 * that asks why. Every figure then reads it as a refusal, and the number is free for another
 * buyer. A refusal marked here can be taken back here; the buyer's own cannot.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { RefuseReason, SaleRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ErrorState,
  Field,
  Loading,
  Modal,
  RelativeTime,
  Row,
  cx,
  inputClass,
  money,
  problemOf,
  selectClass,
} from "../../components/ui";
import { useCan } from "../account/session";
import { maskNumbers } from "../inventory/chat";
import { centsOf } from "./saleMoney";

const SPEAKER: Record<string, string> = { out: "We sent", in: "The buyer", system: "Note" };

/** Why a person marks a sale refused — the server's four words (`refusals.HAND_REASONS`). */
const REFUSE_REASONS: { value: RefuseReason; label: string }[] = [
  { value: "unpaid", label: "The window passed and the buyer will not pay" },
  { value: "refused", label: "The buyer refused it, somewhere this app does not read" },
  { value: "mistaken", label: "Recorded by mistake — the wrong buyer, or never handed over" },
  { value: "other", label: "Something else — say what below" },
];

export function SaleDetail({ sale, onClose }: { sale: SaleRow; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [refusing, setRefusing] = useState(false);

  const receipt = useQuery({
    queryKey: ["sale-receipt", sale.id],
    queryFn: () => api.saleReceipt(sale.id),
  });

  const cents = centsOf(amount);
  const adjust = useMutation({
    mutationFn: () => api.adjustSale(sale.id, { delta_cents: cents as number, reason: reason.trim() }),
    onSuccess: (result) => {
      ["sales", "sales-summary", "dashboard"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success("Correction recorded", `This sale now counts as ${money(result.net_cents)}.`);
      onClose();
    },
    onError: (error) => toast.error("Could not record the correction", problemOf(error)?.detail),
  });

  const words = receipt.data?.transcript ?? [];
  /** Still waiting on the buyer: inside its window, past it, or blocked. Only these are marked
   *  refused by hand; a paid one is put back to waiting first. */
  const waiting = !sale.verified_at && !sale.rejected_at;
  const unrefuse = useMutation({
    mutationFn: () => api.unrefuseSale(sale.id),
    onSuccess: () => {
      ["sales", "sales-summary", "dashboard", "notifications"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success("Refusal taken back", "The sale is waiting on the buyer again.");
      onClose();
    },
    onError: (error) => toast.error("Could not take it back", problemOf(error)?.detail),
  });

  return (
    <Modal
      title={`Sale of ${sale.phone_masked}`}
      subtitle={`${sale.buyer} · sale #${sale.id}`}
      icon={<Icon.Sales size={15} {...ICON} />}
      onClose={onClose}
      width="lg"
    >
      <div className="flex flex-col gap-4">
        <div>
          <Row label="Sold">
            <RelativeTime value={sale.sold_at} />
          </Row>
          <Row label="The buyer's list said">
            {sale.quoted_price_cents === null ? "not recorded" : money(sale.quoted_price_cents)}
          </Row>
          <Row label="The buyer paid">{money(sale.price_cents)}</Row>
          {sale.adjustment_cents !== 0 && (
            <Row label="Corrections">{money(sale.adjustment_cents)}</Row>
          )}
          <Row label="Counts as">
            <span className="font-medium">{money(sale.net_cents)}</span>
          </Row>
          {receipt.data?.raw_price_line && (
            <Row label="Priced from">
              <span className="font-mono text-xs">{receipt.data.raw_price_line}</span>
            </Row>
          )}
        </div>

        <section>
          <h3 className="mb-1.5 text-sm font-medium text-ink">The buyer's own words</h3>
          {receipt.isLoading ? (
            <Loading label="Reading the receipt" pad={3} />
          ) : receipt.error ? (
            <ErrorState error={receipt.error} onRetry={() => receipt.refetch()} />
          ) : words.length === 0 ? (
            <p className="text-sm text-muted">
              No exchange was kept for this sale. A sale read back from the buyer's history, or
              entered by hand, has none.
            </p>
          ) : (
            <ol className="scroll-area flex max-h-[280px] flex-col gap-1.5 rounded-control bg-sunken p-2">
              {words.map((line, index) => (
                <li key={index} className="text-sm">
                  <span
                    className={cx(
                      "mr-2 text-xs",
                      line.direction === "in" ? "text-accent" : "text-faint",
                    )}
                  >
                    {SPEAKER[line.direction] ?? line.direction}
                  </span>
                  <span className="whitespace-pre-wrap break-words text-ink">{maskNumbers(line.text)}</span>
                </li>
              ))}
            </ol>
          )}
        </section>

        {can("sales.manage") && (
          <section className="border-t border-line pt-3">
            <h3 className="text-sm font-medium text-ink">Correct this sale</h3>
            <p className="mb-2 mt-0.5 text-xs text-muted">
              Adds a row beside the sale; the sale itself is never edited. Use a minus for money
              that did not arrive.
            </p>
            <div className="grid grid-cols-[140px_1fr] gap-3">
              <Field
                label="Amount, in dollars"
                error={amount.trim() && cents === null ? "An amount such as -0.50 or 1.25" : null}
              >
                <input
                  className={cx(inputClass, "font-mono")}
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                  placeholder="-0.50"
                  inputMode="decimal"
                />
              </Field>
              <Field label="Why">
                <input
                  className={inputClass}
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  placeholder="The buyer credited less than its list said"
                  maxLength={2000}
                />
              </Field>
            </div>
            <div className="mt-3 flex justify-end">
              <Button
                variant="primary"
                size="sm"
                disabled={cents === null || !reason.trim()}
                loading={adjust.isPending}
                onClick={() => adjust.mutate()}
              >
                Record the correction
              </Button>
            </div>
          </section>
        )}

        {can("sales.manage") && waiting && (
          <section className="border-t border-line pt-3">
            <h3 className="text-sm font-medium text-ink">The buyer will not pay?</h3>
            <p className="mb-2 mt-0.5 text-xs text-muted">
              Mark it refused: it stops counting as money owed, it leaves the overdue list, and the
              number is free for another buyer. You can take it back here.
            </p>
            <div className="flex justify-end">
              <Button variant="danger" size="sm" onClick={() => setRefusing(true)}>
                Mark refused
              </Button>
            </div>
          </section>
        )}

        {can("sales.manage") && sale.rejected_at && receipt.data?.refused_by_hand && (
          <section className="border-t border-line pt-3">
            <h3 className="text-sm font-medium text-ink">Marked refused by a person</h3>
            <p className="mb-2 mt-0.5 text-xs text-muted">
              Not the buyer's own word, so it can be taken back. If the money came, mark it
              verified instead.
            </p>
            <div className="flex justify-end">
              <Button size="sm" loading={unrefuse.isPending} onClick={() => unrefuse.mutate()}>
                Take the refusal back
              </Button>
            </div>
          </section>
        )}
      </div>
      {refusing && (
        <RefuseDialog sale={sale} onClose={() => setRefusing(false)} onDone={onClose} />
      )}
    </Modal>
  );
}

/** The confirmation behind *Mark refused*: what it does, and why — a person's word, kept. */
function RefuseDialog({
  sale,
  onClose,
  onDone,
}: {
  sale: SaleRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [why, setWhy] = useState<RefuseReason>("unpaid");
  const [note, setNote] = useState("");
  const needsNote = why === "other" && !note.trim();

  const refuse = useMutation({
    mutationFn: () => api.refuseSale(sale.id, { reason: why, note: note.trim() || null }),
    onSuccess: () => {
      ["sales", "sales-summary", "dashboard", "notifications"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success("Marked refused", `${sale.phone_masked} no longer counts as money owed.`);
      onClose();
      onDone();
    },
    onError: (error) => toast.error("Could not mark it refused", problemOf(error)?.detail),
  });

  return (
    <Modal
      title="Mark this sale refused?"
      subtitle={`${sale.phone_masked} · ${sale.buyer} · ${money(sale.net_cents)}`}
      icon={<Icon.Alert size={15} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            disabled={needsNote}
            loading={refuse.isPending}
            onClick={() => refuse.mutate()}
          >
            Mark refused
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="text-sm text-muted">
          The sale stops counting as money owed and leaves the overdue list, and the number can go
          to another buyer. Nothing is sent to the buyer and nothing is signed out.
        </p>
        <Field label="Why">
          <select
            className={selectClass}
            value={why}
            onChange={(event) => setWhy(event.target.value as RefuseReason)}
          >
            {REFUSE_REASONS.map((entry) => (
              <option key={entry.value} value={entry.value}>
                {entry.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Note" error={needsNote ? "Say what happened" : null}>
          <input
            className={inputClass}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="What the buyer said, or why"
            maxLength={500}
          />
        </Field>
      </div>
    </Modal>
  );
}
