"""Shared test fixtures."""

from __future__ import annotations

import dataclasses
import random
import secrets

import pytest
from doubleratchet.recommended.diffie_hellman_ratchet_curve25519 import (
    DiffieHellmanRatchet,
)

from linkchat.core.client.mailbox_ids import mailbox_for
from linkchat.core.crypto.acks import AckSigner, identity_signer, sign_ack
from linkchat.core.crypto.suite import new_x3dh_state
from linkchat.core.envelope import ENVELOPE_SIZE, record_id
from linkchat.core.ports import Record
from linkchat.core.types import Credential, EnvelopeId, MailboxId, UserId

from .fakes.clock import FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def rng(seed: int, monkeypatch: pytest.MonkeyPatch) -> random.Random:
    """All the randomness of a test that is parametrized by `seed`.

    The keys come from the seed too. They decide the mailbox ids and so the relays that
    hold each message: with real ones, a seed that fails would pass the next time.
    """
    seed_the_keys(seed, monkeypatch)
    return random.Random(seed)


def seed_the_keys(seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every key and id that is drawn from here on depend on `seed` alone."""
    keys = random.Random(f"keys of {seed}")
    monkeypatch.setattr(secrets, "token_bytes", lambda size=32: keys.randbytes(size))
    monkeypatch.setattr(secrets, "randbits", keys.getrandbits)
    monkeypatch.setattr(secrets, "choice", keys.choice)
    # The ratchet does not use `secrets`, and its keys change every envelope's id.
    monkeypatch.setattr(
        DiffieHellmanRatchet,
        "_generate_priv",
        staticmethod(lambda: keys.randbytes(32)),
    )


def make_record(
    *,
    mailbox: str = "mailbox-1",
    body: bytes = b"ciphertext",
    expires_at: float = 1_000_060.0,
) -> Record:
    """A record whose id really is the hash of its content and expiry.

    Deriving it properly rather than making one up keeps the tests honest about
    the property the whole store depends on: two records with the same content
    and expiry are the same record. `body` is filled up to the size of an envelope.
    """
    envelope = body.ljust(ENVELOPE_SIZE, b"\x00")
    return Record(
        mailbox_id=MailboxId(mailbox),
        envelope_id=record_id(envelope, expires_at),
        envelope=envelope,
        expires_at=expires_at,
    )


def expiring(record: Record, expires_at: float) -> Record:
    """The same envelope with another expiry, and the id that goes with it."""
    return dataclasses.replace(
        record,
        expires_at=expires_at,
        envelope_id=record_id(record.envelope, expires_at),
    )


# -- signed acks (ADR-0007) ----------------------------------------------------

SENDER = UserId("c" * 64)
"""Any well-formed user id: an ack check only needs the sender to derive the mailbox."""


def make_reader() -> AckSigner:
    """A mailbox's reader, holding a real identity key so it can sign its acks."""
    return identity_signer(new_x3dh_state())


def inbox(reader: AckSigner, sender: UserId = SENDER) -> MailboxId:
    """The mailbox `sender` writes to `reader`: the only one `reader` may ack."""
    return mailbox_for(sender, reader.user_id)


def ack_credential(
    reader: AckSigner, mailbox: MailboxId, eids: list[EnvelopeId], sender: UserId = SENDER
) -> Credential:
    """What a client sends with `ack`, and what every relay now requires."""
    return sign_ack(reader, sender, mailbox, eids)
