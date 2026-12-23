"""The digest that relays compare, byte for byte.

Two processes hash the same mailbox and compare the results, so both must hash
exactly the same bytes. `ids_digest` is phase 1's, and goes in S1.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from .types import EnvelopeId, IdsDigest, MailboxDigest

DIGEST_BYTES = 32

_MAILBOX_DOMAIN = b"linkchat-mailbox-digest-v1\x00"
_IDS_DOMAIN = b"linkchat-ids-digest-v1\x00"


def mailbox_digest(envelope_ids: Iterable[EnvelopeId]) -> MailboxDigest:
    """What a relay holds for one mailbox: the ids of its unexpired records.

    BLAKE2b-256 over the domain, then each id as ASCII hex, sorted. The order of
    `envelope_ids` does not matter.
    """
    return MailboxDigest(_digest(_MAILBOX_DOMAIN, envelope_ids))


def ids_digest(envelope_ids: Iterable[EnvelopeId]) -> IdsDigest:
    """The records a client expects one relay to still hold, for `wait_for_mail`."""
    return IdsDigest(_digest(_IDS_DOMAIN, envelope_ids))


def _digest(domain: bytes, envelope_ids: Iterable[EnvelopeId]) -> bytes:
    hasher = hashlib.blake2b(domain, digest_size=DIGEST_BYTES)
    for envelope_id in sorted(envelope_ids):
        hasher.update(envelope_id.encode("ascii"))
    return hasher.digest()
