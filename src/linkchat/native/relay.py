"""One relay: what it holds, when it is ready, and the loops that keep it (SDD 7.1).

It starts `SYNCING`: it takes `store`, `ack` and `publish_prekeys`, and refuses to
serve mail until it has pulled its share from the other relays or given up waiting.
Nothing here opens a socket: `server.py` calls this, and this calls `RelayPeers`.
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import secrets
import time
from collections.abc import Mapping, Sequence

from linkchat.core.clock import SystemClock
from linkchat.core.constants import CHUNK_BUNDLES, CHUNK_RECORDS, MAX_BUNDLES
from linkchat.core.crypto.acks import check_ack
from linkchat.core.crypto.bundle import check_published_bundle
from linkchat.core.loops import supervise
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    BadRequest,
    BundleRejected,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PullPage,
    PushBatch,
    Record,
    RelayPeers,
    RelayState,
    RelayStatus,
    RelaySyncing,
    StoreOutcome,
)
from linkchat.core.repair import SYNC_DEADLINE_S, resync
from linkchat.core.ring import is_primary
from linkchat.core.roster import Roster
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    MailboxId,
    RelayName,
    UserId,
)

from .reachability import (
    HITS_TO_REACHABLE,
    MISSES_TO_UNREACHABLE,
    PROBE_INTERVAL_S,
    Reachability,
    probe,
)

TTL_SWEEP_INTERVAL_S = 1.0

log = logging.getLogger(__name__)


class RelayNode:
    """A `RelayService`. `run` does the background work; the server does the calling."""

    def __init__(
        self,
        name: RelayName,
        roster: Roster,
        peers: RelayPeers,
        *,
        probe_interval_s: float = PROBE_INTERVAL_S,
        sync_deadline_s: float = SYNC_DEADLINE_S,
        misses_to_unreachable: int = MISSES_TO_UNREACHABLE,
        hits_to_reachable: int = HITS_TO_REACHABLE,
    ) -> None:
        self.name = name
        self.epoch = Epoch(secrets.randbits(64))
        self._roster = roster
        self._peers = peers
        self._probe_interval_s = probe_interval_s
        self._sync_deadline_s = sync_deadline_s
        self._clock = SystemClock()
        self._store = MailboxStore(name, roster.names, self._clock)
        self._prekeys: dict[UserId, bytes] = {}
        self._state = RelayState.SYNCING
        self._loops_last_ok: dict[str, float] = {}
        self.view = Reachability(
            peers.peer_names, misses=misses_to_unreachable, hits=hits_to_reachable
        )

    # -- the background work --------------------------------------------------

    async def run(self) -> None:
        """Sync, probe and sweep until cancelled.

        Raises when a loop has failed `MAX_LOOP_FAILURES` times in a row: the process
        should end and be started again rather than look alive with a duty dead.
        """
        async with asyncio.TaskGroup() as group:
            group.create_task(self._sync())
            group.create_task(
                supervise(
                    "prober",
                    self._probe_round,
                    0,
                    clock=self._clock,
                    last_ok=self._loops_last_ok,
                )
            )
            group.create_task(
                supervise(
                    "ttl_sweeper",
                    self._sweep,
                    TTL_SWEEP_INTERVAL_S,
                    clock=self._clock,
                    last_ok=self._loops_last_ok,
                )
            )

    async def _sync(self) -> None:
        log.info("sync.start")
        started = time.monotonic()
        outcome = await resync(
            self.name,
            self._store,
            self._peers,
            take_bundles=self._take_bundles,
            deadline_s=self._sync_deadline_s,
        )
        self._state = RelayState.READY
        fields = {
            "peers_answered": outcome.peers_answered,
            "records": outcome.records,
            "seconds": round(time.monotonic() - started, 3),
        }
        log.info("sync.done", extra={"fields": fields})

    async def _probe_round(self) -> None:
        # The period runs from start to start, so a silent peer does not stretch it.
        await asyncio.gather(
            probe(self._peers, self.view), self._clock.sleep(self._probe_interval_s)
        )

    async def _sweep(self) -> None:
        if removed := self._store.expire():
            log.info("expire", extra={"fields": {"records": removed}})

    def _take_bundles(self, bundles: Mapping[UserId, bytes]) -> None:
        """Keep a peer's bundles that are genuine and that we do not have."""
        for user_id, bundle in bundles.items():
            if user_id in self._prekeys or len(self._prekeys) >= MAX_BUNDLES:
                continue
            try:
                check_published_bundle(user_id, bundle)
            except BundleRejected:
                continue
            self._prekeys[user_id] = bundle

    # -- clients --------------------------------------------------------------

    async def store(self, record: Record) -> StoreOutcome:
        outcome = self._store.store(record)
        fields = {"envelope": record.envelope_id[:8], "outcome": outcome.value}
        log.info("store", extra={"fields": fields})
        if outcome is StoreOutcome.FULL:
            raise MailboxFull(f"{self.name} is at capacity")
        if outcome is StoreOutcome.INVALID:
            raise BadRequest(f"{self.name} would never keep this record")
        return outcome

    async def fetch(
        self, mailbox_id: MailboxId, skip: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        if self._state is RelayState.SYNCING:
            raise RelaySyncing(f"{self.name} is still syncing")
        return self._store.fetch(mailbox_id, skip)

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> int:
        check_ack(credential, mailbox_id, envelope_ids)
        removed = self._store.ack(mailbox_id, envelope_ids)
        log.info("ack", extra={"fields": {"count": removed}})
        return removed

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        check_published_bundle(user_id, bundle)
        if user_id not in self._prekeys and len(self._prekeys) >= MAX_BUNDLES:
            raise MailboxFull(f"{self.name} keeps no more bundles")
        self._prekeys[user_id] = bundle

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        bundle = self._prekeys.get(user_id)
        if bundle is None and self._state is RelayState.SYNCING:
            raise RelaySyncing(f"{self.name} is still syncing")
        return bundle

    async def status(self) -> RelayStatus:
        counts = self._store.counts()
        names = self._roster.names
        return RelayStatus(
            name=self.name,
            state=self._state,
            records=counts.records,
            mailboxes=counts.mailboxes,
            hinted_records=sum(
                len(self._store.ids(mailbox_id))
                for mailbox_id in self._store.mailboxes()
                if not is_primary(self.name, mailbox_id, names)
            ),
            loops_last_ok=dict(self._loops_last_ok),
            epoch=self.epoch,
            roster_fingerprint=self._roster.fingerprint,
            reachable=dict(self.view.reachable),
            peer_epochs=dict(self.view.epochs),
            # No relay has confirmed a copy to us yet (S5), so every record counts.
            under_replicated=counts.records,
        )

    # -- other relays ---------------------------------------------------------

    async def pull_page(self, for_relay: RelayName, cursor: str | None) -> PullPage:
        """The next records and bundles after `cursor`, in the order of their keys.

        The cursor names the last key sent, not a position, so what is acknowledged
        or expires between two pages hides nothing that comes after it.
        """
        parts = ["", "", ""] if cursor is None else cursor.split(".")
        if len(parts) != 3:
            raise BadRequest("not a cursor")
        mailbox_id, envelope_id, user_id = parts
        # shortcut: every page reads the whole store; index it by mailbox if a relay
        # ever holds tens of thousands of records.
        records = heapq.nsmallest(
            CHUNK_RECORDS + 1,
            (
                record
                for record in self._store.share_for(for_relay)
                if (record.mailbox_id, record.envelope_id) > (mailbox_id, envelope_id)
            ),
            key=lambda record: (record.mailbox_id, record.envelope_id),
        )
        users = heapq.nsmallest(
            CHUNK_BUNDLES + 1, (user for user in self._prekeys if user > user_id)
        )
        more = len(records) > CHUNK_RECORDS or len(users) > CHUNK_BUNDLES
        records, users = records[:CHUNK_RECORDS], users[:CHUNK_BUNDLES]
        if records:
            mailbox_id, envelope_id = records[-1].mailbox_id, records[-1].envelope_id
        if users:
            user_id = users[-1]
        return PullPage(
            records=records,
            bundles={user: self._prekeys[user] for user in users},
            next_cursor=f"{mailbox_id}.{envelope_id}.{user_id}" if more else None,
        )

    async def digest(self, query: DigestQuery) -> DigestAnswer:
        raise NotImplementedError("anti-entropy is blueprint step S5")

    async def push(self, batch: PushBatch) -> Sequence[StoreOutcome]:
        raise NotImplementedError("anti-entropy is blueprint step S5")

    async def fetch_ids(
        self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        raise NotImplementedError("anti-entropy is blueprint step S5")
