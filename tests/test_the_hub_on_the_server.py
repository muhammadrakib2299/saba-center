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


# ------------------------------------------------------------------ the staff process (H-16, D220)


def test_the_staff_process_is_on_no_network_the_proxy_is_on() -> None:
    """`hub-staff` answers center's app alone: the network the two share, and the hub's
    database's -- never `edge`, where Caddy, the website and (through Caddy) the internet are."""
    staff = service("hub-staff")
    assert set(staff["networks"]) == {"center-hub", "hub-db"}
    assert staff["networks"]["center-hub"] == {"aliases": ["hub-staff"]}
    assert compose()["networks"]["center-hub"] == {"internal": True}
    assert "center-hub" in service("app")["networks"]
    assert "center-hub" not in service("hub")["networks"]
    for name in ("hub-postgres", "hub-migrate"):
        assert "center-hub" not in service(name)["networks"], name


def test_the_staff_process_is_the_hubs_image_running_its_staff_routes_unprivileged() -> None:
    staff = service("hub-staff")
    assert staff["command"] == ["python", "-m", "app.hub", "staff"]
    assert staff["build"] == {"context": "..", "dockerfile": "deploy/hub.Dockerfile"}
    assert staff["read_only"] is True
    assert staff["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in staff["security_opt"]
    assert "8771/hub/v1/health" in " ".join(staff["healthcheck"]["test"])
    environment = staff["environment"]
    assert environment["SABA_HUB_DATABASE_URL"].startswith("postgresql+pg8000://saba_hub_app:")
    assert "HUB_DASHBOARD_PUBLIC_KEY" in environment["SABA_HUB_DASHBOARD_PUBLIC_KEY"]
    assert "PRIVATE" not in str(staff)
    assert "HUB_DB_OWNER_PASSWORD" not in str(staff)


def test_the_app_holds_the_private_half_and_reads_the_staff_process_by_name() -> None:
    environment = service("app")["environment"]
    assert environment["TGSELL_HUB_STAFF_URL"] == "http://hub-staff:8771"
    assert "HUB_DASHBOARD_PRIVATE_KEY" in environment["TGSELL_HUB_DASHBOARD_KEY"]
    assert "HUB_DASHBOARD_PUBLIC_KEY" not in str(service("app"))


def test_every_deploy_makes_the_key_once_and_proves_the_staff_process_is_private() -> None:
    script = (DEPLOY / "deploy.sh").read_text("utf-8")
    assert "openssl genpkey -algorithm ed25519" in script
    # Made only when missing: a deploy never replaces a pair that is there.
    assert "if ! grep -q '^HUB_DASHBOARD_PRIVATE_KEY=..' .env" in script
    assert "saba-center-hub-staff-1" in script
    assert 'hub_staff.read("overview"' in script
    assert "http://hub-staff:8771/hub/v1/health" in script


def test_clients_files_wait_on_a_volume_of_the_hubs_own() -> None:
    """H-20: the sealed files arrive on the hub's own volume; its root filesystem stays
    read-only, and nothing but the hub's two doors and its worker (H-21) mounts that volume.

    The second door is the staff process (H-27, D234): center hands in the files a client sent
    to center's /upload, so it writes where the programs' door does. It holds the intake key's
    public half to give center, and no key that opens anything."""
    for name in ("hub", "hub-staff"):
        door = service(name)
        assert door["read_only"] is True, name
        assert door["environment"]["SABA_HUB_INTAKE_DIR"] == "/var/lib/saba-hub/intake", name
        assert "hub-intake:/var/lib/saba-hub/intake" in door["volumes"], name
    staff = service("hub-staff")["environment"]
    assert "SABA_HUB_INTAKE_PUBLIC_KEY" in staff
    assert not {"SABA_HUB_SIGNING_KEY", "SABA_HUB_INTAKE_PRIVATE_KEY", "SABA_HUB_FILES_DIR"} & set(
        staff
    )
    for name, spec in compose()["services"].items():
        if name not in ("hub", "hub-staff", "hub-worker"):
            assert "hub-intake" not in str(spec.get("volumes", [])), name
    dockerfile = (DEPLOY / "hub.Dockerfile").read_text("utf-8")
    assert "chown hub:hub /var/lib/saba-hub/intake" in dockerfile


def test_the_worker_has_no_way_out_and_alone_holds_the_secret_keys() -> None:
    """H-21 (D223): the worker reaches the hub's database and nothing else, runs read-only and
    bounded, and is the only service given the intake private key, the master key and the
    blind-index key."""
    worker = service("hub-worker")
    assert worker["command"] == ["python", "-m", "app.hub", "worker"]
    assert worker["networks"] == ["hub-db"]
    assert worker["read_only"] is True
    assert worker["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in worker["security_opt"]
    assert worker["mem_limit"] and worker["pids_limit"]
    assert set(worker["volumes"]) == {
        "hub-intake:/var/lib/saba-hub/intake",
        "hub-files:/var/lib/saba-hub/files",
    }
    secrets = ("HUB_INTAKE_PRIVATE_KEY", "HUB_MASTER_KEY", "HUB_BLIND_KEY")
    for name in secrets:
        assert name in str(worker["environment"]), name
    for other, spec in compose()["services"].items():
        if other == "hub-worker":
            continue
        for name in secrets:
            assert name not in str(spec.get("environment", {})), (other, name)
    # The door publishes the intake key's public half and signs it; it holds no private half.
    # It reads the stored files (H-31), which it cannot open, and writes none.
    assert "hub-files:/var/lib/saba-hub/files:ro" in service("hub")["volumes"]
    hub = service("hub")["environment"]
    assert "HUB_INTAKE_PUBLIC_KEY" in hub["SABA_HUB_INTAKE_PUBLIC_KEY"]
    assert "HUB_SIGNING_KEY" in hub["SABA_HUB_SIGNING_KEY"]


def test_every_deploy_makes_the_hubs_keys_once_with_the_hubs_own_image() -> None:
    script = (DEPLOY / "deploy.sh").read_text("utf-8")
    assert "docker build --quiet -f hub.Dockerfile -t saba-hub:latest .." in script
    assert '-m app.hub.make_keys > "$made"' in script
    assert 'cat "$made" >> .env' in script
    # The keys already there are listed with `if`: `grep && echo` ends the loop on a failure when
    # the last key is missing, and `set -e` then stops the deploy without a word.
    assert 'if grep -q "^${key}=.." .env; then echo "$key"; fi' in script
    # Only the keys not there yet: a new master key would leave every stored account unopenable.
    assert 'grep -q "^${key}=.." .env || echo "$key"' in script
    assert "the worker holds its keys" in script
