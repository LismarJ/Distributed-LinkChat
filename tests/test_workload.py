"""The measuring program: its arithmetic, and one run against two real clients."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from types import ModuleType

import pytest
import uvicorn

from linkchat.client_app.api import create_app
from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History
from linkchat.core.clock import SystemClock

from .fakes.transport import FakeCluster


def load() -> ModuleType:
    """It is a program and not a part of the package, so it is loaded by its path."""
    path = Path(__file__).resolve().parent.parent / "scripts" / "workload.py"
    spec = importlib.util.spec_from_file_location("workload", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look themselves up there
    spec.loader.exec_module(module)
    return module


workload = load()


@pytest.mark.parametrize(
    "values, percent, expected",
    [
        ([3.0], 50, 3.0),
        ([3.0], 99, 3.0),
        ([2.0, 1.0], 50, 1.0),
        ([2.0, 1.0], 95, 2.0),
        ([float(n) for n in range(100, 0, -1)], 95, 95.0),
        ([float(n) for n in range(100, 0, -1)], 99, 99.0),
        ([float(n) for n in range(100, 0, -1)], 100, 100.0),
    ],
)
def test_a_percentile_is_a_time_that_a_message_took(
    values: list[float], percent: int, expected: float
) -> None:
    assert workload.percentile(values, percent) == expected


def test_what_did_not_arrive_is_reported() -> None:
    result = workload.Result(asked=5, refused=1, sent=[0.1, 0.2, 0.3], received=[0.25])
    assert not result.complete
    last = workload.report(result).splitlines()[-1]
    assert last == "asked 5, refused 1, never sent 1, never received 3"


def test_a_run_in_which_nothing_arrived_can_be_reported() -> None:
    assert "never sent 2" in workload.report(workload.Result(asked=2))


@pytest.fixture
async def urls(tmp_path: Path) -> AsyncIterator[list[str]]:
    """Two real clients with their pages, over seven relays in memory."""
    cluster = FakeCluster(SystemClock())
    async with AsyncExitStack() as stack:
        found = []
        for name in ("alice", "bob"):
            history = History(tmp_path / f"{name}.db")
            stack.callback(history.close)
            client = ChatClient(
                history, cluster.directory(), SystemClock(), poll_interval_s=0.02
            )
            config = uvicorn.Config(create_app(client), port=0, log_config=None)
            server = uvicorn.Server(config)
            running = asyncio.create_task(server.serve())
            while not server.started:  # noqa: ASYNC110
                await asyncio.sleep(0.01)

            async def stop(server=server, running=running) -> None:
                server.should_exit = True
                await running

            stack.push_async_callback(stop)
            port = server.servers[0].sockets[0].getsockname()[1]
            found.append(f"http://127.0.0.1:{port}")
        yield found


async def test_it_times_every_message_of_every_client(urls: list[str]) -> None:
    result = await workload.measure(urls, messages=5, rate=100)
    assert (result.asked, result.refused) == (10, 0)
    assert len(result.sent) == len(result.received) == 10
    assert result.complete
    assert all(0 < seconds < 5 for seconds in [*result.sent, *result.received])
