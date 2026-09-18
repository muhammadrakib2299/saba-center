import { Pill } from "tgsell-ui";

/** The stored state is passed as-is; the pill prints the operator's word for it. */
export const AccountStates = () => (
  <div className="flex flex-wrap items-center gap-1.5">
    <Pill value="sellable" />
    <Pill value="unverified" />
    <Pill value="held" />
    <Pill value="locked_2fa" />
    <Pill value="offered" />
    <Pill value="sold" />
    <Pill value="quarantined" />
  </div>
);

export const Health = () => (
  <div className="flex flex-wrap items-center gap-1.5">
    <Pill kind="liveness" value="alive" />
    <Pill kind="liveness" value="unknown" />
    <Pill kind="liveness" value="dead" />
    <Pill kind="liveness" value="banned" />
  </div>
);

export const Fates = () => (
  <div className="flex flex-wrap items-center gap-1.5">
    <Pill value="frozen" />
    <Pill value="banned" />
    <Pill value="dead" />
    <Pill value="deleted" />
  </div>
);

export const PlainTonesAndDots = () => (
  <div className="flex flex-col gap-2">
    <div className="flex flex-wrap items-center gap-1.5">
      <Pill kind="plain" value="verified" tone="good" dot />
      <Pill kind="plain" value="waiting" tone="warn" dot />
      <Pill kind="plain" value="refused" tone="bad" dot />
      <Pill kind="plain" value="live" tone="accent" dot />
      <Pill kind="plain" value="closed" tone="info" dot />
    </div>
    <div className="flex flex-wrap items-center gap-1.5">
      <Pill kind="plain" value="verified" tone="good" size="sm" />
      <Pill kind="plain" value="waiting" tone="warn" size="sm" />
      <Pill kind="plain" value="refused" tone="bad" size="sm" />
      <Pill kind="plain" value="no buyer" tone="neutral" size="sm" />
    </div>
  </div>
);
