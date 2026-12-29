"""The receive loop: fetch, merge, accept, then acknowledge.

Each round reads every relay at once and merges the answers, because after
failures and repair a copy can be on any of them. A `sent` message is on three,
so with two down at least one still offers it.

What to do with each envelope is `accept`'s business (in production,
`SecureChannel.receive`): skip what was seen, decrypt, store. This loop only
decides what to acknowledge: everything accepted or already seen, and nothing
that could not be read. That stays on the relays until its TTL, and goes on a
skip list so that it does not hide the mail behind it.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
from collections.abc import Awaitable, Callable, Iterable, Sequence, Set

from linkchat.core.ask import ask_every_relay
from linkchat.core.client.history import History
from linkchat.core.constants import CHUNK_RECORDS, MAX_FAILURES, MAX_LISTED_IDS
from linkchat.core.crypto import wire
from linkchat.core.envelope import MalformedEnvelope, envelope_id, record_id
from linkchat.core.ports import Clock, Record, RelayDirectory, RelayGateway
from linkchat.core.types import Credential, EnvelopeId, MailboxId, RelayName, UserId

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 1.0
"""How long between two rounds, unless the last one has more to read."""

SKIP_RESET_S = 20.0
"""The least time between two emptyings of the skip list."""

MOST_FULL_ROUNDS = math.ceil(MAX_LISTED_IDS / CHUNK_RECORDS)
"""Rounds with a full answer that a whole mailbox takes, one after another. After more,
somebody is filling a relay as fast as this client empties it."""

LOGGED_ID_CHARS = 8
"""Logs carry the start of an envelope id, and never a mailbox id (ADR-0028)."""

AcceptFn = Callable[[UserId, EnvelopeId, bytes, float], Awaitable[bool]]
"""(peer, envelope id, envelope, received_at) -> True if new, False if seen.

Raises if the envelope cannot be read; it is then not acknowledged.
"""

SignAck = Callable[[UserId, MailboxId, Sequence[EnvelopeId]], Credential]
"""(sender, mailbox, envelope ids) -> the signature relays require to ack (ADR-0007)."""


class Receiver:
    def __init__(
        self,
        history: History,
        directory: RelayDirectory,
        clock: Clock,
        accept: AcceptFn,
        *,
        sign_ack: SignAck,
        poll_interval_s: float = POLL_INTERVAL_S,
        on_new: Callable[[UserId, EnvelopeId], None] | None = None,
    ) -> None:
        self._history = history
        self._directory = directory
        self._clock = clock
        self._accept = accept
        self._sign_ack = sign_ack
        self._poll_interval_s = poll_interval_s
        self._unreadable: set[EnvelopeId] = set()
        self._skipped: dict[UserId, set[EnvelopeId]] = {}
        """Per contact, what not to fetch again for now. Lost on restart, harmlessly."""
        self._skip_emptied: dict[UserId, float] = {}
        self._full_rounds: dict[UserId, int] = {}
        """Per contact, how many rounds in a row brought a full answer."""
        self._on_new = on_new or (lambda peer, eid: None)
        """Told about each message committed for the first time."""

    async def receive_once(self, peer: UserId) -> int:
        """One round for `peer`. Returns how many new messages were committed."""
        new, _ = await self._round(peer)
        return new

    async def run(self, peer: UserId) -> None:
        """Forever. Never dies on an error."""
        while True:
            more = False
            try:
                _, more = await self._round(peer)
            except Exception:
                log.exception("a round of reading failed")
            await asyncio.sleep(0 if more else self._poll_interval_s)

    # -- internals ----------------------------------------------------------

    async def _round(self, peer: UserId) -> tuple[int, bool]:
        """(new messages, whether to ask again at once)."""
        mailbox = self._history.recv_mailbox(peer)
        skipped = self._skipped.setdefault(peer, set())
        emptied = self._skip_emptied.setdefault(peer, self._clock.monotonic())
        skipped_before = len(skipped)
        answered = await self._read(mailbox, skipped)
        silent = len(self._directory.relay_names) - len(answered)
        if silent > MAX_FAILURES:  # now a `sent` message may be out of reach
            log.warning("%d relays did not answer", silent)

        merged = self._merge(answered.values(), skipped)

        # One opened before others skips their keys, and the ratchet keeps only so many.
        # So nothing is opened while a relay may still have something older to give.
        endless = self._full_rounds.get(peer, 0) >= MOST_FULL_ROUNDS
        limit = NOTHING_BEHIND if endless else _complete_until(answered.values())
        old_enough = [r for r in merged if _age_key(r) <= limit]
        too_new = [r for r in merged if _age_key(r) > limit]
        new, to_ack = await self._open(peer, old_enough, skipped)
        if not to_ack:  # junk filled that relay, and must not hold back the rest
            new, to_ack = await self._open(peer, too_new, skipped)

        taken: Set[RelayName] = frozenset()
        if to_ack:
            taken = await self._ack(peer, list(answered), mailbox, to_ack)

        full = {name for name, r in answered.items() if len(r) >= CHUNK_RECORDS}
        self._full_rounds[peer] = self._full_rounds.get(peer, 0) + 1 if full else 0
        if full:
            # Only if something moved, or a lost ack would make the client spin.
            moved = new > 0 or full & taken or len(skipped) > skipped_before
            return new, bool(moved) and not endless
        # As a whole, so that one that arrived before another it needs opens.
        if self._clock.monotonic() - emptied >= SKIP_RESET_S:
            skipped.clear()
            self._skip_emptied[peer] = self._clock.monotonic()
        return new, False

    def _merge(
        self, answers: Iterable[Sequence[Record]], skipped: set[EnvelopeId]
    ) -> list[Record]:
        """Each record once, without the forged ones, which go on the skip list.

        Checked before merging: a relay that lies can serve a forged copy, and merged
        first it would hide the real one from another relay.
        """
        merged: dict[EnvelopeId, Record] = {}
        forged: set[EnvelopeId] = set()
        for record in itertools.chain.from_iterable(answers):
            eid = record.envelope_id
            if eid in merged:
                continue
            if record_id(record.envelope, record.expires_at) != eid:
                self._note_unreadable(eid, "id does not match its content")
                forged.add(eid)
                continue
            merged[eid] = record
        skipped.update(forged - merged.keys())
        return list(merged.values())

    async def _open(
        self, peer: UserId, records: Sequence[Record], skipped: set[EnvelopeId]
    ) -> tuple[int, list[EnvelopeId]]:
        """Open and commit them, in the order of the sender. (new ones, what to ack)."""
        new = 0
        to_ack: list[EnvelopeId] = []
        for record in sorted(records, key=_chain_position):
            eid = record.envelope_id
            message = envelope_id(record.envelope)  # the same for all its copies
            try:
                fresh = await self._accept(
                    peer, message, record.envelope, self._clock.now()
                )
            except Exception as exc:  # unreadable: no ack, it stays until its TTL
                self._note_unreadable(eid, "it does not open", exc)
                skipped.add(eid)
                continue
            if fresh:
                new += 1
                self._on_new(peer, message)
            to_ack.append(eid)  # seen ones too: an earlier ack may have been lost
        return new, to_ack

    async def _read(
        self, mailbox: MailboxId, skipped: set[EnvelopeId]
    ) -> dict[RelayName, Sequence[Record]]:
        """Fetch from every relay at once. Those down or syncing are left out."""
        skip = tuple(itertools.islice(skipped, MAX_LISTED_IDS))
        return await ask_every_relay(
            self._directory, lambda relay: relay.fetch(mailbox, skip)
        )

    def _note_unreadable(
        self, eid: EnvelopeId, why: str, error: Exception | None = None
    ) -> None:
        if eid not in self._unreadable:  # log once, not every round
            self._unreadable.add(eid)
            short = eid[:LOGGED_ID_CHARS]
            log.warning("cannot read envelope %s: %s", short, why, exc_info=error)

    async def _ack(
        self,
        peer: UserId,
        relays: list[RelayName],
        mailbox: MailboxId,
        eids: list[EnvelopeId],
    ) -> Set[RelayName]:
        """The relays that took it. Best effort: after a lost ack the message comes back
        and `seen` drops it.

        Signed once for every relay: the signature covers the mailbox and the ids,
        not which relay receives it. A round has at most 7 x 128 ids, under
        `MAX_ACK_IDS`.
        """
        credential = self._sign_ack(peer, mailbox, eids)

        async def acknowledge(relay: RelayGateway) -> None:
            await relay.ack(mailbox, credential, eids)

        done = await ask_every_relay(self._directory, acknowledge, among=relays)
        if len(done) < len(relays):
            log.info("%d relays missed an ack", len(relays) - len(done))
        return done.keys()


def _age_key(record: Record) -> tuple[float, EnvelopeId]:
    """The order in which a relay gives what it holds: `RelayGateway.fetch`."""
    return (record.expires_at, record.envelope_id)


NOTHING_BEHIND = (math.inf, EnvelopeId(""))
"""The end of an answer that was not full."""


def _complete_until(answers: Iterable[Sequence[Record]]) -> tuple[float, EnvelopeId]:
    """The last place in that order up to which every relay gave all it has.

    A full answer is only the oldest part, and what is behind it is newer than its end.
    Copies of one message count once: anyone can make a full answer of them, one for
    each expiry, out of a single envelope.
    """
    full = [r for r in answers if len({x.envelope for x in r}) >= CHUNK_RECORDS]
    return min((max(map(_age_key, r)) for r in full), default=NOTHING_BEHIND)


def _chain_position(record: Record) -> int:
    """The ratchet counter in the clear header, to read a backlog in order.

    In order, each message needs no skipped keys; out of order, the first one
    read may be far ahead. Envelopes in another format sort first, unchanged.
    """
    try:
        return wire.unpack(record.envelope).message.header.sending_chain_length
    except MalformedEnvelope:
        return 0
