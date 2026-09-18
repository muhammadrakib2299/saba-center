import { useState } from "react";
import { Button, Icon, ICON, PageStepper } from "tgsell-ui";

/** The stepper's home: a table's toolbar, beside View. `Pagination` is the fuller strip for a
 *  table's foot. */
export const InAToolbar = () => {
  const [page, setPage] = useState(3);
  return (
    <div className="flex items-center justify-between gap-3 border border-line bg-surface px-3 py-1.5">
      <span className="text-sm text-muted">Active Stock, 580 accounts</span>
      <span className="flex items-center gap-1.5">
        <PageStepper page={page} pages={12} onPage={setPage} />
        <Button size="sm" variant="ghost">
          <Icon.Columns size={12} {...ICON} />
          View
        </Button>
      </span>
    </div>
  );
};

/** `always` keeps the control on a single-page table, greyed, so it does not move between tabs. */
export const SinglePageAlways = () => (
  <div className="flex items-center justify-between gap-3 border border-line bg-surface px-3 py-1.5">
    <span className="text-sm text-muted">Sold, 2 accounts</span>
    <PageStepper page={1} pages={1} onPage={() => undefined} always />
  </div>
);
