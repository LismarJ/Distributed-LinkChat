"""One relay calling another: the port, the transport and a real server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from linkchat.core import constants
from linkchat.core.ports import (
    DigestQuery,
    PeerReply,
    PushBatch,
    RelayPeers,
    RelaySyncing,
    RelayUnreachable,
    RosterMismatch,
    StoreOutcome,
)
from linkchat.core.roster import Address, Roster
from linkchat.core.types import EnvelopeId, MailboxDigest, MailboxId, RelayName, UserId
from linkchat.native.contracts import Op
from linkchat.native.faults import BadFaults
from linkchat.native.peers import connect_peers

from .test_native_server import ME, OTHER, ROSTER, Relay, serving
from .test_native_wire import ENVELOPE, EPOCH, MAILBOX, RECORD, REQUESTS, RESPONSES

THIRD = RelayName("relay-2")


@pytest.fixture
def relay() -> Relay:
    """The relay that is called, `ME`. The one that calls is `OTHER`."""
    return Relay()


def from_other(address: Address, roster: Roster = ROSTER) -> RelayPeers:
    return connect_peers(OTHER, roster, resolve=lambda _: [address])


def nowhere(_: RelayName) -> list[Address]:
    raise AssertionError("nothing should be sent")


def ids(count: int) -> list[str]:
    return [f"{number:064x}" for number in range(count)]


# -- each call ----------------------------------------------------------------


def test_the_peers_are_every_relay_but_this_one() -> None:
    assert connect_peers(OTHER, ROSTER).peer_names == (ME, THIRD)


async def test_a_probe_gives_the_epoch(relay: Relay) -> None:
    async with serving(relay) as address:
        assert await from_other(address).probe(ME) == EPOCH


async def test_pull_page(relay: Relay) -> None:
    async with serving(relay) as address:
        reply = await from_other(address).pull_page(ME, OTHER, "cursor")
    assert reply == PeerReply(EPOCH, RESPONSES[Op.PULL])
    assert relay.calls == [(Op.PULL, OTHER, "cursor")]


async def test_the_first_page_needs_no_cursor(relay: Relay) -> None:
    async with serving(relay) as address:
        await from_other(address).pull_page(ME, OTHER)
    assert relay.calls == [(Op.PULL, OTHER, None)]


async def test_digest(relay: Relay) -> None:
    query = REQUESTS[Op.DIGEST]
    async with serving(relay) as address:
        reply = await from_other(address).digest(ME, query)
    assert reply == PeerReply(EPOCH, RESPONSES[Op.DIGEST])
    assert relay.calls == [(Op.DIGEST, query)]


async def test_push(relay: Relay) -> None:
    batch = PushBatch((RECORD, RECORD), {UserId("c" * 64): b"bundle"})
    async with serving(relay) as address:
        reply = await from_other(address).push(ME, batch)
    assert reply == PeerReply(EPOCH, (StoreOutcome.STORED, StoreOutcome.FULL))
    assert relay.calls == [(Op.PUSH, batch)]


async def test_fetch_ids(relay: Relay) -> None:
    async with serving(relay) as address:
        reply = await from_other(address).fetch_ids(ME, MAILBOX, [ENVELOPE])
    assert reply == PeerReply(EPOCH, (RECORD,))
    assert relay.calls == [(Op.FETCH_IDS, MAILBOX, (ENVELOPE,))]


async def test_each_call_goes_to_the_peer_it_names(relay: Relay) -> None:
    asked: list[RelayName] = []
    async with serving(relay) as address:

        def resolve(name: RelayName) -> list[Address]:
            asked.append(name)
            return [address]

        peers = connect_peers(OTHER, ROSTER, resolve=resolve)
        await peers.probe(ME)
        await peers.probe(THIRD)
    assert asked == [ME, THIRD]


async def test_without_a_resolver_the_roster_says_where_they_are(relay: Relay) -> None:
    async with serving(relay) as address:
        here = f"127.0.0.1:{address.port}"
        roster = Roster.parse(f"relay-0={here},relay-1={here},relay-2={here}")
        assert await connect_peers(OTHER, roster).probe(ME) == EPOCH


# -- what goes wrong ----------------------------------------------------------


async def test_errors_come_through_untouched(relay: Relay) -> None:
    relay.failure = RelaySyncing("not yet")
    async with serving(relay) as address:
        with pytest.raises(RelaySyncing):
            await from_other(address).digest(ME, DigestQuery({}))


async def test_a_relay_that_places_by_another_roster_is_refused(relay: Relay) -> None:
    another = Roster.parse("relay-0,relay-1,relay-2,relay-3")
    async with serving(relay) as address:
        with pytest.raises(RosterMismatch):
            await from_other(address, another).probe(ME)


@pytest.mark.parametrize("sent", [1, 3])
async def test_outcomes_that_do_not_match_the_records_confirm_nothing(
    relay: Relay, sent: int
) -> None:
    """They are matched by position. One off, and a copy that does not exist would
    count as a confirmation."""
    assert len(RESPONSES[Op.PUSH]) == 2
    async with serving(relay) as address:
        with pytest.raises(RelayUnreachable):
            await from_other(address).push(ME, PushBatch((RECORD,) * sent))


DIGEST = MailboxDigest(b"d" * 32)
TOO_MANY: dict[str, Any] = {
    "records": lambda p: p.push(
        ME, PushBatch(records=[RECORD] * (constants.CHUNK_RECORDS + 1))
    ),
    "bundles": lambda p: p.push(
        ME,
        PushBatch(
            bundles={UserId(i): b"b" for i in ids(constants.CHUNK_BUNDLES + 1)},
        ),
    ),
    "mailboxes": lambda p: p.digest(
        ME, DigestQuery({MailboxId(i): DIGEST for i in ids(constants.DIGEST_BATCH + 1)})
    ),
    "users": lambda p: p.digest(
        ME, DigestQuery({}, [UserId(i) for i in ids(constants.DIGEST_BATCH + 1)])
    ),
    "ids": lambda p: p.fetch_ids(
        ME, MAILBOX, [EnvelopeId(i) for i in ids(constants.CHUNK_RECORDS + 1)]
    ),
    "no ids": lambda p: p.fetch_ids(ME, MAILBOX, []),
}


@pytest.mark.parametrize("batch", TOO_MANY)
async def test_a_batch_outside_its_limits_is_never_sent(batch: str) -> None:
    with pytest.raises(ValueError):
        await TOO_MANY[batch](connect_peers(OTHER, ROSTER, resolve=nowhere))


async def test_a_batch_at_its_limit_is_sent(relay: Relay) -> None:
    outcomes = (StoreOutcome.STORED,) * constants.CHUNK_RECORDS
    relay.answers[Op.PUSH] = outcomes
    batch = PushBatch(records=(RECORD,) * constants.CHUNK_RECORDS)
    async with serving(relay) as address:
        assert (await from_other(address).push(ME, batch)).value == outcomes


def test_a_relay_that_is_not_in_the_roster_cannot_have_peers() -> None:
    with pytest.raises(ValueError):
        connect_peers(RelayName("relay-9"), ROSTER)


async def test_what_only_phase_1_used_is_not_here() -> None:
    peers = connect_peers(OTHER, ROSTER, resolve=nowhere)
    with pytest.raises(NotImplementedError):
        await peers.pull(ME, OTHER)
    with pytest.raises(NotImplementedError):
        await peers.handoff(ME, [], [])


# -- injected faults ----------------------------------------------------------


async def test_a_cut_link_stops_only_the_calls_of_that_relay(
    relay: Relay, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Several relays in one process: each goes by its own name, not the environment's."""
    path = tmp_path / "faults.json"
    path.write_text(json.dumps([{"from": [OTHER], "to": [ME], "drop": True}]))
    monkeypatch.setenv("LINKCHAT_FAULTS", str(path))
    monkeypatch.setenv("LINKCHAT_NODE_NAME", "someone-else")
    async with serving(relay) as address:
        cut = from_other(address)
        whole = connect_peers(THIRD, ROSTER, resolve=lambda _: [address])
        with pytest.raises(RelayUnreachable):
            await cut.probe(ME)
        assert await whole.probe(ME) == EPOCH
        path.write_text("[]")
        assert await cut.probe(ME) == EPOCH


def test_a_wrong_fault_file_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINKCHAT_FAULTS", str(tmp_path / "missing.json"))
    with pytest.raises(BadFaults):
        connect_peers(OTHER, ROSTER)
