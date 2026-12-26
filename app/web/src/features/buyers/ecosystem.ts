import type { QueryClient } from "@tanstack/react-query";

/**
 * Invalidate all queries across the application that depend on buyer configuration,
 * including the Prices Matrix, Sell Overview calculations, Dashboard valuations,
 * and Run candidate options.
 */
export function invalidateBuyerEcosystem(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["buyers"] });
  queryClient.invalidateQueries({ queryKey: ["prices"] });
  queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
  queryClient.invalidateQueries({ queryKey: ["dashboard"] });
  queryClient.invalidateQueries({ queryKey: ["sales-summary"] });
  queryClient.invalidateQueries({ queryKey: ["runs"] });
  queryClient.invalidateQueries({ queryKey: ["onboarding"] });
  queryClient.invalidateQueries({ queryKey: ["notifications"] });
}
