"""The digests are compared between processes, so their bytes are pinned."""

from __future__ import annotations

from linkchat.core.digests import ids_digest, mailbox_digest
from linkchat.core.ports import Held
from linkchat.core.types import EnvelopeId

A, B = EnvelopeId("a" * 64), EnvelopeId("b" * 64)


def test_the_bytes_are_the_agreed_ones() -> None:
    """If one fails, relays of two builds would never agree they hold the same."""
    assert mailbox_digest([]).hex() == (
        "1365bfc9ca6d910ca3306d0490680f5496055c98333c6d460daf8f9dc9ee0450"
    )
    assert mailbox_digest([Held(A), Held(B, 5.0)]).hex() == (
        "ce1c9f9c1dd23f754b03b4e00887679d1b57819ad94b62d1a24dd4b83ecfc766"
    )
    assert ids_digest([]).hex() == (
        "4308e7907f5f71688c411b9d8f338c32dab1f398dd40df54d0959870c7044f27"
    )
    assert ids_digest([A, B]).hex() == (
        "c6636ec78dcd10b5cc719c843978d723f6fd10ae6164c376c03a27ff6a3febbe"
    )


def test_the_order_does_not_matter() -> None:
    entries = [Held(A), Held(B, 5.0)]
    assert mailbox_digest(entries) == mailbox_digest(reversed(entries))
    assert ids_digest([A, B]) == ids_digest([B, A])


def test_a_record_and_its_tombstone_differ() -> None:
    """Otherwise an acknowledgement would never cross to the other side."""
    assert mailbox_digest([Held(A)]) != mailbox_digest([Held(A, 5.0)])


def test_the_expiry_of_a_tombstone_does_not_matter() -> None:
    """Each relay sets its own, so it would make equal mailboxes look different."""
    assert mailbox_digest([Held(A, 5.0)]) == mailbox_digest([Held(A, 6.0)])
