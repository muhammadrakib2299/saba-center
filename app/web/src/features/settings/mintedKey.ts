/**
 * The link a freshly minted key is handed over with. An import key opens the upload page with
 * the key in the fragment — `#key=`, never `?key=`: the fragment never leaves the browser, so
 * the key is not in the tunnel provider's logs, this app's access log or anyone's Referer. Any
 * other key is handed over with the address alone.
 */
export function mintedLink(
  token: string,
  isImportKey: boolean,
  net: { public_url?: string | null; tunnel_url?: string | null; lan_url?: string | null } | undefined,
): { label: string; value: string } {
  const address = net?.public_url || net?.tunnel_url || net?.lan_url || "http://127.0.0.1:8765";
  return isImportKey
    ? { label: "Upload link", value: `${address}/upload#key=${token}` }
    : { label: "Address", value: address };
}
