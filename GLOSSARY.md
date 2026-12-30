# LinkChat

The words of a messenger in which relays keep encrypted messages for people who are offline, and nobody keeps an archive. Use these words in documents, in the browser UI and in new code.

## People and messages

**Contact**:
Another user whom this user has added and can write to.
_Avoid_: peer (the client's code and its routes still use this name), friend

**Message**:
What a person wrote to a **Contact**, as both of them see it in their history.
_Avoid_: envelope, record, when you mean the text

**Envelope**:
A **Message** after it is encrypted and padded to one fixed size. Its content gives it its id, so it never changes. In a client, that id names the **Message**.
_Avoid_: packet, payload

**Mailbox**:
Where the **Envelopes** from one user to another wait. Each conversation has two, one per direction.
_Avoid_: queue, inbox

**Record**:
An **Envelope** together with its **Mailbox** and its expiry, in the form that relays keep and exchange. Its id covers the envelope and the expiry, so the same envelope with another expiry is another record.
_Avoid_: message, when you count what relays hold

**Copy**:
One **Record** on one **Relay**. A message on three relays has three copies.
_Avoid_: replica

**Confirmation**:
A **Relay**'s answer to a sender, or to a **Peer**, that it holds a **Copy**.
_Avoid_: acknowledgement

**Acknowledgement**:
The recipient's signed statement that a message is safe in their own history. Each **Relay** that gets it deletes its **Copy**.
_Avoid_: confirmation, read receipt

## Relays

**Relay**:
A process that keeps **Records** in memory until they are acknowledged or expire. All relays are equal.
_Avoid_: server, node

**Roster**:
The fixed list of all the **Relays**, the same for every process.
_Avoid_: membership, cluster

**Peer**:
Another **Relay**, seen from a relay. Never a person.
_Avoid_: contact

**Unreachable**:
Said of a **Relay** that does not answer the process that is asking. It may have failed, or it may be working on the other side of a partition.
_Avoid_: dead, for anything a process observes

**Epoch**:
A random number that a **Relay** picks each time it starts. A different epoch means a new, empty run of the same relay; the numbers have no order.
_Avoid_: incarnation, version

## Where a message belongs

**Preference list**:
All the **Relays** of the **Roster**, in an order that depends only on the **Mailbox**. Every process computes the same one.
_Avoid_: ranking, ring

**Primary**:
One of the first three **Relays** of a **Preference list**, reachable or not. Senders try the primaries first, and a relay that starts collects the mailboxes it is a primary of.
_Avoid_: owner, master

**Target set**:
The first three **Relays** of a **Preference list** that a process can reach now. This is where a message belongs. Two processes can see different target sets for one **Mailbox**.
_Avoid_: primaries, replica set

**Stand-in**:
A **Relay** of the **Target set** that is not a **Primary**. It is there because a primary is **Unreachable**.
_Avoid_: substitute, backup

**Extra copy**:
A **Copy** on a **Relay** outside the **Target set**. It stays until the message is acknowledged or expires.
_Avoid_: hinted record, surplus

**Repair**:
The work that brings every message back to its **Target set**, after a failure or a partition, by comparing and copying.
_Avoid_: anti-entropy (the technique that repair uses), handoff

## Delivery states

The sender's client and the recipient's client each keep a state for the same message, so it can be **Sent** for one and **Received** for the other.

**Pending**:
The sender's client has saved the message, and fewer than three **Relays** have confirmed it so far. One or two may already hold it.
_Avoid_: queued, not on the relays

**Sent**:
Three different **Relays** have confirmed that they hold the message.
_Avoid_: delivered, stored

**Not delivered**:
The message expired before three **Relays** confirmed it, and it will not be tried again. The **Contact** may still have received it, through one or two relays.
_Avoid_: lost, failed

**Received**:
The message is in the recipient's own history.
_Avoid_: delivered, read

**Held**:
Said of a **Message** in the recipient's history that is not shown yet, because an earlier one is missing. After 30 seconds it is shown anyway, with a gap marked before it.
_Avoid_: pending, which is a state of the sender
