"""Where this app is reached, and where deliveries go.

**On the copy on a server** (center.sabamobela.com) the answer is the site's own public
address: what a partner uploads to and what another program is pointed at.

**On a PC** (D219, 2026-11-24) the answer is this machine, and *deliveries go to
center.sabamobela.com*. A PC opens no door any more: the public tunnel (Cloudflare or ngrok)
that let partners outside the WiFi reach a PC's upload page, the routes that saved, cleared
and tested it, and the WiFi delivery they stood beside are gone -- the owner, 2026-11-20:
*"clients only send all accounts files into center.sabamobela.com, they can't direct access the
saba center desktop"*. A saved tunnel's settings row is left where it was and read by nothing.
"""

from __future__ import annotations

import socket
from typing import Any

from fastapi import APIRouter, Depends

from ...config import get_settings
from ...infra.logging import get_logger
from ...services import device_permissions
from ..deps import require_operator

log = get_logger("network")
router = APIRouter(prefix="/system", tags=["network"])


def get_lan_ip() -> str:
    """Detect the machine's primary local network (WiFi / Ethernet) IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Connect to a public IP to determine the local outbound routing interface; no packets sent
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# The older spelling is still answered for any saved link, but documented once: two paths on
# one function gave the OpenAPI document two operations with one id, which FastAPI warns about
# on every start.
@router.get("/network-info", include_in_schema=False)
@router.get("/network/info")
def get_network_info(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Where this app is reached, and where deliveries are sent.

    On a server, its public address (**D125**). On a PC, this machine alone, and the address
    deliveries go to instead: center.sabamobela.com (**D219**). The keys of the old answer are
    kept, so a screen that reads one finds it, empty.
    """
    settings = get_settings()
    if settings.server_mode:
        return _on_a_server(settings.public_url or "")
    device_permissions.require_capability("Network Diagnostics")
    lan_ip = get_lan_ip()
    center = settings.center_url.rstrip("/")
    return {
        "lan_ip": lan_ip,
        "port": settings.port,
        "lan_url": None,
        "local_url": f"http://127.0.0.1:{settings.port}",
        "tunnel_url": None,
        "public_url": None,
        "tunnel_kind": None,
        "tunnel_active": False,
        "tunnel_source": None,
        "detected_tunnel_url": None,
        "hostname": socket.gethostname(),
        "wifi_connected": lan_ip != "127.0.0.1",
        # (D255) Each delivery key has its own page: this address followed by the key.
        "upload_endpoint": f"{center}/upload/<key>",
        "push_endpoint": f"{center}/api/v1/imports/push",
        "deliveries_go_to": center,
    }


def _on_a_server(public_url: str) -> dict[str, Any]:
    """The network answer of the copy on a server: one address, the public one."""
    public_url = public_url.rstrip("/")
    return {
        "lan_ip": None,
        "port": None,
        "lan_url": None,
        "local_url": public_url,
        "tunnel_url": None,
        "public_url": public_url,
        "tunnel_kind": None,
        "tunnel_active": False,
        "tunnel_source": None,
        "detected_tunnel_url": None,
        "hostname": None,
        "wifi_connected": False,
        "upload_endpoint": f"{public_url}/upload/<key>",
        "push_endpoint": f"{public_url}/api/v1/imports/push",
        "deliveries_go_to": public_url,
    }
