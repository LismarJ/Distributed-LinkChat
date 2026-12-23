"""The numbers the design rests on, in one place.

Changing any of these changes the fault-tolerance argument, so each one carries
the decision that set it.
"""

from __future__ import annotations

from .types import RelayName

PROTOCOL_VERSION = 1
"""The wire-format version of an envelope. ADR pending.

Reserved during the 2026-11-15 interface reconciliation so the protocol can be
versioned the way the other interface draft's `Envelope.version` field intended.
Wiring a version byte into the envelope layout (`envelope.py`) is deferred until
the cryptography library fixes the header and tag sizes (ADR-0009); until then a
relay still learns only that an envelope exists, its mailbox and its expiry.
"""

RELAY_COUNT = 5
"""How many relay actors exist. ADR-0005.

Five, because a write needs three copies and we must survive two failures at
once: 3 + 2 = 5. The set is fixed at bootstrap; phase 1 does not grow it.
"""

PRIMARY_COUNT = 3
"""How many relays hold each record, and how many a reader asks. ADR-0005.

To survive `f` crashes a record needs `f + 1` copies, and `f = 2` here.
"""

WRITE_COPIES = 3
"""How many distinct relays must confirm before a message counts as sent.

Equal to PRIMARY_COUNT on purpose. Confirming at fewer would mean the relays
that confirmed could be exactly the two that fail, which is the mistake the
earlier "write to three, confirm at two" rule made.
"""

RELAY_NAMES: tuple[RelayName, ...] = tuple(
    RelayName(f"relay-{i}") for i in range(RELAY_COUNT)
)
"""Every relay name, in index order. Known to every process without a lookup."""


def relay_name(index: int) -> RelayName:
    """The name of relay `index`.

    Raises:
        IndexError: if `index` is not a relay that exists.
    """
    if not 0 <= index < RELAY_COUNT:
        raise IndexError(f"relay index {index} outside 0..{RELAY_COUNT - 1}")
    return RELAY_NAMES[index]


# ---------------------------------------------------------------------------
# Phase 2, frozen at blueprint step S0. See docs/design/phase-2-interface-freeze.md.
#
# Only the numbers that two processes, or both developers, must agree on. The
# timings one side tunes alone (probe interval, anti-entropy interval, drop grace)
# are in the SDD, section 7.15, and live next to the code that uses them.
# ---------------------------------------------------------------------------

MESSAGE_TTL_S = 7 * 24 * 60 * 60
"""How long a relay keeps an unacknowledged message. ADR-0006.

Its own constant: phase 1 defined it as the tombstone TTL, so raising one would
have raised the other and left no margin between them (SDD section 7.7).
"""

CLOCK_GRACE_S = 5 * 60
"""How far a sender's clock may be ahead of a relay's. A client cannot store a record
that expires later than `MESSAGE_TTL_S` plus this from now."""

TOMBSTONE_TTL_S = MESSAGE_TTL_S + CLOCK_GRACE_S
"""Phase 1 only. Tombstones go in S1 (ADR-0033)."""

CHUNK_RECORDS = 128
"""Most records in one `fetch`, `pull`, `push` or `fetch_ids` message."""

CHUNK_TOMBSTONES = 1_000
"""Most tombstones in one `pull` or `push` message."""

CHUNK_BUNDLES = 256
"""Most prekey bundles in one `pull` or `push` message."""

DIGEST_BATCH = 1_000
"""Most mailboxes, and most user ids, in one `digest` request."""

MAX_DIGEST_ENTRIES = 8_000
"""Most `Held` entries in one `digest` answer, over all its mailboxes.

A full mailbox is 3 000 (records plus tombstones), so an answer always has room
for at least one and the exchange always advances.
"""

MAX_ACK_IDS = 1_000
"""Most ids in one `ack`. The signature covers the exact list, so a longer list is
split by the client before signing. A relay cannot split it afterwards."""

MAX_WAIT_S = 30.0
"""Longest `wait_for_mail` a relay accepts. Clients ask for 25 s."""

MAX_BUNDLE_BYTES = 512
"""Largest prekey bundle a relay accepts. A real one is 149 bytes.

Bounding how many bundles a relay keeps bounds nothing without this: the decoder
ignores unknown fields, so relays used to accept a 900 KB bundle.
"""

MAX_TOMBSTONES_PER_MAILBOX = 2_000
MAX_TOMBSTONES_TOTAL = 100_000
MAX_BUNDLES = 10_000
"""Caps per relay (SDD section 7.14, items 2 and 8)."""
