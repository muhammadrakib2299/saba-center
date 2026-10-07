/**
 * A provider's proxy line, read into the *Add a proxy* form's boxes.
 *
 * Providers hand an exit over as one line, pasted from a dashboard or a message, and the form
 * asks box by box — a password may hold a colon, which a line cannot delimit. Pasting the line
 * into *Host* fills every box, in whichever of the published shapes it came:
 *
 *     host:port
 *     host:port:username:password
 *     username:password@host:port
 *     socks5://username:password@host:port      (also socks5h, socks4, socks4a, http)
 *
 * Nothing is guessed. The colon-separated shapes are exactly the two the server's own
 * `parse_line` accepts, and a line in none of these shapes reads as `null`, so the paste lands
 * in the box as typed and the server's refusal says what was wrong with it. Pure, so
 * `tests/test_a_saved_proxy_waits_for_an_account.py` runs it under Node.
 */

export type ProxyLine = {
  /** From the scheme, when the line carried one; otherwise the form keeps its own choice. */
  kind: "socks5" | "socks4" | "http" | null;
  host: string;
  port: number;
  username: string | null;
  password: string | null;
};

const SCHEMES: Record<string, ProxyLine["kind"]> = {
  socks5: "socks5",
  socks5h: "socks5",
  socks4: "socks4",
  socks4a: "socks4",
  http: "http",
};

export function readProxyLine(text: string): ProxyLine | null {
  let rest = text.trim();
  if (!rest || /\s/.test(rest)) return null;

  let kind: ProxyLine["kind"] = null;
  const scheme = /^([a-z0-9]+):\/\//i.exec(rest);
  if (scheme) {
    kind = SCHEMES[scheme[1].toLowerCase()] ?? null;
    if (kind === null) return null;
    rest = rest.slice(scheme[0].length).replace(/\/+$/, "");
  }

  const at = rest.lastIndexOf("@");
  if (at !== -1) {
    const credentials = rest.slice(0, at);
    const colon = credentials.indexOf(":");
    if (colon <= 0) return null;
    // A URL may percent-encode what it carries; a bare line never does.
    const unwrap = scheme ? decode : (value: string) => value;
    const address = rest.slice(at + 1).split(":");
    if (address.length !== 2) return null;
    return checked(
      kind,
      address[0],
      address[1],
      unwrap(credentials.slice(0, colon)),
      unwrap(credentials.slice(colon + 1)),
    );
  }

  const parts = rest.split(":");
  if (parts.length === 2) return checked(kind, parts[0], parts[1], null, null);
  if (parts.length === 4) return checked(kind, parts[0], parts[1], parts[2], parts[3]);
  return null;
}

function decode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function checked(
  kind: ProxyLine["kind"],
  host: string,
  rawPort: string,
  username: string | null,
  password: string | null,
): ProxyLine | null {
  if (!host || /[/@]/.test(host)) return null;
  if (!/^\d{1,5}$/.test(rawPort)) return null;
  const port = Number(rawPort);
  if (port < 1 || port > 65535) return null;
  // Both or neither, the server's rule: half a credential is a typo, not an exit.
  if (!username !== !password) return null;
  return { kind, host, port, username: username || null, password: password || null };
}
