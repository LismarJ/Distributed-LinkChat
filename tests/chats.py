"""Two real clients on the fake network, and what must be true of them in the end.

Shared by the two fuzz tests, so both check the same promise: whatever a sender
recorded as `sent` is shown to its recipient, once and in order.
"""

from __future__ import annotations

import random
from pathlib import Path

from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History, MessageState, StoredMessage
from linkchat.core.types import UserId

from .fakes.transport import FakeCluster


def a_pair(tmp_path: Path, cluster: FakeCluster) -> tuple[ChatClient, ChatClient]:
    """Two contacts, with the three-copy send that ships. A partition can name them
    `alice` and `bob`."""
    alice, bob = (
        ChatClient(
            History(tmp_path / f"{name}.db"), cluster.directory(name), cluster.clock
        )
        for name in ("alice", "bob")
    )
    for client in (alice, bob):
        client.outbox._rng = random.Random(0)  # a wait that a seed can repeat
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    return alice, bob


def arrived(client: ChatClient, peer: UserId) -> list[StoredMessage]:
    return [m for m in client.history.messages(peer) if not m.outgoing]


def confirmed(client: ChatClient, peer: UserId) -> list[StoredMessage]:
    """Outgoing messages the sender recorded as `sent`: three relays confirmed."""
    return [
        m
        for m in client.history.messages(peer)
        if m.outgoing and m.state is MessageState.SENT
    ]


def assert_delivered_exactly_once(sender: ChatClient, recipient: ChatClient) -> None:
    ids = [m.envelope_id for m in arrived(recipient, sender.me)]
    assert len(ids) == len(set(ids)), "an envelope was committed twice"

    lost = [
        m.text for m in confirmed(sender, recipient.me) if m.envelope_id not in set(ids)
    ]
    assert not lost, f"confirmed but never delivered: {lost}"


def assert_shown_in_order(sender: ChatClient, recipient: ChatClient) -> None:
    """One sender's messages appear in the order they were sent.

    The texts are allocated in increasing order per sender, so a consistent view
    is simply an increasing subsequence: whatever arrived, in send order, with no
    pair swapped.
    """
    shown = [
        display.message.text
        for display in recipient.ordered_messages(sender.me)
        if not display.message.outgoing
    ]
    assert shown == sorted(shown), f"out of order: {shown}"
