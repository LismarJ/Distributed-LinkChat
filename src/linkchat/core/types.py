"""Identifier aliases shared across the core.

These are `NewType` rather than bare `str` so that `mypy --strict` catches a
mailbox id passed where an envelope id belongs. They are all opaque to relays.
"""

from __future__ import annotations

from typing import NewType

MailboxId = NewType("MailboxId", str)
"""Opaque identifier of a mailbox. A relay must learn nothing from it.

One per direction of each conversation, derived from the two user ids
(ADR-0007, `core/client/mailbox_ids.py`).
"""

EnvelopeId = NewType("EnvelopeId", str)
"""Content hash of an envelope, hex. See `envelope.envelope_id`.

Being derived from the content is what makes every relay operation idempotent:
storing the same envelope twice is indistinguishable from storing it once.
"""

RelayName = NewType("RelayName", str)
"""A relay's identity: `relay-0` to `relay-4` in phase 1, a roster name in phase 2.

It is a name, not a machine, and it survives a restart. In phase 2 it is also the
container's name and the name on the relay's certificate (`core/roster.py`).
"""

Epoch = NewType("Epoch", int)
"""A relay's boot epoch: a random 64-bit number chosen when its process starts.

The name says which relay; the epoch says which run of it. A changed epoch means
a new, empty process, so everything the old one confirmed is void (ADR-0026).
Compare epochs for equality only: they are random, so "newer" means nothing.
"""

MailboxDigest = NewType("MailboxDigest", bytes)
"""What one relay holds for a mailbox, as 32 bytes. See `digests.mailbox_digest`."""

IdsDigest = NewType("IdsDigest", bytes)
"""A set of envelope ids, as 32 bytes. See `digests.ids_digest`.

A different type from `MailboxDigest` because it covers different things: a
client knows which records it was given, and nothing about tombstones.
"""

UserId = NewType("UserId", str)
"""Hash of a user's long-term identity public key, hex. Self-generated."""

Credential = NewType("Credential", bytes)
"""Proof that the caller may read from or delete from a mailbox.

Only `ack` needs one: the recipient's signature, `core/crypto/acks.py`
(ADR-0018). `fetch` and `wait_for_mail` still take the argument, ignore it, and
never put it on the wire.
"""
