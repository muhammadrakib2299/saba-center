import { Age, Row } from "tgsell-ui";

/** Freshness in seconds, green until an hour, amber until six, red after. */
export const PriceFreshness = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="TG-LioN channel">
      <Age seconds={45} />
    </Row>
    <Row label="TG GET bot">
      <Age seconds={1800} />
    </Row>
    <Row label="NewOne mini app">
      <Age seconds={7200} />
    </Row>
    <Row label="Old buyer list">
      <Age seconds={32_400} />
    </Row>
    <Row label="Never synced">
      <Age seconds={null} />
    </Row>
  </div>
);

/** The thresholds are yours: here a quote goes stale after ten minutes and dead after thirty. */
export const CustomThresholds = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Quote for DE">
      <Age seconds={420} warnAfter={600} badAfter={1800} />
    </Row>
    <Row label="Quote for VE">
      <Age seconds={1500} warnAfter={600} badAfter={1800} />
    </Row>
  </div>
);
