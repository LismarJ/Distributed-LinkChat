"""The client program: `python -m linkchat.client_app`.

One user: their keys, their history, and the page their browser opens. Its settings are
in `native/settings.py`.

Exit codes: 0 after SIGTERM, 2 for bad configuration, for a folder that another client
is using or that holds a damaged history, 3 if it cannot listen on the host and port.
"""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import sys
from collections.abc import Mapping

import uvicorn
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from linkchat.client_app.api import create_app
from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History, IdentityConflict
from linkchat.core.clock import SystemClock
from linkchat.native.directory import connect_directory
from linkchat.native.logs import log_to_stdout
from linkchat.native.settings import (
    DEFAULT_CLIENT_HOST,
    ENV_DATA_DIR,
    BadSetting,
    ClientSettings,
    for_client,
)

STOP_TIMEOUT_S = 5
"""How long an open page can delay the end. Docker kills after 10 seconds."""


def main(env: Mapping[str, str] = os.environ) -> int:
    try:
        settings = for_client(env)
        client = _open_client(settings)
    except BadSetting as error:
        print(f"linkchat client: {error}", file=sys.stderr)
        return 2
    _start_logging(settings)

    # Uvicorn stops cleanly on SIGTERM and then raises the signal again, which would
    # end the process as if it had been killed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        uvicorn.run(
            _only_under_its_own_names(create_app(client), settings.host),
            host=settings.host,
            port=settings.port,
            log_config=None,  # ours
            access_log=False,  # its lines hold the user ids that are in the paths
            timeout_graceful_shutdown=STOP_TIMEOUT_S,
        )
    finally:
        client.history.close()
    return 0


def _only_under_its_own_names(app: FastAPI, host: str) -> FastAPI:
    """Refuse a request that calls this machine by another name.

    Any web site can point its own name at 127.0.0.1. The browser then takes our page
    for a part of that site, and lets it read the chats and write in them.
    """
    in_an_address = f"[{host}]" if ":" in host else host  # as browsers write IPv6
    names = ["localhost", DEFAULT_CLIENT_HOST, in_an_address]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=names)
    return app


def _open_client(settings: ClientSettings) -> ChatClient:
    """The client whose keys and history are in the folder, both new if it is empty."""
    directory = connect_directory(
        settings.roster, tls=settings.tls, faults=settings.faults
    )
    where = f"{ENV_DATA_DIR}: {settings.data_dir}"
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return ChatClient(
            History(settings.data_dir / "client.db"),
            directory,
            SystemClock(),
            poll_interval_s=settings.poll_interval_s,
        )
    except (OSError, sqlite3.Error) as error:
        raise BadSetting(f"{where}: {error}") from error
    except (ValueError, IdentityConflict) as error:
        # Only the kind of error: its text can quote what was read, private keys too.
        kind = type(error).__name__
        raise BadSetting(f"{where}: the history is damaged ({kind})") from error


def _start_logging(settings: ClientSettings) -> None:
    log_to_stdout(settings.name, settings.log_level)
    # Its DEBUG lines hold what is sent to the browser, user ids included.
    quiet = max(logging.INFO, logging.getLogger().level)
    logging.getLogger("uvicorn.error").setLevel(quiet)


if __name__ == "__main__":
    raise SystemExit(main())
