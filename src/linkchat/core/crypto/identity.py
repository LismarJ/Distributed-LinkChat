"""What a UserId is: blake2b(identity public key).

`user_id_of` is also how a client checks that a bundle fetched from
a relay really belongs to the UserId it expected: the signature on the signed
prekey is not enough on its own, since a relay can sign a bundle of its own.
"""

from __future__ import annotations

import hashlib

from linkchat.core.types import UserId

IDENTITY_KEY_SIZE = 32
"""Ed25519 public key size in bytes."""


def user_id_of(identity_key: bytes) -> UserId:
    """The UserId for an identity public key.

    Deterministic: the same key always yields the same UserId, on every
    machine.

    Raises:
        ValueError: if the key is not 32 bytes. For our own key that is a bug;
            for a key in a bundle fetched from a relay it is bad input
            from the network, and the caller must treat the bundle as invalid.
    """
    if len(identity_key) != IDENTITY_KEY_SIZE:
        raise ValueError(
            f"an Ed25519 identity key is {IDENTITY_KEY_SIZE} bytes,"
            f" got {len(identity_key)}"
        )
    return UserId(hashlib.blake2b(identity_key, digest_size=32).hexdigest())
