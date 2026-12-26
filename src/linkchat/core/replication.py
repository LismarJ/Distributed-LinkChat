"""Three-copy send with stand-ins. Task R5.

**This is a graded mechanism — write the body yourself (work plan section 7).**
At the delivery you have to defend why two simultaneous failures cannot lose a
confirmed message, and reading an implementation is not the same as having built
it. This file is only the *contract*; the behaviour is pinned by failing tests
in `tests/test_three_copy_send.py`. Make them pass.

The shape of the mechanism:

1. Call `store` on the first three relays of the mailbox's preference list at
   once, each with its own timeout.
2. For every one that fails or times out, call `store` on the next relay of the
   list.
3. When THREE DISTINCT relays have confirmed, the message is `sent`.
4. If three confirmations cannot be collected, it stays `pending` and the
   caller's outbox retries.

`store` is idempotent, so a retry and a duplicate after an ambiguous error are
both harmless.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .constants import WRITE_COPIES
from .ports import Clock, Record, RelayDirectory, RelayError
from .ring import preference_list
from .types import RelayName

DEFAULT_SEND_TIMEOUT_S = 5.0
"""Per-relay timeout for a store during a send. Tune with the spike (G1)."""


@dataclass(frozen=True, slots=True)
class SendResult:
    """The outcome of trying to store one record on three distinct relays."""

    confirmed_relays: tuple[RelayName, ...]
    """The distinct relays that confirmed the store, in confirmation order."""

    @property
    def sent(self) -> bool:
        """True once `WRITE_COPIES` distinct relays have confirmed."""
        return len(set(self.confirmed_relays)) >= WRITE_COPIES


async def send_to_three(
    record: Record,
    directory: RelayDirectory,
    *,
    clock: Clock,
    timeout_s: float = DEFAULT_SEND_TIMEOUT_S,
) -> SendResult:
    """Store `record` on three distinct relays, falling through stand-ins. R5.

    Returns a `SendResult`; `result.sent` says whether three confirmations were
    collected. Must be safe to call again with the same record (idempotent).

    Raises nothing for a normal partial failure — fewer than three confirmations
    is reported through `SendResult.sent`, not an exception.

    Three slots start on the first three relays of the preference list. A slot
    whose store fails moves to the next unused relay, so two senders that see the
    same failure choose the same stand-in. If the list runs out first, the message
    stays `pending`.
    """
    prefs = preference_list(record.mailbox_id, directory.relay_names)
    confirmed: list[RelayName] = []
    slots = list(prefs[:WRITE_COPIES])
    next_fallback = WRITE_COPIES  # index into `prefs` of the next stand-in to try

    async def _store_on(relay: RelayName) -> bool:
        """True if `relay` confirmed.

        A failure of any kind (unreachable, full, slow) is a `False`, and so is an
        answer that is not a confirmation: a relay that finds the record expired
        says so without raising, and holds nothing.
        """
        try:
            outcome = await asyncio.wait_for(
                directory.gateway(relay).store(record), timeout_s
            )
        except (RelayError, TimeoutError):
            return False
        return outcome.accepted

    while slots and len(confirmed) < WRITE_COPIES:
        outcomes = await asyncio.gather(*(_store_on(relay) for relay in slots))
        confirmed += [relay for relay, ok in zip(slots, outcomes, strict=True) if ok]
        failed = outcomes.count(False)
        slots = list(prefs[next_fallback : next_fallback + failed])
        next_fallback += failed

    return SendResult(confirmed_relays=tuple(confirmed))
