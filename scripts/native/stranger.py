"""A stranger on the network: neither a relay nor one of the two users.

It runs in a container of its own, and has what anyone could have: where the relays are,
the certificate of their authority, and two user ids. A relay does not ask who stores or
reads, so it lets a stranger do both.

    fill <from> <to> <count> <seconds>   puts junk that lives that long in the mailbox
                                         from one to the other, on every relay
    copy <from> <to>                     prints the messages that wait in it, one a line
    replay <from> <to>                   reads those lines, and stores the messages again

What only relays may do, it can try:

    pass-for <relay>                     says to the other relays that it is that one,
                                         asks for all they hold and gives them junk. First
                                         with no certificate, and then with one that it
                                         made itself. Prints what they answered
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from linkchat.core.client.mailbox_ids import mailbox_for
from linkchat.core.envelope import ENVELOPE_SIZE, record_id
from linkchat.core.ports import PushBatch, Record, RelayDirectory, RelayError
from linkchat.core.types import EnvelopeId, MailboxId, RelayName, UserId
from linkchat.native import tls
from linkchat.native.directory import connect_directory
from linkchat.native.peers import connect_peers
from linkchat.native.settings import ENV_CERTS_DIR, InspectSettings, for_inspect

FORGED = Path("/forged")
"""A certificate with the name of a relay, signed by an authority of its own."""

CALLS_AT_ONCE = 8
"""To each relay. Enough to be quick, and far from the most that a relay serves."""


def junk(mailbox: MailboxId, count: int, expires_at: float) -> list[Record]:
    """Of the right size and with the right ids, or no relay would take it."""
    envelopes = [os.urandom(ENVELOPE_SIZE) for _ in range(count)]
    return [Record(mailbox, record_id(e, expires_at), e, expires_at) for e in envelopes]


async def store_everywhere(directory: RelayDirectory, records: Iterable[Record]) -> int:
    """How many copies the relays took."""
    records = tuple(records)

    async def store_on(name: RelayName) -> int:
        limit = asyncio.Semaphore(CALLS_AT_ONCE)

        async def store(record: Record) -> bool:
            async with limit:
                try:
                    return (await directory.gateway(name).store(record)).accepted
                except RelayError:  # full, most of the time
                    return False

        return sum(await asyncio.gather(*map(store, records)))

    return sum(await asyncio.gather(*map(store_on, directory.relay_names)))


async def copy(directory: RelayDirectory, mailbox: MailboxId) -> dict[EnvelopeId, Record]:
    found: dict[EnvelopeId, Record] = {}
    for name in directory.relay_names:
        for record in await directory.gateway(name).fetch(mailbox):
            found[record.envelope_id] = record
    return found


def as_line(record: Record) -> str:
    envelope = base64.b64encode(record.envelope).decode()
    return json.dumps({"envelope": envelope, "expires_at": record.expires_at})


def from_line(mailbox: MailboxId, line: str) -> Record:
    fields = json.loads(line)
    envelope = base64.b64decode(fields["envelope"])
    expires_at = fields["expires_at"]
    return Record(mailbox, record_id(envelope, expires_at), envelope, expires_at)


async def pass_for(relay: RelayName, settings: InspectSettings) -> dict[str, int]:
    """How many times it got each answer. What it was given counts as `let in`."""
    contexts = {"no certificate": settings.tls}
    if settings.tls is not None:
        forged = tls.for_caller(Path(os.environ[ENV_CERTS_DIR]))
        forged.load_cert_chain(FORGED / "relay.pem", FORGED / "relay.key")
        contexts["forged"] = forged
    batch = PushBatch(junk(MailboxId("f" * 64), 1, time.time() + 60), {})
    answers: Counter[str] = Counter()
    for shown, context in contexts.items():
        peers = connect_peers(relay, settings.roster, tls=context)
        for peer in peers.peer_names:
            for call in (peers.pull_page(peer, peer), peers.push(peer, batch)):
                try:
                    await call
                    answers[f"{shown}: let in"] += 1
                except RelayError as error:
                    answers[f"{shown}: {type(error).__name__}"] += 1
    return dict(answers)


async def main(what: str, *arguments: str) -> None:
    settings = for_inspect(os.environ)
    if what == "pass-for":
        print(json.dumps(await pass_for(RelayName(arguments[0]), settings)))
        return
    directory = connect_directory(settings.roster, tls=settings.tls)
    sender, recipient, *numbers = arguments
    mailbox = mailbox_for(UserId(sender), UserId(recipient))
    if what == "copy":
        for record in (await copy(directory, mailbox)).values():
            print(as_line(record))
        return
    if what == "fill":
        count, seconds = map(int, numbers)
        records = junk(mailbox, count, time.time() + seconds)
    else:
        records = [from_line(mailbox, line) for line in sys.stdin]
    print(await store_everywhere(directory, records))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
