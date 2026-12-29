"""Whom to compare with next, and when (Report 4, section 3.14).

One peer at a time, in turn, with a pause between two. After a change in what can be
reached, every peer is due at once: a relay that died left copies to replace, and one
that came back may lack what it should hold.
"""

from __future__ import annotations

import asyncio
from collections.abc import Container, Mapping
from contextlib import suppress

from linkchat.core.types import RelayName


class Visits:
    """The order of the visits. The relay's loop asks for the next one."""

    def __init__(self, reachable: Mapping[RelayName, bool], interval_s: float) -> None:
        """`reachable` is the live view: it is read again at every turn."""
        self._reachable = reachable
        self._interval_s = interval_s
        self._turns = list(reachable)
        self._due_now: set[RelayName] = set()
        self._changed = asyncio.Event()

    def hurry(self) -> None:
        """Visit every peer again, without pauses. Also ends a pause that has begun."""
        self._due_now = set(self._turns)
        self._changed.set()

    async def next(self) -> RelayName | None:
        """The next peer, once it is due. None if none can be reached then."""
        if self._first(self._due_now) is None:
            with suppress(TimeoutError):
                async with asyncio.timeout(self._interval_s):
                    await self._changed.wait()
        self._changed.clear()

        peer = self._first(self._due_now) or self._first(self._turns)
        if peer is not None:
            self._due_now.discard(peer)
            self._turns.remove(peer)
            self._turns.append(peer)
        return peer

    def _first(self, among: Container[RelayName]) -> RelayName | None:
        """The one that has waited longest, of those that can be reached."""
        for peer in self._turns:
            if peer in among and self._reachable[peer]:
                return peer
        return None
