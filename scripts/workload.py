"""Measure how long messages take, through the HTTP API of clients that are running.

    uv run python scripts/workload.py http://localhost:8100 http://localhost:8101
                                      [--messages 200] [--rate 10]

Each client writes to the next one of the list, all at the same time, `--rate` messages
a second. For each message it measures, from the moment it asks the client to send it:

    sent        until three relays have it and the client says so
    received    until it is in the history of the other user

Both are read from the WebSocket of each client, so the measure adds no work of its own
to the clients. Phase 1 has the same API, so the Ray system is measured in the same way.
The clock is `perf_counter`, because `monotonic` moves in steps of 16 ms on Windows.

It adds contacts and messages to those clients: do not use your own conversations.
Exit code: 0 if every message was sent and received, 1 if not.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field

import httpx
from websockets.asyncio.client import connect

PERCENTILES = (50, 95, 99)
WAIT_S = 60.0
"""For the last messages, once all are written. And for the keys of a new contact."""


@dataclass
class Client:
    """One user, and when its page was told about each message."""

    url: str
    http: httpx.AsyncClient
    user_id: str = ""
    sent_at: dict[str, float] = field(default_factory=dict)
    received_at: dict[str, float] = field(default_factory=dict)

    async def listen(self, ready: asyncio.Event) -> None:
        async with connect(self.url.replace("http", "ws", 1) + "/api/ws") as socket:
            ready.set()
            async for text in socket:
                event = json.loads(text)
                # A client also hears of the messages that it writes. Their ids are
                # different from those it receives, so they do no harm here.
                times = self.sent_at if event["kind"] == "state" else self.received_at
                times.setdefault(event["envelope_id"], time.perf_counter())

    async def write(self, peer: str, text: str) -> str:
        """The id of the message. Raises `httpx.HTTPError` if it is refused."""
        answer = await self.http.post(
            f"/api/conversations/{peer}/messages", json={"text": text}
        )
        answer.raise_for_status()
        return str(answer.json()["envelope_id"])


@dataclass
class Result:
    """Seconds, one for each message that got there."""

    asked: int = 0
    refused: int = 0
    sent: list[float] = field(default_factory=list)
    received: list[float] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.asked == len(self.sent) == len(self.received)


def percentile(values: Sequence[float], percent: int) -> float:
    """The smallest value that is not exceeded by `percent` of them. No interpolation:
    it is always a time that some message really took."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * percent / 100) - 1)]


async def meet(client: Client, peer: Client) -> None:
    """Make them contacts and send the first message, which needs the other's keys."""
    for one, other in ((client, peer), (peer, client)):
        answer = await one.http.post("/api/contacts", json={"user_id": other.user_id})
        answer.raise_for_status()
    deadline = time.perf_counter() + WAIT_S
    while True:
        try:
            first = await client.write(peer.user_id, "first")
            break
        except httpx.HTTPStatusError:
            if time.perf_counter() > deadline:
                raise
            await asyncio.sleep(0.5)
    await _until(lambda: first in peer.received_at)


async def write_to(
    client: Client, peer: Client, messages: int, rate: float, result: Result
) -> dict[str, float]:
    """When each message was asked for, by its id. Slow answers do not slow the rest."""
    asked_at: dict[str, float] = {}

    async def one(number: int) -> None:
        await asyncio.sleep(number / rate)
        started = time.perf_counter()
        result.asked += 1
        try:
            asked_at[await client.write(peer.user_id, f"message {number}")] = started
        except httpx.HTTPError:
            result.refused += 1

    await asyncio.gather(*map(one, range(messages)))
    return asked_at


async def measure(urls: Sequence[str], messages: int, rate: float) -> Result:
    result = Result()
    async with asyncio.TaskGroup() as group:
        clients = [
            Client(url.rstrip("/"), httpx.AsyncClient(base_url=url, timeout=30))
            for url in urls
        ]
        listeners = []
        for client in clients:
            client.user_id = (await client.http.get("/api/me")).json()["user_id"]
            ready = asyncio.Event()
            listeners.append(group.create_task(client.listen(ready)))
            await ready.wait()

        pairs = list(zip(clients, [*clients[1:], clients[0]], strict=True))
        for client, peer in pairs:
            await meet(client, peer)
        written = await asyncio.gather(
            *(write_to(*pair, messages, rate, result) for pair in pairs)
        )

        def missing() -> bool:
            return any(
                eid not in client.sent_at or eid not in peer.received_at
                for (client, peer), asked_at in zip(pairs, written, strict=True)
                for eid in asked_at
            )

        await _until(lambda: not missing())
        for listener in listeners:
            listener.cancel()
        for client in clients:
            await client.http.aclose()

    for (client, peer), asked_at in zip(pairs, written, strict=True):
        for eid, started in asked_at.items():
            if eid in client.sent_at:
                result.sent.append(client.sent_at[eid] - started)
            if eid in peer.received_at:
                result.received.append(peer.received_at[eid] - started)
    return result


async def _until(condition: Callable[[], bool]) -> None:
    """Gives up after `WAIT_S`. What is missing then is counted as missing."""
    with suppress(TimeoutError):
        async with asyncio.timeout(WAIT_S):
            while not condition():  # noqa: ASYNC110
                await asyncio.sleep(0.05)


def report(result: Result) -> str:
    heads = "".join(f"{f'p{percent}':>9}" for percent in PERCENTILES)
    lines = [f"{'':<10}{'messages':>9}{heads}{'most':>9}"]
    for name, values in (("sent", result.sent), ("received", result.received)):
        times = [percentile(values, p) for p in (*PERCENTILES, 100)] if values else []
        row = "".join(f"{seconds * 1000:>6.0f} ms" for seconds in times)
        lines.append(f"{name:<10}{len(values):>9}{row}")
    taken = result.asked - result.refused
    lines.append(
        f"asked {result.asked}, refused {result.refused}, "
        f"never sent {taken - len(result.sent)}, "
        f"never received {taken - len(result.received)}"
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure how long messages take.")
    parser.add_argument("urls", nargs="+", metavar="URL", help="two clients or more")
    parser.add_argument("--messages", type=int, default=200, help="by each client")
    parser.add_argument("--rate", type=float, default=10, help="a second, each client")
    options = parser.parse_args()
    if len(options.urls) < 2:
        parser.error("a client needs another one to write to")
    if options.messages < 1 or options.rate <= 0:
        parser.error("--messages and --rate are positive")
    result = asyncio.run(measure(options.urls, options.messages, options.rate))
    print(report(result))
    return 0 if result.complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
