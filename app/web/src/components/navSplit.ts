/**
 * The rail's two places: the groups at the top, and the items pinned to its foot (Settings and
 * Audits & Logs, at the operator's request on 2026-11-04). An item marked `bottom` leaves its
 * group, keeps its order, and a group left empty is not drawn.
 */
export function splitNav<G extends { items: { bottom?: boolean }[] }>(
  groups: G[],
): { main: G[]; bottom: G["items"][number][] } {
  const main = groups
    .map((group) => ({ ...group, items: group.items.filter((item) => !item.bottom) }))
    .filter((group) => group.items.length > 0);
  const bottom = groups.flatMap((group) => group.items.filter((item) => item.bottom));
  return { main, bottom };
}
