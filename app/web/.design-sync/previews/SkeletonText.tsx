import { SkeletonText } from "tgsell-ui";

/** Placeholders breathe between two flat greys; no sweep. */
export const Lines = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface p-3">
    <SkeletonText />
  </div>
);

export const Short = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface p-3">
    <SkeletonText lines={2} />
  </div>
);
