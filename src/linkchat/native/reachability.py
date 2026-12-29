"""Which other relays this one can reach right now (ADR-0022, SDD section 7.3).

The view is local and never passed on. Repair and `under_replicated` go by it, but
nothing deletes a copy because of it, so a wrong verdict costs time and extra copies,
never a message.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence

from linkchat.core.ports import RelayError, RelayPeers
from linkchat.core.types import Epoch, RelayName

PROBE_INTERVAL_S = 1.0
MISSES_TO_UNREACHABLE = 3
HITS_TO_REACHABLE = 2

log = logging.getLogger(__name__)


class Reachability:
    """Every peer, unreachable until it has answered often enough.

    `on_change` is told the peer when it becomes reachable or unreachable, and when
    it comes back as another process.
    """

    def __init__(
        self,
        peers: Sequence[RelayName],
        *,
        misses: int = MISSES_TO_UNREACHABLE,
        hits: int = HITS_TO_REACHABLE,
        on_change: Callable[[RelayName], None] = lambda _: None,
    ) -> None:
        self.reachable = dict.fromkeys(peers, False)
        """Changed in place, never replaced: `Visits` reads this same object."""
        self.epochs: dict[RelayName, Epoch] = {}
        """The last epoch of every peer that ever answered."""
        self._against = dict.fromkeys(peers, 0)
        """Probes in a row that disagree with `reachable`."""
        self._why: dict[RelayName, str | None] = {}
        """The last reason logged for each peer that is not answering."""
        self._needed = {True: hits, False: misses}
        self._on_change = on_change

    @property
    def up(self) -> frozenset[RelayName]:
        """The peers that can be reached now."""
        return frozenset(peer for peer, up in self.reachable.items() if up)

    def hit(self, peer: RelayName, epoch: Epoch) -> None:
        old = self.epochs.get(peer)
        self.epochs[peer] = epoch
        restarted = old is not None and old != epoch
        if restarted:
            fields = {"peer": peer, "old": f"{old:016x}", "new": f"{epoch:016x}"}
            log.info("probe.epoch_changed", extra={"fields": fields})
        if self._count(peer, answered=True) or restarted:
            self._on_change(peer)

    def miss(self, peer: RelayName, why: str | None = None) -> None:
        """One probe that was not answered. `why` is logged when it changes."""
        if why != self._why.get(peer):
            self._why[peer] = why
            log.warning("probe.failed", extra={"fields": {"peer": peer, "error": why}})
        if self._count(peer, answered=False):
            self._on_change(peer)

    def _count(self, peer: RelayName, *, answered: bool) -> bool:
        """Whether this probe changed the verdict."""
        if answered == self.reachable[peer]:
            self._against[peer] = 0
            return False
        self._against[peer] += 1
        if self._against[peer] < self._needed[answered]:
            return False
        self.reachable[peer] = answered
        self._against[peer] = 0
        if answered:
            self._why.pop(peer, None)
        event = "probe.reachable" if answered else "probe.unreachable"
        log.info(event, extra={"fields": {"peer": peer}})
        return True


async def probe(peers: RelayPeers, view: Reachability) -> None:
    """One probe of every peer at once. A peer that fails is a miss, never an error.

    A peer with another roster refuses the probe, so it is never reachable.
    """

    async def one(peer: RelayName) -> None:
        try:
            view.hit(peer, await peers.probe(peer))
        except RelayError as error:
            view.miss(peer, type(error).__name__)

    await asyncio.gather(*(one(peer) for peer in peers.peer_names))
