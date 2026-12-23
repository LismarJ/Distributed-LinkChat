"""The two digests that cross the wire, byte for byte.

Two processes compare these, so both must hash exactly the same bytes. An equal
`mailbox_digest` counts as a confirmation that licenses deleting a copy
(ADR-0024), which is why it is 32 bytes and not something shorter.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from .ports import Held
from .types import EnvelopeId, IdsDigest, MailboxDigest

DIGEST_BYTES = 32

_MAILBOX_DOMAIN = b"linkchat-mailbox-digest-v1\x00"
_IDS_DOMAIN = b"linkchat-ids-digest-v1\x00"


def mailbox_digest(entries: Iterable[Held]) -> MailboxDigest:
    """What a relay holds for one mailbox: its unexpired records and tombstones.

    BLAKE2b-256 over the domain, then for each entry in id order the id as ASCII
    hex and one byte, `01` for a tombstone and `00` for a record. The order of
    `entries` does not matter. Expiries are left out: each relay sets its own when
    it is acknowledged, so two relays that agree would look different.
    """
    hasher = hashlib.blake2b(_MAILBOX_DOMAIN, digest_size=DIGEST_BYTES)
    for entry in sorted(entries, key=lambda held: held.envelope_id):
        hasher.update(entry.envelope_id.encode("ascii"))
        hasher.update(b"\x01" if entry.is_tombstone else b"\x00")
    return MailboxDigest(hasher.digest())


def ids_digest(envelope_ids: Iterable[EnvelopeId]) -> IdsDigest:
    """The records a client expects one relay to still hold, for `wait_for_mail`.

    BLAKE2b-256 over the domain, then each id as ASCII hex, in order.
    """
    hasher = hashlib.blake2b(_IDS_DOMAIN, digest_size=DIGEST_BYTES)
    for envelope_id in sorted(envelope_ids):
        hasher.update(envelope_id.encode("ascii"))
    return IdsDigest(hasher.digest())
