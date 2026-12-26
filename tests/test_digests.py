"""The digests are compared between processes, so their bytes are pinned."""

from __future__ import annotations

from linkchat.core.digests import mailbox_digest
from linkchat.core.types import EnvelopeId

A, B = EnvelopeId("a" * 64), EnvelopeId("b" * 64)


def test_a_missing_envelope_changes_the_digest() -> None:
    """Otherwise a relay that lost a copy would never be given it again."""
    assert mailbox_digest([A]) != mailbox_digest([A, B]) != mailbox_digest([B])
