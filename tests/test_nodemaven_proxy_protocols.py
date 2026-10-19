"""Tests for NodeMaven dual-protocol proxy auto-detection, normalization, and fallback."""

from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.sidecar import _parse_proxy
from app.server.infra.telegram.gateway import ProxySpec
from app.server.infra.telegram.telethon_gateway import _proxy_tuple
from app.server.services import proxies as proxy_service


def test_sidecar_nodemaven_port_protocol_normalization():
    # Port 8080 should auto-normalize to http even if registrator marked it as 2 (SOCKS5)
    p_8080 = _parse_proxy([2, "gate.nodemaven.com", 8080, True, "user", "pass"])
    assert p_8080 is not None
    assert p_8080.kind == "http"
    assert p_8080.port == 8080
    assert p_8080.host == "gate.nodemaven.com"

    # Port 1080 should stay socks5
    p_1080 = _parse_proxy([2, "gate.nodemaven.com", 1080, True, "user", "pass"])
    assert p_1080 is not None
    assert p_1080.kind == "socks5"
    assert p_1080.port == 1080


def test_sidecar_nodemaben_typo_correction():
    # gate.nodemaben.com should auto-correct to gate.nodemaven.com
    p_typo = _parse_proxy([2, "gate.nodemaben.com", 8080, True, "user", "pass"])
    assert p_typo is not None
    assert p_typo.host == "gate.nodemaven.com"
    assert p_typo.kind == "http"


def test_sidecar_string_proxy_parsing():
    p_str = _parse_proxy("gate.nodemaven.com:8080:testuser:testpass")
    assert p_str is not None
    assert p_str.kind == "http"
    assert p_str.host == "gate.nodemaven.com"
    assert p_str.port == 8080
    assert p_str.username == "testuser"
    assert p_str.password == "testpass"


def test_resolved_value_normalization():
    raw_val = ProxyValue(
        kind="socks5",
        host="gate.nodemaben.com",
        port=8080,
        rdns=True,
        username="user1",
        password="pass1",
    )
    resolved = proxy_service.resolved_value(raw_val)
    assert resolved is not None
    assert resolved.host == "gate.nodemaven.com"
    assert resolved.kind == "http"
    assert resolved.port == 8080


def test_telethon_gateway_proxy_tuple_mapping():
    # HTTP proxy on 8080 maps to Telethon proxy type 3
    spec_8080 = ProxySpec(
        kind="socks5",  # Even if spec arrived with socks5, port 8080 on NodeMaven normalizes
        host="gate.nodemaben.com",
        port=8080,
        username="u",
        password="p",
    )
    t = _proxy_tuple(spec_8080)
    assert t is not None
    # Tuple format: (proxy_type, host, port, rdns, username, password)
    assert t[0] == 3  # HTTP type
    assert t[1] == "gate.nodemaven.com"
    assert t[2] == 8080

    # SOCKS5 proxy on 1080 maps to Telethon proxy type 2
    spec_1080 = ProxySpec(
        kind="socks5",
        host="gate.nodemaven.com",
        port=1080,
        username="u",
        password="p",
    )
    t2 = _proxy_tuple(spec_1080)
    assert t2 is not None
    assert t2[0] == 2  # SOCKS5 type
    assert t2[1] == "gate.nodemaven.com"
    assert t2[2] == 1080
