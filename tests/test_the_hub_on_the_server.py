"""H-15 (D203): the hub on the server, as `deploy/` describes it -- held to its rules here, since
the server itself is only reached by a deploy.

The rules: nothing publishes a port; the hub's database sits on a network that reaches nothing
else; the hub connects as its own role, never as the database's owner, and the owner's address
goes only to the one-shot that migrates and provisions; the hub's image carries the hub and not
the desktop app, and runs as nobody in particular; every deploy makes the passwords once, waits
for the hub, and proves the two paths that matter.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def compose() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text("utf-8"))
    return loaded


def service(name: str) -> dict[str, Any]:
    found: dict[str, Any] = compose()["services"][name]
    return found


def test_nothing_on_the_server_publishes_a_port() -> None:
    for name, spec in compose()["services"].items():
        assert "ports" not in spec, f"{name} publishes a port: only Caddy may"


def test_the_hubs_database_is_on_a_network_that_reaches_nothing_else() -> None:
    assert compose()["networks"]["hub-db"] == {"internal": True}
    assert service("hub-postgres")["networks"] == ["hub-db"]
    assert service("hub-migrate")["networks"] == ["hub-db"]


def test_the_website_reaches_the_hub_as_hub_on_its_network() -> None:
    networks = service("hub")["networks"]
    assert networks["edge"] == {"aliases": ["hub"]}
    assert "hub-db" in networks
    assert compose()["networks"]["edge"] == {"name": "saba_edge", "external": True}


def test_the_hub_connects_as_its_own_role_and_only_the_one_shot_as_the_owner() -> None:
    hub = service("hub")["environment"]
    migrate = service("hub-migrate")["environment"]
    assert hub["SABA_HUB_DATABASE_URL"].startswith("postgresql+pg8000://saba_hub_app:")
    assert "HUB_DB_OWNER_PASSWORD" not in str(service("hub"))
    assert migrate["SABA_HUB_OWNER_DATABASE_URL"].startswith("postgresql+pg8000://saba_hub_owner:")
    assert service("hub-migrate")["command"] == ["python", "-m", "app.hub.provision"]
    assert service("hub")["depends_on"] == {
        "hub-migrate": {"condition": "service_completed_successfully"}
    }


def test_the_hub_runs_read_only_and_unprivileged() -> None:
    for name in ("hub", "hub-migrate"):
        spec = service(name)
        assert spec["read_only"] is True, name
        assert spec["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in spec["security_opt"], name
        assert spec["build"] == {"context": "..", "dockerfile": "deploy/hub.Dockerfile"}, name


def test_the_hub_asks_for_the_websites_keys_through_the_proxy() -> None:
    hub = service("hub")
    assert hub["environment"]["SABA_HUB_JWKS_URL"] == "https://${DOMAIN}/api/v1/center/jwks"
    assert hub["extra_hosts"] == ["${DOMAIN}:${TRUSTED_PROXY:-172.28.0.10}"]
    assert hub["environment"]["SABA_HUB_PUBLIC_URL"].startswith("https://hub.")


def test_the_hubs_image_carries_the_hub_alone_and_is_nobody() -> None:
    dockerfile = (DEPLOY / "hub.Dockerfile").read_text("utf-8")
    copied = [line for line in dockerfile.splitlines() if line.startswith("COPY")]
    assert copied == [
        "COPY requirements.txt ./",
        "COPY alembic.ini ./",
        "COPY app/hub ./app/hub",
    ]
    assert "\nUSER hub\n" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/hub/v1/health" in dockerfile
    assert 'CMD ["python", "-m", "app.hub"]' in dockerfile
    assert "!app/hub/**" in (ROOT / ".dockerignore").read_text("utf-8").splitlines()


def test_every_deploy_makes_the_passwords_once_waits_for_the_hub_and_proves_its_paths() -> None:
    script = (DEPLOY / "deploy.sh").read_text("utf-8")
    assert "for key in HUB_DB_OWNER_PASSWORD HUB_DB_APP_PASSWORD; do" in script
    assert 'if ! grep -q "^${key}=.." .env; then' in script  # once, never over a kept one
    assert "saba-center-hub-1" in script
    assert "http://hub:8770/hub/v1/health" in script
    assert "/api/v1/center/jwks" in script
