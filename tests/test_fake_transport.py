"""The in-process cluster: real relays, with links and faults that a test controls.

If these fail, the harness is wrong and every test built on it is suspect.
"""

from __future__ import annotations

import pytest

from linkchat.core.constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    DIGEST_BATCH,
    MAX_LISTED_IDS,
)
from linkchat.core.crypto.bundle import encode_bundle
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import new_x3dh_state
from linkchat.core.digests import mailbox_digest
from linkchat.core.ports import (
    BadRequest,
    CredentialRejected,
    DigestQuery,
    PushBatch,
    Record,
    RelayGone,
    RelayState,
    RelaySyncing,
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.ring import primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import Credential, EnvelopeId, MailboxId, RelayName, UserId
from linkchat.native.contracts import OPS, Op
from linkchat.native.relay import RelayNode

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


async def test_pull_page_and_handoff_between_peers():
    cluster = FakeCluster()
    mailbox = "mb-peer"
    prim = primaries(MailboxId(mailbox), DEFAULT_RELAY_NAMES)
    holder, other = prim[0], prim[1]

    record = make_record(mailbox=mailbox, body=b"shared")
    await cluster.directory().gateway(holder).store(record)

    # `other` pulls what it should hold; the record's mailbox has it as a primary.
    pulled = await cluster.peers(other).pull_page(holder, other)
    assert record.envelope_id in {r.envelope_id for r in pulled.value.records}

    # Hand it to `other` and it holds it.
    await cluster.peers(holder).handoff(other, [record])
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


# -- links ---------------------------------------------------------------------

R = DEFAULT_RELAY_NAMES


def sees(cluster: FakeCluster, name: str) -> list[int]:
    """The numbers of the relays that `name` reaches."""
    return sorted(R.index(relay) for relay in cluster.reachable_from(name))


async def test_partition_splits_relays_and_clients():
    cluster = FakeCluster()
    cluster.partition([*R[:3], "alice"], R[3:5])

    assert sees(cluster, R[0]) == sees(cluster, "alice") == [0, 1, 2]
    assert sees(cluster, R[4]) == [3, 4]
    # Whoever is in no group is with the others that are in none.
    assert sees(cluster, R[5]) == sees(cluster, "bob") == [5, 6]


async def test_isolate_leaves_a_node_alone():
    cluster = FakeCluster()
    cluster.isolate(R[2])
    assert sees(cluster, R[2]) == [2]
    assert sees(cluster, R[0]) == sees(cluster, "client") == [0, 1, 3, 4, 5, 6]

    cluster.isolate("client")
    assert sees(cluster, "client") == []
    assert sees(cluster, R[2]) == list(range(7))


async def test_bridge_joins_two_sides_that_do_not_see_each_other():
    cluster = FakeCluster()
    cluster.bridge(R[3], R[:3], R[4:])
    assert sees(cluster, R[3]) == list(range(7))
    assert sees(cluster, R[0]) == [0, 1, 2, 3]
    assert sees(cluster, R[6]) == [3, 4, 5, 6]


async def test_ring_of_majorities_gives_each_relay_another_five():
    cluster = FakeCluster()
    cluster.ring_of_majorities()
    assert sees(cluster, R[0]) == [0, 1, 2, 5, 6]
    views = {cluster.reachable_from(name) for name in R}
    assert {len(view) for view in views} == {5}
    assert len(views) == len(R)
    assert sees(cluster, "client") == list(range(7))


async def test_cut_blocks_one_direction_and_adds_to_the_shape():
    cluster = FakeCluster()
    cluster.partition(R[:5], R[5:])
    cluster.cut(R[0], R[1])
    assert sees(cluster, R[0]) == [0, 2, 3, 4]
    assert sees(cluster, R[1]) == [0, 1, 2, 3, 4]

    cluster.isolate(R[6])  # a new shape: the cut goes with the old one
    assert sees(cluster, R[0]) == [0, 1, 2, 3, 4, 5]


async def test_heal_joins_everything_but_does_not_raise_the_dead():
    cluster = FakeCluster()
    cluster.kill(R[1])
    cluster.partition(R[:3])
    cluster.cut(R[0], R[2])
    cluster.heal()
    assert sees(cluster, R[0]) == [0, 2, 3, 4, 5, 6]


@pytest.mark.parametrize(
    "shape",
    [
        lambda c: c.partition(R[:3], R[2:]),
        lambda c: c.bridge(R[3], R[:4], R[4:]),
        lambda c: c.bridge(R[3], R[:3], R[2:3]),
    ],
)
async def test_a_node_cannot_be_on_two_sides(shape):
    with pytest.raises(ValueError):
        shape(FakeCluster())


async def test_calls_obey_the_links():
    cluster = FakeCluster()
    cluster.partition([R[0], R[1], "alice"])
    record = make_record(mailbox="mb-links")

    alice, bob = cluster.directory("alice"), cluster.directory("bob")
    await alice.gateway(R[0]).store(record)
    with pytest.raises(RelayUnreachable):
        await bob.gateway(R[0]).store(record)
    await cluster.peers(R[0]).probe(R[1])
    with pytest.raises(RelayUnreachable):
        await cluster.peers(R[0]).probe(R[2])

    await cluster.probe_until_settled()
    status = await alice.gateway(R[0]).status()
    assert [name for name, seen in status.reachable.items() if seen] == [R[1]]


# -- what relays ask each other ------------------------------------------------


async def test_a_call_ends_by_itself_at_the_limit_of_its_operation():
    cluster = FakeCluster()
    slow = DEFAULT_RELAY_NAMES[0]
    limit = OPS[Op.STATUS].timeout_s
    started = cluster.clock.monotonic()

    cluster.faults.latency[slow] = limit - 0.1
    await cluster.directory().gateway(slow).status()
    cluster.faults.latency[slow] = 60
    with pytest.raises(RelayUnreachable):
        await cluster.directory().gateway(slow).status()

    assert cluster.clock.monotonic() - started == pytest.approx(2 * limit - 0.1)


async def test_digest_tells_equal_from_differing_and_changes_nothing():
    cluster = FakeCluster()
    here, there = cluster.stores[R[0]], cluster.stores[R[1]]
    same, other, absent = (MailboxId(name) for name in ("same", "other", "absent"))
    for store in (here, there):
        store.store(make_record(mailbox=same))
    here.store(make_record(mailbox=other, body=b"ours"))
    theirs = make_record(mailbox=other, body=b"theirs")
    there.store(theirs)
    here.store(make_record(mailbox=absent))
    cluster.prekeys[R[1]][UserId("known")] = b"bundle"

    query = DigestQuery(
        {mailbox: mailbox_digest(here.ids(mailbox)) for mailbox in here.mailboxes()},
        users=[UserId("known"), UserId("unknown")],
    )
    reply = await cluster.peers(R[0]).digest(R[1], query)

    assert reply.epoch == cluster.epochs[R[1]]
    assert reply.value.equal == {same}
    assert reply.value.differing == {other: [theirs.envelope_id], absent: []}
    assert reply.value.missing_users == {"unknown"}
    assert len(there) == 2


async def test_a_digest_answer_that_is_full_leaves_whole_mailboxes_out(monkeypatch):
    monkeypatch.setattr("linkchat.core.mailbox.MAX_LISTED_IDS", 3)
    cluster = FakeCluster()
    boxes = [MailboxId(name) for name in ("a", "b")]
    for mailbox in boxes:
        for n in range(2):
            cluster.stores[R[1]].store(make_record(mailbox=mailbox, body=bytes([n])))

    query = DigestQuery(dict.fromkeys(boxes, mailbox_digest([])))
    answer = (await cluster.peers(R[0]).digest(R[1], query)).value

    assert answer.equal == frozenset()
    assert [len(ids) for ids in answer.differing.values()] == [2]


async def test_push_answers_once_per_record_and_keeps_only_good_bundles():
    cluster = FakeCluster()
    good, dead = make_record(body=b"good"), make_record(body=b"dead", expires_at=1.0)
    bundle = new_x3dh_state().bundle
    owner, stranger = user_id_of(bundle.identity_key), UserId("d" * 64)
    encoded = encode_bundle(bundle)
    batch = PushBatch([good, dead, good], {owner: encoded, stranger: encoded})

    reply = await cluster.peers(R[0]).push(R[1], batch)

    assert reply.value == [
        StoreOutcome.STORED,
        StoreOutcome.EXPIRED,
        StoreOutcome.ALREADY_PRESENT,
    ]
    assert cluster.prekeys[R[1]] == {owner: encoded}


async def test_fetch_ids_leaves_out_what_is_gone():
    cluster = FakeCluster()
    held, other = make_record(body=b"held"), make_record(body=b"other")
    for record in (held, other):
        cluster.stores[R[1]].store(record)
    asked = [held.envelope_id, EnvelopeId("0" * 64)]

    reply = await cluster.peers(R[0]).fetch_ids(R[1], held.mailbox_id, asked)

    assert reply.value == [held]


async def test_a_batch_over_its_limit_is_refused_before_it_is_sent():
    peers = FakeCluster().peers(R[0])
    boxes = {MailboxId(str(n)): mailbox_digest([]) for n in range(DIGEST_BATCH + 1)}
    bundles = {UserId(str(n)): b"" for n in range(CHUNK_BUNDLES + 1)}
    mailbox = MailboxId("mb")
    for call in (
        peers.digest(R[1], DigestQuery(boxes)),
        peers.digest(R[1], DigestQuery({}, users=[UserId("u")] * (DIGEST_BATCH + 1))),
        peers.push(R[1], PushBatch([make_record()] * (CHUNK_RECORDS + 1))),
        peers.push(R[1], PushBatch(bundles=bundles)),
        peers.fetch_ids(R[1], mailbox, []),
        peers.fetch_ids(R[1], mailbox, [EnvelopeId("0" * 64)] * (CHUNK_RECORDS + 1)),
    ):
        with pytest.raises(ValueError):
            await call


async def test_a_syncing_relay_takes_writes_but_serves_no_mail():
    cluster = FakeCluster()
    reader = make_reader()
    mailbox = inbox(reader)
    bundle = new_x3dh_state().bundle
    user = user_id_of(bundle.identity_key)
    name: RelayName = _primary(mailbox)
    cluster.restart(name)
    gateway = cluster.directory().gateway(name)
    record = make_record(mailbox=mailbox)

    assert await gateway.store(record) is StoreOutcome.STORED
    with pytest.raises(RelaySyncing):
        await gateway.fetch(mailbox, CRED)
    eids = [record.envelope_id]
    await gateway.ack(mailbox, ack_credential(reader, mailbox, eids), eids)
    assert len(cluster.stores[name]) == 0

    with pytest.raises(RelaySyncing):  # it may still learn of it
        await gateway.get_prekeys(user)
    await gateway.publish_prekeys(user, encode_bundle(bundle))
    assert await gateway.get_prekeys(user) == encode_bundle(bundle)


# -- what runs behind it is the real thing -------------------------------------


async def test_the_cluster_runs_the_relay_that_ships(monkeypatch):
    """The cluster once had its own copy of what a relay does, so a relay that kept
    nothing passed the whole two-failure fuzz."""

    async def keep_nothing(self: RelayNode, record: Record) -> StoreOutcome:
        return StoreOutcome.STORED

    monkeypatch.setattr(RelayNode, "store", keep_nothing)
    cluster = FakeCluster()
    gateway = cluster.directory().gateway(R[0])

    await gateway.store(make_record(mailbox="mb"))

    assert await gateway.fetch(MailboxId("mb"), CRED) == []


async def test_a_relay_learns_of_a_cut_by_probing():
    cluster = FakeCluster()
    await cluster.probe_until_settled()
    cluster.isolate(R[2])
    seen_before = cluster.nodes[R[0]].view.reachable[R[2]]

    await cluster.probe_until_settled()

    assert seen_before is True
    for name in R:
        view = cluster.nodes[name].view.reachable
        reached = {peer for peer, seen in view.items() if seen} | {name}
        assert reached == cluster.reachable_from(name)
