"""The application: API, worker and static frontend in one process.

One process, one port, one log. The worker runs in the same event loop as the API
because the work is I/O-bound conversation, and because a second process to protect a
few hundred dollars of stock is not a trade worth making until it is.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, worker
from .api import errors
from .api.routes import accounts, buyers, health, imports, ops, sales, sellers, selling
from .api.routes import auth as auth_routes
from .config import get_settings
from .infra.db import session_scope
from .infra.logging import configure_logging, get_logger
from .schema import ensure_schema
from .services import auth as auth_service
from .services import settlement
from .services.buyers import seed_buyers

log = get_logger("app")

_worker_task: asyncio.Task | None = None
_stop_event: asyncio.Event | None = None

WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


def worker_is_running() -> bool:
    return _worker_task is not None and not _worker_task.done()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    global _worker_task, _stop_event

    settings = get_settings()
    configure_logging(settings)
    settings.ensure_dirs()
    ensure_schema()

    from .cli import check_runtime_imports

    for problem in check_runtime_imports():
        log.error("startup.dependency_missing", detail=problem)

    reclaimed = worker.recover_stale_leases()
    if reclaimed:
        log.info("startup.leases_reclaimed", count=reclaimed)

    # Nothing is ever re-sent automatically: ambiguity stops and asks (I9).
    recovery = settlement.recover()
    if any(recovery.values()):
        log.warning("startup.recovery", **{k: len(v) for k, v in recovery.items()})

    with session_scope() as session:
        if auth_service.autounlock_from_settings(session):
            log.warning("startup.autounlocked", reason="TGSELL_PASSPHRASE is set")
        seeded = seed_buyers(session)
        if seeded:
            log.info("startup.buyers_seeded", keys=",".join(seeded))

    _stop_event = asyncio.Event()
    _worker_task = (
        asyncio.create_task(worker.loop(_stop_event), name="tgsell-worker")
        if settings.worker_enabled
        else None
    )
    log.info(
        "startup.ready",
        version=__version__,
        data_dir=str(settings.data_dir),
        safe_mode=settings.safe_mode,
    )

    try:
        yield
    finally:
        if _stop_event is not None:
            _stop_event.set()
        if _worker_task is not None:
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(_worker_task, timeout=10)
        log.info("shutdown.complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title="TG Sell Automations",
        version=__version__,
        description=(
            "Inventory, prices and recorded sales for Telegram accounts. "
            "P0: import and inventory only — nothing here connects to Telegram."
        ),
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    errors.install(app)

    api_prefix = "/api/v1"
    app.include_router(health.router, prefix=api_prefix)
    app.include_router(auth_routes.router, prefix=api_prefix)
    app.include_router(accounts.router, prefix=api_prefix)
    app.include_router(imports.router, prefix=api_prefix)
    app.include_router(buyers.router, prefix=api_prefix)
    app.include_router(sales.router, prefix=api_prefix)
    app.include_router(selling.router, prefix=api_prefix)
    app.include_router(ops.router, prefix=api_prefix)
    app.include_router(sellers.router, prefix=api_prefix)

    if WEB_DIST.is_dir():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            # This route is last, so it is what an unknown /api/ path falls through to. It
            # must answer as the API does — a bare {"detail": ...} has no `code`, and the
            # client switches on `code`, so the UI would show "undefined" and no reason.
            if full_path.startswith("api/"):
                return errors.problem(
                    status=404,
                    code="request.not_found",
                    title="No such endpoint",
                    detail=f"There is no endpoint at /{full_path}.",
                    instance=f"/{full_path}",
                )
            candidate = WEB_DIST / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(WEB_DIST / "index.html")
    else:

        @app.get("/", include_in_schema=False)
        async def no_frontend() -> JSONResponse:
            return JSONResponse(
                {
                    "app": "TG Sell Automations",
                    "version": __version__,
                    "note": "The frontend is not built yet. Run: cd app/web && npm install && npm run build",
                    "api": "/api/docs",
                }
            )

    return app


app = create_app()
