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
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { SaleRow } from "../../api/client";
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
} from "../../components/ui";
import { useCan } from "../account/session";
import { maskNumbers } from "../inventory/chat";
import { centsOf } from "./saleMoney";

const SPEAKER: Record<string, string> = { out: "We sent", in: "The buyer", system: "Note" };

export function SaleDetail({ sale, onClose }: { sale: SaleRow; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");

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
      </div>
    </Modal>
  );
}
