"""Telling the UI that time alone has changed a conversation."""

from __future__ import annotations

import asyncio

from linkchat.core.client.held import HeldMessages
from linkchat.core.client.ordering import Timeline, timeline
from linkchat.core.types import EnvelopeId, UserId

from .test_ordering import BOB, ME, msg

HOLD_S = 0.2


class Conversation:
    """Messages of Bob's, a clock that may run behind, and what was announced."""

    def __init__(self, *, behind_s: float = 0.0) -> None:
        self.messages = [self.lost_its_past("b2", 2, received_at=0.0)]
        self.announced: list[tuple[EnvelopeId, bool]] = []
        self.asked = 0
        self._behind_s = behind_s
        self._started = asyncio.get_running_loop().time()
        self.held = HeldMessages(self.look, self.now, self.announce)

    @staticmethod
    def lost_its_past(eid: str, counter: int, *, received_at: float):
        return msg(eid, outgoing=False, low=0, high=counter, received_at=received_at)

    def now(self) -> float:
        """Real seconds since the start, but late for the first half second."""
        elapsed = asyncio.get_running_loop().time() - self._started
        return elapsed - self._behind_s if elapsed < 0.5 else elapsed

    def look(self, peer: UserId) -> Timeline:
        self.asked += 1
        return self.at(self.now())

    def at(self, now: float) -> Timeline:
        return timeline(self.messages, me=ME, peer=BOB, now=now, hold_timeout_s=HOLD_S)

    def announce(self, peer: UserId, eid: EnvelopeId) -> None:
        shown = {d.message.envelope_id for d in self.at(self.now()).shown}
        self.announced.append((eid, eid in shown))


async def test_a_held_message_is_announced_when_it_can_be_shown() -> None:
    chat = Conversation()
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S / 2)
    assert chat.announced == []
    await asyncio.sleep(HOLD_S)
    assert chat.announced == [("b2", True)]


async def test_a_timer_that_ends_early_does_not_announce_too_soon() -> None:
    """K6: the browser asked, saw nothing new, and never asked again."""
    chat = Conversation(behind_s=0.03)
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S + 0.2)
    assert chat.announced == [("b2", True)]


async def test_a_message_that_moves_the_release_forward_is_noticed() -> None:
    """#4 waits for #1. When #1 to #3 arrive, #4 is shown, and the older #6 is next."""
    chat = Conversation()
    chat.messages = [
        chat.lost_its_past("b4", 4, received_at=5.0),
        chat.lost_its_past("b6", 6, received_at=0.0),
    ]
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S / 2)
    chat.messages += [chat.lost_its_past(f"b{n}", n, received_at=0.1) for n in (1, 2, 3)]
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S)
    assert chat.announced == [("b6", True)]


async def test_a_backlog_is_ordered_once_and_not_once_per_message() -> None:
    chat = Conversation()
    for _ in range(500):
        chat.held.watch(BOB)
        await asyncio.sleep(0)
    await asyncio.sleep(HOLD_S / 2)
    assert chat.asked == 1


async def test_nothing_is_left_running_once_nothing_is_held() -> None:
    chat = Conversation()
    chat.messages = [msg("b1", outgoing=False, low=0, high=1, received_at=0.0)]
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S)
    assert chat.announced == []
    assert not chat.held.watching


async def test_stop_ends_the_wait() -> None:
    chat = Conversation()
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S / 2)
    await chat.held.stop()
    await asyncio.sleep(HOLD_S)
    assert chat.announced == []
    assert not chat.held.watching


async def test_it_can_watch_again_after_stopping_at_once() -> None:
    """A task cancelled before it first runs cleans nothing up."""
    chat = Conversation()
    chat.held.watch(BOB)
    await chat.held.stop()
    chat.held.watch(BOB)
    await asyncio.sleep(HOLD_S + 0.2)
    assert chat.announced == [("b2", True)]
