"""The other relays, as one relay sees them: `RelayPeers` over the transport.

Each method is one call to one peer. None retries, splits a batch or picks another
peer: whoever repairs knows what a failure means for the repair, and this does not.
"""

from __future__ import annotations

import os
import ssl
from collections.abc import Sequence
from typing import TYPE_CHECKING

from linkchat.core.constants import CHUNK_BUNDLES, CHUNK_RECORDS, DIGEST_BATCH
from linkchat.core.ports import (
    DigestAnswer,
    DigestQuery,
    PeerReply,
    PullPage,
    PullResult,
    PushBatch,
    Record,
    RelayPeers,
    RelayUnreachable,
    StoreOutcome,
    Tombstone,
)
from linkchat.core.roster import InvalidRoster, Roster
from linkchat.core.types import EnvelopeId, Epoch, MailboxId, RelayName

from . import faults
from .bodies import FetchIds, Pull
from .contracts import ConnectPeers, Op, Resolver
from .transport import Transport


class Peers:
    """A `RelayPeers`. Made by `connect_peers`."""

    def __init__(self, names: Sequence[RelayName], transport: Transport) -> None:
        self._names = tuple(names)
        self._transport = transport

    @property
    def peer_names(self) -> Sequence[RelayName]:
        return self._names

    async def probe(self, peer: RelayName) -> Epoch:
        return (await self._transport.call(peer, Op.PROBE, None)).epoch

    async def pull_page(
        self, peer: RelayName, for_relay: RelayName, cursor: str | None = None
    ) -> PeerReply[PullPage]:
        response = await self._transport.call(peer, Op.PULL, Pull(for_relay, cursor))
        return PeerReply(response.epoch, response.body)

    async def digest(
        self, peer: RelayName, query: DigestQuery
    ) -> PeerReply[DigestAnswer]:
        _check_size("mailboxes", len(query.mailboxes), DIGEST_BATCH)
        _check_size("users", len(query.users), DIGEST_BATCH)
        response = await self._transport.call(peer, Op.DIGEST, query)
        return PeerReply(response.epoch, response.body)

    async def push(
        self, peer: RelayName, batch: PushBatch
    ) -> PeerReply[Sequence[StoreOutcome]]:
        _check_size("records", len(batch.records), CHUNK_RECORDS)
        _check_size("bundles", len(batch.bundles), CHUNK_BUNDLES)
        response = await self._transport.call(peer, Op.PUSH, batch)
        # An outcome belongs to the record in the same position. With another length
        # nobody can say which, and a guess could confirm a copy that is not there.
        if len(response.body) != len(batch.records):
            raise RelayUnreachable(f"{peer} did not answer once per record")
        return PeerReply(response.epoch, response.body)

    async def fetch_ids(
        self, peer: RelayName, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> PeerReply[Sequence[Record]]:
        _check_size("envelope_ids", len(envelope_ids), CHUNK_RECORDS, least=1)
        body = FetchIds(mailbox_id, envelope_ids)
        response = await self._transport.call(peer, Op.FETCH_IDS, body)
        return PeerReply(response.epoch, response.body)

    # Phase 1 only. They go with the port's own.

    async def pull(self, peer: RelayName, for_relay: RelayName) -> PullResult:
        raise NotImplementedError("use pull_page")

    async def handoff(
        self,
        peer: RelayName,
        records: Sequence[Record],
        tombstones: Sequence[Tombstone],
    ) -> None:
        raise NotImplementedError("use push")


def connect_peers(
    name: RelayName,
    roster: Roster,
    *,
    resolve: Resolver | None = None,
    tls: ssl.SSLContext | None = None,
) -> RelayPeers:
    """The other relays, as seen from `name`. Opens nothing until called.

    Raises `InvalidRoster` if `name` is not in the roster, and `BadFaults` if a fault
    file is configured and wrong. Both are a `ValueError`: do not start.
    """
    if name not in roster.names:
        raise InvalidRoster(f"{name!r} is not in its own roster")
    transport = Transport(
        caller=name,
        resolve=resolve or roster.addresses,
        roster=roster.fingerprint,
        tls=tls,
        faults=faults.from_env(os.environ, node=name),
    )
    return Peers([peer for peer in roster.names if peer != name], transport)


def _check_size(what: str, count: int, most: int, *, least: int = 0) -> None:
    """The peer would refuse it anyway. Here the mistake shows where it was made."""
    if not least <= count <= most:
        raise ValueError(f"{count} {what}: not between {least} and {most}")


if TYPE_CHECKING:
    _: ConnectPeers = connect_peers
