"""An in-process implementation of the relay ports that can be told to fail. C2.

This is the harness the replication and repair mechanisms (R5-R7) are written
against. It is far easier to script than killing containers: a test can say
"kill relays 1 and 3 after the second call" and watch the core behave exactly as
it would on the real cluster.

It is deliberately *real where it matters*: every relay is backed by a genuine
`linkchat.core.mailbox.MailboxStore`, so the store logic under test is the
production one. Only the transport around it is fake, and only the transport is
where faults are injected:

- **kill / revive** a relay — calls to it raise `RelayUnreachable` (or
  `RelayGone`), as a client would see for a dead or unreachable actor;
- **restart** a relay — a new empty store and `SYNCING` state, exactly what Ray
  does when it reruns an actor's constructor;
- **drop / delay / duplicate** individual calls — for the randomized fuzzing
  (S5). Reordering is achieved with per-relay delays plus the manual clock:
  completion order, not call order, is what the sender reacts to;
- **partition** the network — the shapes are in `links.py`. They belong to a link and
  not to a relay, so every call carries the name of its caller.

Pure Python, no Ray. Runs under plain `pytest`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from contextlib import suppress
from typing import TypeVar

from linkchat.core.constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    DIGEST_BATCH,
    MAX_ACK_IDS,
    MAX_BUNDLES,
    MAX_LISTED_IDS,
)
from linkchat.core.crypto.acks import check_ack
from linkchat.core.crypto.bundle import check_published_bundle
from linkchat.core.digests import mailbox_digest
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    BadRequest,
    BundleRejected,
    Clock,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PeerReply,
    PullPage,
    PushBatch,
    Record,
    RelayDirectory,
    RelayGateway,
    RelayGone,
    RelayPeers,
    RelayState,
    RelayStatus,
    RelaySyncing,
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.roster import (
    CLIENT_CALLER,
    DEFAULT_RELAY_NAMES,
    roster_fingerprint,
)
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    MailboxId,
    RelayName,
    UserId,
)

from . import links

T = TypeVar("T")


class ManualClock:
    """A `Clock` that only moves when a test moves it (or when `sleep` is used).

    Expiry and delays can then be tested in microseconds. Satisfies the `Clock`
    port, including `monotonic`.
    """

    def __init__(self, now: float = 1_000_000.0) -> None:
        self._now = now

    def now(self) -> float:
        return self._now

    def monotonic(self) -> float:
        return self._now

    async def sleep(self, seconds: float) -> None:
        self._now += seconds

    def advance(self, seconds: float) -> None:
        self._now += seconds


class FaultController:
    """What is currently wrong with the cluster. A test mutates this directly.

    Everything defaults to healthy. Faults are per relay name so a test can be
    precise about which relays misbehave and when.
    """

    def __init__(self) -> None:
        self.killed: set[RelayName] = set()
        """Relays that do not answer. Calls raise `RelayUnreachable`."""
        self.gone: set[RelayName] = set()
        """Relays known dead. Calls raise `RelayGone` instead of unreachable."""
        self.drop_next: dict[RelayName, int] = {}
        """Drop (raise on) the next N calls to a relay, then recover."""
        self.latency: dict[RelayName, float] = {}
        """Seconds a call to a relay takes, advancing the manual clock."""
        self.duplicate: set[RelayName] = set()
        """Relays that apply every write twice (tests idempotence)."""


class FakeCluster:
    """The default roster in one process, with a fault controller and a manual clock.

    Hand a test the `directory()` to drive the client side (R5), and
    `peers(name)` to drive a relay's view of the others (R6, R7). Mutate
    `faults` and call `kill`/`revive`/`restart` to script a scenario.
    """

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock: Clock = clock or ManualClock()
        self.faults = FaultController()
        self.stores: dict[RelayName, MailboxStore] = {
            name: MailboxStore(name, DEFAULT_RELAY_NAMES, self.clock)
            for name in DEFAULT_RELAY_NAMES
        }
        self.state: dict[RelayName, RelayState] = {
            name: RelayState.READY for name in DEFAULT_RELAY_NAMES
        }
        self.prekeys: dict[RelayName, dict[UserId, bytes]] = {
            name: {} for name in DEFAULT_RELAY_NAMES
        }
        self.epochs: dict[RelayName, Epoch] = {
            name: Epoch(1) for name in DEFAULT_RELAY_NAMES
        }
        """Which run of each relay this is. `restart` moves it on."""
        self._links = links.Links()

    # -- scripting a scenario ----------------------------------------------

    def kill(self, *names: RelayName) -> None:
        """Make these relays unreachable (a client sees `RelayUnreachable`)."""
        self.faults.killed.update(names)

    def revive(self, *names: RelayName) -> None:
        self.faults.killed.difference_update(names)
        self.faults.gone.difference_update(names)

    def restart(self, name: RelayName) -> None:
        """Simulate Ray restarting the actor: empty store, `SYNCING`, reachable.

        The relay must refill from peers (R6) and flip to READY before it serves
        clients again.
        """
        self.stores[name] = MailboxStore(name, DEFAULT_RELAY_NAMES, self.clock)
        self.prekeys[name] = {}
        self.epochs[name] = Epoch(self.epochs[name] + 1)
        self.state[name] = RelayState.SYNCING
        self.faults.killed.discard(name)
        self.faults.gone.discard(name)

    def set_ready(self, name: RelayName) -> None:
        self.state[name] = RelayState.READY

    # -- partitions: each call replaces the shape before it, but `cut` adds --

    def partition(self, *groups: Iterable[str]) -> None:
        """Each group reaches only itself. Nodes in no group form one more together."""
        self._links.set_shape(links.partition(groups))

    def isolate(self, name: str) -> None:
        self.partition([name])

    def bridge(self, name: str, left: Iterable[str], right: Iterable[str]) -> None:
        """`left` and `right` do not reach each other. `name` reaches both."""
        self._links.set_shape(links.bridge(name, left, right))

    def ring_of_majorities(self) -> None:
        """Every relay reaches five of the seven, and no two the same five."""
        self._links.set_shape(links.ring_of_majorities(DEFAULT_RELAY_NAMES))

    def cut(self, caller: str, callee: str) -> None:
        """Block calls from `caller` to `callee` only. The other way still works."""
        self._links.cut(caller, callee)

    def heal(self) -> None:
        """Every link works again. Killed relays stay killed."""
        self._links.set_shape(links.whole)

    def reachable_from(self, name: str) -> frozenset[RelayName]:
        """The truth, for checking invariants. A relay reaches itself."""
        return frozenset(
            relay
            for relay in DEFAULT_RELAY_NAMES
            if relay not in self.faults.killed | self.faults.gone
            and (relay == name or self._links.open(name, relay))
        )

    # -- the ports ----------------------------------------------------------

    def directory(self, client: str = CLIENT_CALLER) -> RelayDirectory:
        return _FakeDirectory(self, client)

    def peers(self, this_relay: RelayName) -> RelayPeers:
        return _FakePeers(self, this_relay)

    # -- internals used by the fake gateway/peers ---------------------------

    async def _transport(self, caller: str, relay: RelayName) -> None:
        """Apply transport-level faults before a call reaches a relay's store."""
        if not self._links.open(caller, relay):
            raise RelayUnreachable(f"{caller} cannot reach {relay}")
        if relay in self.faults.gone:
            raise RelayGone(f"{relay} is gone")
        if relay in self.faults.killed:
            raise RelayUnreachable(f"{relay} is unreachable")
        remaining = self.faults.drop_next.get(relay, 0)
        if remaining > 0:
            self.faults.drop_next[relay] = remaining - 1
            raise RelayUnreachable(f"{relay} dropped the call")
        latency = self.faults.latency.get(relay, 0.0)
        if latency:
            await self.clock.sleep(latency)


class _FakeDirectory(RelayDirectory):
    def __init__(self, cluster: FakeCluster, client: str) -> None:
        self._cluster = cluster
        self._client = client

    @property
    def relay_names(self) -> Sequence[RelayName]:
        return DEFAULT_RELAY_NAMES

    def gateway(self, name: RelayName) -> RelayGateway:
        if name not in DEFAULT_RELAY_NAMES:
            raise ValueError(f"{name!r} is not one of {DEFAULT_RELAY_NAMES}")
        return _FakeGateway(self._cluster, name, self._client)


class _FakeGateway(RelayGateway):
    """One relay's client-facing surface, backed by its real store."""

    def __init__(self, cluster: FakeCluster, name: RelayName, client: str) -> None:
        self._cluster = cluster
        self._name = name
        self._client = client

    def _store(self) -> MailboxStore:
        return self._cluster.stores[self._name]

    def _require_ready(self) -> None:
        if self._cluster.state[self._name] is not RelayState.READY:
            raise RelaySyncing(f"{self._name} is still syncing")

    async def store(self, record: Record) -> StoreOutcome:
        await self._cluster._transport(self._client, self._name)
        outcome = self._store().store(record)
        if self._name in self._cluster.faults.duplicate:
            self._store().store(record)  # idempotent: must change nothing
        if outcome is StoreOutcome.FULL:
            raise MailboxFull(f"{self._name} is full")
        if outcome is StoreOutcome.INVALID:
            raise BadRequest(f"{self._name} would never keep this record")
        return outcome

    async def fetch(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        skip: Sequence[EnvelopeId] = (),
    ) -> Sequence[Record]:
        await self._cluster._transport(self._client, self._name)
        self._require_ready()
        if len(skip) > MAX_LISTED_IDS:
            raise BadRequest(f"{len(skip)} ids to skip")
        return self._store().fetch(mailbox_id, skip)

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> None:
        await self._cluster._transport(self._client, self._name)
        if len(envelope_ids) > MAX_ACK_IDS:
            raise BadRequest(f"{len(envelope_ids)} ids in one ack")
        check_ack(credential, mailbox_id, envelope_ids)  # what the real relay runs
        self._store().ack(mailbox_id, list(envelope_ids))

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        await self._cluster._transport(self._client, self._name)
        check_published_bundle(user_id, bundle)  # exactly what the real relay runs
        self._cluster.prekeys[self._name][user_id] = bundle

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        await self._cluster._transport(self._client, self._name)
        bundle = self._cluster.prekeys[self._name].get(user_id)
        if bundle is None:
            self._require_ready()  # it may still learn of it
        return bundle

    async def status(self) -> RelayStatus:
        # status never raises RelaySyncing, and is reachable even mid-sync.
        await self._cluster._transport(self._client, self._name)
        counts = self._store().counts()
        reachable = self._cluster.reachable_from(self._name)
        others = [name for name in DEFAULT_RELAY_NAMES if name != self._name]
        return RelayStatus(
            name=self._name,
            state=self._cluster.state[self._name],
            records=counts.records,
            mailboxes=counts.mailboxes,
            hinted_records=counts.hinted_records,
            loops_last_ok={},
            epoch=self._cluster.epochs[self._name],
            roster_fingerprint=roster_fingerprint(DEFAULT_RELAY_NAMES),
            reachable={name: name in reachable for name in others},
            peer_epochs={name: self._cluster.epochs[name] for name in others},
            under_replicated=0,  # the fake repairs nothing by itself
        )


class _FakePeers(RelayPeers):
    """What relay `this_relay` can ask of the others."""

    def __init__(self, cluster: FakeCluster, this_relay: RelayName) -> None:
        self._cluster = cluster
        self._this = this_relay

    @property
    def peer_names(self) -> Sequence[RelayName]:
        return tuple(name for name in DEFAULT_RELAY_NAMES if name != self._this)

    async def handoff(
        self,
        peer: RelayName,
        records: Sequence[Record],
    ) -> None:
        await self._cluster._transport(self._this, peer)
        outcomes = self._cluster.stores[peer].absorb(records)
        if refused := sum(
            o in (StoreOutcome.FULL, StoreOutcome.INVALID) for o in outcomes
        ):
            raise MailboxFull(f"{peer} refused {refused} handed-over records")

    async def probe(self, peer: RelayName) -> Epoch:
        await self._cluster._transport(self._this, peer)
        return self._cluster.epochs[peer]

    async def pull_page(
        self, peer: RelayName, for_relay: RelayName, cursor: str | None = None
    ) -> PeerReply[PullPage]:
        await self._cluster._transport(self._this, peer)
        records = self._cluster.stores[peer].share_for(for_relay)
        bundles = sorted(self._cluster.prekeys[peer].items())
        # The cursor is a page number: enough while nothing changes between pages.
        page = int(cursor or 0)

        def this_page(size: int) -> slice:
            return slice(page * size, (page + 1) * size)

        done = (
            len(records) <= (page + 1) * CHUNK_RECORDS
            and len(bundles) <= (page + 1) * CHUNK_BUNDLES
        )
        return PeerReply(
            self._cluster.epochs[peer],
            PullPage(
                records=records[this_page(CHUNK_RECORDS)],
                bundles=dict(bundles[this_page(CHUNK_BUNDLES)]),
                next_cursor=None if done else str(page + 1),
            ),
        )

    async def digest(
        self, peer: RelayName, query: DigestQuery
    ) -> PeerReply[DigestAnswer]:
        _check_size("mailboxes", len(query.mailboxes), DIGEST_BATCH)
        _check_size("users", len(query.users), DIGEST_BATCH)
        await self._cluster._transport(self._this, peer)
        store = self._cluster.stores[peer]
        equal: set[MailboxId] = set()
        differing: dict[MailboxId, Sequence[EnvelopeId]] = {}
        room = MAX_LISTED_IDS
        for mailbox_id, theirs in query.mailboxes.items():
            held = store.ids(mailbox_id)
            if mailbox_digest(held) == theirs:
                equal.add(mailbox_id)
            elif len(held) <= room:  # a whole mailbox or nothing of it
                differing[mailbox_id] = held
                room -= len(held)
        missing = frozenset(query.users) - self._cluster.prekeys[peer].keys()
        return self._reply(peer, DigestAnswer(frozenset(equal), differing, missing))

    async def push(
        self, peer: RelayName, batch: PushBatch
    ) -> PeerReply[Sequence[StoreOutcome]]:
        _check_size("records", len(batch.records), CHUNK_RECORDS)
        _check_size("bundles", len(batch.bundles), CHUNK_BUNDLES)
        await self._cluster._transport(self._this, peer)
        store = self._cluster.stores[peer]
        outcomes = store.absorb(batch.records)
        if peer in self._cluster.faults.duplicate:
            store.absorb(batch.records)  # idempotent: must change nothing
        prekeys = self._cluster.prekeys[peer]
        for user_id, bundle in batch.bundles.items():
            if user_id in prekeys or len(prekeys) >= MAX_BUNDLES:
                continue
            with suppress(BundleRejected):
                check_published_bundle(user_id, bundle)
                prekeys[user_id] = bundle
        return self._reply(peer, outcomes)

    async def fetch_ids(
        self, peer: RelayName, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> PeerReply[Sequence[Record]]:
        _check_size("envelope_ids", len(envelope_ids), CHUNK_RECORDS, least=1)
        await self._cluster._transport(self._this, peer)
        wanted = set(envelope_ids)
        held = self._cluster.stores[peer]._live(mailbox_id)
        return self._reply(peer, [r for r in held if r.envelope_id in wanted])

    def _reply(self, peer: RelayName, value: T) -> PeerReply[T]:
        return PeerReply(self._cluster.epochs[peer], value)


def _check_size(what: str, size: int, most: int, *, least: int = 0) -> None:
    """The caller's mistake, so it is refused before anything is sent."""
    if not least <= size <= most:
        raise ValueError(f"{what}: {size}, not {least} to {most}")
