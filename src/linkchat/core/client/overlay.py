"""The reduced overlay view. Task C10.

What the browser shows about the relay tier, and nothing more. ADR-0014 cut this
down from a full overlay map: Ray's own dashboard already shows nodes and where
each actor runs, so the only thing missing — and the only thing that makes the
replication *visible* during the demonstration — is which relays are up and
which three hold the mailbox being written to right now.

Deliberately built from the same calls the client already makes. It asks each
relay for its `status`, which is the one method that never raises `RelaySyncing`,
so a relay that is mid-sync reports itself as syncing rather than vanishing. A
relay that does not answer is `unreachable`, which is exactly what a sender would
conclude about it.

Ray-free, like everything else under `core`: it reaches relays only through
`RelayDirectory`, so the same view works over the fake transport in tests.
"""

from __future__ import annotations

from dataclasses import dataclass

from linkchat.core.ask import ask_every_relay
from linkchat.core.ports import RelayDirectory, RelayStatus
from linkchat.core.ring import preference_list, primaries
from linkchat.core.types import MailboxId, RelayName

UNREACHABLE = "unreachable"
"""Not a `RelayState`: that enum describes a relay that answered. This is what
the client concludes when nothing answered at all."""


@dataclass(frozen=True, slots=True)
class RelayView:
    """One relay, as the browser shows it."""

    name: RelayName
    state: str
    """`ready`, `syncing`, or `unreachable`."""

    records: int
    hinted_records: int
    """How many records it holds for mailboxes it is not a primary of."""

    holds_mailbox: bool
    """Whether this relay is one of the three primaries of the asked-about mailbox."""

    rank: int
    """Position on that mailbox's preference list, 0-based. The first three are
    the primaries and the rest are the stand-in order, which is what makes a
    fall-through visible when a primary is killed."""

    @property
    def reachable(self) -> bool:
        return self.state != UNREACHABLE


async def overlay(
    directory: RelayDirectory, *, mailbox: MailboxId | None = None
) -> list[RelayView]:
    """Ask every relay how it is, in one round.

    Returns one `RelayView` per relay. With `mailbox`, the list comes back in
    that mailbox's preference order and the three primaries are marked; without
    it, in the directory's own order with nothing marked.

    Never raises: a relay that fails is reported as `unreachable`, because the
    point of this view is to show failures rather than to propagate them.
    """
    names = tuple(directory.relay_names)
    holders: tuple[RelayName, ...] = ()
    if mailbox is not None:
        holders = primaries(mailbox, names)
        names = preference_list(mailbox, names)
    answers = await ask_every_relay(directory, lambda relay: relay.status())
    return [
        _view(name, answers.get(name), name in holders, rank)
        for rank, name in enumerate(names)
    ]


def _view(
    name: RelayName, status: RelayStatus | None, holds_mailbox: bool, rank: int
) -> RelayView:
    """`status` is None if it did not answer: `unreachable`, with zero counts."""
    return RelayView(
        name=name,
        state=UNREACHABLE if status is None else status.state.value,
        records=0 if status is None else status.records,
        hinted_records=0 if status is None else status.hinted_records,
        holds_mailbox=holds_mailbox,
        rank=rank,
    )
