"""Prekey bundles: encoding, the identity check, and the relays failing.

Red until `linkchat/core/crypto/bundle.py` is implemented. The tests assert
guarantees, not steps: how the relays are asked, and in what order, is yours.
"""

from __future__ import annotations

import asyncio
import time

import msgpack
import pytest
from x3dh import Bundle, KeyAgreementException

from linkchat.core.constants import MAX_BUNDLE_BYTES
from linkchat.core.crypto import bundle as bundle_module
from linkchat.core.crypto.bundle import (
    InvalidBundle,
    NoRelayAnswered,
    check_published_bundle,
    decode_bundle,
    encode_bundle,
    fetch_bundle,
    publish_bundle,
)
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import (
    LinkChatX3DH,
    accept_ratchet,
    new_x3dh_state,
    start_ratchet,
)
from linkchat.core.ports import BundleRejected, RelayUnreachable
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import UserId
from linkchat.native.logs import JsonLines

from .fakes.transport import FakeCluster


def identity() -> tuple[LinkChatX3DH, UserId]:
    state = new_x3dh_state()
    return state, user_id_of(state.bundle.identity_key)


def without_prekeys(bundle: Bundle) -> Bundle:
    return Bundle(
        bundle.identity_key, bundle.signed_pre_key, bundle.signed_pre_key_sig, frozenset()
    )


def raw(**fields: object) -> bytes:
    """A hand-built document, for the malformed cases."""
    packed: bytes = msgpack.packb(fields, use_bin_type=True)
    return packed


# -- encoding -----------------------------------------------------------------


def test_round_trip() -> None:
    bob, bob_id = identity()

    decoded = decode_bundle(encode_bundle(bob.bundle), bob_id)

    assert decoded == without_prekeys(bob.bundle)


def test_one_time_prekeys_are_never_published() -> None:
    bob, bob_id = identity()
    with_prekeys = Bundle(
        bob.bundle.identity_key,
        bob.bundle.signed_pre_key,
        bob.bundle.signed_pre_key_sig,
        frozenset({b"o" * 32}),
    )

    assert decode_bundle(encode_bundle(with_prekeys), bob_id).pre_keys == frozenset()


def test_a_bundle_of_another_identity_is_rejected() -> None:
    """The relay's trick: a valid, correctly signed bundle that is not Bob's."""
    _, bob_id = identity()
    mallory, _ = identity()

    with pytest.raises(InvalidBundle):
        decode_bundle(encode_bundle(mallory.bundle), bob_id)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda b: b"not msgpack at all \xc1", id="garbage"),
        pytest.param(lambda b: msgpack.packb([1, 2, 3]), id="not-a-map"),
        pytest.param(lambda b: raw(v=1, ik=b["ik"], spk=b["spk"]), id="no-signature"),
        pytest.param(lambda b: raw(**{**b, "v": 2}), id="unknown-version"),
        pytest.param(lambda b: raw(**{**b, "v": True}), id="version-is-a-bool"),
        pytest.param(lambda b: raw(**{**b, "spk": b["spk"][:31]}), id="short-prekey"),
        pytest.param(lambda b: raw(**{**b, "sig": b["sig"][:63]}), id="short-signature"),
        pytest.param(lambda b: raw(**{**b, "ik": "a string"}), id="key-not-bytes"),
    ],
)
def test_malformed_bundles_are_rejected(mutate) -> None:
    bob, bob_id = identity()
    fields = {
        "v": 1,
        "ik": bob.bundle.identity_key,
        "spk": bob.bundle.signed_pre_key,
        "sig": bob.bundle.signed_pre_key_sig,
    }

    with pytest.raises(InvalidBundle):
        decode_bundle(mutate(fields), bob_id)


async def test_a_tampered_signature_fails_key_agreement() -> None:
    """The library checks it once more when the bundle is used."""
    bob, _ = identity()
    alice, _ = identity()
    sig = bytearray(bob.bundle.signed_pre_key_sig)
    sig[0] ^= 0x01
    forged = Bundle(
        bob.bundle.identity_key, bob.bundle.signed_pre_key, bytes(sig), frozenset()
    )

    with pytest.raises(KeyAgreementException):
        await alice.get_shared_secret_active(forged, require_pre_key=False)


def with_a_false_prekey(theirs: LinkChatX3DH, mallory: LinkChatX3DH) -> bytes:
    """Their real identity key, and a prekey that only Mallory can use."""
    return encode_bundle(
        Bundle(
            theirs.bundle.identity_key,
            mallory.bundle.signed_pre_key,
            mallory.bundle.signed_pre_key_sig,
            frozenset(),
        )
    )


def test_a_prekey_that_its_owner_did_not_sign_is_rejected() -> None:
    bob, bob_id = identity()
    mallory, _ = identity()
    with pytest.raises(InvalidBundle, match="signature"):
        decode_bundle(with_a_false_prekey(bob, mallory), bob_id)


def test_an_identity_key_that_is_no_key_is_rejected() -> None:
    bob, _ = identity()
    no_key = b"\xff" * 32
    fields = {"spk": bob.bundle.signed_pre_key, "sig": bob.bundle.signed_pre_key_sig}
    with pytest.raises(InvalidBundle):
        decode_bundle(raw(v=1, ik=no_key, **fields), user_id_of(no_key))


# -- on the relays --------------------------------------------------------------


async def test_publish_reaches_every_relay() -> None:
    cluster = FakeCluster()
    bob, bob_id = identity()

    confirmed = await publish_bundle(
        cluster.directory(), bob_id, encode_bundle(bob.bundle)
    )

    assert confirmed == len(DEFAULT_RELAY_NAMES)
    assert all(bob_id in cluster.prekeys[name] for name in DEFAULT_RELAY_NAMES)


async def test_two_relays_down_while_publishing() -> None:
    cluster = FakeCluster()
    bob, bob_id = identity()
    cluster.kill(DEFAULT_RELAY_NAMES[0], DEFAULT_RELAY_NAMES[3])

    confirmed = await publish_bundle(
        cluster.directory(), bob_id, encode_bundle(bob.bundle)
    )

    assert confirmed == len(DEFAULT_RELAY_NAMES) - 2
    fetched = await fetch_bundle(cluster.directory(), bob_id)
    assert fetched == without_prekeys(bob.bundle)


async def test_relays_that_lost_it_or_are_down_are_skipped() -> None:
    """Two relays restarted empty, two are down: the fifth still answers."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))
    for name in DEFAULT_RELAY_NAMES[:2]:
        cluster.restart(name)  # comes back with no bundles at all
        cluster.set_ready(name)
    cluster.kill(DEFAULT_RELAY_NAMES[2], DEFAULT_RELAY_NAMES[3])

    fetched = await fetch_bundle(cluster.directory(), bob_id)

    assert fetched == without_prekeys(bob.bundle)


async def test_forged_bundles_are_skipped_whatever_the_order() -> None:
    """Four relays serve Mallory's bundle under Bob's id; only one is honest."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    mallory, _ = identity()
    honest = DEFAULT_RELAY_NAMES[-1]
    for name in DEFAULT_RELAY_NAMES:
        source = bob if name == honest else mallory
        cluster.prekeys[name][bob_id] = encode_bundle(source.bundle)

    fetched = await fetch_bundle(cluster.directory(), bob_id)

    assert fetched is not None
    assert fetched.identity_key == bob.bundle.identity_key


async def test_a_stranger_cannot_replace_the_keys_of_somebody_who_is_offline() -> None:
    cluster = FakeCluster()
    bob, bob_id = identity()
    mallory, _ = identity()
    false = with_a_false_prekey(bob, mallory)
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))

    assert await publish_bundle(cluster.directory(), bob_id, false) == 0
    assert await fetch_bundle(cluster.directory(), bob_id) == without_prekeys(bob.bundle)

    # A relay that lies and serves it anyway is skipped.
    for name in DEFAULT_RELAY_NAMES[:-1]:
        cluster.prekeys[name][bob_id] = false
    assert await fetch_bundle(cluster.directory(), bob_id) == without_prekeys(bob.bundle)


async def test_garbage_on_a_relay_is_skipped() -> None:
    cluster = FakeCluster()
    bob, bob_id = identity()
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))
    for name in DEFAULT_RELAY_NAMES[:-1]:
        cluster.prekeys[name][bob_id] = b"\x00garbage"

    assert await fetch_bundle(cluster.directory(), bob_id) == without_prekeys(bob.bundle)


async def test_logs_never_hold_what_a_relay_says(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The text of an error can come from the relay: any text, of any length."""
    caplog.set_level("DEBUG")
    said = "text that the relay chose"
    answers: list[Exception | bytes] = [
        RelayUnreachable(said),
        RuntimeError(said),
        b"not a bundle",
    ]

    async def answer(*_: object) -> bytes | None:
        given = answers.pop() if answers else None
        if isinstance(given, Exception):
            raise given
        return given

    def refuse(*_: object, **__: object) -> None:
        raise InvalidBundle(said)

    directory = FakeCluster().directory()
    monkeypatch.setattr(
        type(directory.gateway(DEFAULT_RELAY_NAMES[0])), "get_prekeys", answer
    )
    monkeypatch.setattr(bundle_module, "decode_bundle", refuse)
    assert await fetch_bundle(directory, UserId("ab" * 32)) is None

    lines = [JsonLines("alice").format(record) for record in caplog.records]
    for kind in ("RelayUnreachable", "RuntimeError", "InvalidBundle"):
        assert any(kind in line for line in lines), "each one must have been logged"
    assert said not in "".join(lines)


async def test_nobody_has_it() -> None:
    _, bob_id = identity()

    assert await fetch_bundle(FakeCluster().directory(), bob_id) is None


async def test_every_relay_down_says_so_rather_than_nobody_has_it() -> None:
    """No answer is not the same as "no bundle": the caller must be able to tell."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    cluster.kill(*DEFAULT_RELAY_NAMES)

    assert (
        await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle)) == 0
    )
    with pytest.raises(NoRelayAnswered):
        await fetch_bundle(cluster.directory(), bob_id)


async def test_one_relay_answering_is_enough_to_say_nobody_has_it() -> None:
    _, bob_id = identity()
    cluster = FakeCluster()
    cluster.kill(*DEFAULT_RELAY_NAMES[1:])

    assert await fetch_bundle(cluster.directory(), bob_id) is None


async def test_a_relay_refuses_someone_elses_bundle_and_keeps_the_owners() -> None:
    """Mallory cannot overwrite Bob's keys: the relay checks the binding first."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    mallory, _ = identity()
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))
    gateway = cluster.directory().gateway(DEFAULT_RELAY_NAMES[0])

    with pytest.raises(BundleRejected):
        await gateway.publish_prekeys(bob_id, encode_bundle(mallory.bundle))
    with pytest.raises(BundleRejected):
        await gateway.publish_prekeys(bob_id, b"\x00garbage")

    assert await gateway.get_prekeys(bob_id) == encode_bundle(bob.bundle)


async def test_publishing_a_forged_bundle_confirms_nowhere() -> None:
    cluster = FakeCluster()
    _, bob_id = identity()
    mallory, _ = identity()

    forged = encode_bundle(mallory.bundle)
    assert await publish_bundle(cluster.directory(), bob_id, forged) == 0
    assert await fetch_bundle(cluster.directory(), bob_id) is None


# -- end to end -----------------------------------------------------------------


async def test_alice_opens_a_session_from_a_fetched_bundle() -> None:
    """Bob publishes and leaves; Alice, knowing only his UserId, reaches him."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))

    alice, _ = identity()
    bundle = await fetch_bundle(cluster.directory(), bob_id)
    assert bundle is not None
    sk_a, ad_a, header = await alice.get_shared_secret_active(
        bundle, require_pre_key=False
    )
    _, first = await start_ratchet(sk_a, bundle.signed_pre_key, b"hola", ad_a)

    sk_b, ad_b, spk = await bob.get_shared_secret_passive(header, require_pre_key=False)
    _, plaintext = await accept_ratchet(sk_b, spk.priv, first, ad_b)

    assert plaintext == b"hola"


# -- latency --------------------------------------------------------------------


class _HangingGateway:
    """A relay that is slow to say anything."""

    def __init__(self, inner, hangs: bool) -> None:
        self._inner, self._hangs = inner, hangs

    async def get_prekeys(self, user_id):
        if self._hangs:
            await asyncio.sleep(60)
        return await self._inner.get_prekeys(user_id)


class _HangingDirectory:
    relay_names = DEFAULT_RELAY_NAMES

    def __init__(self, inner, hanging: set[str]) -> None:
        self._inner, self._hanging = inner, hanging

    def gateway(self, name):
        return _HangingGateway(self._inner.gateway(name), name in self._hanging)


async def test_hanging_relays_do_not_add_up() -> None:
    """Four relays hang: the fifth answers at once, without waiting for them."""
    cluster = FakeCluster()
    bob, bob_id = identity()
    await publish_bundle(cluster.directory(), bob_id, encode_bundle(bob.bundle))
    directory = _HangingDirectory(cluster.directory(), set(DEFAULT_RELAY_NAMES[:4]))

    started = time.monotonic()
    fetched = await fetch_bundle(directory, bob_id)

    assert fetched == without_prekeys(bob.bundle)
    assert time.monotonic() - started < 0.5


def test_a_padded_bundle_is_refused_by_relays_and_readers() -> None:
    """The decoder ignores fields it does not know, so a relay kept a 900 KB one."""
    alice, alice_id = identity()
    fields = msgpack.unpackb(encode_bundle(without_prekeys(alice.bundle)))
    padded = msgpack.packb({**fields, "junk": b"x" * MAX_BUNDLE_BYTES})

    with pytest.raises(BundleRejected):
        check_published_bundle(alice_id, padded)
    with pytest.raises(InvalidBundle):
        decode_bundle(padded, expected=alice_id)
