import type { SaleLike } from "tgsell-ui";
import { Row, Window } from "tgsell-ui";

const HOUR = 3_600_000;
const MINUTE = 60_000;
const at = (ms: number) => new Date(Date.now() + ms).toISOString();
const sale = (patch: Partial<SaleLike>): SaleLike => ({
  sold_at: at(-20 * HOUR),
  verified_at: null,
  rejected_at: null,
  blocked_at: null,
  verification_deadline_at: null,
  price_cents: 140,
  quoted_price_cents: 140,
  unpriced: false,
  ...patch,
});

/** The buyer's own clock, counted down. Pass a ticking `nowMs` (useTicker) so it stays honest. */
export const EveryState = () => {
  const now = Date.now();
  return (
    <div className="max-w-sm rounded-[10px] border border-line bg-surface px-3 py-1">
      <Row label="TG-LioN, 18h window">
        <span style={{ width: 120, display: "inline-block" }}>
          <Window nowMs={now} sale={sale({ sold_at: at(-2 * HOUR), verification_deadline_at: at(16 * HOUR) })} />
        </span>
      </Row>
      <Row label="TG GET, 1h window">
        <span style={{ width: 120, display: "inline-block" }}>
          <Window nowMs={now} sale={sale({ sold_at: at(-50 * MINUTE), verification_deadline_at: at(10 * MINUTE) })} />
        </span>
      </Row>
      <Row label="Past the window">
        <span style={{ width: 120, display: "inline-block" }}>
          <Window nowMs={now} sale={sale({ sold_at: at(-25 * HOUR), verification_deadline_at: at(-7 * HOUR) })} />
        </span>
      </Row>
      <Row label="Another device">
        <Window nowMs={now} sale={sale({ blocked_at: at(-6 * HOUR), verification_deadline_at: at(18 * HOUR) })} />
      </Row>
      <Row label="Credited">
        <Window nowMs={now} sale={sale({ verified_at: at(-19 * HOUR) })} />
      </Row>
      <Row label="Refused">
        <Window nowMs={now} sale={sale({ rejected_at: at(-18 * HOUR) })} />
      </Row>
      <Row label="No window named">
        <Window nowMs={now} sale={sale({ sold_at: at(-3 * HOUR) })} />
      </Row>
    </div>
  );
};
