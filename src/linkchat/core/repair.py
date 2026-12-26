"""Sync on restart (R6) and hinted handoff (R7). Repair over the RelayPeers port.

They bring a message back to three copies after a failure, so that the next two
failures cannot lose it either. `tests/test_repair.py` pins the behaviour.

Both work through `RelayPeers` and a `MailboxStore`, so they run the same over
the fake transport of the tests and over the real network.

- **R6, sync on restart.** A relay that starts empty asks every other relay, at
  once, for the records of every mailbox it is a primary of
  (`RelayPeers.pull_page`), and `absorb`s each page as it arrives. Since every
  acknowledged record is on three relays and at most two are down, at least one
  holder answers. It never waits past `SYNC_DEADLINE_S`.
- **R7, hinted handoff.** A stand-in holding a record for an unreachable primary
  (`record.hint == primary`) tries to deliver it (`RelayPeers.handoff`). When the
  primary confirms, the stand-in drops its copy (`store.forget_record`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import replace
from typing import NamedTuple

from .mailbox import MailboxStore
from .ports import Clock, RelayError, RelayPeers, StoreOutcome
from .types import RelayName, UserId

SYNC_DEADLINE_S = 5.0
"""A relay that is alone must not wait: what it misses, anti-entropy brings later."""


class SyncOutcome(NamedTuple):
    """What one `resync` achieved, for the log."""

    peers_answered: int
    """Peers that sent every page. Zero means nothing was learned from anyone."""

    records: int
    """Records this relay did not have and now does."""


async def resync(
    this_relay: RelayName,
    store: MailboxStore,
    peers: RelayPeers,
    *,
    take_bundles: Callable[[Mapping[UserId, bytes]], None] = lambda _: None,
    deadline_s: float = SYNC_DEADLINE_S,
) -> SyncOutcome:
    """Refill `store` from the peers, for every mailbox `this_relay` owns. R6.

    Every peer is asked at once, so one that hangs costs no time to the others.
    Each page is absorbed as it arrives: what came before a failure or the deadline
    is kept. It never raises because of a peer and never outlasts `deadline_s`.

    Why this is enough to survive two failures. Every acknowledged record sits on
    three relays, and at most two are down at once, so for any mailbox this relay
    owns at least one holder answers. `absorb` is idempotent, so the same record
    from two peers is stored once. A peer that is itself syncing answers with what
    it has, which only ever helps.
    """
    answered: list[RelayName] = []
    stored = 0

    async def pull(peer: RelayName) -> None:
        nonlocal stored
        cursor = None
        while True:
            try:
                page = (await peers.pull_page(peer, this_relay, cursor)).value
            except RelayError:
                return  # Another holder of each record answers.
            outcomes = store.absorb(page.records)
            stored += sum(outcome is StoreOutcome.STORED for outcome in outcomes)
            take_bundles(page.bundles)
            cursor = page.next_cursor
            if cursor is None:
                answered.append(peer)
                return

    with suppress(TimeoutError):
        async with asyncio.timeout(deadline_s):
            await asyncio.gather(*(pull(peer) for peer in peers.peer_names))
    return SyncOutcome(peers_answered=len(answered), records=stored)


async def handoff_round(
    this_relay: RelayName,
    store: MailboxStore,
    peers: RelayPeers,
    *,
    clock: Clock,
) -> int:
    """Return hinted records to their primaries; drop our copy on success. R7.

    For each primary this relay is covering for (`store.hinted_primaries()`),
    hand the hinted records to that primary (`peers.handoff`) and, only if that
    succeeds, `store.forget_record` each one locally. Returns how many records
    were handed off and dropped. A primary still unreachable is left for the next
    round; the stand-in keeps serving the record meanwhile.

    Two details the fault-tolerance argument rests on. The hint is cleared before
    handing a record over (`replace(..., hint=None)`): the record is the primary's
    own now, so leaving the hint set would make the primary think it is standing
    in for itself and hand the record straight back. And the local copy is dropped
    with `forget_record`: the record has *moved*, not been acknowledged. Confirm
    the primary has it *then* drop ours, so that a failure between the two leaves
    a harmless duplicate, never a gap.
    """
    handed = 0
    for primary in store.hinted_primaries():
        if primary == this_relay:
            # Never hand a record to ourselves. `forget_record` is only safe
            # once a *different* relay has confirmed it holds the record; a
            # self-handoff confirms nothing, because the absorb and the forget
            # hit the same store under the same `envelope_id`, so the forget
            # deletes exactly what the absorb stored. If the stand-in we
            # absorbed from was the last other holder, the record is gone. A
            # hint naming us is a record we are a primary of and should simply
            # keep, so clear the hint rather than act on it.
            for record in store.hinted_for(primary):
                store.clear_hint(record.mailbox_id, record.envelope_id)
            continue
        records = store.hinted_for(primary)
        if not records:
            continue
        payload = [replace(record, hint=None) for record in records]
        try:
            await peers.handoff(primary, payload)
        except RelayError:
            # Primary still unreachable, or it refused at least one record: keep
            # our copies and serve them; the next round tries again.
            continue
        for record in records:
            if store.forget_record(record.mailbox_id, record.envelope_id):
                handed += 1
    return handed
