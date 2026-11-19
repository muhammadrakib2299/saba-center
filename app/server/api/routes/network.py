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
from ...services import device_permissions
from ..deps import pc_only, require_operator, require_permission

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
    """The tunnel the operator chose: saved in Settings, or ``TGSELL_TUNNEL_URL``.

    Only these are trusted as a host (``deps.host_allowed``). An ngrok merely found running on
    :4040 is not — that would publish the delivery routes the moment anyone started ngrok on
    this machine, for any reason — so :func:`detected_ngrok_tunnel` only *offers* it.
    Read on every request from a host that is not loopback, so it is cached and never touches
    the network.
    """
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
                data.setdefault("source", "settings")
                result = data
    except Exception:
        log.warning("network.tunnel_read_failed", exc_info=True)

    if result is None and env_tunnel:
        result = {
            "url": env_tunnel.rstrip("/"),
            "kind": detect_tunnel_kind(env_tunnel),
            "source": "environment",
            "active": True,
        }

    _TUNNEL_CACHE["val"] = result
    _TUNNEL_CACHE["ts"] = now
    return result


def detected_ngrok_tunnel() -> str | None:
    """The HTTPS address of an ngrok running on this machine, if its inspect API answers."""
    try:
        with httpx.Client(timeout=0.4) as client:
            resp = client.get("http://127.0.0.1:4040/api/tunnels")
            if resp.status_code == 200:
                for t in resp.json().get("tunnels", []):
                    pub = str(t.get("public_url", ""))
                    if pub.startswith("https://"):
                        return pub.rstrip("/")
    except Exception:
        return None
    return None


def get_configured_tunnel_host() -> str | None:
    """Return hostname of the configured public tunnel if set."""
    tunnel = get_stored_tunnel()
    if tunnel and tunnel.get("url"):
        try:
            return urlparse(tunnel["url"]).hostname
        except ValueError:
            return None
    return None


# The older spelling is still answered for any saved link, but documented once: two paths on
# one function gave the OpenAPI document two operations with one id, which FastAPI warns about
# on every start.
@router.get("/network-info", include_in_schema=False)
@router.get("/network/info")
def get_network_info(_: str = Depends(require_operator)) -> dict[str, Any]:
    """Return local LAN and public tunnel (Cloudflare / Ngrok) connection details.

    On the copy on a server (**D125**) the answer is the site's own public address: what a
    partner uploads to and what another program -- the desktop app among them -- is pointed
    at. Until 2026-11-19 it was worked out as on a PC, from the container's address on its own
    network, so the page there offered an upload link and a push address nobody outside could
    reach. There is no LAN, no tunnel and no device permission to ask on a server.
    """
    settings = get_settings()
    if settings.server_mode:
        return _on_a_server(settings.public_url or "")
    device_permissions.require_capability("Network Diagnostics")
    lan_ip = get_lan_ip()
    port = settings.port
    is_lan = lan_ip != "127.0.0.1"
    lan_url = f"http://{lan_ip}:{port}"
    local_url = f"http://127.0.0.1:{port}"

    tunnel = get_stored_tunnel()
    tunnel_url = tunnel["url"].rstrip("/") if tunnel and tunnel.get("url") else None
    tunnel_kind = tunnel.get("kind") if tunnel else None
    detected = None if tunnel_url else detected_ngrok_tunnel()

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
        "detected_tunnel_url": detected,
        "hostname": socket.gethostname(),
        "wifi_connected": is_lan,
        "upload_endpoint": f"{public_url}/upload",
        "push_endpoint": f"{public_url}/api/v1/imports/push",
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
        "upload_endpoint": f"{public_url}/upload",
        "push_endpoint": f"{public_url}/api/v1/imports/push",
    }


# A tunnel gives a PC an address outside its WiFi. The copy on a server has its own, and a
# tunnel there would be a second public door nobody chose: refused in one sentence (2026-11-19).
_NOT_ON_A_SERVER = Depends(pc_only("A tunnel"))


@router.put("/network/tunnel", dependencies=[_NOT_ON_A_SERVER])
def set_tunnel_config(
    payload: TunnelConfigIn,
    actor: str = Depends(require_operator),
    _: object = Depends(require_permission("settings.manage")),
) -> dict[str, Any]:
    """Configure or update the public HTTPS reverse tunnel URL."""
    raw_url = payload.url.strip().rstrip("/")
    if not re.match(r"^https?://[a-zA-Z0-9_\-\.:]+", raw_url):
        raise HTTPException(
            status_code=400, detail="Invalid tunnel URL. Must start with http:// or https://"
        )
    # The tunnel publishes the upload portal, and the key with it, on the Internet: plain
    # http there is the key in clear. Loopback is the one place http is fine (a local test).
    if not _tunnel_target_allowed(raw_url, saving=True):
        raise HTTPException(
            status_code=400,
            detail="A tunnel URL must be https:// — it carries the upload key over the Internet.",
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


@router.delete("/network/tunnel", dependencies=[_NOT_ON_A_SERVER])
def clear_tunnel_config(
    actor: str = Depends(require_operator),
    _: object = Depends(require_permission("settings.manage")),
) -> dict[str, Any]:
    """Remove the stored public tunnel configuration."""
    with session_scope() as session:
        row = session.get(SettingRow, KEY_TUNNEL)
        if row is not None:
            session.delete(row)

    invalidate_tunnel_cache()
    log.info("network.tunnel_cleared", actor=actor)
    return {"ok": True, "cleared": True}


def _is_our_refusal(resp: httpx.Response) -> bool:
    try:
        return resp.json().get("code") == "request.csrf"
    except ValueError:
        return False


def _tunnel_target_allowed(url: str, *, saving: bool = False) -> bool:
    """May this app be asked to fetch, or to publish itself at, this address?

    ``https`` only, except loopback. Never a private or link-local address, and never a
    bare IP on the Internet: the test endpoint fetches whatever it is given and reports what
    came back, which made it a probe of ``127.0.0.1:4040``, the router and the LAN for any
    caller holding a read key. A tunnel has a public hostname; that is all this accepts.
    """
    import ipaddress
    from urllib.parse import urlparse

    try:
        parts = urlparse(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if host == "localhost" or (ip is not None and ip.is_loopback):
        # A local address may be *saved* (a tunnel pointed at this machine, for a test), but
        # the reachability test fetching ``127.0.0.1:4040`` is the ngrok-inspector probe.
        return saving and parts.scheme in ("http", "https")
    if ip is not None:
        # Private, link-local, reserved, or simply an IP: a tunnel is a name.
        return False
    return parts.scheme == "https"


@router.post("/network/tunnel/test", dependencies=[_NOT_ON_A_SERVER])
def test_tunnel_reachability(
    payload: TunnelTestIn | None = None,
    _: str = Depends(require_operator),
    __: object = Depends(require_permission("settings.manage")),
) -> dict[str, Any]:
    """Test whether the public tunnel URL is reachable over the Internet and routes back to our app."""
    device_permissions.require_capability("Network Diagnostics")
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
    if not _tunnel_target_allowed(target_url):
        raise HTTPException(
            status_code=400,
            detail="Only a public https:// tunnel address can be tested from here.",
        )

    upload_endpoint = f"{target_url}/upload"

    try:
        # No redirects: a 3xx to somewhere else is not this app answering.
        with httpx.Client(timeout=8.0, follow_redirects=False) as client:
            upload_resp = client.get(upload_endpoint)
            if upload_resp.status_code == 200 and (
                "Saba Center" in upload_resp.text or "TG Sell" in upload_resp.text
            ):
                return {
                    "ok": True,
                    "reachable": True,
                    "status_code": upload_resp.status_code,
                    "url": target_url,
                    "kind": detect_tunnel_kind(target_url),
                    "message": "Tunnel is alive! Account upload portal verified over public HTTPS.",
                }
            # A tunnel not saved yet reaches this app and is refused by it — this app's own
            # refusal is the proof the tunnel works. Only a saved tunnel's host is served.
            if upload_resp.status_code == 403 and _is_our_refusal(upload_resp):
                return {
                    "ok": True,
                    "reachable": True,
                    "status_code": upload_resp.status_code,
                    "url": target_url,
                    "kind": detect_tunnel_kind(target_url),
                    "message": (
                        "The tunnel reaches this app. Save it to open the upload portal through "
                        "it — until then this app refuses that address."
                    ),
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
            "error": type(exc).__name__,
            "message": "Could not reach the tunnel. The server log has the reason.",
        }
