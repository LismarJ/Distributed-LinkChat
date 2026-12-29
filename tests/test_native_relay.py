"""`RelayNode`: one relay called directly, then seven of them on localhost."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from dataclasses import replace

import pytest

from linkchat.core.constants import CHUNK_RECORDS
from linkchat.core.crypto.bundle import encode_bundle
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import new_x3dh_state
from linkchat.core.mailbox import DEFAULT_MAX_RECORDS_PER_MAILBOX
from linkchat.core.ports import (
    BadRequest,
    BundleRejected,
    CredentialRejected,
    MailboxFull,
    Record,
    RelayState,
    RelaySyncing,
    RosterMismatch,
    StoreOutcome,
)
from linkchat.core.ring import primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES, Address, Roster
from linkchat.core.types import Credential, MailboxId, RelayName, UserId
from linkchat.native.__main__ import _relay, _serve, main
from linkchat.native.logs import JsonLines
from linkchat.native.peers import connect_peers
from linkchat.native.relay import RelayNode
from linkchat.native.server import Server, start_server
from linkchat.native.settings import for_relay

from .conftest import make_record

ROSTER = Roster.parse(",".join(DEFAULT_RELAY_NAMES))
MAILBOX = MailboxId("ab" * 32)


def later(body: bytes = b"x", mailbox: str = MAILBOX) -> Record:
    """A record that a relay with a real clock keeps."""
    return make_record(mailbox=mailbox, body=body, expires_at=time.time() + 600)


class Cluster:
    """Relays in this process, each behind a real server on a port of its own."""

    def __init__(self) -> None:
        self.repair_interval_s = 0.05
        self.ports: dict[RelayName, int] = {}
        self.nodes: dict[RelayName, RelayNode] = {}
        self._servers: dict[RelayName, Server] = {}
        self._running: dict[RelayName, asyncio.Task[None]] = {}

    def resolve(self, name: RelayName) -> list[Address]:
        # A relay that was never started refuses the connection, like a dead one.
        return [Address("127.0.0.1", self.ports.get(name, _closed_port()))]

    def node(self, name: RelayName, roster: Roster = ROSTER) -> RelayNode:
        peers = connect_peers(name, roster, resolve=self.resolve)
        return RelayNode(
            name,
            roster,
            peers,
            probe_interval_s=0.05,
            sync_deadline_s=1.0,
            repair_interval_s=self.repair_interval_s,
        )

    async def start(self, name: RelayName, roster: Roster = ROSTER) -> RelayNode:
        node = self.node(name, roster)
        server = await start_server(node, roster, host="127.0.0.1", port=0)
        self.ports[name] = server.port
        self.nodes[name], self._servers[name] = node, server
        self._running[name] = asyncio.create_task(node.run())
        return node

    async def stop(self, name: RelayName) -> None:
        await self._servers.pop(name).close()
        running = self._running.pop(name)
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running
        del self.nodes[name]
        del self.ports[name]

    def running(self, name: RelayName) -> bool:
        return not self._running[name].done()

    async def close(self) -> None:
        for name in list(self.nodes):
            await self.stop(name)


def _closed_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return int(free.getsockname()[1])


@pytest.fixture
async def cluster() -> AsyncIterator[Cluster]:
    them = Cluster()
    yield them
    await them.close()


async def until(true: Callable[[], bool], within_s: float = 10.0) -> None:
    async with asyncio.timeout(within_s):
        while not true():  # noqa: ASYNC110 -- nothing signals the change
            await asyncio.sleep(0.02)


async def state_of(node: RelayNode) -> RelayState:
    return (await node.status()).state


async def ready(node: RelayNode) -> None:
    async with asyncio.timeout(3):
        while await state_of(node) is not RelayState.READY:  # noqa: ASYNC110
            await asyncio.sleep(0.02)


def alone() -> RelayNode:
    """A relay nobody runs: it stays SYNCING."""
    return Cluster().node(DEFAULT_RELAY_NAMES[0])


# -- one relay ------------------------------------------------------------


async def test_a_syncing_relay_takes_mail_but_does_not_serve_it() -> None:
    node = alone()
    record = later()

    assert await node.store(record) is StoreOutcome.STORED
    with pytest.raises(RelaySyncing):
        await node.fetch(MAILBOX, [])
    with pytest.raises(RelaySyncing):
        await node.get_prekeys(UserId("c" * 64))

    status = await node.status()
    assert (status.state, status.records, status.mailboxes) == (
        RelayState.SYNCING,
        1,
        1,
    )
    assert status.under_replicated == 1
    assert status.reachable == dict.fromkeys(DEFAULT_RELAY_NAMES[1:], False)
    assert status.roster_fingerprint == ROSTER.fingerprint


async def test_a_record_that_is_not_one_is_refused() -> None:
    with pytest.raises(BadRequest):
        await alone().store(replace(later(), expires_at=float("inf")))


async def test_a_full_mailbox_is_refused_not_dropped_in_silence() -> None:
    node = alone()
    for n in range(DEFAULT_MAX_RECORDS_PER_MAILBOX):
        await node.store(later(f"m{n}".encode()))
    with pytest.raises(MailboxFull):
        await node.store(later(b"one more"))


async def test_an_ack_that_is_not_the_owners_deletes_nothing() -> None:
    node = alone()
    record = later()
    await node.store(record)
    with pytest.raises(CredentialRejected):
        await node.ack(MAILBOX, Credential(b"junk"), [record.envelope_id])
    assert (await node.status()).records == 1


async def test_the_sweep_drops_a_record_nobody_acknowledged() -> None:
    node = alone()
    await node.store(replace(later(), expires_at=time.time() + 0.05))
    await asyncio.sleep(0.1)
    await node._sweep()
    assert (await node.status()).records == 0


async def test_a_bundle_that_is_not_the_users_is_refused() -> None:
    with pytest.raises(BundleRejected):
        await alone().publish_prekeys(UserId("c" * 64), b"junk")


async def test_pull_pages_give_every_record_once_even_while_some_go() -> None:
    node = alone()
    peer = primaries(MAILBOX, DEFAULT_RELAY_NAMES)[0]
    records = [later(f"m{n}".encode()) for n in range(CHUNK_RECORDS * 2 + 5)]
    for record in records:
        await node.store(record)

    first = await node.pull_page(peer, None)
    gone = first.records[0].envelope_id
    node._store.ack(MAILBOX, [gone])  # acknowledged between two pages

    seen = [record.envelope_id for record in first.records]
    cursor = first.next_cursor
    while cursor is not None:
        page = await node.pull_page(peer, cursor)
        seen += [record.envelope_id for record in page.records]
        cursor = page.next_cursor

    assert sorted(seen) == sorted(record.envelope_id for record in records)


async def test_a_cursor_that_is_not_one_is_refused() -> None:
    with pytest.raises(BadRequest):
        await alone().pull_page(DEFAULT_RELAY_NAMES[1], "nonsense")


async def test_logs_never_hold_a_mailbox_id(caplog: pytest.LogCaptureFixture) -> None:
    node = alone()
    record = later()
    with caplog.at_level(logging.DEBUG):
        await node.store(record)
        with suppress(BundleRejected):
            await node.publish_prekeys(UserId(MAILBOX), b"junk")
        lines = [
            JsonLines("linkchat-relay-0", node.epoch).format(r) for r in caplog.records
        ]

    assert any('"event": "store"' in line for line in lines)
    assert not any(re.search(r"[0-9a-f]{64}", line) for line in lines)


async def test_a_probe_round_that_fails_still_lasts_its_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Otherwise ten brief failures pass in an instant and end the relay."""

    async def broken(*_: object) -> None:
        raise KeyError(MAILBOX)

    monkeypatch.setattr("linkchat.native.relay.probe", broken)
    node = alone()
    started = time.monotonic()
    with pytest.raises(KeyError):
        await node._probe_round()
    assert time.monotonic() - started >= 0.03  # the period is 0.05


async def test_stopping_does_not_wait_for_the_probe_period(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("linkchat.native.relay.probe", lambda *_: asyncio.sleep(60))
    node = alone()
    node._probe_interval_s = 60
    probing = asyncio.create_task(node._probe_round())
    await asyncio.sleep(0.01)
    probing.cancel()
    done, _ = await asyncio.wait({probing}, timeout=1)
    assert done


async def test_a_relay_whose_work_fails_exits_1_and_says_where(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_: object, **__: object) -> None:
        raise KeyError(MAILBOX)

    monkeypatch.setattr("linkchat.native.relay.resync", broken)

    assert await _serve(alone(), ROSTER, 0) == 1

    [entry] = [r for r in caplog.records if r.message == "loop.failed"]
    line = JsonLines("linkchat-relay-0").format(entry)
    assert json.loads(line)["error"] == "KeyError"
    assert "test_native_relay.py:" in json.loads(line)["where"]
    assert MAILBOX not in line


def test_the_relay_is_built_with_every_timing_that_is_set() -> None:
    """A setting that is read and not passed on looks like it works."""
    settings = for_relay(
        {
            "LINKCHAT_NODE_NAME": DEFAULT_RELAY_NAMES[0],
            "LINKCHAT_PROBE_INTERVAL_S": "11",
            "LINKCHAT_SYNC_DEADLINE_S": "12",
            "LINKCHAT_REPAIR_INTERVAL_S": "13",
            "LINKCHAT_MISSES_TO_UNREACHABLE": "4",
            "LINKCHAT_HITS_TO_REACHABLE": "5",
        }
    )

    node = _relay(settings)

    timings = (node._probe_interval_s, node._sync_deadline_s, node._visits._interval_s)
    assert timings == (11.0, 12.0, 13.0)
    assert node.view._needed == {True: 5, False: 4}


async def test_why_a_relay_stops_is_logged_even_if_closing_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_: object, **__: object) -> None:
        raise KeyError("a bug")

    close = Server.close

    async def failing_close(server: Server) -> None:
        await close(server)
        raise RuntimeError("cannot close")

    monkeypatch.setattr("linkchat.native.relay.resync", broken)
    monkeypatch.setattr(Server, "close", failing_close)

    with pytest.raises(RuntimeError):
        await _serve(alone(), ROSTER, 0)

    assert [r for r in caplog.records if r.message == "loop.failed"]


# -- seven relays -----------------------------------------------------------


async def test_the_others_notice_a_stop_and_a_restart(
    cluster: Cluster, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    for name in DEFAULT_RELAY_NAMES:
        await cluster.start(name)
    victim, *others = DEFAULT_RELAY_NAMES
    seen = lambda up: all(  # noqa: E731
        cluster.nodes[name].view.reachable[victim] is up for name in others
    )
    await until(lambda: seen(True))
    first_epoch = cluster.nodes[victim].epoch

    await cluster.stop(victim)
    await until(lambda: seen(False))

    restarted = await cluster.start(victim)
    await until(lambda: seen(True))

    assert restarted.epoch != first_epoch
    for name in others:
        assert cluster.nodes[name].view.epochs[victim] == restarted.epoch
    assert [r.message for r in caplog.records].count("probe.epoch_changed") == 6


async def test_a_restarted_relay_is_refilled_by_the_one_holder_left(
    cluster: Cluster,
) -> None:
    for name in DEFAULT_RELAY_NAMES:
        await cluster.start(name)
    first, second, third = primaries(MAILBOX, DEFAULT_RELAY_NAMES)
    records = [later(f"m{n}".encode()) for n in range(CHUNK_RECORDS * 2 + 1)]
    for name in (first, second, third):
        for record in records:
            await cluster.nodes[name].store(record)
    bob = new_x3dh_state().bundle
    bob_id, nobody = user_id_of(bob.identity_key), UserId("c" * 64)
    await cluster.nodes[third].publish_prekeys(bob_id, encode_bundle(bob))
    cluster.nodes[third]._store._bundles[nobody] = b"junk"  # a peer that lies

    await cluster.stop(first)
    await cluster.stop(second)
    restarted = await cluster.start(first)
    await ready(restarted)

    assert (await restarted.status()).records == len(records)
    assert all(record in records for record in await restarted.fetch(MAILBOX, []))
    assert await restarted.get_prekeys(bob_id) == encode_bundle(bob)
    assert await restarted.get_prekeys(nobody) is None


async def test_a_relay_started_alone_becomes_ready_and_stays_up(
    cluster: Cluster,
) -> None:
    node = await cluster.start(DEFAULT_RELAY_NAMES[0])
    await ready(node)
    assert cluster.running(node.name)


async def test_a_relay_with_another_roster_is_refused(cluster: Cluster) -> None:
    ours, theirs = DEFAULT_RELAY_NAMES[:2]
    await cluster.start(ours)
    other = Roster.parse(",".join(DEFAULT_RELAY_NAMES[:3]))
    peers = connect_peers(theirs, other, resolve=cluster.resolve)

    with pytest.raises(RosterMismatch):
        await peers.probe(ours)
    with pytest.raises(RosterMismatch):
        await peers.pull_page(ours, theirs)


async def converged(cluster: Cluster) -> None:
    """What a script waits for (freeze, section 6.3)."""

    async def now() -> bool:
        statuses = {name: await node.status() for name, node in cluster.nodes.items()}
        return all(
            status.state is RelayState.READY
            and {peer for peer, up in status.reachable.items() if up} | {name}
            == statuses.keys()
            and all(
                status.peer_epochs[peer] == cluster.nodes[peer].epoch
                for peer in statuses
                if peer != name
            )
            and status.under_replicated == 0
            for name, status in statuses.items()
        )

    async with asyncio.timeout(15):
        while not await now():  # noqa: ASYNC110 -- nothing signals it
            await asyncio.sleep(0.02)


async def seven_with_mail(cluster: Cluster) -> list[Record]:
    """All relays running and seeing each other, and 30 messages, each on three."""
    for name in DEFAULT_RELAY_NAMES:
        await cluster.start(name)
    await until(lambda: all(len(n.view.up) == 6 for n in cluster.nodes.values()))
    mail = [later(b"%d" % n, f"{n:064x}") for n in range(30)]
    for record in mail:
        for name in primaries(record.mailbox_id, DEFAULT_RELAY_NAMES):
            await cluster.nodes[name].store(record)
    return mail


def least_copies(cluster: Cluster, mail: list[Record]) -> int:
    return min(
        sum(n._store.has(r.mailbox_id, r.envelope_id) for n in cluster.nodes.values())
        for r in mail
    )


async def test_the_share_of_a_dead_relay_is_copied_again_at_once(
    cluster: Cluster, caplog: pytest.LogCaptureFixture
) -> None:
    """The pause between two visits is an hour, so only the change that the probes
    notice can start them. That a relay does not answer is no failure of the loop."""
    caplog.set_level(logging.INFO)
    cluster.repair_interval_s = 3600.0
    mail = await seven_with_mail(cluster)

    await cluster.stop(DEFAULT_RELAY_NAMES[0])
    assert least_copies(cluster, mail) == 2
    await until(lambda: least_copies(cluster, mail) >= 3)

    events = {record.message for record in caplog.records}
    assert {"ae.round", "ae.push"} <= events
    assert "loop.failed" not in events


async def test_the_relays_say_when_the_share_of_a_dead_one_is_safe(
    cluster: Cluster,
) -> None:
    """The exit criterion of blueprint S5: `under_replicated` back to 0."""
    mail = await seven_with_mail(cluster)
    await converged(cluster)

    await cluster.stop(DEFAULT_RELAY_NAMES[0])
    await converged(cluster)
    assert least_copies(cluster, mail) >= 3


async def test_relays_without_changes_still_compare_in_turn(cluster: Cluster) -> None:
    """A copy that is missing although no relay failed: its sender reached only the
    first of the three."""
    await seven_with_mail(cluster)
    await converged(cluster)

    record = later()
    first, *others = primaries(MAILBOX, DEFAULT_RELAY_NAMES)
    await cluster.nodes[first].store(record)
    assert (await cluster.nodes[first].status()).under_replicated == 1

    await converged(cluster)
    for name in others:
        assert cluster.nodes[name]._store.has(MAILBOX, record.envelope_id)


# -- the command ----------------------------------------------------------


@pytest.mark.parametrize(
    "arguments, env",
    [
        (["relay"], {}),
        (["relay"], {"LINKCHAT_NODE_NAME": "nobody"}),
        (["relay"], {"LINKCHAT_NODE_NAME": "linkchat-relay-0", "LINKCHAT_RELAYS": ""}),
        (
            ["relay"],
            {"LINKCHAT_NODE_NAME": "linkchat-relay-0", "LINKCHAT_RELAY_PORT": "x"},
        ),
        (["nonsense"], {}),
    ],
)
def test_bad_configuration_is_one_line_and_exit_2(
    arguments: list[str],
    env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(arguments, env) == 2
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGTERM")
def test_the_relay_exits_0_after_sigterm() -> None:
    env = {
        "LINKCHAT_NODE_NAME": "linkchat-relay-0",
        "LINKCHAT_RELAY_PORT": str(_closed_port()),
        "LINKCHAT_SYNC_DEADLINE_S": "0.2",
    }
    relay = subprocess.Popen(
        [sys.executable, "-m", "linkchat.native", "relay"],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert relay.stdout is not None
    assert '"sync.start"' in relay.stdout.readline()
    relay.send_signal(signal.SIGTERM)
    assert relay.wait(timeout=5) == 0
    relay.stdout.close()
