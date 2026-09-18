import { PageRange, PageStepper } from "tgsell-ui";

/** Where the range lives: the foot of a table, in the status-strip type. */
export const InATableFoot = () => (
  <div className="flex items-center justify-between border border-line bg-sunken px-3 py-1.5 text-xs text-muted">
    <PageRange page={2} total={1204} pageSize={50} unit="account" />
    <PageStepper page={2} pages={25} onPage={() => undefined} />
  </div>
);

/** One page says only the count; `units` covers a plural that is not the unit plus s. */
export const Counts = () => (
  <div className="flex flex-col gap-1.5">
    <div className="border border-line bg-sunken px-3 py-1.5 text-xs text-muted">
      <PageRange page={1} total={2} unit="buyer" />
    </div>
    <div className="border border-line bg-sunken px-3 py-1.5 text-xs text-muted">
      <PageRange page={1} total={1} unit="buyer" />
    </div>
    <div className="border border-line bg-sunken px-3 py-1.5 text-xs text-muted">
      <PageRange page={1} total={3} unit="person" units="people" />
    </div>
  </div>
);
