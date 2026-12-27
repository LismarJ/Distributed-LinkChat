"""Where a mailbox lives. Task R1.

Every process computes this independently and they all have to agree, because
nothing coordinates them: a sender picks three relays, a relay decides what it
is responsible for, and a repair decides where a copy belongs, all from this
function alone. If two processes disagreed, copies would be written and repaired
in different places. A reader does not depend on it: it asks every relay.

Agreement rests on two things.

**The relay set is a configured roster.** Its names are the same on every
process (ADR-0021), and every function here takes them as an argument.

**The hash is stable.** BLAKE2b, never Python's `hash()`, which is randomized
per process and would make every container place mailboxes differently.

## Why rendezvous hashing rather than a hash ring

The obvious choice is consistent hashing: place each relay at points on a ring,
then walk clockwise from the mailbox's point. We wrote that first, for the five
relays of phase 1 with 64 virtual nodes each, and measured it: relays ended up
first primary for between 15.8% and 24.8% of mailboxes against an ideal 20%, and
primary for between 54% and 66% against an ideal 60%. The imbalance is
structural, not sampling noise, because the relays carve the ring into arcs of
accidental sizes, and virtual nodes only shrink that as the square root of their
count.

Rendezvous hashing (highest random weight) gives each relay a score per
mailbox and sorts by it. The ordering is then a uniform random permutation, so
balance is as good as the hash function, with no parameter to tune. Measured on
20000 mailboxes with the seven relays of phase 2: first primary for 13.8% to
14.7% against an ideal 14.3%, and primary for 42.5% to 43.4% against an ideal
42.9% (`tests/test_ring.py` keeps measuring it).

It is also less code, needs no ring built at import, and costs seven hashes, one per
relay, the first time a mailbox is looked up. And it keeps consistent hashing's one
real advantage: when the relay set changes, only the mailboxes a departing relay
actually won have to move.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from functools import lru_cache

from .constants import PRIMARY_COUNT, WRITE_COPIES
from .types import MailboxId, RelayName

SCORE_BYTES = 8
"""Width of a score, 64 bits. Ties are vanishingly unlikely and broken by name
anyway, so a tie would only reorder one mailbox's preference list."""

REMEMBERED_MAILBOXES = 65_536
"""How many preference lists are kept, so that each is worked out once.

A little over the most records a relay holds, and so over its most mailboxes. A
relay asks for the place of every mailbox it holds whenever it reports, gives a page
or repairs, and the roster never changes while it runs.
"""


def _score(mailbox_id: str, relay: str) -> int:
    """How strong `relay`'s claim to `mailbox_id` is. Higher wins.

    The null byte between the two keeps the inputs unambiguous: without it,
    mailbox "ab" with relay "c" and mailbox "a" with relay "bc" would hash the
    same string.
    """
    material = f"{mailbox_id}\x00{relay}".encode()
    digest = hashlib.blake2b(material, digest_size=SCORE_BYTES).digest()
    return int.from_bytes(digest, "big")


def preference_list(
    mailbox_id: MailboxId, names: Sequence[RelayName]
) -> tuple[RelayName, ...]:
    """Every relay in `names`, ordered by how responsible it is for this mailbox.

    Sorted by score descending, with the name as a tie-break, so the result does
    not depend on the order the roster happens to be written in.
    """
    return _preference_list(mailbox_id, tuple(names))


@lru_cache(maxsize=REMEMBERED_MAILBOXES)
def _preference_list(
    mailbox_id: MailboxId, names: tuple[RelayName, ...]
) -> tuple[RelayName, ...]:
    return tuple(sorted(names, key=lambda relay: (-_score(mailbox_id, relay), relay)))


def primaries(mailbox_id: MailboxId, names: Sequence[RelayName]) -> tuple[RelayName, ...]:
    """The first three relays of the preference list, reachable or not.

    A sender tries them first, and a relay that starts collects the mailboxes it
    is a primary of. Where a record belongs right now is `target_set`.
    """
    return preference_list(mailbox_id, names)[:PRIMARY_COUNT]


def stand_ins(mailbox_id: MailboxId, names: Sequence[RelayName]) -> tuple[RelayName, ...]:
    """The relays after the primaries, in the order they stand in for one."""
    return preference_list(mailbox_id, names)[PRIMARY_COUNT:]


def is_primary(
    relay: RelayName, mailbox_id: MailboxId, names: Sequence[RelayName]
) -> bool:
    """Whether `relay` is one of this mailbox's primaries."""
    return relay in primaries(mailbox_id, names)


def target_set(
    mailbox_id: MailboxId,
    names: Sequence[RelayName],
    reachable: AbstractSet[RelayName],
) -> tuple[RelayName, ...]:
    """The first three reachable relays of the preference list.

    Where a record belongs right now, as seen by whoever supplies `reachable`. A
    relay must include itself, or it would not count its own copy. Fewer than
    three names come back when fewer are reachable.
    """
    order = preference_list(mailbox_id, names)
    return tuple(relay for relay in order if relay in reachable)[:WRITE_COPIES]
