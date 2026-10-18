"""Network and WiFi environment telemetry for local network sharing and API access."""

from __future__ import annotations

import socket
from typing import Any

from fastapi import APIRouter

from ...config import get_settings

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


@router.get("/network-info")
@router.get("/network/info")
def get_network_info() -> dict[str, Any]:
    """Return local and LAN connection details for sharing API keys across the same WiFi network."""
    settings = get_settings()
    lan_ip = get_lan_ip()
    port = settings.port
    is_lan = lan_ip != "127.0.0.1"
    lan_url = f"http://{lan_ip}:{port}"
    local_url = f"http://127.0.0.1:{port}"

    return {
        "lan_ip": lan_ip,
        "port": port,
        "lan_url": lan_url,
        "local_url": local_url,
        "hostname": socket.gethostname(),
        "wifi_connected": is_lan,
        "upload_endpoint": f"{lan_url}/api/v1/imports/upload",
        "push_endpoint": f"{lan_url}/api/v1/imports/push",
    }
