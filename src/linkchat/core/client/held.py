"""Announcing the messages that time alone shows.

A message whose past is missing is held, and shown later even if nothing else
arrives. Nobody asks for the conversation again at that moment unless told to.

The wait is not saved anywhere: it follows from the stored messages, so a client that
restarts looks once at each conversation and waits for what is left.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from linkchat.core.types import EnvelopeId, UserId

from .ordering import Timeline

SETTLE_S = 0.05
"""How long to let messages arrive before looking at the conversation. A backlog comes
in a burst, and one look after it is enough."""

log = logging.getLogger(__name__)


class HeldMessages:
    def __init__(
        self,
        look: Callable[[UserId, float], Timeline],
        now: Callable[[], float],
        announce: Callable[[UserId, EnvelopeId], None],
    ) -> None:
        """`look` gives a conversation as it is at a time, and `announce` is told the
        last message that became visible in it."""
        self._look = look
        self._now = now
        self._announce = announce
        self._changed: dict[UserId, asyncio.Event] = {}
        self._changed_at: dict[UserId, float] = {}
        """When something last arrived: what was visible then needs no announcing."""
        self._watches: dict[UserId, asyncio.Task[None]] = {}

    @property
    def watching(self) -> bool:
        return bool(self._watches)

    def watch(self, peer: UserId) -> None:
        """Something arrived from `peer`, or the client has just started.

        Returns at once. Until nothing is held, one task per conversation waits.
        """
        self._changed.setdefault(peer, asyncio.Event()).set()
        self._changed_at[peer] = self._now()
        if peer not in self._watches:
            self._watches[peer] = asyncio.create_task(self._watch(peer))

    async def stop(self) -> None:
        # Emptied here: a task cancelled before it first ran never reaches its `finally`.
        watches, self._watches = list(self._watches.values()), {}
        for watch in watches:
            watch.cancel()
        await asyncio.gather(*watches, return_exceptions=True)

    async def _watch(self, peer: UserId) -> None:
        try:
            await self._announce_releases(peer)
        except Exception:  # the next message starts another
            log.exception("waiting for a held message failed")
        finally:
            self._watches.pop(peer, None)

    async def _announce_releases(self, peer: UserId) -> None:
        changed = self._changed[peer]
        while True:
            await asyncio.sleep(SETTLE_S)
            changed.clear()
            # As it was at the last arrival and not as it is now: a release that fell
            # after it is one that nobody has announced.
            before = self._look(peer, self._changed_at[peer])
            while before.next_release_at is not None and not changed.is_set():
                wait_s = max(before.next_release_at - self._now(), 0)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(changed.wait(), wait_s)
                    break
                after = self._look(peer, self._now())
                # A timer can end a little early. Then nothing is new: wait the rest.
                if len(after.shown) > len(before.shown):
                    self._announce(peer, after.shown[-1].message.envelope_id)
                before = after
            if before.next_release_at is None and not changed.is_set():
                return
