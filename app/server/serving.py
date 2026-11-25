"""Running the app under uvicorn — and, the part that needed writing, stopping it.

``serve`` used to be one call to ``uvicorn.run``. Two things about the way uvicorn stops were
wrong for this app, and both are fixed by owning the :class:`uvicorn.Server` (bugs.md §1, §2):

* **An open tab held Ctrl+C for ever.** uvicorn's graceful shutdown waits for every open
  connection before it stops the application, and ``GET /events`` stays open for as long as a
  tab does. The wait had no limit, and the force-quit could not break it: on Python 3.12 it still
  awaits ``asyncio.Server.wait_closed()``, which waits for every connection to drop. So
  :meth:`Server.shutdown` ends the live streams before uvicorn starts waiting, and
  ``timeout_graceful_shutdown`` bounds whatever else is open.

* **A second Ctrl+C skipped the app's own shutdown.** That is uvicorn's *force exit*: it never
  sends the application its shutdown, ``asyncio.run`` then cancels the lifespan task, and
  Starlette reports the cancellation as ``lifespan.shutdown.failed`` — the ``ERROR: Traceback …
  CancelledError`` the console showed, over a worker that was cancelled rather than stopped. The
  application's shutdown is bounded on its own (ten seconds for the worker), so it is run anyway.
"""

from __future__ import annotations

import copy
import socket
from typing import Any

import uvicorn
import uvicorn.config

from .config import get_settings
from .services import live

#: How long a stop waits for open requests once the live streams have ended. Nothing the
#: browser does takes this long; it bounds a download in progress, or a client that never hangs
#: up, after which uvicorn cancels what is left and carries on stopping.
SHUTDOWN_TIMEOUT_SECONDS = 5

#: uvicorn's own exit status for an application that never finished starting (``uvicorn.main``).
STARTUP_FAILURE = 3


class Server(uvicorn.Server):
    """uvicorn's server, with the two changes above. Everything else is uvicorn's."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        # Before uvicorn waits for connections to close: a live stream is one of them, and it
        # would otherwise be the one it waits on.
        live.close_streams()
        await super().shutdown(sockets=sockets)
        # A forced exit skipped the application's shutdown. Run it now — unless uvicorn did,
        # because the second Ctrl+C arrived while that shutdown was already under way.
        if self.force_exit and not lifespan_finished(self.lifespan):
            await self.lifespan.shutdown()


def lifespan_finished(lifespan: Any) -> bool:
    """Has the application's shutdown already run — or is there none to run?"""
    finished = getattr(lifespan, "shutdown_event", None)
    return finished is None or finished.is_set()


def log_config() -> dict[str, Any]:
    """uvicorn's own logging, with one change: its logger also hands its lines on to the app's
    handlers, so that what it says about the server reaches `app.jsonl`
    (`infra.logging.ServerLinesOnly`). Its console, and its access log, are as uvicorn makes them.
    """
    made = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    made["loggers"]["uvicorn"]["propagate"] = True
    return made


def config(app: Any, *, host: str, port: int, **options: Any) -> uvicorn.Config:
    """The uvicorn configuration every way of serving this app shares."""
    options.setdefault("timeout_graceful_shutdown", SHUTDOWN_TIMEOUT_SECONDS)
    # *Application startup failed*, a port it could not bind, the traceback of a start that
    # raised: uvicorn said these on the console alone, and the installed app's console was
    # nobody's (install review, startup A3). They reach the app's log now as well.
    options.setdefault("log_config", log_config())
    # The installed app's console is a file the window keeps for a start that fails
    # (`desktop/startup.cjs`), and nobody watches it: a line for every request would only grow
    # it, with the phone numbers some addresses carry unmasked.
    installed_app = get_settings().installed_app
    options.setdefault("access_log", not installed_app)
    # `deps.is_local_request` decides locality from the client address, and a tunnel's own
    # process is local: it is the `X-Forwarded-For` that cloudflared and ngrok add, honoured
    # only from 127.0.0.1, that turns such a request into the remote one it is. Those are
    # uvicorn's defaults today; pinned here so a future option or version cannot quietly
    # make every Internet request look local.
    options.setdefault("proxy_headers", True)
    options.setdefault("forwarded_allow_ips", "127.0.0.1")
    # The browser sign-in's way back carries a state and a code in its address, and uvicorn's
    # access line writes the address (D210). Its logger is uvicorn's own, so the gate goes on
    # after uvicorn has set its loggers up, as well as in `configure_logging`.
    from .infra.logging import (
        keep_callback_query_out_of_the_log,
        keep_uvicorns_console_to_the_server,
    )

    made = uvicorn.Config(app, host=host, port=port, **options)
    keep_callback_query_out_of_the_log()
    if installed_app:
        keep_uvicorns_console_to_the_server()
    return made


_running_server: Server | None = None


def get_server() -> Server | None:
    """Return the active Server instance if running."""
    return _running_server


def stop_server() -> None:
    """Signal the active uvicorn server to initiate graceful shutdown."""
    global _running_server
    if _running_server is not None:
        _running_server.should_exit = True


def run(app: Any, *, host: str, port: int, **options: Any) -> None:
    """What ``uvicorn.run`` does, through :class:`Server`: serve until stopped.

    ``app`` is an import string or the application itself; ``reload=True`` needs the string,
    as it does for uvicorn.
    """
    global _running_server
    settings = config(app, host=host, port=port, **options)
    server = Server(settings)
    _running_server = server
    try:
        if settings.should_reload:
            from uvicorn.supervisors import ChangeReload

            ChangeReload(settings, target=server.run, sockets=[settings.bind_socket()]).run()
        else:
            server.run()
    except KeyboardInterrupt:
        pass  # Ctrl+C is the ordinary way to stop, and uvicorn.run swallows it the same way
    finally:
        _running_server = None
    if not server.started and not settings.should_reload:
        raise SystemExit(STARTUP_FAILURE)
