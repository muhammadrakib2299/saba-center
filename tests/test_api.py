"""The HTTP surface: auth, CSRF, redaction, inventory, the import report.

The redaction test is the important one. It walks every response model in the API and
asserts that no field named in the secret list exists — I7 enforced by a test rather than
by code review.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.api import schemas
from app.server.api.schemas import FORBIDDEN_FIELDS
from app.server.services import auth
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE, make_pair, make_session_file, make_sidecar

CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text


def _response_schema_names(openapi: dict) -> set[str]:
    """Every component schema reachable from a response body."""
    reachable: set[str] = set()

    def walk_ref(ref: str) -> None:
        name = ref.rsplit("/", 1)[-1]
        if name in reachable:
            return
        reachable.add(name)
        walk(openapi["components"]["schemas"].get(name, {}))

    def walk(node) -> None:
        if isinstance(node, dict):
            if "$ref" in node:
                walk_ref(node["$ref"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for methods in openapi.get("paths", {}).values():
        for operation in methods.values():
            if isinstance(operation, dict):
                walk(operation.get("responses", {}))
    return reachable


class TestRedaction:
    def test_no_response_body_can_carry_a_secret(self, client: TestClient) -> None:
        """I7 — the mechanism, not the convention.

        Walks the generated OpenAPI document rather than the module, so this covers what
        the server actually sends, including anything a future route introduces.
        """
        openapi = client.get("/api/openapi.json").json()
        components = openapi["components"]["schemas"]

        offenders: list[str] = []
        for name in _response_schema_names(openapi):
            for field in components.get(name, {}).get("properties", {}):
                if field.lower() in FORBIDDEN_FIELDS:
                    offenders.append(f"{name}.{field}")
        assert offenders == []

    def test_request_models_may_take_a_passphrase(self) -> None:
        """The passphrase has to arrive somehow; it just never goes back out."""
        assert "passphrase" in schemas.UnlockRequest.model_fields
        assert inspect.isclass(schemas.UnlockRequest)

    def test_account_detail_shows_the_2fa_gap_without_the_password(
        self, client: TestClient, data_dir: Path, tmp_path: Path
    ) -> None:
        source = tmp_path / "delivery"
        make_pair(source, "2385912118", twoFA="cloud-password-secret")
        from app.server.services.importing import Importer

        Importer().run(source)

        _unlock(client)
        body = client.get("/api/v1/accounts/2385912118").json()

        assert body["twofa_present"] is True
        assert body["twofa_password_stored"] is True
        assert "cloud-password-secret" not in client.get("/api/v1/accounts/2385912118").text
        assert "api_hash" not in body


class TestAuth:
    def test_locked_by_default(self, client: TestClient) -> None:
        auth.lock()
        response = client.get("/api/v1/accounts")
        assert response.status_code == 401
        assert response.json()["code"] == "auth.locked"

    def test_unlock_then_read(self, client: TestClient) -> None:
        _unlock(client)
        assert client.get("/api/v1/accounts").status_code == 200

    def test_wrong_passphrase_is_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/unlock", json={"passphrase": "not-the-passphrase"}, headers=CSRF
        )
        assert response.status_code == 401
        assert response.json()["code"] == "auth.locked"

    def test_lock_clears_the_session(self, client: TestClient) -> None:
        _unlock(client)
        assert client.post("/api/v1/auth/lock", headers=CSRF).status_code == 200
        assert client.get("/api/v1/accounts").status_code == 401

    def test_mutation_without_the_csrf_header_is_blocked(self, client: TestClient) -> None:
        """T5: any page in the operator's browser can reach 127.0.0.1."""
        _unlock(client)
        response = client.post("/api/v1/accounts/bulk", json={"action": "hold", "phones": ["1"]})
        assert response.status_code == 403
        assert response.json()["code"] == "request.csrf"


class TestErrors:
    def test_unknown_account_is_a_problem_document(self, client: TestClient) -> None:
        _unlock(client)
        response = client.get("/api/v1/accounts/999999999")
        assert response.status_code == 404
        body = response.json()
        assert body["code"] == "resource.not_found"
        assert body["type"].endswith("resource.not_found")
        assert "correlation_id" in body

    def test_a_bad_import_path_fails_fast(self, client: TestClient, tmp_path: Path) -> None:
        _unlock(client)
        response = client.post(
            "/api/v1/imports",
            json={"source_path": str(tmp_path / "nowhere")},
            headers=CSRF,
        )
        assert response.status_code == 422
        assert response.json()["code"] == "import.path_invalid"


class TestImportFlow:
    def test_import_runs_as_a_task_and_produces_a_report(
        self, client: TestClient, data_dir: Path, tmp_path: Path
    ) -> None:
        source = tmp_path / "delivery"
        make_pair(source, "2385912118")
        # An orphan, on purpose — and a lone *sidecar* since §209, because a lone session in a
        # delivery that has readable sidecars beside it is rebuilt and imported now. What this
        # test is about is the report reaching the operator through the API with a quarantine
        # in it, so it keeps a quarantine in it.
        make_sidecar(source / "34643850914.json", "34643850914")

        _unlock(client)
        accepted = client.post(
            "/api/v1/imports", json={"source_path": str(source), "note": "api test"}, headers=CSRF
        )
        assert accepted.status_code == 202
        task_id = accepted.json()["id"]

        assert run_once() is True  # the worker, driven explicitly

        task = client.get(f"/api/v1/tasks/{task_id}").json()
        assert task["state"] == "done"

        report = client.get(f"/api/v1/imports/{task['result']['import_id']}/report").json()
        assert report["found"] == 2
        assert report["imported"] == 1
        assert report["quarantined"] == 1
        assert report["reconciles"] is True
        assert report["by_country"] == {"cv": 1}
        # The report never leaks a full number.
        assert all("…" in item["phone_masked"] for item in report["items"])

    def test_quarantine_is_visible(
        self, client: TestClient, data_dir: Path, tmp_path: Path
    ) -> None:
        source = tmp_path / "delivery"
        make_session_file(source / "34643850914.session")
        from app.server.services.importing import Importer

        Importer().run(source)

        _unlock(client)
        rows = client.get("/api/v1/quarantine").json()
        assert len(rows) == 1
        assert rows[0]["reason"] == "orphan_session"
        assert rows[0]["resolved_at"] is None


class TestInventory:
    @pytest.fixture()
    def seeded(self, client: TestClient, data_dir: Path, tmp_path: Path) -> TestClient:
        source = tmp_path / "delivery"
        make_pair(source, "2385912118")  # cv
        make_pair(source, "34643850914")  # es
        make_pair(source, "963992400915", twoFA="secret")  # sy, 2FA
        from app.server.services.importing import Importer

        Importer().run(source)
        _unlock(client)
        return client

    def test_list_and_filter(self, seeded: TestClient) -> None:
        everything = seeded.get("/api/v1/accounts").json()
        assert everything["total"] == 3

        spain = seeded.get("/api/v1/accounts", params={"country": "es"}).json()
        assert spain["total"] == 1
        assert spain["items"][0]["country_iso"] == "es"

        with_2fa = seeded.get("/api/v1/accounts", params={"has_2fa": True}).json()
        assert with_2fa["total"] == 1

    def test_search_matches_a_phone_suffix(self, seeded: TestClient) -> None:
        found = seeded.get("/api/v1/accounts", params={"q": "850914"}).json()
        assert found["total"] == 1

    def test_stats(self, seeded: TestClient) -> None:
        body = seeded.get("/api/v1/accounts/stats").json()
        assert body["total"] == 3
        assert body["by_availability"] == {"unverified": 3}
        assert body["by_country"]["es"] == 1

    def test_hold_and_release(self, seeded: TestClient) -> None:
        held = seeded.post(
            "/api/v1/accounts/bulk",
            json={"action": "hold", "phones": ["2385912118"], "reason": "keeping this one"},
            headers=CSRF,
        ).json()
        assert held["changed"] == 1

        detail = seeded.get("/api/v1/accounts/2385912118").json()
        assert detail["availability"] == "held"
        assert detail["held_reason"] == "keeping this one"
        assert any(e["kind"] == "held" for e in detail["events"])

        seeded.post(
            "/api/v1/accounts/bulk",
            json={"action": "release", "phones": ["2385912118"]},
            headers=CSRF,
        )
        assert seeded.get("/api/v1/accounts/2385912118").json()["availability"] == "sellable"

    def test_a_bad_row_does_not_abort_a_bulk_action(self, seeded: TestClient) -> None:
        body = seeded.post(
            "/api/v1/accounts/bulk",
            json={"action": "hold", "phones": ["2385912118", "000000000"]},
            headers=CSRF,
        ).json()
        assert body["changed"] == 1
        assert len(body["skipped"]) == 1


class TestHealth:
    def test_health_is_readable_while_locked(self, client: TestClient) -> None:
        auth.lock()
        body = client.get("/api/v1/health").json()
        assert body["status"] == "ok"
        assert body["safe_mode"] is True
        assert body["vault_unlocked"] is False

    def test_the_suite_runs_without_a_background_worker(self, client: TestClient) -> None:
        """The `client` fixture drives tasks explicitly; no loop may compete with it.

        This is a harness invariant, not a feature. When the loop *is* running it claims
        leases the test meant to claim, so a `_drain()` that stops because the queue looks
        empty returns while an import is still in flight — and the assertion that follows
        reads a half-built world. It fails only where the machine is slow enough to lose
        the race, which is CI, never a workstation. Nothing enforced this before: the
        fixture's docstring promised the loop was off and no code turned it off.
        """
        assert client.get("/api/v1/health").json()["worker_running"] is False


class TestPassphraseHandling:
    """A copied passphrase almost always carries a trailing space."""

    def test_surrounding_whitespace_is_ignored(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/unlock",
            json={"passphrase": f"  {TEST_PASSPHRASE}\n"},
            headers=CSRF,
        )
        assert response.status_code == 200
        assert response.json()["authenticated"] is True

    def test_a_genuinely_wrong_passphrase_still_fails(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/unlock", json={"passphrase": f"{TEST_PASSPHRASE}x"}, headers=CSRF
        )
        assert response.status_code == 401


def test_runtime_dependencies_are_actually_importable() -> None:
    """The gap that shipped a broken build.

    Every other test runs against an in-memory Telegram, so a missing client passes the
    whole suite and fails on the operator's first real command. This one imports the real
    libraries the features need.
    """
    from app.server.cli import check_runtime_imports

    assert check_runtime_imports() == []
