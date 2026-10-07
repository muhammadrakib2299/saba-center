export type InventoryStats = {
  total: number;
  by_availability?: Record<string, number>;
  by_disposition?: Record<string, number>;
  by_liveness?: Record<string, number>;
  ready?: number;
  twofa_wall?: number;
  stale?: number;
  country_ambiguous?: number;
};

export type InventoryQueryLike = {
  availability?: string[];
  liveness?: string[];
  disposition?: string[];
  undispositioned?: boolean;
  twofa_waiting?: boolean;
  twofa_wall?: boolean;
  country?: string[];
  q?: string;
  has_2fa?: boolean;
  stale?: boolean;
  country_ambiguous?: boolean;
  ready?: boolean;
  import_id?: number;
  page?: number;
  page_size?: number;
  sort?: string;
};

export type InventorySnapshotState = {
  state: "loading" | "error" | "stale" | "refreshing" | "reconciling" | "empty" | "ready";
  countsAvailable: boolean;
  canBulkAct: boolean;
  availabilityTotal?: number;
  expectedFilteredTotal?: number;
};

export function inventoryAccountsQueryKey(query: InventoryQueryLike): readonly ["accounts", InventoryQueryLike];
export function expectedInventoryResultTotal(
  query: InventoryQueryLike,
  stats: InventoryStats,
): number | undefined;
export function availabilityCountTotal(stats?: InventoryStats | null): number | undefined;
export function inventorySnapshotState(input: {
  stats?: InventoryStats | null;
  accounts?: { total: number } | null;
  query: InventoryQueryLike;
  statsError?: boolean;
  accountsError?: boolean;
  statsFetching?: boolean;
  accountsFetching?: boolean;
  accountsPlaceholder?: boolean;
}): InventorySnapshotState;
export function runIfInventoryActionable<T>(snapshot: { canBulkAct: boolean }, action: () => T): T;
