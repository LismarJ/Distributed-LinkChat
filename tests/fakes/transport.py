"""Seven real relays in one process, over a network that a test can break. C2.

Every relay is the `RelayNode` that ships, so a test sees what production would do:
what a relay accepts, keeps, gives to others and reports. Only what lies between them
is fake, and only there can a test inject faults:

- **kill / revive** a relay: calls to it raise `RelayUnreachable` (or `RelayGone`).
  It keeps what it holds;
- **restart** a relay: a new process, empty and `SYNCING`;
- **drop / delay / duplicate** single calls, for the randomized fuzzing (S5).
  Reordering is a delay plus the manual clock: completion order, not call order, is
  what a sender reacts to;
- **partition** the network: the shapes are in `links.py`. They belong to a link and
  not to a relay, so every call carries the name of its caller.

The relays' background loops do not run by themselves, so that a test decides when each
thing happens. `probe_until_settled`, `sync` and `repair` are those loops, on demand.

The real sockets and the wire format are tested in `test_native_*.py`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from linkchat.core.constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    DIGEST_BATCH,
    MAX_ACK_IDS,
    MAX_LISTED_IDS,
)
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    BadRequest,
    Clock,
    DigestAnswer,
    DigestQuery,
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
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.roster import CLIENT_CALLER, DEFAULT_RELAY_NAMES, Roster
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    MailboxId,
    RelayName,
    UserId,
)
from linkchat.native.contracts import OPS, Op
from linkchat.native.reachability import (
    HITS_TO_REACHABLE,
    MISSES_TO_UNREACHABLE,
    probe,
)
from linkchat.native.relay import RelayNode

from . import links
from .clock import FakeClock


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
        """Seconds a call to a relay takes, advancing the manual clock. At the limit of
        its operation the call ends, as in the real transport."""
        self.duplicate: set[RelayName] = set()
        """Relays that apply each `store` and `push` twice (tests idempotence)."""


class FakeCluster:
    """The default roster in one process, with a fault controller and a manual clock.

    Hand a test the `directory()` to drive the client side (R5), and
    `peers(name)` to drive a relay's view of the others (R6, R7). Mutate
    `faults` and call `kill`/`revive`/`restart` to script a scenario.
    """

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock: Clock = clock or FakeClock()
        self.faults = FaultController()
        self._links = links.Links()
        self.nodes: dict[RelayName, RelayNode] = {}
        for name in DEFAULT_RELAY_NAMES:
            self._start(name)
            self.set_ready(name)

    def _start(self, name: RelayName, store: MailboxStore | None = None) -> None:
        self.nodes[name] = RelayNode(
            name, Roster.default(), self.peers(name), clock=self.clock, store=store
        )

    # -- looking inside, and arranging what is there ------------------------

    @property
    def stores(self) -> Mapping[RelayName, MailboxStore]:
        return {name: node._store for name, node in self.nodes.items()}

    @property
    def prekeys(self) -> Mapping[RelayName, dict[UserId, bytes]]:
        """The bundles themselves, unchecked: writing here makes a relay lie."""
        return {name: store._bundles for name, store in self.stores.items()}

    @property
    def epochs(self) -> Mapping[RelayName, Epoch]:
        return {name: node.epoch for name, node in self.nodes.items()}

    def give_store(self, name: RelayName, store: MailboxStore) -> None:
        """Start this relay again on another store: with other limits, or a clock of
        its own. It is as ready as it was."""
        state = self.nodes[name]._state
        self._start(name, store)
        self.nodes[name]._state = state

    # -- scripting a scenario ----------------------------------------------

    def kill(self, *names: RelayName) -> None:
        """Make these relays unreachable (a client sees `RelayUnreachable`)."""
        if unknown := set(names) - self.nodes.keys():
            raise ValueError(f"no such relay: {sorted(unknown)}")
        self.faults.killed.update(names)

    def revive(self, *names: RelayName) -> None:
        self.faults.killed.difference_update(names)
        self.faults.gone.difference_update(names)

    def restart(self, name: RelayName) -> None:
        """A new process in its place: reachable, empty, `SYNCING`, with a new epoch.

        It must refill from its peers and become READY before it serves clients.
        """
        self._start(name)
        self.revive(name)

    async def sync(self, name: RelayName) -> None:
        """What a relay does when it starts: refill from its peers, then serve."""
        await self.nodes[name]._sync()

    def set_ready(self, name: RelayName) -> None:
        """Serve without refilling first."""
        self.nodes[name]._state = RelayState.READY

    async def probe_until_settled(self) -> None:
        """Probe until every live relay's view of the others is the truth."""
        for _ in range(max(HITS_TO_REACHABLE, MISSES_TO_UNREACHABLE)):
            await self.probe_once()

    async def probe_once(self) -> None:
        for name in self._running():
            await probe(self.peers(name), self.nodes[name].view)

    async def repair(self) -> None:
        """Every live relay visits, once, every peer that it believes it can reach."""
        for name in self._running():
            for peer in sorted(self.nodes[name].view.up):
                await self.nodes[name]._visit(peer)

    def _running(self) -> list[RelayName]:
        return [n for n in self.nodes if n not in self.faults.killed | self.faults.gone]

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

    async def _transport(self, caller: str, relay: RelayName, op: Op) -> None:
        """Apply the faults of the network before a call reaches a relay."""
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
        limit = OPS[op].timeout_s
        await self.clock.sleep(min(latency, limit))
        if latency >= limit:
            raise RelayUnreachable(f"{relay} did not answer in time")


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
    """What a client can ask of one relay. The limits are those of the server."""

    def __init__(self, cluster: FakeCluster, name: RelayName, client: str) -> None:
        self._cluster = cluster
        self._name = name
        self._client = client

    async def _reach(self, op: Op) -> RelayNode:
        await self._cluster._transport(self._client, self._name, op)
        return self._cluster.nodes[self._name]

    async def store(self, record: Record) -> StoreOutcome:
        relay = await self._reach(Op.STORE)
        outcome = await relay.store(record)
        if self._name in self._cluster.faults.duplicate:
            await relay.store(record)  # idempotent: must change nothing
        return outcome

    async def fetch(
        self,
        mailbox_id: MailboxId,
        skip: Sequence[EnvelopeId] = (),
    ) -> Sequence[Record]:
        if len(skip) > MAX_LISTED_IDS:
            raise BadRequest(f"{len(skip)} ids to skip")
        return await (await self._reach(Op.FETCH)).fetch(mailbox_id, skip)

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> None:
        if len(envelope_ids) > MAX_ACK_IDS:
            raise BadRequest(f"{len(envelope_ids)} ids in one ack")
        relay = await self._reach(Op.ACK)
        await relay.ack(mailbox_id, credential, envelope_ids)

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        relay = await self._reach(Op.PUBLISH_PREKEYS)
        await relay.publish_prekeys(user_id, bundle)

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        return await (await self._reach(Op.GET_PREKEYS)).get_prekeys(user_id)

    async def status(self) -> RelayStatus:
        return await (await self._reach(Op.STATUS)).status()


class _FakePeers(RelayPeers):
    """What relay `this_relay` can ask of the others."""

    def __init__(self, cluster: FakeCluster, this_relay: RelayName) -> None:
        self._cluster = cluster
        self._this = this_relay

    @property
    def peer_names(self) -> Sequence[RelayName]:
        return tuple(name for name in DEFAULT_RELAY_NAMES if name != self._this)

    async def _reach(self, peer: RelayName, op: Op) -> RelayNode:
        await self._cluster._transport(self._this, peer, op)
        return self._cluster.nodes[peer]

    async def probe(self, peer: RelayName) -> Epoch:
        return (await self._reach(peer, Op.PROBE)).epoch

    async def pull_page(
        self, peer: RelayName, for_relay: RelayName, cursor: str | None = None
    ) -> PeerReply[PullPage]:
        relay = await self._reach(peer, Op.PULL)
        return PeerReply(relay.epoch, await relay.pull_page(for_relay, cursor))

    async def digest(
        self, peer: RelayName, query: DigestQuery
    ) -> PeerReply[DigestAnswer]:
        _check_size("mailboxes", len(query.mailboxes), DIGEST_BATCH)
        _check_size("users", len(query.users), DIGEST_BATCH)
        relay = await self._reach(peer, Op.DIGEST)
        return PeerReply(relay.epoch, await relay.digest(query))

    async def push(
        self, peer: RelayName, batch: PushBatch
    ) -> PeerReply[Sequence[StoreOutcome]]:
        _check_size("records", len(batch.records), CHUNK_RECORDS)
        _check_size("bundles", len(batch.bundles), CHUNK_BUNDLES)
        relay = await self._reach(peer, Op.PUSH)
        outcomes = await relay.push(batch)
        if peer in self._cluster.faults.duplicate:
            await relay.push(batch)  # idempotent: must change nothing
        return PeerReply(relay.epoch, outcomes)

    async def fetch_ids(
        self, peer: RelayName, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> PeerReply[Sequence[Record]]:
        _check_size("envelope_ids", len(envelope_ids), CHUNK_RECORDS, least=1)
        relay = await self._reach(peer, Op.FETCH_IDS)
        return PeerReply(relay.epoch, await relay.fetch_ids(mailbox_id, envelope_ids))


def _check_size(what: str, size: int, most: int, *, least: int = 0) -> None:
    """The caller's mistake, so it is refused before anything is sent."""
    if not least <= size <= most:
        raise ValueError(f"{what}: {size}, not {least} to {most}")
