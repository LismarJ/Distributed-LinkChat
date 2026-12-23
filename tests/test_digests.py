"""The digests are compared between processes, so their bytes are pinned."""

from __future__ import annotations

from linkchat.core.digests import ids_digest, mailbox_digest
from linkchat.core.types import EnvelopeId

A, B = EnvelopeId("a" * 64), EnvelopeId("b" * 64)


def test_the_bytes_are_the_agreed_ones() -> None:
    """If one fails, relays of two builds would never agree they hold the same."""
    assert mailbox_digest([]).hex() == (
        "1365bfc9ca6d910ca3306d0490680f5496055c98333c6d460daf8f9dc9ee0450"
    )
    assert mailbox_digest([A, B]).hex() == (
        "16951b28623227e730edb8f9b0561d828945a6021eeb5a19b4b66a36deccfd7c"
    )
    assert ids_digest([]).hex() == (
        "4308e7907f5f71688c411b9d8f338c32dab1f398dd40df54d0959870c7044f27"
    )
    assert ids_digest([A, B]).hex() == (
        "c6636ec78dcd10b5cc719c843978d723f6fd10ae6164c376c03a27ff6a3febbe"
    )


def test_the_order_does_not_matter() -> None:
    assert mailbox_digest([A, B]) == mailbox_digest([B, A])
    assert ids_digest([A, B]) == ids_digest([B, A])


def test_a_missing_envelope_changes_the_digest() -> None:
    """Otherwise a relay that lost a copy would never be given it again."""
    assert mailbox_digest([A]) != mailbox_digest([A, B]) != mailbox_digest([B])
