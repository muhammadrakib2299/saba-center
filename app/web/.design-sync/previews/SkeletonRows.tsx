import { SkeletonRows } from "tgsell-ui";

/** The table's first-load stand-in: 36px rows, the columns' rough widths. */
export const TableLoading = () => (
  <div className="rounded-[10px] border border-line bg-surface">
    <SkeletonRows rows={6} cols={5} />
  </div>
);
