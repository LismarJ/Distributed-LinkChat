# Review of S0: design, interface freeze, latent defects

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed.

**In short:** S0 did its job, apart from X3, which is still open. Two serious problems reach the
system through rules frozen or built on here. **An outsider can make a `sent` message disappear**
(finding 1), and **old messages can hold back new ones** (finding 2).

## Pull requests of this step

| PR | What it brought | Merge |
|---|---|---|
| [17](https://github.com/LismarJ/Distributed-LinkChat/pull/17) | Phase 2 design (documents only) | `1b5b469` |
| [18](https://github.com/LismarJ/Distributed-LinkChat/pull/18) | Interface freeze as code | `61fff1a` |
| [19](https://github.com/LismarJ/Distributed-LinkChat/pull/19) | Fixes of defects that already existed | `84cc9e3` |
| [20](https://github.com/LismarJ/Distributed-LinkChat/pull/20) | Simplified design: no tombstones, no parked calls, the skip list | `a29556f` |
| [21](https://github.com/LismarJ/Distributed-LinkChat/pull/21) | Blueprint correction (documents only) | `4e2bb32` |

## State of `main`

`ruff`, `ruff format` and `mypy` are clean. The 49 test files hold 1,683 tests. On Windows one
fails (`test_an_answer_nobody_takes_does_not_keep_its_place`, already listed as K8) and two are
skipped (no SIGTERM).

## Exit criteria

| Criterion or task | Result | Evidence |
|---|---|---|
| ADRs 0020 to 0031 accepted or rejected, owners named | Met | All twelve say accepted 2026-12-21 |
| X1, X2 and X3 each decided | **Partly** | X1 not built, X2 withdrawn, **X3 still open** (by 17 January) |
| The tag exists | Met | `phase-1-submission` at `3887ae9`, also on `origin` |
| Port, wire and addressing decisions frozen | Met, one gap | The digest bytes are no longer tested (finding 4) |
| Behavioural contract amended | Met | `behavioral-contract.md` §7 |
| Task 1: joint reading | No evidence | The blueprint still lists it as to do |
| Task 2: confirm how part 2 is submitted | Partly | The blueprint says it is still to be confirmed |

## Findings

**How we know:** "reproduced" means a script or a changed copy of the code showed it.

### Must fix

#### 1. HIGH: an outsider can make a `sent` message disappear, and every relay reports that all is well

- **Where:** `src/linkchat/core/mailbox.py`, `_take`; the digest in `core/digests.py`.
- **What happens:** a message's id is the hash of its bytes. The expiry time is not part of it, and
  a relay that already has the id answers `already_present` without looking at the expiry. Someone
  who knows the two user ids can download a message and store the same bytes elsewhere with a
  short expiry. That copy then counts as one of the three.
  - **Sender retry:** two relays hold a `pending` message, and the outsider plants a 60-second copy
    on a third. The retry marks it `sent`. The two good relays fail: `sent` 1, arrived 0.
  - **Repair:** short copies planted on the stand-ins. The primaries fail one at a time. The digests
    match, so nothing is copied and `under_replicated` stays 0. After an hour: `sent` 1, arrived 0.
    The same run without the outsider delivers it.
- **How we know:** both reproduced twice, on the fake network with real relays.
- **Fix (corrected after the review):** use two ids. `envelope_id` stays the hash of the bytes and
  names the message in the clients. A new `record_id`, over the bytes and the expiry, names the copy
  in the relays. It changes a frozen rule and the meaning of the wire, so follow freeze §10 and raise
  `WIRE_VERSION`. Fix it **together with finding 2**: one saved envelope can now get any number of
  valid record ids, and 400 of them held back a new message for more than 42 seconds.
- **What the review first advised, and why not:** one id that covers the expiry. It stops both
  attacks. But if the recipient reads a planted copy first, the message gets another id than the
  sender gave it: the next two were hidden for 30 s, with a false gap, and three copies stayed on
  the relays.
- **Smaller, incomplete fix:** keep the later expiry. Tried: the retry is safe, and repair still
  loses the message.
- **Tests:** "a copy that expires sooner does not count as one of the three" and "repair replaces a
  short-lived copy".
- **Also:** Report 4 §5.7 says that what is already `sent` still arrives when a mailbox is attacked.
  That is not true today.

#### 2. HIGH: messages already read can hold back new ones

- **Where:** `src/linkchat/core/client/receiver.py`, `_round`.
- **Which step:** the hold came with `15625e0` (PR 31, the fix of K32), so it belongs to **S6**. It
  is recorded here because it was found here.
- **What happens:** when a relay sends a full answer of 128, newer messages wait. Messages already
  read also count as something to acknowledge, so 128 of them hold back every new one, and the
  client waits a second before it asks again.
  - **No attacker:** one relay was unreachable while the recipient read. After it heals, a new
    message waits 1 s behind 128 old copies and 7 s behind 1,000.
  - **Attacker:** 128 saved envelopes stored again and again on one relay. The new message was
    `sent` and had not arrived after 25 seconds. The control took 1 second.
- **How we know:** the delays of 1 s and 7 s reproduced twice. The attack was reproduced once by the
  review agent, over TCP on one machine.
- **Fix:** ask again at once if every relay that sent a full answer also confirmed the `ack` (tried
  on a copy: 7 s becomes 0, and 82 tests pass). To bound the attack, stop holding after
  `MAX_LISTED_IDS / CHUNK_RECORDS` full answers in a row, and count copies of one message once
  (both tried later over TCP: a new message arrives in at most 2 seconds during the attack).
- **What does not work:** to stop holding when the round opened nothing new. It is one word, and it
  lost 34 of 500 messages for good in one test.
- **Tests:** "a relay that offers 1,000 read messages does not delay a new one" and "read messages
  stored again and again do not hold back a new one for ever".

### Should fix

#### 3. MEDIUM: one relay process can count as three copies

- **Where:** `src/linkchat/core/roster.py`, `Roster.__post_init__` (PR 18).
- **What happens:** only duplicate names are refused. With
  `a=10.0.0.1:7400,b=10.0.0.1:7400,c=10.0.0.1:7400`, three stores reach one process, the message
  shows as `sent` and there is one real copy.
- **How we know:** the roster is accepted (reproduced). The effect on a send was only read.
- **Fix:** raise `InvalidRoster` when an address appears twice. **Test:** that roster is refused.

#### 4. MEDIUM: nothing checks the digest bytes

- **Where:** `tests/test_digests.py`, `src/linkchat/core/digests.py`. The pinned values were removed
  by `0af88a1` (S1).
- **What happens:** the test file says the bytes are pinned, and freeze §1 says they are checked
  byte for byte. With another domain string, or without `sorted`, no test fails. Without `sorted`,
  two relays with the same mail in another order never agree.
- **How we know:** both changes tried by the review agent on 19 test files.
- **Fix:** two assertions, no production code.
  `mailbox_digest([])` is `1365bfc9ca6d910ca3306d0490680f5496055c98333c6d460daf8f9dc9ee0450`, and
  `mailbox_digest([A, B])` equals `mailbox_digest([B, A])`,
  `16951b28623227e730edb8f9b0561d828945a6021eeb5a19b4b66a36deccfd7c`.

#### 5. MEDIUM: a malformed address is accepted

- **Where:** `src/linkchat/core/roster.py`, `_parse_address` (PR 18).
- **What happens:** `c=fe80::1` becomes host `fe80:` and port 1; `c= 10.0.0.1:7400` keeps the space;
  `c=http://x:7400` is accepted. The process starts, and that relay looks unreachable for ever.
- **How we know:** reproduced.
- **Fix:** refuse spaces and `/`, unwrap `[...]`, refuse an unbracketed host with `:`. **Test:** add
  the cases to `test_a_roster_that_cannot_be_right_is_refused`.

#### 6. MEDIUM: two rules of the skip list have no test

- **Where:** `src/linkchat/core/client/receiver.py`, `_round` and `_read`.
- **What happens:** freeze §4 rules 5 and 7. If the client always asked again after a full answer,
  or never cut the list to `MAX_LISTED_IDS`, no test would fail.
- **How we know:** both changes tried by the review agent.
- **Fix:** "a full answer of read messages with a lost ack waits for the next second" and "a skip
  list over the limit is cut and not refused". Write the first with the fix of finding 2.

### Nice to have

#### 7. LOW: dead names and one false sentence in frozen files

- `core/constants.py`: `PROTOCOL_VERSION` is used nowhere. The real one is
  `contracts.WIRE_VERSION`.
- `core/ports.py`: `RelayGone` is never raised in `src`. Only the fake network and tests use it.
- `core/types.py`, docstring of `Credential`: says that `fetch` still takes the argument. It does
  not.

## Added after the review

#### 8. HIGH: junk can make a client lose messages of a long backlog

Found while comparing fixes for finding 2. It is [K33](../../KNOWN-ISSUES.md), which has the
measurements. None of the fixes above changes it.

## Checked and found correct

- **PR 19:** only accepted outcomes count as copies; the expiry limit applies to clients and not
  between relays; bundles over 512 bytes are refused; a forged copy from one relay does not hide the
  real one.
- **PR 20:** skipped ids are left out before counting to 128, and the list empties as a whole after
  20 s; the sender's limit does not apply to repair; nothing trims the table of seen messages.
- The largest message of each kind fits in a frame, and the error codes match the exceptions.

## Not checked

Docker, a real network split, TLS and Linux. The prose of pull requests 17 and 21.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 3 (one added after the review) |
| MEDIUM | 4 |
| LOW | 1 |

**Verdict:** warning. Fix 1 and 2 before the defence.
