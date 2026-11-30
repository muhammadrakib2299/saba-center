type Where = {
  public_url?: string | null;
  tunnel_url?: string | null;
  lan_url?: string | null;
  local_url?: string | null;
};

export function mintedBaseUrl(where?: Where): string {
  const browserOrigin =
    typeof window !== "undefined" && window.location?.origin ? window.location.origin : null;
  return (
    where?.public_url ||
    where?.tunnel_url ||
    where?.lan_url ||
    where?.local_url ||
    browserOrigin ||
    "http://127.0.0.1:8765"
  );
}

export function mintedLink(
  token: string,
  isImportKey: boolean,
  where?: Where,
  isPricesKey = false,
) {
  const base = mintedBaseUrl(where);
  if (isImportKey) {
    // (D255) The key is the address: the page shows nothing to anybody without it.
    return { label: "Upload link", value: `${base}/upload/${encodeURIComponent(token)}` };
  }
  if (isPricesKey) {
    return { label: "Realtime prices API", value: `${base}/api/v1/prices/realtime` };
  }
  return { label: "Address", value: base };
}
