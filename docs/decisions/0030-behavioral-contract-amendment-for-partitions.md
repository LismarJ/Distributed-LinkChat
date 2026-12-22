# ADR-0030: Amend the behavioural contract for partitions

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 · **Amends:** [`../design/behavioral-contract.md`](../design/behavioral-contract.md) §2, §4, §5, under its own §7 change control
**Inputs:** SDD [§11](../reports/Report3-Native-Software-Design-Document.md) · [ADR-0020](0020-ap-sloppy-quorum-under-partitions.md)

## Context

The contract was frozen at the phase 1 exit gate (2026-11-26), and is what the
methodology says must survive the redesign. Its §6 predicted that removing Ray
would need no change, and **that prediction held**: no operation, state or
guarantee mentions Ray. But §5 says "Partition tolerance: not promised", and
examiner statement E8 makes partitions a phase 2 requirement. The contract's
§7 requires a dated record, an ADR for any change to §4 or §5, and a statement
of whether the change was forced by removing Ray. A change forced that way is
"a finding worth reporting, not a detail".

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| The contract under partitions | "Not promised" | Amend §2/§4/§5 · keep the contract silent · write a new contract | **Amend, under §7** | The frozen contract changes |

## Decision

**Applied to the contract on 2026-12-21**, with a dated entry in its §7. Changes
1 and 2 are marked there as holding for the native implementation only, since
the same contract also measures phase 1:

1. **§4, new guarantee 8, partitions.** "During a network partition, a user
   whose client can reach at least three relays can send, and messages reach
   `sent`. A recipient on the same side receives them normally; a recipient
   on the other side receives them after the partition heals, within the
   TTL. Neither the partition nor its healing loses or duplicates a message."
2. **§4, guarantee 2.** "Any two simultaneous failures" gains "with no
   component exempt". Phase 1's head exemption does not carry over, and
   phase 2 has no head.
3. **§5.** Replace the row "Partition tolerance: not promised" with two limits:
   - "`sent` on a side of a partition with fewer than three reachable relays:
     messages stay `pending`, and may still be delivered to a recipient on
     that side."
   - "Delivery across a partition while it lasts."
4. **§2, `409`.** "No relay has this contact's prekey bundle" becomes "no
   relay this client can reach has this contact's prekey bundle".

5. **§4 guarantee 5 and §5, the metadata claim (a correction, added after the
   second review).** §5 says a relay "can link a pair over time. It cannot
   tell who they are". That has been **false since ADR-0018**: the ack
   credential carries the sender's user id in the clear, next to the signer's
   public key, whose hash is the recipient's id. The first envelopes of a
   session also carry the sender's identity key (ADR-0015).
   - Replace the sentence with: "A relay that receives an acknowledgement
     learns both user ids of that mailbox, and can link the pair's traffic
     over time. It cannot read any message."
   - In §4 guarantee 5, "Relays learn nothing" becomes "Relays learn nothing
     of the content".

   This correction is not forced by removing Ray. It is a phase 1 inaccuracy,
   like the 2026-11-28 correction of `not_delivered`.

6. **§4 guarantee 4, ordering (a correction, added while writing Report 4).**
   "Both clients display the same order for the same conversation" is true when
   both hold the same messages. After a message is permanently lost, the
   recipient releases what followed it with a gap marker, and may place it
   differently from the sender. Shown by running `core/client/ordering.py`:
   with Alice's first message lost, Alice sees `b1 a1 b2 a2 b3` and Bob sees
   `b1 b2 b3 a2`. Add: "for the messages both clients hold, unless a message
   was permanently lost, in which case the gap is marked". Not forced by
   removing Ray.

**Unchanged:** the meaning of `sent`, the four delivery states, every route,
and the relay view's states (`ready`, `syncing`, `unreachable`).

**Forced by the Ray removal?** No. It is forced by the new partition
requirement (E8). The Ray removal alone changed nothing in the contract,
which is the finding the methodology asked us to check.

## Alternatives considered

### Keep the contract silent about partitions
- **Pros:** no change to a frozen document.
- **Cons:** the contract would say "not promised" about something phase 2 is graded on, and a grader reading it alone would think partitions unsupported.
- **Why not:** the contract is what both implementations are measured against.

### Write a separate phase 2 contract
- **Pros:** the phase 1 contract stays pristine.
- **Cons:** two contracts defeat the methodology's point that *one* contract survives the redesign.
- **Why not:** that point is exactly what is graded.

## Consequences

### Positive
- The contract states phase 2's guarantee and its limits before a grader asks.
- The phase 3 comparison gains a clean row: a guarantee present in the native system and absent in the Ray one.

### Negative
- The frozen contract changes once. The change is recorded and justified, as its §7 requires.

### Risks
- The minority-side behaviour (received while the sender sees `pending`) surprises a reader. Stated explicitly in the new §5 row.

## Assumptions and open questions
- None.
