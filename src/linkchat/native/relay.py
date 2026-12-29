"""One relay: what it holds, when it is ready, and the loops that keep it (SDD 7.1).

It starts `SYNCING`: it takes `store`, `ack` and `publish_prekeys`, and refuses to
serve mail until it has pulled its share from the other relays or given up waiting.
Nothing here opens a socket: `server.py` calls this, and this calls `RelayPeers`.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Sequence

from linkchat.core.clock import SystemClock
from linkchat.core.crypto.acks import check_ack
from linkchat.core.loops import supervise
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    BadRequest,
    Clock,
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
from linkchat.core.repair import SYNC_DEADLINE_S, Repair, resync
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
from .visits import Visits

TTL_SWEEP_INTERVAL_S = 1.0
REPAIR_INTERVAL_S = 2.0
"""Between two visits, so all six peers take about twelve seconds."""

log = logging.getLogger(__name__)


class RelayNode:
    """A `RelayService`. `run` does the background work; the server does the calling."""

    def __init__(
        self,
        name: RelayName,
        roster: Roster,
        peers: RelayPeers,
        *,
        clock: Clock | None = None,
        probe_interval_s: float = PROBE_INTERVAL_S,
        sync_deadline_s: float = SYNC_DEADLINE_S,
        repair_interval_s: float = REPAIR_INTERVAL_S,
        misses_to_unreachable: int = MISSES_TO_UNREACHABLE,
        hits_to_reachable: int = HITS_TO_REACHABLE,
        store: MailboxStore | None = None,
    ) -> None:
        self.name = name
        self.epoch = Epoch(secrets.randbits(64))
        self._roster = roster
        self._peers = peers
        self._probe_interval_s = probe_interval_s
        self._sync_deadline_s = sync_deadline_s
        self._clock = clock or SystemClock()
        # An empty store is false, so `or` would replace the one we were given.
        if store is None:
            store = MailboxStore(name, roster.names, self._clock)
        self._store = store
        self._repair = Repair(name, roster.names, self._store, peers)
        self._state = RelayState.SYNCING
        self._loops_last_ok: dict[str, float] = {}
        self._changed: set[RelayName] = set()
        """Peers whose verdict or process changed in the probe round that is running."""
        self.view = Reachability(
            peers.peer_names,
            misses=misses_to_unreachable,
            hits=hits_to_reachable,
            on_change=self._changed.add,
        )
        self._visits = Visits(self.view.reachable, repair_interval_s)

    # -- the background work --------------------------------------------------

    async def run(self) -> None:
        """Sync, probe, repair and sweep until cancelled.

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
                    "repair",
                    self._repair_round,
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
        started = self._clock.monotonic()
        outcome = await resync(
            self.name,
            self._store,
            self._peers,
            deadline_s=self._sync_deadline_s,
        )
        self._state = RelayState.READY
        fields = {
            "peers_answered": outcome.peers_answered,
            "records": outcome.records,
            "seconds": round(self._clock.monotonic() - started, 3),
        }
        log.info("sync.done", extra={"fields": fields})

    async def _probe_round(self) -> None:
        # The period runs from start to start, so a silent peer does not stretch it.
        # Nor does a probe that fails shorten it, and stopping waits for neither.
        probed, _ = await asyncio.gather(
            self._probe_all(),
            self._clock.sleep(self._probe_interval_s),
            return_exceptions=True,
        )
        if isinstance(probed, BaseException):
            raise probed

    async def _probe_all(self) -> None:
        await probe(self._peers, self.view)
        # Only now: a visit counts copies by the peers that are up, and halfway
        # through a round one that has not answered yet still looks down.
        if self._changed:
            self._changed.clear()
            self._visits.hurry()

    async def _repair_round(self) -> None:
        if (peer := await self._visits.next()) is not None:
            await self._visit(peer)

    async def _visit(self, peer: RelayName) -> None:
        """Compare with `peer` and copy what is missing. One that fails is no error."""
        report = await self._repair.round(peer, self.view.up)
        fields = {
            "peer": peer,
            "compared": report.compared,
            "differing": report.differing,
            "taken": report.taken,
        }
        level = logging.INFO
        if report.failed:
            level, fields["failed"] = logging.WARNING, report.failed
        log.log(level, "ae.round", extra={"fields": fields})
        if report.given or report.bundles:
            fields = {"peer": peer, "records": report.given, "bundles": report.bundles}
            log.info("ae.push", extra={"fields": fields})

    async def _sweep(self) -> None:
        if removed := self._store.expire():
            log.info("expire", extra={"fields": {"records": removed}})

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
        self._store.put_bundle(user_id, bundle)

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        bundle = self._store.bundle(user_id)
        if bundle is None and self._state is RelayState.SYNCING:
            raise RelaySyncing(f"{self.name} is still syncing")
        return bundle

    async def status(self) -> RelayStatus:
        counts = self._store.counts()
        return RelayStatus(
            name=self.name,
            state=self._state,
            records=counts.records,
            mailboxes=counts.mailboxes,
            hinted_records=counts.hinted_records,
            loops_last_ok=dict(self._loops_last_ok),
            epoch=self.epoch,
            roster_fingerprint=self._roster.fingerprint,
            reachable=dict(self.view.reachable),
            peer_epochs=dict(self.view.epochs),
            under_replicated=self._repair.under_replicated(
                self.view.up, self.view.epochs
            ),
        )

    # -- other relays ---------------------------------------------------------

    async def pull_page(self, for_relay: RelayName, cursor: str | None) -> PullPage:
        return self._store.page_for(for_relay, cursor)

    async def digest(self, query: DigestQuery) -> DigestAnswer:
        return self._store.compare(query)

    async def push(self, batch: PushBatch) -> Sequence[StoreOutcome]:
        self._store.absorb_bundles(batch.bundles)
        return self._store.absorb(batch.records)

    async def fetch_ids(
        self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        return self._store.records(mailbox_id, envelope_ids)
