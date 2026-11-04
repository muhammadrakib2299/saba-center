/**
 * The Sales page's cache keys. The table is a paged (infinite) query and a tile's slice is a
 * single page, so they must never share a key: under one key the table read a page where it
 * expected pages, and pressing the Waiting tile took the page down. Both stay under "sales" so
 * an invalidation of ["sales"] still reaches every one of them.
 */

export function tableKey(days: number, account: string, show: string) {
  return ["sales", "table", days, account, show] as const;
}

export function sliceKey(days: number, account: string, slice: "waiting" | "refused") {
  return ["sales", "slice", days, account, slice] as const;
}
