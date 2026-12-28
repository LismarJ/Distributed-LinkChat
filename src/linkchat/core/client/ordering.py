"""The order in which a conversation is shown, and which messages wait (C7).

A pure function of the stored messages and the time. Each message carries two
counters, how many messages of each side its author had seen, and the id of the
author's previous one. It is shown once all of that has been shown. Two messages that
are independent go by envelope id, so both users see the same order.

A message whose past is missing is held. After `hold_timeout_s` it is shown anyway,
with a gap marked before it, and what follows flows normally.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from linkchat.core.client.history import StoredMessage
from linkchat.core.payload import slot_of
from linkchat.core.types import EnvelopeId, UserId

DEFAULT_HOLD_TIMEOUT_S = 30.0
"""How long a message waits for an earlier one before it is shown without it."""


@dataclass(frozen=True, slots=True)
class DisplayMessage:
    message: StoredMessage
    after_gap: bool = False
    """Shown although something before it is missing."""


class Timeline(NamedTuple):
    shown: list[DisplayMessage]
    """What the user sees, in order."""

    next_release_at: float | None
    """When time alone will show one more. None if no message is held.

    Ask again then: nothing else tells anyone that `shown` has changed."""


def timeline(
    messages: Sequence[StoredMessage],
    *,
    me: UserId,
    peer: UserId,
    now: float,
    hold_timeout_s: float = DEFAULT_HOLD_TIMEOUT_S,
) -> Timeline:
    """The conversation as it looks at `now`. One pass, whatever its length.

    A message is shown when its counter is the next of its author, the messages of
    the other side that it counts have been shown, and so has its `prev`.

    Two messages of the peer with the same counter are a conflict: neither is shown
    normally, and each waits out its hold. Only the peer can cause one, because the
    history gives our own messages their counters. For the same reason ours are never
    held for long: they depend only on what is already here.
    """
    if hold_timeout_s < 0:
        raise ValueError("hold_timeout_s cannot be negative")
    return _Pass(messages, me, peer).run(now, hold_timeout_s)


class _Pass:
    """One run over a conversation: what has been shown so far, and what is left."""

    def __init__(
        self, messages: Sequence[StoredMessage], me: UserId, peer: UserId
    ) -> None:
        self._mine_is_low = slot_of(me, peer) == "low"
        self._shown: list[DisplayMessage] = []
        self._shown_ids: set[EnvelopeId] = set()
        self._shown_upto = {True: 0, False: 0}
        """By side, ours being True: the counter of the last message shown."""

        unique = {m.envelope_id: m for m in reversed(messages)}.values()
        incoming = [m for m in unique if not m.outgoing]
        times_used = Counter(self._own(m) for m in incoming)
        self._by_counter = {
            (m.outgoing, self._own(m)): m
            for m in unique
            if m.outgoing or times_used[self._own(m)] == 1
        }
        self._incoming = sorted(incoming, key=lambda m: (self._own(m), m.envelope_id))
        self._first_waiting = 0

    def run(self, now: float, hold_timeout_s: float) -> Timeline:
        while True:
            if ready := self._ready():
                for message in sorted(ready, key=lambda m: m.envelope_id):
                    self._show(message)
                continue
            waiting = self._lowest_waiting()
            if not waiting:
                return Timeline(self._shown, None)
            # Only the lowest counter: a later message never overtakes an earlier one
            # that is here and may still be shown in its place.
            release_at = {m.envelope_id: _arrival(m) + hold_timeout_s for m in waiting}
            due = [m for m in waiting if release_at[m.envelope_id] <= now]
            if not due:
                return Timeline(self._shown, min(release_at.values()))
            self._show(due[0], after_gap=True)

    def _own(self, message: StoredMessage) -> int:
        """The counter of its author: which of their messages this one is."""
        low, high = message.clock.low, message.clock.high
        return low if message.outgoing == self._mine_is_low else high

    def _other(self, message: StoredMessage) -> int:
        """How many messages of the other side its author had seen."""
        low, high = message.clock.low, message.clock.high
        return high if message.outgoing == self._mine_is_low else low

    def _ready(self) -> list[StoredMessage]:
        """The next message of each side, if nothing it depends on is missing."""
        following = (
            self._by_counter.get((side, upto + 1))
            for side, upto in self._shown_upto.items()
        )
        return [
            m
            for m in following
            if m is not None
            and self._other(m) <= self._shown_upto[not m.outgoing]
            and (m.prev is None or m.prev in self._shown_ids)
        ]

    def _lowest_waiting(self) -> list[StoredMessage]:
        """The peer's messages that are not shown and have the lowest counter."""
        while (
            self._first_waiting < len(self._incoming)
            and self._incoming[self._first_waiting].envelope_id in self._shown_ids
        ):
            self._first_waiting += 1
        waiting: list[StoredMessage] = []
        for message in self._incoming[self._first_waiting :]:
            if waiting and self._own(message) != self._own(waiting[0]):
                break
            if message.envelope_id not in self._shown_ids:
                waiting.append(message)
        return waiting

    def _show(self, message: StoredMessage, *, after_gap: bool = False) -> None:
        self._shown.append(DisplayMessage(message, after_gap))
        self._shown_ids.add(message.envelope_id)
        side = message.outgoing
        self._shown_upto[side] = max(self._shown_upto[side], self._own(message))


def _arrival(message: StoredMessage) -> float:
    assert message.received_at is not None, "every incoming message has one"
    return message.received_at
