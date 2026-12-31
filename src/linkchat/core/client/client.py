"""The client core: identity, encrypted channel, outbox and receivers.

What the FastAPI app holds. Every message is end-to-end encrypted: `send`
seals it through `SecureChannel` and the outbox only retries the stored bytes;
the receivers hand each envelope to the same channel to open and store.

`start()` creates the background tasks (outbox, one receiver per contact, and
the bundle republisher), `stop()` cancels them.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from linkchat.core.client.channel import SecureChannel
from linkchat.core.client.events import Event, EventBus
from linkchat.core.client.held import HeldMessages
from linkchat.core.client.history import History
from linkchat.core.client.identity import load_or_create_identity
from linkchat.core.client.ordering import (
    DEFAULT_HOLD_TIMEOUT_S,
    DisplayMessage,
    Timeline,
    timeline,
)
from linkchat.core.client.outbox import Outbox, SendFn
from linkchat.core.client.overlay import RelayView, overlay
from linkchat.core.client.receiver import POLL_INTERVAL_S, Receiver
from linkchat.core.constants import MESSAGE_TTL_S, WRITE_COPIES
from linkchat.core.crypto.acks import identity_signer, sign_ack
from linkchat.core.crypto.bundle import encode_bundle, fetch_bundle, publish_bundle
from linkchat.core.crypto.sessions import Sessions
from linkchat.core.mailbox_ids import mailbox_for
from linkchat.core.ports import Clock, RelayDirectory
from linkchat.core.replication import send_to_three
from linkchat.core.types import EnvelopeId, UserId

log = logging.getLogger(__name__)

DEFAULT_TTL_S = MESSAGE_TTL_S
"""How long relays keep a message (ADR-0006). Relays refuse a longer one."""

REPUBLISH_S = 60.0
"""How often the bundle is published again. Relays keep it in memory only, so
one restarted while this client is online has it back within this time."""

REPUBLISH_RETRY_S = 1.0
"""How soon to publish again when too few relays took the bundle: they are starting, or
there is a partition. Without it nobody new can write to this user."""


class ChatClient:
    def __init__(
        self,
        history: History,
        directory: RelayDirectory,
        clock: Clock,
        *,
        send: SendFn | None = None,
        ttl_s: float = DEFAULT_TTL_S,
        hold_timeout_s: float = DEFAULT_HOLD_TIMEOUT_S,
        republish_s: float = REPUBLISH_S,
        poll_interval_s: float = POLL_INTERVAL_S,
    ) -> None:
        self.history = history
        self.identity = load_or_create_identity(history)
        fetch = functools.partial(fetch_bundle, directory)
        self.channel = SecureChannel(history, Sessions(history.me, self.identity, fetch))
        self.channel.restore()

        self._directory = directory
        self._clock = clock
        self._ttl_s = ttl_s
        self._hold_timeout_s = hold_timeout_s
        self._republish_s = republish_s

        send = send or functools.partial(send_to_three, directory=directory)
        self.events = EventBus()
        """What the UI subscribes to: a conversation changed, fetch it again."""
        self.outbox = Outbox(history, send, clock, on_change=self._state_changed)
        self.receiver = Receiver(
            history,
            directory,
            clock,
            self._accept,
            sign_ack=functools.partial(sign_ack, identity_signer(self.identity)),
            poll_interval_s=poll_interval_s,
            on_new=self._received,
        )
        self._held = HeldMessages(self._timeline, clock.now, self._announce)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._started = False

    @property
    def me(self) -> UserId:
        return self.history.me

    def contacts(self) -> list[UserId]:
        """Everyone this user has added."""
        return self.history.peers()

    def add_contact(self, peer: UserId) -> None:
        """Open the conversation with its two mailboxes, and start listening."""
        self.history.open_conversation(
            peer,
            send_mailbox=mailbox_for(self.me, peer),
            recv_mailbox=mailbox_for(peer, self.me),
        )
        if self._started:
            self._listen(peer)

    async def send(self, peer: UserId, text: str) -> EnvelopeId:
        """Encrypt and queue durably. The message starts `pending`.

        Raises `NoBundle` if this is the first message to `peer` and no relay
        has their bundle yet: nothing is stored, and the caller may retry.
        """
        now = self._clock.now()
        eid = await self.channel.send(
            peer, text, sent_at=now, expires_at=now + self._ttl_s
        )
        self._announce(peer, eid)
        self.outbox.notify()
        return eid

    async def publish(self) -> int:
        """Publish this client's bundle on every relay. Returns how many confirmed."""
        bundle = encode_bundle(self.identity.bundle)
        return await publish_bundle(self._directory, self.me, bundle)

    async def relays(self, peer: UserId | None = None) -> list[RelayView]:
        """The overlay view (C10). With `peer`, focused on that conversation.

        Focused means: in the preference order of the mailbox this client writes
        to for `peer`, with the three primaries marked. That is what makes the
        replication visible while relays are being killed.
        """
        mailbox = self.history.send_mailbox(peer) if peer is not None else None
        return await overlay(self._directory, mailbox=mailbox)

    def ordered_messages(self, peer: UserId) -> list[DisplayMessage]:
        """The conversation as the user sees it now."""
        return self._timeline(peer, self._clock.now()).shown

    async def start(self) -> None:
        self._started = True
        self._spawn("outbox", self.outbox.run)
        self._spawn("republish", self._republish)
        for peer in self.history.peers():
            self._listen(peer)
            self._held.watch(peer)  # one may have been waiting when we stopped

    async def stop(self) -> None:
        self._started = False
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._held.stop()  # last: a message that still arrives starts a wait

    def close(self) -> None:
        """Close the history, after `stop`. This client cannot be used again."""
        self.history.close()

    # -- internals ----------------------------------------------------------

    async def _accept(
        self, peer: UserId, eid: EnvelopeId, envelope: bytes, received_at: float
    ) -> bool:
        return await self.channel.receive(peer, eid, envelope, received_at=received_at)

    def _timeline(self, peer: UserId, now: float) -> Timeline:
        return timeline(
            self.history.messages(peer),
            me=self.me,
            peer=peer,
            now=now,
            hold_timeout_s=self._hold_timeout_s,
        )

    def _received(self, peer: UserId, eid: EnvelopeId) -> None:
        self._announce(peer, eid)
        self._held.watch(peer)

    def _announce(self, peer: UserId, eid: EnvelopeId) -> None:
        self.events.publish(Event("message", peer, eid))

    def _state_changed(self, eid: EnvelopeId) -> None:
        peer = self.history.peer_of(eid)
        if peer is not None:
            self.events.publish(Event("state", peer, eid))

    async def _republish(self) -> None:
        """Forever: publish now, then again every `republish_s`. Never dies.

        Sooner while fewer relays have it than a message needs to be `sent`: those
        few could all fail.
        """
        while True:
            confirmed = 0
            try:
                confirmed = await self.publish()
                log.debug("bundle republished on %d relays", confirmed)
            except Exception:
                log.exception("bundle republish failed")
            safe = confirmed >= WRITE_COPIES
            await asyncio.sleep(self._republish_s if safe else REPUBLISH_RETRY_S)

    def _listen(self, peer: UserId) -> None:
        self._spawn(f"recv:{peer}", functools.partial(self.receiver.run, peer))

    def _spawn(self, key: str, run: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Start the background task `key`, unless it was already started."""
        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(run())
