import type { SaleLike } from "tgsell-ui";
import { Row, VerifiedPill } from "tgsell-ui";

const HOUR = 3_600_000;
const at = (hours: number) => new Date(Date.now() + hours * HOUR).toISOString();
const sale = (patch: Partial<SaleLike>): SaleLike => ({
  sold_at: at(-20),
  verified_at: null,
  rejected_at: null,
  blocked_at: null,
  verification_deadline_at: null,
  price_cents: 140,
  quoted_price_cents: 140,
  unpriced: false,
  ...patch,
});

/** The sale's state, read from its timestamps: verified, waiting, blocked, refused. The hover
 *  says what each one means for the money. */
export const FourStates = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Credited">
      <VerifiedPill sale={sale({ verified_at: at(-19) })} />
    </Row>
    <Row label="Inside the window">
      <VerifiedPill sale={sale({ sold_at: at(-2), verification_deadline_at: at(16) })} />
    </Row>
    <Row label="Another device on it">
      <VerifiedPill sale={sale({ blocked_at: at(-6), verification_deadline_at: at(18) })} />
    </Row>
    <Row label="Refused as spam">
      <VerifiedPill sale={sale({ rejected_at: at(-18) })} />
    </Row>
  </div>
);

export const Small = () => (
  <div className="flex items-center gap-1.5">
    <VerifiedPill size="sm" sale={sale({ verified_at: at(-19) })} />
    <VerifiedPill size="sm" sale={sale({ sold_at: at(-2), verification_deadline_at: at(16) })} />
    <VerifiedPill size="sm" sale={sale({ rejected_at: at(-18) })} />
  </div>
);
