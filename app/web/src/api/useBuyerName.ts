import { useCallback } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "./client";

/** A buyer's own name for its key. The key itself while the list loads, and for a buyer that was
 *  removed since: a row that says `tg_get2` is better than one that says nothing. */
export function useBuyerName(): (key: string) => string {
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  return useCallback(
    (key: string) => buyers.data?.find((buyer) => buyer.key === key)?.display_name ?? key,
    [buyers.data],
  );
}
