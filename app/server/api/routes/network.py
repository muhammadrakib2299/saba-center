"""Network and WiFi environment telemetry for local network and public tunnel (Cloudflare / Ngrok) access."""

from __future__ import annotations

import os
import re
import socket
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ...config import get_settings
from ...infra.db import session_scope, utcnow
from ...infra.logging import get_logger
from ...infra.models import SettingRow
from ..deps import require_operator

log = get_logger("network")
router = APIRouter(prefix="/system", tags=["network"])

KEY_TUNNEL = "network.tunnel"


class TunnelConfigIn(BaseModel):
    url: str = Field(
        ...,
        description="Public HTTPS tunnel URL (e.g. https://xxx.trycloudflare.com or https://xxx.ngrok-free.app)",
    )
    kind: str | None = Field(
        None, description="Optional tunnel kind: 'cloudflare', 'ngrok', or 'custom'"
    )


class TunnelTestIn(BaseModel):
    url: str | None = Field(None, description="Optional URL to test; defaults to stored tunnel URL")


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


def detect_tunnel_kind(url: str) -> str:
    """Infer tunnel provider from URL hostname."""
    lower = url.lower()
    if "trycloudflare.com" in lower or "cloudflare" in lower:
        return "cloudflare"
    if "ngrok" in lower:
        return "ngrok"
    return "custom"


_TUNNEL_CACHE: dict[str, Any] = {"val": None, "ts": 0.0}


def invalidate_tunnel_cache() -> None:
    """Invalidate memory cache when tunnel settings are mutated."""
    _TUNNEL_CACHE["ts"] = 0.0
    _TUNNEL_CACHE["val"] = None


def get_stored_tunnel(bypass_cache: bool = False) -> dict[str, Any] | None:
    """Read configured tunnel details from database, environment, or active ngrok."""
    import time

    now = time.monotonic()
    if not bypass_cache and (now - _TUNNEL_CACHE["ts"] < 3.0):
        return _TUNNEL_CACHE["val"]

    env_tunnel = os.environ.get("TGSELL_TUNNEL_URL", "").strip()
    result: dict[str, Any] | None = None
    try:
        with session_scope() as session:
            row = session.get(SettingRow, KEY_TUNNEL)
            if row is not None and isinstance(row.value, dict) and row.value.get("url"):
                data = dict(row.value)
                if not data.get("kind"):
                    data["kind"] = detect_tunnel_kind(data["url"])
                result = data
    except Exception:
        pass

    if result is None and env_tunnel:
        result = {
            "url": env_tunnel.rstrip("/"),
            "kind": detect_tunnel_kind(env_tunnel),
            "source": "environment",
            "active": True,
        }

    # Auto-detect local running ngrok tunnel if inspect API is alive
    if result is None:
        try:
            with httpx.Client(timeout=0.4) as client:
                resp = client.get("http://127.0.0.1:4040/api/tunnels")
                if resp.status_code == 200:
                    data = resp.json()
                    tunnels = data.get("tunnels", [])
                    for t in tunnels:
                        pub = t.get("public_url", "")
                        if pub.startswith("https://"):
                            result = {
                                "url": pub.rstrip("/"),
                                "kind": "ngrok",
                                "source": "auto_detected",
                                "active": True,
                            }
                            break
        except Exception:
            pass

    _TUNNEL_CACHE["val"] = result
    _TUNNEL_CACHE["ts"] = now
    return result


def get_configured_tunnel_host() -> str | None:
    """Return hostname of the configured public tunnel if set."""
    tunnel = get_stored_tunnel()
    if tunnel and tunnel.get("url"):
        try:
            parsed = urlparse(tunnel["url"])
            return parsed.hostname
        except Exception:
            return None
    return None


@router.get("/network-info")
@router.get("/network/info")
def get_network_info() -> dict[str, Any]:
    """Return local LAN and public tunnel (Cloudflare / Ngrok) connection details."""
    settings = get_settings()
    lan_ip = get_lan_ip()
    port = settings.port
    is_lan = lan_ip != "127.0.0.1"
    lan_url = f"http://{lan_ip}:{port}"
    local_url = f"http://127.0.0.1:{port}"

    tunnel = get_stored_tunnel()
    tunnel_url = tunnel["url"].rstrip("/") if tunnel and tunnel.get("url") else None
    tunnel_kind = tunnel.get("kind") if tunnel else None

    # Public URL defaults to tunnel URL if configured, otherwise falls back to LAN URL
    public_url = tunnel_url or lan_url

    return {
        "lan_ip": lan_ip,
        "port": port,
        "lan_url": lan_url,
        "local_url": local_url,
        "tunnel_url": tunnel_url,
        "public_url": public_url,
        "tunnel_kind": tunnel_kind,
        "tunnel_active": bool(tunnel_url),
        "tunnel_source": tunnel.get("source") if tunnel else None,
        "hostname": socket.gethostname(),
        "wifi_connected": is_lan,
        "upload_endpoint": f"{public_url}/upload",
        "push_endpoint": f"{public_url}/api/v1/imports/push",
    }


@router.put("/network/tunnel")
def set_tunnel_config(
    payload: TunnelConfigIn,
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Configure or update the public HTTPS reverse tunnel URL."""
    raw_url = payload.url.strip().rstrip("/")
    if not re.match(r"^https?://[a-zA-Z0-9_\-\.:]+", raw_url):
        raise HTTPException(
            status_code=400, detail="Invalid tunnel URL. Must start with http:// or https://"
        )

    kind = payload.kind or detect_tunnel_kind(raw_url)
    data = {
        "url": raw_url,
        "kind": kind,
        "updated_at": utcnow().isoformat(),
        "updated_by": actor,
    }

    with session_scope() as session:
        row = session.get(SettingRow, KEY_TUNNEL)
        if row is None:
            session.add(SettingRow(key=KEY_TUNNEL, value=data, updated_by=actor))
        else:
            row.value = data
            row.updated_by = actor
            row.updated_at = utcnow()

    invalidate_tunnel_cache()
    log.info("network.tunnel_configured", url=raw_url, kind=kind, actor=actor)
    return {
        "ok": True,
        "tunnel_url": raw_url,
        "tunnel_kind": kind,
        "upload_url": f"{raw_url}/upload",
    }


@router.delete("/network/tunnel")
def clear_tunnel_config(
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Remove the stored public tunnel configuration."""
    with session_scope() as session:
        row = session.get(SettingRow, KEY_TUNNEL)
        if row is not None:
            session.delete(row)

    invalidate_tunnel_cache()
    log.info("network.tunnel_cleared", actor=actor)
    return {"ok": True, "cleared": True}


@router.post("/network/tunnel/test")
def test_tunnel_reachability(
    payload: TunnelTestIn | None = None,
    _: str = Depends(require_operator),
) -> dict[str, Any]:
    """Test whether the public tunnel URL is reachable over the Internet and routes back to our app."""
    target_url = payload.url.strip() if payload and payload.url else None
    if not target_url:
        stored = get_stored_tunnel(bypass_cache=True)
        if not stored or not stored.get("url"):
            raise HTTPException(
                status_code=400, detail="No tunnel URL provided or configured to test."
            )
        target_url = stored["url"]

    target_url = target_url.rstrip("/")
    if not target_url.startswith("http://") and not target_url.startswith("https://"):
        target_url = f"https://{target_url}"

    upload_endpoint = f"{target_url}/upload"
    health_endpoint = f"{target_url}/api/v1/health"

    try:
        with httpx.Client(timeout=8.0, follow_redirects=True, verify=False) as client:
            upload_resp = client.get(upload_endpoint)
            if upload_resp.status_code == 200 and (
                "TG Sell" in upload_resp.text
                or "Account" in upload_resp.text
                or "upload" in upload_resp.text
            ):
                return {
                    "ok": True,
                    "reachable": True,
                    "status_code": upload_resp.status_code,
                    "url": target_url,
                    "kind": detect_tunnel_kind(target_url),
                    "message": "Tunnel is alive! Account upload portal verified over public HTTPS.",
                }
            health_resp = client.get(health_endpoint)
            if health_resp.status_code == 200:
                return {
                    "ok": True,
                    "reachable": True,
                    "status_code": health_resp.status_code,
                    "url": target_url,
                    "kind": detect_tunnel_kind(target_url),
                    "message": "Tunnel is alive! Backend API answered cleanly.",
                }
            return {
                "ok": False,
                "reachable": False,
                "status_code": upload_resp.status_code,
                "url": target_url,
                "message": f"Tunnel answered with HTTP status {upload_resp.status_code}.",
            }
    except Exception as exc:
        return {
            "ok": False,
            "reachable": False,
            "url": target_url,
            "error": str(exc),
            "message": f"Could not reach tunnel: {exc}",
        }
