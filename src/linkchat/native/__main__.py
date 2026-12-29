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
import ssl
import sys
from collections.abc import Mapping, Sequence
from contextlib import suppress

from linkchat.core.roster import Roster
from linkchat.core.types import RelayName

from .inspection import inspect
from .logs import log_to_stdout
from .peers import connect_peers
from .relay import RelayNode
from .server import start_server
from .settings import BadSetting, RelaySettings, for_inspect, for_relay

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
        settings = for_relay(env)
    except BadSetting as error:
        print(f"linkchat relay: {error}", file=sys.stderr)
        return 2
    node = _relay(settings)
    log_to_stdout(node.name, settings.log_level, node.epoch)
    tls = settings.tls.server if settings.tls else None
    return asyncio.run(_serve(node, settings.roster, settings.port, tls))


def _inspect(arguments: Sequence[str], env: Mapping[str, str]) -> int:
    as_json = "--json" in arguments
    names = [RelayName(argument) for argument in arguments if argument != "--json"]
    try:
        settings = for_inspect(env)
        for name in names:
            if name not in settings.roster.names:
                raise BadSetting(f"{name!r} is not in the roster")
    except BadSetting as error:
        print(f"linkchat inspect: {error}", file=sys.stderr)
        return 2
    names = names or list(settings.roster.names)
    return asyncio.run(
        inspect(
            settings.roster,
            names,
            as_json=as_json,
            tls=settings.tls,
            faults=settings.faults,
        )
    )


def _relay(settings: RelaySettings) -> RelayNode:
    return RelayNode(
        settings.name,
        settings.roster,
        connect_peers(
            settings.name,
            settings.roster,
            tls=settings.tls.peers if settings.tls else None,
            faults=settings.faults,
        ),
        probe_interval_s=settings.probe_interval_s,
        sync_deadline_s=settings.sync_deadline_s,
        repair_interval_s=settings.repair_interval_s,
        misses_to_unreachable=settings.misses_to_unreachable,
        hits_to_reachable=settings.hits_to_reachable,
    )


async def _serve(
    node: RelayNode, roster: Roster, port: int, tls: ssl.SSLContext | None = None
) -> int:
    try:
        server = await start_server(node, roster, host="0.0.0.0", port=port, tls=tls)
    except OSError as error:
        print(f"linkchat relay: cannot listen on {port}: {error}", file=sys.stderr)
        return 2

    stop = asyncio.Event()
    with suppress(NotImplementedError):  # Windows: Ctrl+C is all there is.
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    running = asyncio.create_task(node.run())
    running.add_done_callback(_log_why)  # before closing, which can fail too
    stopped = asyncio.create_task(stop.wait())
    await asyncio.wait({running, stopped}, return_when=asyncio.FIRST_COMPLETED)
    await server.close()
    stopped.cancel()
    if running.done():
        return 1
    running.cancel()
    with suppress(asyncio.CancelledError):
        await running
    return 0


def _log_why(running: asyncio.Task[None]) -> None:
    """Log what ended `run`, if it was not asked to stop."""
    if running.cancelled():
        return
    failure = running.exception()
    while isinstance(failure, BaseExceptionGroup):  # `run` wraps what its tasks raise.
        failure = failure.exceptions[0]
    log.error("loop.failed", exc_info=failure, extra={"fields": {"loop": "relay"}})


if __name__ == "__main__":
    raise SystemExit(main())
