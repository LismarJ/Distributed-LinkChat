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
from collections.abc import Awaitable, Callable, Sequence

from linkchat.core.client.history import History
from linkchat.core.constants import CHUNK_RECORDS, MAX_FAILURES, MAX_LISTED_IDS
from linkchat.core.crypto import wire
from linkchat.core.envelope import MalformedEnvelope, envelope_id
from linkchat.core.ports import Clock, Record, RelayDirectory, RelayError
from linkchat.core.types import Credential, EnvelopeId, MailboxId, RelayName, UserId

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 1.0
"""How long between two rounds, unless the last one has more to read."""

SKIP_RESET_S = 20.0
"""The least time between two emptyings of the skip list."""

ACK_TIMEOUT_S = 5.0

LOGGED_ID_CHARS = 8
"""Logs carry the start of an envelope id, and never a mailbox id (ADR-0028)."""

AcceptFn = Callable[[UserId, EnvelopeId, bytes, float], Awaitable[bool]]
"""(peer, envelope id, envelope, received_at) -> True if new, False if seen.

Raises if the envelope cannot be read; it is then not acknowledged.
"""

NO_CREDENTIAL = Credential(b"")
"""For `fetch`, which returns only ciphertext and needs no proof."""

SignAck = Callable[[UserId, MailboxId, Sequence[EnvelopeId]], Credential]
"""(sender, mailbox, envelope ids) -> the signed credential relays require to ack."""


class Receiver:
    def __init__(
        self,
        history: History,
        directory: RelayDirectory,
        clock: Clock,
        accept: AcceptFn,
        *,
        credential: Credential = NO_CREDENTIAL,
        sign_ack: SignAck | None = None,
        timeout_s: float = ACK_TIMEOUT_S,
        poll_interval_s: float = POLL_INTERVAL_S,
        on_new: Callable[[UserId, EnvelopeId], None] | None = None,
    ) -> None:
        self._history = history
        self._directory = directory
        self._clock = clock
        self._accept = accept
        self._credential = credential
        self._sign_ack = sign_ack
        """Without it acks carry no proof, and relays refuse them (ADR-0007)."""
        self._timeout_s = timeout_s
        self._poll_interval_s = poll_interval_s
        self._unreadable: set[EnvelopeId] = set()
        self._skipped: dict[UserId, set[EnvelopeId]] = {}
        """Per contact, what not to fetch again for now. Lost on restart, harmlessly."""
        self._skip_emptied: dict[UserId, float] = {}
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
                log.exception("receive loop for %s failed", peer)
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

        # Checked before merging: relays do not verify ids yet, and a forged copy
        # merged first would hide the real one from another relay.
        merged: dict[EnvelopeId, Record] = {}
        forged: set[EnvelopeId] = set()
        for records in answered.values():
            for record in records:
                eid = record.envelope_id
                if eid in merged:
                    continue
                if envelope_id(record.envelope) != eid:
                    self._note_unreadable(eid, "id does not match its content")
                    forged.add(eid)
                    continue
                merged[eid] = record
        skipped.update(forged - merged.keys())

        new = 0
        to_ack: list[EnvelopeId] = []
        for record in sorted(merged.values(), key=_chain_position):
            eid = record.envelope_id
            try:
                fresh = await self._accept(peer, eid, record.envelope, self._clock.now())
            except Exception as exc:  # unreadable: no ack, it stays until its TTL
                self._note_unreadable(eid, repr(exc))
                skipped.add(eid)
                continue
            if fresh:
                new += 1
                self._on_new(peer, eid)
            to_ack.append(eid)  # seen ones too: an earlier ack may have been lost

        if to_ack:
            await self._ack(peer, list(answered), mailbox, to_ack)

        full = any(len(records) >= CHUNK_RECORDS for records in answered.values())
        if full:
            # Only if something moved, or a lost ack would make the client spin.
            return new, new > 0 or len(skipped) > skipped_before
        # As a whole, so that one that arrived before another it needs opens.
        if self._clock.monotonic() - emptied >= SKIP_RESET_S:
            skipped.clear()
            self._skip_emptied[peer] = self._clock.monotonic()
        return new, False

    async def _read(
        self, mailbox: MailboxId, skipped: set[EnvelopeId]
    ) -> dict[RelayName, Sequence[Record]]:
        """Fetch from every relay at once. Those that do not answer are left out."""
        names = self._directory.relay_names
        skip = tuple(itertools.islice(skipped, MAX_LISTED_IDS))
        results = await asyncio.gather(
            *(self._fetch(name, mailbox, skip) for name in names)
        )
        return {
            name: records
            for name, records in zip(names, results, strict=True)
            if records is not None
        }

    async def _fetch(
        self, name: RelayName, mailbox: MailboxId, skip: Sequence[EnvelopeId]
    ) -> Sequence[Record] | None:
        """None if the relay is down or syncing.

        No timeout here, unlike the ack: the gateway sets its own.
        """
        try:
            gateway = self._directory.gateway(name)
            return await gateway.fetch(mailbox, self._credential, skip)
        except RelayError:
            return None

    def _note_unreadable(self, eid: EnvelopeId, why: str) -> None:
        if eid not in self._unreadable:  # log once, not every round
            self._unreadable.add(eid)
            log.warning("cannot read envelope %s: %s", eid[:LOGGED_ID_CHARS], why)

    async def _ack(
        self,
        peer: UserId,
        relays: list[RelayName],
        mailbox: MailboxId,
        eids: list[EnvelopeId],
    ) -> None:
        """Best effort: a lost ack means the message comes back and `seen` drops it.

        Signed once for every relay: the signature covers the mailbox and the ids,
        not which relay receives it. A round has at most 7 x 128 ids, under
        `MAX_ACK_IDS`.
        """
        credential = (
            self._sign_ack(peer, mailbox, eids) if self._sign_ack else self._credential
        )

        async def one(name: RelayName) -> None:
            gateway = self._directory.gateway(name)
            await asyncio.wait_for(
                gateway.ack(mailbox, credential, eids), self._timeout_s
            )

        results = await asyncio.gather(*(one(n) for n in relays), return_exceptions=True)
        for name, result in zip(relays, results, strict=True):
            if isinstance(result, Exception):
                log.info("ack to %s failed: %r", name, result)


def _chain_position(record: Record) -> int:
    """The ratchet counter in the clear header, to read a backlog in order.

    In order, each message needs no skipped keys; out of order, the first one
    read may be far ahead. Envelopes in another format sort first, unchanged.
    """
    try:
        return wire.unpack(record.envelope).message.header.sending_chain_length
    except MalformedEnvelope:
        return 0
