"""The numbers the design rests on, in one place.

Changing any of these changes the fault-tolerance argument, so each one carries
the decision that set it.
"""

from __future__ import annotations

PROTOCOL_VERSION = 1
"""The wire-format version of an envelope. ADR pending.

Reserved during the 2026-11-15 interface reconciliation so the protocol can be
versioned the way the other interface draft's `Envelope.version` field intended.
Wiring a version byte into the envelope layout (`envelope.py`) is deferred until
the cryptography library fixes the header and tag sizes (ADR-0009); until then a
relay still learns only that an envelope exists, its mailbox and its expiry.
"""

MAX_FAILURES = 2
"""How many relays may be down at once without losing a `sent` message."""

PRIMARY_COUNT = 3
"""How many relays hold each record, and how many a reader asks. ADR-0005.

To survive `f` crashes a record needs `f + 1` copies, and `f = 2` here.
"""

WRITE_COPIES = MAX_FAILURES + 1
"""How many distinct relays must confirm before a message counts as sent.

Confirming at fewer would mean the relays that confirmed could be exactly the
ones that fail. The relays themselves are listed in `roster.py`.
"""


# ---------------------------------------------------------------------------
# Phase 2, frozen at blueprint step S0. See docs/design/phase-2-interface-freeze.md.
#
# Only the numbers that two processes, or both developers, must agree on. The
# timings one side tunes alone (probe interval, anti-entropy interval) live next to
# the code that uses them.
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

CHUNK_BUNDLES = 256
"""Most prekey bundles in one `pull` or `push` message."""

DIGEST_BATCH = 1_000
"""Most mailboxes, and most user ids, in one `digest` request."""

MAX_LISTED_IDS = 8_000
"""Most envelope ids in one `digest` answer, over all its mailboxes, and in the `skip`
of one `fetch`.

A whole mailbox must fit, so it is also the most one mailbox may hold, however the
records arrive. Senders are stopped far earlier, at 1 000 per mailbox. That limit
does not apply to repair, and seven relays that took different mail during a
partition merge into at most 7 000 (ADR-0033).
"""

MAX_ACK_IDS = 1_000
"""Most ids in one `ack`. One round of reading gives at most 7 x 128 = 896."""

MAX_BUNDLE_BYTES = 512
"""Largest prekey bundle a relay accepts. A real one is 149 bytes.

Bounding how many bundles a relay keeps bounds nothing without this: the decoder
ignores unknown fields, so relays used to accept a 900 KB bundle.
"""

MAX_BUNDLES = 10_000
"""Most prekey bundles one relay keeps (SDD section 7.14, item 8)."""
