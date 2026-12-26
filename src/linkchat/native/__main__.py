"""`python -m linkchat.native relay|inspect` (the freeze, sections 6.1 and 6.2).

Exit codes of `relay`: 0 after SIGTERM, 1 after a loop gave up, 2 for bad
configuration. Of `inspect`: 0 if every relay asked answered, 1 if one did not, 2 for
bad configuration or arguments.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import traceback
from collections.abc import Mapping, Sequence
from contextlib import suppress

from linkchat.core.repair import SYNC_DEADLINE_S
from linkchat.core.roster import Roster
from linkchat.core.types import RelayName

from .inspection import inspect
from .logs import JsonLines
from .peers import connect_peers
from .reachability import HITS_TO_REACHABLE, MISSES_TO_UNREACHABLE, PROBE_INTERVAL_S
from .relay import RelayNode
from .server import start_server

DEFAULT_PORT = 7400
USAGE = "usage: python -m linkchat.native relay | inspect [--json] [NAME ...]"

log = logging.getLogger(__name__)


def main(
    arguments: Sequence[str] | None = None, env: Mapping[str, str] = os.environ
) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    if arguments[:1] == ["inspect"]:
        return _inspect(arguments[1:], env)
    if arguments != ["relay"]:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        node, roster, port = _configure(env)
    except ValueError as error:
        print(f"linkchat relay: {error}", file=sys.stderr)
        return 2
    return asyncio.run(_serve(node, roster, port))


def _inspect(arguments: Sequence[str], env: Mapping[str, str]) -> int:
    as_json = "--json" in arguments
    names = [RelayName(argument) for argument in arguments if argument != "--json"]
    try:
        roster = Roster.from_env(env)
        for name in names:
            if name not in roster.names:
                raise ValueError(f"{name!r} is not in the roster")
        return asyncio.run(inspect(roster, names or roster.names, as_json=as_json))
    except ValueError as error:
        print(f"linkchat inspect: {error}", file=sys.stderr)
        return 2


def _configure(env: Mapping[str, str]) -> tuple[RelayNode, Roster, int]:
    """The relay `env` describes. Raises `ValueError` for what is wrong with it."""
    name = RelayName(env.get("LINKCHAT_NODE_NAME", ""))
    if not name:
        raise ValueError("LINKCHAT_NODE_NAME is required")
    roster = Roster.from_env(env)
    port = int(env.get("LINKCHAT_RELAY_PORT", DEFAULT_PORT))
    if not 0 < port < 65536:
        raise ValueError(f"LINKCHAT_RELAY_PORT {port} is not a port")

    def timing(parameter: str, default: float) -> float:
        value = float(env.get(f"LINKCHAT_{parameter}", default))
        if not 0 < value < float("inf"):
            raise ValueError(f"LINKCHAT_{parameter} must be a positive number")
        return value

    node = RelayNode(
        name,
        roster,
        connect_peers(name, roster),
        probe_interval_s=timing("PROBE_INTERVAL_S", PROBE_INTERVAL_S),
        sync_deadline_s=timing("SYNC_DEADLINE_S", SYNC_DEADLINE_S),
        misses_to_unreachable=int(timing("MISSES_TO_UNREACHABLE", MISSES_TO_UNREACHABLE)),
        hits_to_reachable=int(timing("HITS_TO_REACHABLE", HITS_TO_REACHABLE)),
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines(name, node.epoch))
    logging.basicConfig(
        level=env.get("LINKCHAT_LOG_LEVEL", "INFO"), handlers=[handler], force=True
    )
    return node, roster, port


async def _serve(node: RelayNode, roster: Roster, port: int) -> int:
    try:
        server = await start_server(node, roster, host="0.0.0.0", port=port)
    except OSError as error:
        print(f"linkchat relay: cannot listen on {port}: {error}", file=sys.stderr)
        return 2

    stop = asyncio.Event()
    with suppress(NotImplementedError):  # Windows: Ctrl+C is all there is.
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    running = asyncio.create_task(node.run())
    stopped = asyncio.create_task(stop.wait())
    await asyncio.wait({running, stopped}, return_when=asyncio.FIRST_COMPLETED)
    await server.close()
    stopped.cancel()
    if not running.done():
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running
        return 0

    failure = running.exception()
    while isinstance(failure, BaseExceptionGroup):  # `run` wraps what its tasks raise.
        failure = failure.exceptions[0]
    assert failure is not None
    frame = traceback.extract_tb(failure.__traceback__)[-1]
    fields = {
        "loop": "relay",
        "error": type(failure).__name__,
        "where": f"{frame.filename}:{frame.lineno}",
    }
    log.error("loop.failed", extra={"fields": fields})
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
