"""The client program: `python -m linkchat.client_app`.

One user: their keys, their history, and the page their browser opens. Its settings are
in `native/settings.py`.

Exit codes: 0 after SIGTERM, 2 for bad configuration or if another client is using
the folder, 3 if the port is taken.
"""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path

import uvicorn

from linkchat.client_app.api import create_app
from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History
from linkchat.core.clock import SystemClock
from linkchat.native.directory import connect_directory
from linkchat.native.logs import log_to_stdout
from linkchat.native.settings import (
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
        history = _open_history(settings.data_dir)
    except BadSetting as error:
        print(f"linkchat client: {error}", file=sys.stderr)
        return 2
    _start_logging(settings)
    client = ChatClient(
        history,
        connect_directory(settings.roster, faults=settings.faults),
        SystemClock(),
        poll_interval_s=settings.poll_interval_s,
    )

    # Uvicorn stops cleanly on SIGTERM and then raises the signal again, which would
    # end the process as if it had been killed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        uvicorn.run(
            create_app(client),
            host=settings.host,
            port=settings.port,
            log_config=None,  # ours
            access_log=False,  # its lines hold the user ids that are in the paths
            timeout_graceful_shutdown=STOP_TIMEOUT_S,
        )
    finally:
        history.close()
    return 0


def _open_history(data_dir: Path) -> History:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        return History(data_dir / "client.db")
    except (OSError, sqlite3.Error) as error:
        raise BadSetting(f"{ENV_DATA_DIR}: {data_dir}: {error}") from error


def _start_logging(settings: ClientSettings) -> None:
    log_to_stdout(settings.name, settings.log_level)
    # Its DEBUG lines hold what is sent to the browser, user ids included.
    quiet = max(logging.INFO, logging.getLogger().level)
    logging.getLogger("uvicorn.error").setLevel(quiet)


if __name__ == "__main__":
    raise SystemExit(main())
