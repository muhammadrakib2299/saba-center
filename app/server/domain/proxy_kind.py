"""Which protocol to speak to an exit — one rule, read by the sidecar parser, the probe and the dial.

Pure. No I/O.

It used to be three rules in three files (``sidecar._parse_proxy``,
``proxies.normalize_proxy_kind``, ``telethon_gateway._proxy_tuple``), and the two that
disagreed with the sidecar were wrong in the same direction: an exit the sidecar declared
**SOCKS5** on port 80, 3128, 8080 or 8888 was stored and dialled as HTTP, on the guess that
those ports are "almost universally" HTTP. A SOCKS5 server answers an HTTP ``CONNECT`` by
closing the connection, so the import showed *"the exit refused the connection"* for accounts
that were alive and sellable through the exit they actually had.

The rule now:

* **NodeMaven** decides by port, because the provider does: HTTP on any port 8080–9080, SOCKS5
  on any port 1080–2080 (docs/nodemaven-Proxy Provider/DYNAMIC_PROXY.md). Registrators write
  ``proxy_type: 2`` on 8080 regardless, so here the port outranks the label.
* **Every other exit** speaks what its sidecar or its operator declared. Only an exit that
  declares nothing is guessed from its port.
* ``socks5h`` (SOCKS5 with the name resolved at the proxy — which is what ``rdns`` already
  does) is SOCKS5. Anything still unknown is returned as it is, for the caller to **refuse**:
  the dial used to answer an unknown kind with no proxy at all, which is a direct dial from the
  operator's own IP (**R5**).
"""

from __future__ import annotations

import re

KINDS = ("socks5", "socks4", "http")

_ALIASES = {"socks5h": "socks5", "socks": "socks5", "socks4a": "socks4"}

NODEMAVEN_HTTP_PORTS = range(8080, 9081)
NODEMAVEN_SOCKS5_PORTS = range(1080, 2081)

#: Ports an exit that declares no protocol is assumed to speak HTTP on. A guess, so it is
#: only ever used when there is nothing better: a declared kind always outranks it.
_HTTP_GUESS_PORTS = frozenset({80, 3128, 8080, 8888})

_NODEMAVEN_TYPO = re.compile("nodemaben", re.IGNORECASE)


def clean_host(host: object) -> str:
    """Whitespace off, and the registrators' recurring ``nodemaben`` typo corrected."""
    return _NODEMAVEN_TYPO.sub("nodemaven", str(host or "").strip())


def is_nodemaven_host(host: object) -> bool:
    return "nodemaven" in clean_host(host).lower()


def kind_for(kind: object, host: object, port: object) -> str:
    """The protocol to speak to ``host:port``, given what was declared for it.

    Returns one of :data:`KINDS`, or the declared value itself when it is none of them — the
    caller refuses that rather than guessing.
    """
    declared = str(kind or "").strip().lower()
    declared = _ALIASES.get(declared, declared)
    try:
        number = int(port or 0)
    except (TypeError, ValueError):
        number = 0

    if is_nodemaven_host(host):
        if number in NODEMAVEN_HTTP_PORTS:
            return "http"
        if number in NODEMAVEN_SOCKS5_PORTS:
            return "socks5"

    if declared:
        return declared
    return "http" if number in _HTTP_GUESS_PORTS else "socks5"
