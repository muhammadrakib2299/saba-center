import type { ExitProvider, ExitProviderKey } from "../../api/client";

/**
 * Which proxy account *Change proxy → From a proxy account* opens on.
 *
 * The operator's own pick first. With one usable account there is nothing to choose. With two,
 * the one the operator made the default on Connects → Proxy — their choice, made in advance
 * (2026-11-09) — and with no default, none: the operator chooses, never the app (asked for in
 * so many words on 2026-10-20). A default that cannot be used now — a locked vault, credentials
 * missing — is skipped, as the default Telegram account is (D56).
 */
export function preselectedProvider(
  providers: Pick<ExitProvider, "key" | "usable" | "is_default">[],
  picked: ExitProviderKey | null,
): ExitProviderKey | null {
  if (picked) return picked;
  const usable = providers.filter((row) => row.usable);
  if (usable.length === 1) return usable[0].key;
  return usable.find((row) => row.is_default)?.key ?? null;
}
