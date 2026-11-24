"""`python -m app.hub` -- serve the hub; `python -m app.hub staff` -- serve its staff API;
`python -m app.hub worker` -- open and judge what clients delivered (H-21).

`SABA_HUB_HOST` and `SABA_HUB_PORT` say where (loopback and 8770 unless told otherwise; the
container binds all of its own interfaces and sits behind Caddy, H-15). The staff API (H-16,
D220) is a process of its own on `SABA_HUB_STAFF_PORT` (8771): no proxy is in front of it, so no
forwarded header is believed there.
"""

from __future__ import annotations

import os
import sys

import uvicorn


def main() -> None:
    if sys.argv[1:] == ["staff"]:
        uvicorn.run(
            "app.hub.main:create_staff_app",
            factory=True,
            host=os.environ.get("SABA_HUB_HOST", "127.0.0.1"),
            port=int(os.environ.get("SABA_HUB_STAFF_PORT", "8771")),
            proxy_headers=False,
            server_header=False,
        )
        return
    if sys.argv[1:] == ["worker"]:
        # H-21: no port at all -- the worker reads the database and the volumes, and listens to
        # nobody.
        from app.hub.worker import run

        run()
        return
    if sys.argv[1:]:
        raise SystemExit("usage: python -m app.hub [staff | worker]")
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
