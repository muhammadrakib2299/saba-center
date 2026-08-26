"""Phase 2 — scoped proxy checks, controllable preview probing, validation.

Three audit findings pinned here:

* Post-import `check_proxies` ignored its `import_id` and checked every proxy. The task
  now carries the import's `proxy_ids`, and the handler checks exactly those. "Check every
  exit" remains `proxies.check_all` (the hourly job) as a separate, explicitly named path.
* The preview always probed proxies. `ImportPreviewRequest.check_proxies` now controls it,
  end to end: checkbox → client body → schema → route → `preview(check_proxies=...)`.
* `ImportRequest.note` and `list_imports.limit` had no bounds.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Proxy, Task
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer, preview, schedule_scan
from app.server.worker import _check_proxies
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE_A = "2385912118"  # +238 Cape Verde
PHONE_B = "34643850914"  # +34 Spain

PROXY_ONE = [2, "203.0.113.10", 1000, True, "user-one", "password-one"]
PROXY_TWO = [2, "203.0.113.11", 1000, True, "user-two", "password-two"]


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


# ------------------------------------------------------- scoped post-import check


def test_post_import_proxy_check_names_only_the_imports_proxies(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A, proxy=PROXY_ONE)
    make_pair(source, PHONE_B, proxy=PROXY_TWO)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        proxies = sorted(p.id for p in session.scalars(select(Proxy)))
        schedule_scan(session, report.import_id, verify=False, proxies=True)
        task = session.scalar(select(Task).where(Task.kind == "check_proxies"))
        assert task is not None
        payload_ids = sorted(task.payload["proxy_ids"])

    assert len(proxies) == 2, "two distinct exits were extracted from the sidecars"
    assert payload_ids == proxies


def test_check_proxies_handler_checks_only_requested_proxies(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, list[int]] = {}

    def fake_check_ids(session, proxy_ids):
        calls["ids"] = list(proxy_ids)
        return []

    monkeypatch.setattr(proxy_service, "check_ids", fake_check_ids)
    _check_proxies({"proxy_ids": [7, 8]})
    assert calls["ids"] == [7, 8]


def test_check_proxies_handler_without_ids_still_checks_all(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"all": False}

    def fake_check_all(session):
        calls["all"] = True
        return []

    monkeypatch.setattr(proxy_service, "check_all", fake_check_all)
    _check_proxies({})
    assert calls["all"] is True, "the hourly job payload has no proxy_ids"


# -------------------------------------------------------- preview proxy control


def test_preview_skips_proxy_probing_when_asked(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "src"
    make_pair(source, PHONE_A)

    def boom(proxies, *, timeout_s=0):
        raise AssertionError("check_proxies=False must not probe the network")

    monkeypatch.setattr(proxy_service, "probe_many", boom)

    report = preview(source, check_proxies=False)
    assert report.items[0].proxy_code is None
    assert report.proxy_failing == 0


def test_preview_endpoint_honours_the_check_proxies_flag(
    data_dir: Path, client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "src"
    make_pair(source, PHONE_A)
    _unlock(client)

    probed: list[int] = []

    def fake_probe_many(proxies, *, timeout_s=0):
        probed.append(1)
        return {}

    monkeypatch.setattr(proxy_service, "probe_many", fake_probe_many)

    body = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(source), "check_proxies": False},
        headers=CSRF,
    ).json()
    assert body["items"][0]["proxy_code"] is None
    assert probed == [], "no network probe when check_proxies is false"

    client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(source), "check_proxies": True},
        headers=CSRF,
    )
    assert probed == [1], "one probe (one distinct exit) when check_proxies is true"


# ------------------------------------------------------------------- validation


def test_import_note_is_bounded(client, tmp_path: Path) -> None:
    _unlock(client)
    too_long = client.post(
        "/api/v1/imports",
        json={"source_path": str(tmp_path), "note": "x" * 501},
        headers=CSRF,
    )
    assert too_long.status_code == 422

    fine = client.post(
        "/api/v1/imports",
        json={"source_path": str(tmp_path), "note": "x" * 500},
        headers=CSRF,
    )
    assert fine.status_code == 202


def test_list_imports_limit_is_bounded(client) -> None:
    _unlock(client)
    assert client.get("/api/v1/imports?limit=0").status_code == 422
    assert client.get("/api/v1/imports?limit=1000").status_code == 422
    assert client.get("/api/v1/imports?limit=50").status_code == 200
