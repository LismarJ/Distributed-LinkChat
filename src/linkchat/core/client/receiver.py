"""The receive loop: fetch, merge, accept, then acknowledge.

Reading three relays out of five is enough: a `sent` message is on three
distinct relays, and any two sets of three out of five share at least one
(W + R > N). So with two relays down, the read still finds every message.

What to do with each envelope is `accept`'s business (in production,
`SecureChannel.receive`): skip what was seen, decrypt, store. This loop only
decides what to acknowledge: everything accepted or already seen, and nothing
that could not be read, which stays on the relays until its TTL.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from linkchat.core.client.history import History
from linkchat.core.constants import MAX_ACK_IDS, RELAY_COUNT, WRITE_COPIES
from linkchat.core.crypto import wire
from linkchat.core.envelope import MalformedEnvelope, envelope_id
from linkchat.core.ports import Clock, Record, RelayDirectory, RelayError
from linkchat.core.ring import preference_list
from linkchat.core.types import Credential, EnvelopeId, MailboxId, RelayName, UserId

log = logging.getLogger(__name__)

READ_COPIES = 3
assert READ_COPIES + WRITE_COPIES > RELAY_COUNT, "reads must overlap writes"

FETCH_TIMEOUT_S = 5.0
WAIT_TIMEOUT_S = 25.0
ERROR_PAUSE_S = 1.0

LOGGED_ID_CHARS = 8
"""Logs carry the start of an envelope id, and never a mailbox id (ADR-0028)."""

AcceptFn = Callable[[UserId, EnvelopeId, bytes, float], Awaitable[bool]]
"""(peer, envelope id, envelope, received_at) -> True if new, False if seen.

Raises if the envelope cannot be read; it is then not acknowledged.
"""

NO_CREDENTIAL = Credential(b"")
"""For `fetch` and `wait_for_mail`, which return only ciphertext and need no proof."""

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
        timeout_s: float = FETCH_TIMEOUT_S,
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
        self._unreadable: set[EnvelopeId] = set()
        self._on_new = on_new or (lambda peer, eid: None)
        """Told about each message committed for the first time."""

    async def receive_once(self, peer: UserId) -> int:
        """One round for `peer`. Returns how many new messages were committed."""
        mailbox = self._history.recv_mailbox(peer)
        answered = await self._read(mailbox)
        if len(answered) < READ_COPIES:
            log.warning("read a mailbox from %d relays only", len(answered))

        # Checked before merging: relays do not verify ids yet, and a forged copy
        # merged first would hide the real one from another relay.
        merged: dict[EnvelopeId, Record] = {}
        for records in answered.values():
            for record in records:
                eid = record.envelope_id
                if eid in merged:
                    continue
                if envelope_id(record.envelope) != eid:
                    self._note_unreadable(eid, "id does not match its content")
                    continue
                merged[eid] = record

        new = 0
        to_ack: list[EnvelopeId] = []
        for record in sorted(merged.values(), key=_chain_position):
            eid = record.envelope_id
            try:
                fresh = await self._accept(peer, eid, record.envelope, self._clock.now())
            except Exception as exc:  # unreadable: no ack, it stays until its TTL
                self._note_unreadable(eid, repr(exc))
                continue
            if fresh:
                new += 1
                self._on_new(peer, eid)
            to_ack.append(eid)  # seen ones too: an earlier ack may have been lost

        if to_ack:
            await self._ack(peer, list(answered), mailbox, to_ack)
        return new

    async def run(self, peer: UserId) -> None:
        """Forever: receive, then park until mail arrives. Never dies on an error."""
        while True:
            try:
                await self.receive_once(peer)
                await self._park(self._history.recv_mailbox(peer))
            except Exception:
                log.exception("receive loop for %s failed", peer)
                await asyncio.sleep(ERROR_PAUSE_S)
            await asyncio.sleep(0)  # always yield, even if every call returned at once

    # -- internals ----------------------------------------------------------

    async def _read(self, mailbox: MailboxId) -> dict[RelayName, Sequence[Record]]:
        """Fetch from the first READ_COPIES relays that answer, in preference order."""
        order = list(preference_list(mailbox))
        answered: dict[RelayName, Sequence[Record]] = {}
        while len(answered) < READ_COPIES and order:
            batch, order = (
                order[: READ_COPIES - len(answered)],
                order[READ_COPIES - len(answered) :],
            )
            results = await asyncio.gather(
                *(self._fetch(name, mailbox) for name in batch)
            )
            for name, records in zip(batch, results, strict=True):
                if records is not None:
                    answered[name] = records
        return answered

    async def _fetch(
        self, name: RelayName, mailbox: MailboxId
    ) -> Sequence[Record] | None:
        """None if the relay is down, syncing or too slow: try the next one.

        No timeout here, unlike the other calls. The gateway sets its own: in
        phase 2 one per page, because a limit on the whole would cut off a long
        backlog in every round.
        """
        try:
            return await self._directory.gateway(name).fetch(mailbox, self._credential)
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

        Signed once for every relay: the signature covers the mailbox and the
        ids, not which relay receives it. It covers the exact list, so a long one is
        split before signing: relays refuse more than `MAX_ACK_IDS` at once.
        """
        signed = [
            (
                batch,
                self._sign_ack(peer, mailbox, batch)
                if self._sign_ack
                else self._credential,
            )
            for batch in (
                eids[start : start + MAX_ACK_IDS]
                for start in range(0, len(eids), MAX_ACK_IDS)
            )
        ]

        async def one(name: RelayName) -> None:
            gateway = self._directory.gateway(name)
            for batch, credential in signed:
                await asyncio.wait_for(
                    gateway.ack(mailbox, credential, batch), self._timeout_s
                )

        results = await asyncio.gather(*(one(n) for n in relays), return_exceptions=True)
        for name, result in zip(relays, results, strict=True):
            if isinstance(result, Exception):
                log.info("ack to %s failed: %r", name, result)

    async def _park(self, mailbox: MailboxId) -> None:
        """One wait_for_mail on the first relay that takes it."""
        for name in preference_list(mailbox):
            gateway = self._directory.gateway(name)
            try:
                await asyncio.wait_for(
                    gateway.wait_for_mail(mailbox, self._credential, WAIT_TIMEOUT_S),
                    WAIT_TIMEOUT_S + self._timeout_s,
                )
                return
            except (RelayError, TimeoutError):
                continue
        await asyncio.sleep(ERROR_PAUSE_S)  # every relay refused: do not spin


def _chain_position(record: Record) -> int:
    """The ratchet counter in the clear header, to read a backlog in order.

    In order, each message needs no skipped keys; out of order, the first one
    read may be far ahead. Envelopes in another format sort first, unchanged.
    """
    try:
        return wire.unpack(record.envelope).message.header.sending_chain_length
    except MalformedEnvelope:
        return 0
