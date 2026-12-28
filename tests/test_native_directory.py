"""A client calling relays: the port, the short memory of failures, a real server."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from linkchat.core.ports import (
    MailboxFull,
    RelayDirectory,
    RelayGateway,
    RelaySyncing,
    RelayUnreachable,
)
from linkchat.core.replication import send_to_three
from linkchat.core.roster import Address, Roster
from linkchat.core.types import Credential, RelayName, UserId
from linkchat.native import transport
from linkchat.native.contracts import Op, OpSpec
from linkchat.native.directory import (
    QUARANTINE_S,
    Directory,
    connect_directory,
)
from linkchat.native.faults import FaultTable

from .fakes.clock import FakeClock
from .test_native_server import ME, OTHER, ROSTER, Relay, serving, until
from .test_native_wire import ENVELOPE, MAILBOX, RECORD, RESPONSES, STATUS

USER = UserId("c" * 64)


@pytest.fixture
def relay() -> Relay:
    return Relay()


class Door:
    """Where every relay is found. Moving it makes them all disappear or return."""

    def __init__(self, address: Address) -> None:
        self.address: Address | None = address
        self.asked: list[RelayName] = []

    def __call__(self, name: RelayName) -> list[Address]:
        self.asked.append(name)
        return [self.address] if self.address else []


def client(door: Door, clock: FakeClock) -> Directory:
    return Directory(ROSTER, door, clock)


# -- each call ----------------------------------------------------------------

CALLS: dict[Op, tuple[Callable[[RelayGateway], Awaitable[Any]], tuple[object, ...]]] = {
    Op.STORE: (lambda g: g.store(RECORD), (RECORD,)),
    Op.FETCH: (
        lambda g: g.fetch(MAILBOX, [ENVELOPE]),
        (MAILBOX, (ENVELOPE,)),
    ),
    Op.PUBLISH_PREKEYS: (
        lambda g: g.publish_prekeys(USER, b"bundle"),
        (USER, b"bundle"),
    ),
    Op.GET_PREKEYS: (lambda g: g.get_prekeys(USER), (USER,)),
    Op.STATUS: (lambda g: g.status(), ()),
}


@pytest.mark.parametrize("op", CALLS)
async def test_each_call_reaches_the_relay(relay: Relay, op: Op) -> None:
    call, arguments = CALLS[op]
    async with serving(relay) as address:
        directory = connect_directory(ROSTER, resolve=lambda _: [address])
        assert await call(directory.gateway(ME)) == RESPONSES[op]
    assert relay.calls == [(op, *arguments)]


async def test_an_ack_returns_nothing(relay: Relay) -> None:
    signature = Credential(b"signature")
    async with serving(relay) as address:
        directory = connect_directory(ROSTER, resolve=lambda _: [address])
        # The port says None; the relay's count is only for its log.
        gateway: Any = directory.gateway(ME)
        assert await gateway.ack(MAILBOX, signature, [ENVELOPE]) is None
    assert relay.calls == [(Op.ACK, MAILBOX, signature, (ENVELOPE,))]


async def test_without_a_resolver_the_roster_says_where_they_are(relay: Relay) -> None:
    async with serving(relay) as address:
        here = f"127.0.0.1:{address.port}"
        roster = Roster.parse(f"relay-0={here},relay-1={here},relay-2={here}")
        assert await connect_directory(roster).gateway(ME).fetch(MAILBOX)


def test_it_knows_every_relay_and_no_other() -> None:
    directory: RelayDirectory = connect_directory(ROSTER)
    assert directory.relay_names == ROSTER.names
    with pytest.raises(ValueError):
        directory.gateway(RelayName("relay-9"))


# -- relays that fail ---------------------------------------------------------


async def test_a_relay_that_failed_is_left_alone_for_a_while(
    relay: Relay, clock: FakeClock
) -> None:
    async with serving(relay) as address:
        door = Door(address)
        directory = client(door, clock)
        door.address = None
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)
        assert len(door.asked) == 1

        door.address = address
        clock.advance(QUARANTINE_S - 0.1)
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)
        assert len(door.asked) == 1, "nobody went to look"

        clock.advance(0.1)
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)
        await until(lambda: not directory._looks)
        assert [op for op, *_ in relay.calls] == [Op.STATUS]

        await directory.gateway(ME).store(RECORD)
        assert [op for op, *_ in relay.calls] == [Op.STATUS, Op.STORE]


async def test_no_call_waits_for_a_relay_that_may_still_be_dead(
    relay: Relay, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dead machine does not refuse, it stays silent, and a call to it takes its whole
    time limit. One question goes to look, and no message waits for the answer."""
    monkeypatch.setattr(transport, "OPS", dict.fromkeys(Op, OpSpec(timeout_s=0.1)))
    async with serving(relay) as address:
        door = Door(address)
        directory = client(door, clock)
        relay.gate.clear()
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)

        for _ in range(2):  # still silent after the first pause
            door.asked.clear()
            clock.advance(QUARANTINE_S)
            calls = (directory.gateway(ME).store(RECORD) for _ in range(10))
            async with asyncio.timeout(0.05):
                results = await asyncio.gather(*calls, return_exceptions=True)
            assert {type(result) for result in results} == {RelayUnreachable}
            await until(lambda: not directory._looks)
            assert door.asked == [ME], "only the question"


async def test_only_the_relay_that_failed_is_skipped(
    relay: Relay, clock: FakeClock
) -> None:
    async with serving(relay) as address:
        door = Door(address)
        directory = client(door, clock)
        door.address = None
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)
        door.address = address
        await directory.gateway(OTHER).store(RECORD)


@pytest.mark.parametrize("error", [MailboxFull, RelaySyncing])
async def test_a_relay_that_answers_with_an_error_is_alive(
    relay: Relay, clock: FakeClock, error: type[Exception]
) -> None:
    async with serving(relay) as address:
        directory = client(Door(address), clock)
        relay.failure = error("why")
        with pytest.raises(error):
            await directory.gateway(ME).fetch(MAILBOX)
        relay.failure = None
        await directory.gateway(ME).fetch(MAILBOX)


@pytest.mark.parametrize("op", CALLS)
async def test_a_relay_that_stays_silent_has_failed_whatever_it_was_asked(
    relay: Relay, clock: FakeClock, op: Op, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transport, "OPS", dict.fromkeys(Op, OpSpec(timeout_s=0.05)))
    call, _ = CALLS[op]
    async with serving(relay) as address:
        door = Door(address)
        directory = client(door, clock)
        relay.gate.clear()
        with pytest.raises(RelayUnreachable):
            await call(directory.gateway(ME))
        relay.gate.set()
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).store(RECORD)
        assert len(door.asked) == 1, "the second call went to look"


async def test_a_call_nobody_waits_for_any_more_says_nothing(
    relay: Relay, clock: FakeClock
) -> None:
    """Reading a bundle asks every relay and drops the rest after the first answer."""
    async with serving(relay) as address:
        directory = client(Door(address), clock)
        relay.gate.clear()
        call = asyncio.ensure_future(directory.gateway(ME).store(RECORD))
        await until(lambda: relay.waiting == 1)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        relay.gate.set()
        await directory.gateway(ME).store(RECORD)


# -- a relay with another roster ----------------------------------------------


def mismatches(caplog: pytest.LogCaptureFixture) -> list[object]:
    return [
        r.__dict__["fields"] for r in caplog.records if r.message == "roster.mismatch"
    ]


async def test_a_relay_with_another_roster_is_reported_once(
    relay: Relay, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    async with serving(relay) as address:
        gateway = client(Door(address), clock).gateway(ME)
        relay.answers[Op.STATUS] = dataclasses.replace(
            STATUS, roster_fingerprint="0" * 5_000
        )
        await gateway.status()
        await gateway.status()
        assert mismatches(caplog) == [{"peer": ME, "theirs": "0" * 32}]

        caplog.clear()
        relay.answers[Op.STATUS] = dataclasses.replace(
            STATUS, roster_fingerprint=ROSTER.fingerprint
        )
        await gateway.status()
        assert mismatches(caplog) == []


# -- with the rest of the client ----------------------------------------------


async def test_a_message_is_sent_through_three_real_servers(clock: FakeClock) -> None:
    """Phase 1's sender, unchanged, over the native directory."""
    # It still places over phase 1's five names.
    names = [RelayName(f"relay-{n}") for n in range(5)]
    relays = {name: Relay() for name in names}
    async with (
        serving(relays[names[0]]) as a,
        serving(relays[names[1]]) as b,
        serving(relays[names[2]]) as c,
    ):
        where = dict(zip(names, [a, b, c], strict=False))
        roster = Roster.parse(",".join(names))
        directory = connect_directory(
            roster, resolve=lambda name: [where[name]] if name in where else []
        )
        result = await send_to_three(RECORD, directory)
    assert result.sent
    assert set(result.confirmed_relays) == set(names[:3])


async def test_a_client_can_be_cut_from_a_relay(relay: Relay, tmp_path: Path) -> None:
    path = tmp_path / "faults.json"
    path.write_text(json.dumps([{"from": ["client-a"], "to": [ME], "drop": True}]))
    async with serving(relay) as address:
        directory = connect_directory(
            ROSTER, resolve=lambda _: [address], faults=FaultTable(path, "client-a")
        )
        with pytest.raises(RelayUnreachable):
            await directory.gateway(ME).fetch(MAILBOX)
        await directory.gateway(OTHER).fetch(MAILBOX)
