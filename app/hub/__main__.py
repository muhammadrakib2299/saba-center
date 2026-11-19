"""`python -m app.hub` -- serve the hub.

`SABA_HUB_HOST` and `SABA_HUB_PORT` say where (loopback and 8770 unless told otherwise; the
container binds all of its own interfaces and sits behind Caddy, H-15).
"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "app.hub.main:create_app",
        factory=True,
        host=os.environ.get("SABA_HUB_HOST", "127.0.0.1"),
        port=int(os.environ.get("SABA_HUB_PORT", "8770")),
        # Only the proxy in front may say who the client is (as the server mode's front door).
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("SABA_HUB_TRUSTED_PROXY", "127.0.0.1"),
        server_header=False,
    )


if __name__ == "__main__":
    main()
