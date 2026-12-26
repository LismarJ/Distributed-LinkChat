"""Tests for the fake transport itself (C2). These PASS: they prove the harness.

If these ever fail, the harness is wrong and every R5-R7 test built on it is
suspect, so they are the foundation the rest stands on.
"""

from __future__ import annotations

import pytest

from linkchat.core.constants import CHUNK_RECORDS, MAX_LISTED_IDS
from linkchat.core.digests import ids_digest
from linkchat.core.ports import (
    BadRequest,
    CredentialRejected,
    RelayGone,
    RelayState,
    RelaySyncing,
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.ring import primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import Credential, EnvelopeId, MailboxId

from .conftest import ack_credential, inbox, make_reader, make_record
from .fakes.transport import FakeCluster

CRED = Credential(b"cred")


def _primary(mailbox: str):
    return primaries(MailboxId(mailbox), DEFAULT_RELAY_NAMES)[0]


async def test_store_fetch_ack_roundtrip():
    cluster = FakeCluster()
    reader = make_reader()
    mailbox = inbox(reader)
    gw = cluster.directory().gateway(_primary(mailbox))
    record = make_record(mailbox=mailbox, body=b"hi")

    await gw.store(record)
    held = await gw.fetch(mailbox, CRED)
    assert [r.envelope_id for r in held] == [record.envelope_id]

    eids = [record.envelope_id]
    await gw.ack(mailbox, ack_credential(reader, mailbox, eids), eids)
    assert await gw.fetch(mailbox, CRED) == []


async def test_an_unsigned_ack_is_refused_and_deletes_nothing():
    """Knowing the mailbox id is not enough to empty it (ADR-0007)."""
    cluster = FakeCluster()
    mailbox = inbox(make_reader())
    gw = cluster.directory().gateway(_primary(mailbox))
    record = make_record(mailbox=mailbox, body=b"keep me")
    await gw.store(record)

    with pytest.raises(CredentialRejected):
        await gw.ack(mailbox, CRED, [record.envelope_id])

    assert [r.envelope_id for r in await gw.fetch(mailbox, CRED)] == [record.envelope_id]


async def test_killed_relay_is_unreachable():
    cluster = FakeCluster()
    name = _primary("mb")
    cluster.kill(name)
    with pytest.raises(RelayUnreachable):
        await cluster.directory().gateway(name).store(make_record(mailbox="mb"))


async def test_gone_relay_raises_relaygone():
    cluster = FakeCluster()
    name = _primary("mb")
    cluster.faults.gone.add(name)
    with pytest.raises(RelayGone):
        await cluster.directory().gateway(name).status()


async def test_restarted_relay_is_syncing_but_status_works():
    cluster = FakeCluster()
    mailbox = "mb-sync"
    name = _primary(mailbox)
    gw = cluster.directory().gateway(name)
    await gw.store(make_record(mailbox=mailbox))

    cluster.restart(name)
    # Client calls refuse while syncing...
    with pytest.raises(RelaySyncing):
        await gw.fetch(MailboxId(mailbox), CRED)
    # ...but status is reachable and reports SYNCING and an empty store.
    status = await gw.status()
    assert status.state is RelayState.SYNCING
    assert status.records == 0


async def test_drop_next_then_recovers():
    cluster = FakeCluster()
    name = _primary("mb-drop")
    cluster.faults.drop_next[name] = 1
    gw = cluster.directory().gateway(name)
    with pytest.raises(RelayUnreachable):
        await gw.store(make_record(mailbox="mb-drop", body=b"a"))
    # The next call goes through.
    await gw.store(make_record(mailbox="mb-drop", body=b"b"))


async def test_duplicate_fault_is_idempotent():
    cluster = FakeCluster()
    mailbox = "mb-dup"
    name = _primary(mailbox)
    cluster.faults.duplicate.add(name)
    gw = cluster.directory().gateway(name)
    record = make_record(mailbox=mailbox, body=b"once")
    await gw.store(record)
    held = await gw.fetch(MailboxId(mailbox), CRED)
    assert len(held) == 1  # applied twice, stored once


async def test_pull_and_handoff_between_peers():
    cluster = FakeCluster()
    mailbox = "mb-peer"
    prim = primaries(MailboxId(mailbox), DEFAULT_RELAY_NAMES)
    holder, other = prim[0], prim[1]

    record = make_record(mailbox=mailbox, body=b"shared")
    await cluster.directory().gateway(holder).store(record)

    # `other` pulls what it should hold; the record's mailbox has it as a primary.
    pulled = await cluster.peers(other).pull(holder, other)
    assert record.envelope_id in {r.envelope_id for r in pulled.records}

    # Hand it to `other` and it holds it.
    await cluster.peers(holder).handoff(other, [record], [])
    assert cluster.stores[other].has(MailboxId(mailbox), record.envelope_id)


async def test_store_reports_what_happened_to_the_record():
    cluster = FakeCluster()
    mailbox = "mb-outcome"
    gateway = cluster.directory().gateway(_primary(mailbox))
    record = make_record(mailbox=mailbox)
    assert await gateway.store(record) is StoreOutcome.STORED
    assert await gateway.store(record) is StoreOutcome.ALREADY_PRESENT


async def test_a_fetch_gives_the_oldest_records_first_and_at_most_one_chunk():
    cluster = FakeCluster()
    mailbox = MailboxId("mb-chunk")
    name = _primary(mailbox)
    now = cluster.clock.now()
    newest_first = [
        make_record(mailbox=mailbox, body=str(n).encode(), expires_at=now + 1_000 - n)
        for n in range(CHUNK_RECORDS + 1)
    ]
    for record in newest_first:
        cluster.stores[name].store(record)

    fetched = await cluster.directory().gateway(name).fetch(mailbox, CRED)

    assert list(fetched) == newest_first[:0:-1]


async def test_unreadable_envelopes_do_not_hide_the_mail_behind_them():
    """Skipped ones are left out before counting. Counted first, a full chunk of them
    would come back every time and nothing behind it ever would."""
    cluster = FakeCluster()
    mailbox = MailboxId("mb-skip")
    name = _primary(mailbox)
    now = cluster.clock.now()
    junk = [
        make_record(mailbox=mailbox, body=str(n).encode(), expires_at=now + 10)
        for n in range(CHUNK_RECORDS)
    ]
    good = make_record(mailbox=mailbox, body=b"good", expires_at=now + 20)
    for record in [*junk, good]:
        cluster.stores[name].store(record)
    gateway = cluster.directory().gateway(name)

    assert good not in await gateway.fetch(mailbox, CRED)
    skip = [record.envelope_id for record in junk]
    assert list(await gateway.fetch(mailbox, CRED, skip)) == [good]


async def test_a_skip_list_over_the_limit_is_a_bad_request():
    cluster = FakeCluster()
    gateway = cluster.directory().gateway(_primary("mb-long"))
    too_many = [EnvelopeId(f"{n:064x}") for n in range(MAX_LISTED_IDS + 1)]
    with pytest.raises(BadRequest):
        await gateway.fetch(MailboxId("mb-long"), CRED, too_many)


async def test_a_wait_parks_while_the_relay_holds_only_what_is_known():
    """Phase 1 returned at once, so one unreadable envelope made a client spin."""
    cluster = FakeCluster()
    mailbox = "mb-known"
    gateway = cluster.directory().gateway(_primary(mailbox))
    record = make_record(mailbox=mailbox)
    await gateway.store(record)
    known = ids_digest([record.envelope_id])

    assert await gateway.wait_for_mail(MailboxId(mailbox), CRED, 25.0) is True
    before = cluster.clock.now()
    assert await gateway.wait_for_mail(MailboxId(mailbox), CRED, 25.0, known) is False
    assert cluster.clock.now() == before + 25.0

    await gateway.store(make_record(mailbox=mailbox, body=b"new"))
    assert await gateway.wait_for_mail(MailboxId(mailbox), CRED, 25.0, known) is True


async def test_a_restarted_relay_has_a_new_epoch():
    cluster = FakeCluster()
    name = _primary("mb-epoch")
    gateway = cluster.directory().gateway(name)
    before = (await gateway.status()).epoch
    cluster.restart(name)
    assert (await gateway.status()).epoch != before


async def test_a_probe_reports_the_epoch_of_a_live_peer_only():
    cluster = FakeCluster()
    here, there = (
        _primary("mb-probe"),
        primaries(MailboxId("mb-probe"), DEFAULT_RELAY_NAMES)[1],
    )
    peers = cluster.peers(here)
    before = await peers.probe(there)
    cluster.restart(there)
    assert await peers.probe(there) != before
    cluster.kill(there)
    with pytest.raises(RelayUnreachable):
        await peers.probe(there)


async def test_pull_page_returns_the_whole_share_over_several_pages():
    cluster = FakeCluster()
    mailbox = "mb-pages"
    asker, holder = primaries(MailboxId(mailbox), DEFAULT_RELAY_NAMES)[:2]
    count = 2 * CHUNK_RECORDS + 1
    sent = [make_record(mailbox=mailbox, body=str(n).encode()) for n in range(count)]
    for record in sent:
        cluster.stores[holder].store(record)

    pages, cursor = [], None
    while True:
        reply = await cluster.peers(asker).pull_page(holder, asker, cursor)
        assert reply.epoch == cluster.epochs[holder]
        pages.append(reply.value.records)
        cursor = reply.value.next_cursor
        if cursor is None:
            break

    assert [len(page) for page in pages] == [CHUNK_RECORDS, CHUNK_RECORDS, 1]
    received = {record.envelope_id for page in pages for record in page}
    assert received == {record.envelope_id for record in sent}


async def test_a_record_no_relay_may_keep_is_a_bad_request():
    cluster = FakeCluster()
    gateway = cluster.directory().gateway(_primary("mb-bad"))
    with pytest.raises(BadRequest):
        await gateway.store(make_record(mailbox="mb-bad", expires_at=float("nan")))
