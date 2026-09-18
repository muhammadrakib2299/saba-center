import { SkeletonTiles } from "tgsell-ui";

/** A row of Stat tiles still loading; it lays out on the same four-up Grid. */
export const StatRowLoading = () => (
  <div className="bg-app p-3">
    <SkeletonTiles count={4} />
  </div>
);
