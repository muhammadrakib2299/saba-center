import { CountryCell } from "tgsell-ui";

/** The flag, the name a person reads, and the dial and ISO codes underneath. Names come from
 *  the browser's own region list. */
export const Default = () => (
  <div className="flex max-w-xs flex-col gap-2.5 rounded-[10px] border border-line bg-surface p-3">
    <CountryCell iso="DE" dial="+49" />
    <CountryCell iso="UZ" dial="+998" />
    <CountryCell iso="SZ" dial="+268" />
    <CountryCell iso={null} />
  </div>
);

/** One line, flag and code, for a matrix where the country is the row's title. */
export const Compact = () => (
  <div className="flex max-w-xs flex-col gap-2 rounded-[10px] border border-line bg-surface p-3">
    <CountryCell iso="VE" compact />
    <CountryCell iso="BR" compact />
    <CountryCell iso="FJ" compact />
  </div>
);

/** A country read from the sidecar rather than the number is starred. */
export const FromTheSidecar = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface p-3">
    <CountryCell iso="GB" dial="+44" source="sidecar" />
  </div>
);
