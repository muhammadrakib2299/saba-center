/**
 * What a frozen account's line says, on the tab's banner and in the drawer. One place, because
 * the meaning is easy to invert: a passing session check does not show that Telegram lifted the
 * freeze, so the lines say a recheck does not lift it — release once Telegram has.
 */
export const FROZEN_BANNER = "A recheck does not lift a freeze; release once Telegram has";
export const FROZEN_STATUS = "Frozen · a recheck does not lift it";
