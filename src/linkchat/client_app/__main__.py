"""The client program: `python -m linkchat.client_app`.

One user: their keys, their history, and the page their browser opens.

Settings, from the environment:
    LINKCHAT_RELAYS           the relays, in the format of `core/roster.py`
    LINKCHAT_DATA_DIR         where the SQLite file lives (default `data`)
    LINKCHAT_HOST             who reaches the page (default 127.0.0.1: this machine)
    LINKCHAT_PORT             the port the page is on (default 8000)
    LINKCHAT_POLL_INTERVAL_S  seconds between two rounds of reading
    LINKCHAT_NODE_NAME        who it is in its logs and in the fault file
    LINKCHAT_LOG_LEVEL        default INFO
    LINKCHAT_FAULTS           the fault file, if any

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
from linkchat.core.client.receiver import POLL_INTERVAL_S
from linkchat.core.clock import SystemClock
from linkchat.core.roster import CLIENT_CALLER, Roster
from linkchat.native.directory import connect_directory
from linkchat.native.logs import JsonLines

DEFAULT_HOST = "127.0.0.1"
"""The page asks for no password: whoever reaches it reads and writes as the user."""

DEFAULT_PORT = 8000

STOP_TIMEOUT_S = 5
"""How long an open page can delay the end. Docker kills after 10 seconds."""


def main(env: Mapping[str, str] = os.environ) -> int:
    try:
        client, port = _configure(env)
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"linkchat client: {error}", file=sys.stderr)
        return 2

    # Uvicorn stops cleanly on SIGTERM and then raises the signal again, which would
    # end the process as if it had been killed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        uvicorn.run(
            create_app(client),
            host=env.get("LINKCHAT_HOST", DEFAULT_HOST),
            port=port,
            log_config=None,  # ours
            access_log=False,  # its lines hold the user ids that are in the paths
            timeout_graceful_shutdown=STOP_TIMEOUT_S,
        )
    finally:
        client.history.close()
    return 0


def _configure(env: Mapping[str, str]) -> tuple[ChatClient, int]:
    """The client `env` describes. Raises if something is wrong with it."""
    port = int(env.get("LINKCHAT_PORT", DEFAULT_PORT))
    if not 0 < port < 65536:
        raise ValueError(f"LINKCHAT_PORT {port} is not a port")
    poll_interval_s = float(env.get("LINKCHAT_POLL_INTERVAL_S", POLL_INTERVAL_S))
    if not 0 < poll_interval_s < float("inf"):
        raise ValueError("LINKCHAT_POLL_INTERVAL_S must be a positive number")

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines(env.get("LINKCHAT_NODE_NAME", CLIENT_CALLER)))
    logging.basicConfig(
        level=env.get("LINKCHAT_LOG_LEVEL", "INFO"), handlers=[handler], force=True
    )

    # Its DEBUG lines hold what is sent to the browser, user ids included.
    quiet = max(logging.INFO, logging.getLogger().level)
    logging.getLogger("uvicorn.error").setLevel(quiet)

    directory = connect_directory(Roster.from_env(env))
    data_dir = Path(env.get("LINKCHAT_DATA_DIR", "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    history = History(data_dir / "client.db")
    client = ChatClient(
        history, directory, SystemClock(), poll_interval_s=poll_interval_s
    )
    return client, port


if __name__ == "__main__":
    raise SystemExit(main())
