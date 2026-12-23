# LinkChat: the architecture without Ray

**Architecture report, part 2** · P08, Mensajería segura descentralizada · Sistemas Distribuidos 2026, Universidad de La Habana
**Authors:** Jocdan Lismar López Mantecón, Lianet Soto Aguirre
**Version:** 2026-12-21

LinkChat is one-to-one messaging for people whose devices may be switched off, with no server that keeps their conversations. This report explains how it works once Ray is removed: which processes exist, what each one is responsible for, how they cooperate, and why any two of them can fail together, or the network can split, without losing a message that was reported as sent.

**Status of the implementation.** This version describes the design. The client core (cryptography, outbox, ordering, history), the relay's mailbox store and the HTTP interface already exist from part 1 and carry over with the changes noted here. The native runtime that replaces Ray is not yet implemented. Times are therefore marked as either *measured* (on the part 1 system) or *design values*.

**Companion documents.** The [software design document](Report3-Native-Software-Design-Document.md) has the full edge-case analysis and test plan. Each decision has a record with its alternatives and sources in [`../decisions/`](../decisions/), numbered 0020 to 0032 for this part.

| Section | Content |
|---|---|
| 1 | Service and guarantees |
| 2 | Architecture without Ray |
| 3 | Component profiles |
| 4 | One request, end to end |
| 5 | Two failures and recovery |
| 6 | The seventeen architectural decisions |
| 7 | Decision table |

---

## 1. Service and guarantees

### 1.1 Who the clients are

The service has clients at two levels.

**A user** is a person with a browser and one container of their own, which we call the *client container*. It holds their identity, their keys and their whole message history. There is no account and no registration. A user's id is the hash of a public key generated on first start, so holding the key proves the id. Two people become contacts by exchanging ids outside the system.

**A client process** is the program inside that container. It is the only client of the *relays*, the seven always-on processes that hold a message while its recipient is away. Relays also call one another, but as parts of the service.

### 1.2 What users can do

These operations are unchanged from part 1. They are the behavioural contract that both implementations are measured against ([full text](../design/behavioral-contract.md)). Part 2 made six amendments to it, such as adding partitions. The contract lists them with their reasons.

| Operation | Route | On success | When it cannot be done |
|---|---|---|---|
| Learn my id | `GET /api/me` | The user id | |
| Add a contact | `POST /api/contacts` | `201` | `422` not a valid id; `400` it is your own |
| List contacts | `GET /api/contacts` | The list | |
| Send a message | `POST /api/conversations/{peer}/messages` | `201`, state `pending` | `404` not a contact; `413` longer than about 3 900 bytes. Only for the first message to a contact: `409` no reachable relay has their keys, `503` no relay answered |
| Read a conversation | `GET /api/conversations/{peer}` | Messages in order, once each | `404` not a contact |
| Watch for changes | `WS /api/ws` | One event per change | The socket closes |
| Inspect the relays | `GET /api/relays` | Each relay's state and counts | Never fails because a relay is down |

The client process in turn needs seven operations from a relay: `store`, `fetch`, `ack`, `wait`, `publish_prekeys`, `get_prekeys` and `status`. No operation returns messages that were already delivered. A relay cannot be asked for history, so it cannot become the central archive the project forbids.

### 1.3 What a user observes

Every message has one delivery state.

| State | Whose copy | Meaning |
|---|---|---|
| `pending` | Sender | Saved on the sender's disk. It will be retried, across restarts, until it is `sent` or expires |
| `sent` | Sender | Three different relays have confirmed that they hold it |
| `not_delivered` | Sender | Seven days passed before three relays confirmed it |
| `received` | Recipient | It is in the recipient's own history |

`sent` is the claim the rest of this report defends. It means three confirmations from three distinct relays, collected in one attempt.

### 1.4 What the system promises

1. **Delivery to someone who is away.** A message sent while the recipient is offline reaches them when they return, within seven days.
2. **Two failures.** Once a message is `sent`, no two simultaneous failures of relay processes or relay nodes lose it. No component is exempt.
3. **No duplicates.** A message is never shown twice, whatever is retried, repeated or restarted.
4. **One order.** Two clients that hold the same messages of a conversation show them in the same order, and a reply appears after the message it answers. If that message is still missing after 30 seconds, the reply is shown with a visible gap marker, and the order corrects itself if the message arrives.
5. **Confidential content.** Relays hold fixed-size ciphertext and never have a key.
6. **Only the recipient can delete.** Emptying a mailbox needs the recipient's signature.
7. **History belongs to the users.** If every relay is wiped, both users still have their conversation.
8. **Partitions.** While the network is split, a user who can reach at least three relays can send and see `sent`. A recipient on the same side receives normally. A recipient on the other side receives after the network heals, within the seven days.

Promise 8 is new. The part 1 contract excluded partitions, and part 2 requires them. Removing Ray by itself changed nothing in the contract, which was the purpose of writing it without Ray concepts.

### 1.5 What it does not promise

- **Delivery after seven days.** "Deliver to people who are offline" and "do not become an archive" conflict, so a limit has to be chosen.
- **A read receipt.** A sender cannot tell a collected message from one that expired after being `sent`. In one rare case the opposite happens: during a split longer than seven days, a message can reach a recipient through one or two relays while the sender ends with `not_delivered`.
- **Survival of a total power loss.** Relays keep messages in memory. Losing all seven at once loses undelivered mail, though no history.
- **`sent` on a side of a partition with fewer than three relays.** Messages wait as `pending` there.
- **Hiding who talks to whom from the relays.** A deletion request names both users, and the first messages of a conversation carry the sender's public key, so relays learn who the pair is. They never learn what was said.
- **The same order after a permanent loss.** If a message never arrives, the gap marker stays, and what follows may be placed differently relative to the recipient's own messages than in the sender's view.

---

## 2. Architecture without Ray

### 2.1 Language

The methodology recommends Go for native services. LinkChat uses Python with the examiners' permission ([ADR-0019](../decisions/0019-python-for-every-phase.md)). The domain reason is the end-to-end encryption. The client core already integrates and tests maintained Python libraries for its two protocols, X3DH and the Double Ratchet, together with the storage that keeps their state consistent. Porting that code to another language was the riskier choice, because an error in it would not show in a demonstration. No framework hides a distributed mechanism. The runtime is `asyncio` over TCP, and membership, failure detection, placement, replication, retry and repair are our own code. Between processes, libraries only serialize messages (`msgpack`) and encrypt (`cryptography`, `ssl` and the two protocol libraries). Inside the client node, FastAPI serves the user's own browser and SQLite stores their data.

### 2.2 Nodes, processes and paths

A node is one container, started by its own `docker run` command.

```
   Alice's browser                                      Bob's browser
         │ HTTP, WebSocket                                    │
 ┌───────▼────────────────────┐             ┌─────────────────▼──────────┐
 │ CLIENT NODE (Alice)        │             │ CLIENT NODE (Bob)          │
 │ one process:               │             │ one process:               │
 │  · HTTP interface          │             │  the same program          │
 │  · encryption              │             │                            │
 │  · outbox and sender       │             │                            │
 │  · receiver                │             │                            │
 │ SQLite on a volume:        │             │ SQLite on a volume:        │
 │  keys, history, outbox     │             │  keys, history, outbox     │
 └───────┬────────────────────┘             └─────────────────┬──────────┘
         │                                                    │
         │   TCP: store, fetch, ack, wait,                    │
         │        publish_prekeys, get_prekeys, status        │
         │                                                    │
 ┌───────▼────────────────────────────────────────────────────▼──────────┐
 │ RELAY NODES  r0  r1  r2  r3  r4  r5  r6                               │
 │ one process each, all running the same program:                       │
 │  · server             · mailbox store and bundle store (memory only)  │
 │  · prober             · repair                     · expiry sweeper   │
 │                                                                       │
 │ every relay ◄── TCP: probe, pull, digest, push, fetch_ids ──► every   │
 │                                                               relay   │
 └───────────────────────────────────────────────────────────────────────┘
```

There are three communication paths:

1. **Browser to client process**, over HTTP and WebSocket, on the user's own machine.
2. **Client process to relays**, over our TCP protocol. A client talks to all seven relays directly. No relay forwards for another.
3. **Relay to relay**, over the same protocol, with a separate set of operations. Every relay probes every other one each second and exchanges missing data with them.

Clients never talk to each other. No relay is special: there is no head, leader, coordinator or registry. Each runs with the same configuration, so nodes can start in any order and any of them can be killed.

**What Docker does here.** It isolates the nodes and carries packets between them. It does not restart our processes, choose or discover relays, or resolve their names. Relays have fixed addresses that our own configuration lists (section 3.6). Docker Compose is not used.

### 2.3 What replaces each of Ray's responsibilities

The part 1 [middleware dependency map](../design/middleware-dependency-map.md) listed thirteen jobs Ray did for us.

| Ray's job | What takes it over | How |
|---|---|---|
| Nodes finding each other through the head | Roster (3.6) | Every process starts with the same list of relays and their addresses |
| Knowing who is alive | Prober (3.13) | Each relay probes the other six every second and trusts only what it observes itself. Detection takes about 3 s by design. With Ray, recovery from a dead node took 31 s, measured, most of it spent on detection |
| Remote calls | Transport (3.7) | One TCP connection per call, always with a timeout |
| Serialization | Transport (3.7) | A length-prefixed `msgpack` message, checked field by field on arrival |
| Finding a relay by name | Roster (3.6) | Lookup in the local list |
| Restarting a dead relay, possibly elsewhere | Repair (3.14) | Nothing restarts it. The survivors copy its share of the messages onto other relays |
| One relay per node | Deployment | One relay process per container |
| Retrying calls across a restart | Outbox (3.3) | Retry with random back-off. Every operation can safely be repeated |
| Concurrency limits inside a relay | Relay server (3.9) | One event loop, with a separate limit for each kind of work |
| Access control between nodes | TLS (3.8) | Relays prove their identity to each other and to clients with certificates |
| Dashboard and state commands | Status and logs (3.16) | Each relay reports its own state, and logs are machine-readable |
| Creating the set of relays | Relay lifecycle (3.10) | Each relay starts by itself, fetches its share from the others and begins serving |
| The head node itself | Nothing | It was the single point of failure of part 1, and no component now plays that role |

The largest change is the sixth row. In part 1, Ray kept the *relays* alive and we kept the data alive. Now nobody keeps relays alive, and the data moves to wherever relays are.

---

## 3. Component profiles

Sections 3.1 to 3.5 are the client process, 3.6 to 3.8 are used by both kinds of process, and 3.9 to 3.16 are the relay process. Section 3.17 covers two pieces outside the running system.

Four terms recur:

- A **mailbox** holds the messages from one user to another. Each conversation has two, one per direction.
- A mailbox's **preference list** is all seven relays in an order computed from the mailbox's id. Every process computes the same order.
- A mailbox's **target set** is the first three relays on its preference list that a given process can currently reach. That is where the mailbox's messages belong. A relay judges what it can reach by probing (3.13), and a client by whether its recent calls succeeded.
- A **tombstone** is the note a relay keeps in place of a deleted message, so that a late copy is recognised and refused.

### 3.1 HTTP interface

| | |
|---|---|
| Responsibility | Serve the web page and the operations in section 1.2 |
| Placement | Client process |
| Inputs and outputs | HTTP requests in; JSON and change events out |
| State owned | None |
| Dependencies | The other client components |
| Protocol | HTTP and WebSocket |

**How it decides.** It translates outcomes into answers a person can act on. The two that matter are both "you cannot send yet". `409` means that relays answered and none of them has the contact's keys, so the contact has probably never been online. `503` means that no relay answered, so trying again shortly may work.

**Why this design.** A change event says only that a conversation changed, and the browser then fetches the conversation again. A lost event therefore leaves the page briefly out of date and never wrong, so events need no delivery guarantee of their own.

**When something fails.** If the client process dies, the user restarts their container and nothing is lost, because every change was on disk before it was reported. If relays are unreachable, messages to existing conversations are still accepted as `pending`, and the relay view shows the relays as `unreachable`. Only the first message to a new contact needs a relay at once, to obtain their keys.

### 3.2 Secure channel

| | |
|---|---|
| Responsibility | Encrypt and decrypt messages, name them, and sign deletion requests |
| Placement | Client process |
| Inputs and outputs | Text and the contact's public keys in, sealed envelopes out; and the reverse |
| State owned | The user's identity key and one encryption session per contact, stored in SQLite |
| Dependencies | History store; the X3DH and Double Ratchet libraries |
| Protocol | None. Other components carry its envelopes |

**How it works.** X3DH lets Alice start an encrypted session with Bob while he is offline, using a small set of public keys that he published earlier (his *prekey bundle*). The Double Ratchet then gives every message its own key. Before encryption the text is padded, so every envelope is exactly 4 090 bytes and its size reveals nothing.

The envelope's id is the BLAKE2b hash of its bytes. This choice carries much of the distributed design: the same envelope always has the same id, so storing it twice is the same as storing it once, and nobody can attach a known id to different content without being noticed.

**How it decides.** Relays return messages in no particular order, so the second message of a session may be read before the first. The initiator therefore attaches the session's opening keys to every envelope until it has seen a reply, and any of them can open the session. If both users start a session at the same moment, both sessions are kept, and both sides send on the one started by the smaller user id.

**Why this design.** Relays must be able to store a message without being able to read it, so encryption has to happen before a message leaves the sender's machine. We adopted library implementations of the protocols because an incorrect one looks the same as a correct one in a demonstration.

**When something fails.** The session state advances with every message. It is written in the same database transaction as the message that advanced it, so a crash can never leave one without the other. An envelope that cannot be decrypted is left on the relays, is never acknowledged, and disappears when it expires.

### 3.3 Outbox and sender

| | |
|---|---|
| Responsibility | Get each outgoing message onto three relays, or report that it could not be done |
| Placement | Client process |
| Inputs and outputs | Queued envelopes in; `store` calls and state changes out |
| State owned | The outbox table: the message, its expiry time, and when to try next |
| Dependencies | History store, roster, transport |
| Protocol | `store` |

**How it decides.** The message is written to the outbox before any network call. The sender then calls `store` on the first three relays of the mailbox's preference list at once, allowing each five seconds. For each one that fails, it moves on to the next relay on the list. It stops when three different relays have confirmed, or when the list runs out.

With three confirmations the message becomes `sent` and leaves the outbox. With fewer, it stays `pending`. The copies already placed are left where they are, and the attempt is repeated after a random wait whose upper limit doubles from 0.5 s to 30 s. The randomness stops many clients from retrying in step when a relay comes back.

A relay that already has the message, or has a tombstone for it, also counts as a confirmation. In the second case the recipient has already received it. A relay that is full, or that finds the message expired, does not count.

**Why this design.** Surviving two failures needs three copies, and all three must exist *before* the user is told `sent`; with two, those could be the two that fail. We do not need a majority vote. Majorities let nodes agree on one value among competing ones, and here there is nothing to agree on, because an envelope never changes. Requiring the three *preferred* relays specifically would be simpler, but then a single dead relay would block sending for three mailboxes in seven.

**When something fails.** If the client dies during a send, the outbox row is still there and the send resumes on restart. Relays that already stored the message recognise it. If an attempt raises an unexpected error, the loop logs it and carries on after a second. If relays fail, the sender works down the list, so a failure costs time (at most one timeout per step) and not the message. A relay that just failed is skipped for three seconds so that a burst of messages does not wait for it repeatedly.

### 3.4 Receiver

| | |
|---|---|
| Responsibility | Collect incoming messages, have them decrypted and stored, then ask relays to delete them |
| Placement | Client process, one loop per contact |
| Inputs and outputs | Relay answers in; stored messages and deletion requests out |
| State owned | None that must survive |
| Dependencies | Transport, secure channel, history store |
| Protocol | `fetch`, `ack`, `wait` |

**How it decides.** One round has four steps:

1. **Ask every relay** for the mailbox, at once. A long backlog arrives in pages of up to 128 messages, each asked for with the last id of the previous page. Any copy whose bytes do not match its id is discarded, and the rest are merged by id.
2. **Commit** each new message to the local database, decrypted. Ids seen before are skipped.
3. **Acknowledge** to every relay that answered, with one signature covering all the ids, including those already seen, since an earlier acknowledgement may have been lost.
4. **Wait** on the first three reachable relays of the preference list. Each returns when something new arrives, or after 25 s.

With each `wait`, the client sends a fingerprint of the ids it expects that relay to still hold: those the relay returned, minus those just acknowledged. The relay returns immediately only if it holds something different. If a `wait` reports news and the next round finds none, the client pauses, for one second at first and up to 25. Without this, one unreadable message left on a relay would make every `wait` return at once, and the client would fetch in a tight loop. We found exactly that behaviour in the part 1 code while designing this one.

**Why this design.** Part 1 read from three relays and relied on the readers' three overlapping the writers' three. That needs both sides to agree on which relays are down, and in a partition they do not. Asking all seven removes the assumption: if any reachable relay has the message, the reader gets it. The cost is seven small requests per round, which is negligible at this scale. Beyond roughly fifteen relays we would ask only those likely to hold the mailbox.

**When something fails.** The order "commit, then acknowledge" is what makes a crash harmless. If the client dies between the two, the message is fetched again, recognised and acknowledged. A failed relay adds nothing to the merge, though a round can last up to the five-second timeout while one is unresponsive. If sender and recipient can reach different relays, a message may be stored where the recipient is not waiting, and is then found at the next round, at most 25 seconds later. An unexpected error in the loop is logged, and the loop continues after a second.

### 3.5 History store and ordering

| | |
|---|---|
| Responsibility | The permanent copy of every conversation, each message once, in a consistent order |
| Placement | Client node, SQLite on a persistent volume |
| Inputs and outputs | Decrypted messages in; the ordered conversation out |
| State owned | Identity, contacts, sessions, messages, outbox, and the ids already seen |
| Dependencies | The local disk |
| Protocol | SQL, in the same process |

**How it decides.** Duplicates are stopped by a table of seen ids: a message is stored in the same transaction that records its id, and an id already present stores nothing.

Order comes from the messages themselves. Each carries two counters, one per participant, saying how many messages from each side its author had seen when writing it, and the id of the author's previous message. A message is shown once everything it depends on has been shown. When two messages are independent, because both users wrote at the same time, the smaller id goes first. Both clients apply the same rule, so they arrive at the same order without exchanging anything.

If a dependency does not arrive, the message is held for 30 seconds and then shown with a gap marker. Should the missing message come later, it takes its proper place above.

**Why this design.** The usual objection to vector clocks is that they grow with the number of participants. A conversation here has exactly two. Ordering in the client also means relays need no agreement about order, so they can work independently on both sides of a partition. Timestamps are displayed and never used for ordering, because clocks disagree.

**When something fails.** SQLite is configured to reach the disk before a transaction reports success, so the database reopens at its last completed change. Losing the volume means losing the identity and history. That is equivalent to losing the device, and it is outside the fault model.

### 3.6 Roster and placement

| | |
|---|---|
| Responsibility | Say which relays exist, where they are, and which of them should hold a given mailbox |
| Placement | A library used in every process |
| Inputs and outputs | A mailbox id, and which relays are reachable, in; an ordered list of relays out |
| State owned | The roster: seven relay names with their addresses, read from configuration at start |
| Dependencies | None at run time |
| Protocol | None. A fingerprint of the roster is included in every call between relays |

**How it decides.** For a given mailbox, each relay gets a score: the hash of the mailbox id combined with the relay's name. Sorting by score gives the preference list. This is rendezvous hashing. The first three entries are the mailbox's *primaries*, and the first three *reachable* entries are its target set.

The preference list depends only on the mailbox and the names, so all processes compute the same one, on both sides of any partition. Only the target set depends on what a process can reach.

**Why this design.** We compared three ways of deciding who the members are:

- *Discovering relays by gossip* lets relays join at will. During a partition, though, the two sides could end up with different member lists and compute different placements, so a message could be stored where nobody looks for it.
- *Placing over the relays currently alive* has the same problem and also moves data at every brief failure.
- *A fixed list* cannot diverge. Dynamo makes the same separation: failures are temporary and handled locally, while membership changes are explicit.

The shared ranking has a second use. The proof in section 5.3 that repair never removes the last copies depends on it.

For the hash we first tried a consistent-hashing ring and measured it. With five relays, one could be the first choice for anywhere between 15.8% and 24.8% of mailboxes, against an ideal of 20%. Rendezvous hashing gave 19.6% to 20.3% with less code.

**When something fails.** The library itself cannot fail at run time. Its failure is wrong configuration: a relay with a different list would misplace messages. Relays compare roster fingerprints in every call between them and refuse any exchange with one that differs, which makes the mistake visible immediately. A client reads the fingerprint in each relay's `status` and warns the user if it differs from its own.

**Its limit.** Relays cannot be added or removed while messages are in flight. A relay started with a new list is refused by those holding the old one, so it could not collect its share. The list is changed by letting the mailboxes empty and restarting the relays. Replacing a dead relay with a new one under the same name and address is always possible.

### 3.7 Transport

| | |
|---|---|
| Responsibility | Turn "call this operation on that relay" into bytes on the network, and any problem into a clear error |
| Placement | Every process |
| Inputs and outputs | Relay name, operation, arguments and time limit in; a result or an error out |
| State owned | None. In clients, a note of which relays failed in the last 3 s |
| Dependencies | Roster, TLS |
| Protocol | Described below |

**The protocol.** One TCP connection carries one request and one response. Each message is a four-byte length followed by a `msgpack` map:

```
request    { v: 1, op: "store", id: 7, from: "client", body: { ... } }
response   { v: 1, id: 7, epoch: 9183..., ok: true,  body: "stored" }
       or  { v: 1, id: 7, epoch: 9183..., ok: false, err: "full", msg: "..." }
```

`epoch` identifies the running instance of the relay that answered (section 3.10). A message may not exceed 1 MiB, about 250 envelopes, while a mailbox may hold 1 000. Every operation that returns envelopes (`fetch`, `pull`, `fetch_ids`) therefore answers in pages of at most 128, with a marker for requesting the next, and `push` sends in groups of the same size.

A relay may be listed with two addresses, one per network, which our partition tests use. The caller then connects to both at once and keeps the first connection that succeeds. Trying them in turn would spend the whole time limit on an address that no longer exists.

| Called by | Operations |
|---|---|
| Clients | `store`, `fetch`, `ack`, `wait`, `publish_prekeys`, `get_prekeys`, `status` |
| Relays only | `probe`, `pull`, `digest`, `push`, `fetch_ids` |

**How it decides.** Very little, on purpose. A refused connection, a timeout or a broken message all become "relay unreachable". The transport does not retry or choose another relay, because those decisions depend on what the caller is doing.

"Unreachable" also means *unknown*: the relay may have done the work and failed before replying. We never try to find out. Every operation can be repeated safely, so the caller repeats it.

**Why this design.** Keeping one permanent connection per pair of processes would avoid reconnecting. After a network split, however, a permanent connection can appear healthy while nothing gets through. With a connection per call, each call discovers the truth for itself. gRPC would have provided retries, load balancing and name resolution, which are precisely the decisions this part asks us to make ourselves.

**When something fails.** There is no state to lose. Every field of an incoming message is checked before use, so a malformed one is refused with an error and cannot crash the receiver.

### 3.8 TLS

| | |
|---|---|
| Responsibility | Prove that a relay is the one it claims to be |
| Placement | Every process |
| Inputs and outputs | Certificate files in; authenticated connections out |
| State owned | In a relay, its own key and certificate; in every process, the certificate of the authority that signed them |
| Dependencies | Python's `ssl` module |
| Protocol | TLS under the transport's protocol |

**How it decides.** Between relays, both ends present a certificate, and the name on it must be in the roster. A client checks the relay's certificate against the name it meant to call. Clients present none, because relays do not need to know who is storing or fetching.

**Why this design.** Two attacks matter. An outsider who could call `push` could plant tombstones and delete mail. An outsider who could answer in a relay's place could confirm a `store` it never made, so that `sent` would be false. A password shared by all relays would stop the first and not the second, since clients cannot be given it without becoming able to act as relays.

**When something fails.** A relay with missing or invalid certificates refuses to start and counts as one failed node. The authority's private key stays on the operator's machine and is needed only to issue certificates. If the system is run without TLS, the protection is only the isolation of the Docker network, as in part 1.

### 3.9 Relay server

| | |
|---|---|
| Responsibility | Accept calls, check that they are allowed, pass them to the right component and answer |
| Placement | Relay process |
| Inputs and outputs | Requests in; responses out |
| State owned | How many calls of each kind are in progress |
| Dependencies | The other relay components |
| Protocol | The transport's |

**How it decides.** Calls fall into four classes, each with its own limit: 256 client operations, 1 000 parked `wait` calls, 16 relay-to-relay operations, and 16 status requests and probes. Probes are kept apart from repair because a relay that is busy sending copies must not look dead. A `wait` beyond the limit is refused at once, and any other call waits for a place until the caller's timeout. A thousand idle conversations waiting for mail therefore cannot stop anyone from sending, and a relay refilling from its peers cannot starve users. The relay also accepts at most 1 500 connections and closes one that sends no complete request within five seconds.

Relay-to-relay operations require a relay's certificate and a matching roster. While the relay is still collecting its share after a start, it accepts `store` and refuses `fetch` and `wait`. A stored copy is real from the first moment, but an answer of "nothing here" would be misleading.

**Why this design.** The whole relay runs in a single event loop, so no two pieces of code ever modify the same data at the same time and no locks are needed. In part 1, Ray gave each class of work its own thread and loop. A wake-up sent from one to another was silently lost, which we found only by experiment. With one loop that error cannot occur.

**When something fails.** If a handler raises an unexpected error, the caller receives an explicit failure and goes to another relay. If the loop is blocked for several seconds, other relays will consider this one unreachable, which costs some extra copying and nothing else.

### 3.10 Relay lifecycle and boot epoch

| | |
|---|---|
| Responsibility | Bring a relay from an empty start to serving, and let others notice that it restarted |
| Placement | Relay process |
| Inputs and outputs | Data from the other relays in; a filled store and a state out |
| State owned | The boot epoch, and the state `syncing` or `ready` |
| Dependencies | Transport, stores, the other relays |
| Protocol | `pull`; the epoch travels in every response |

**How it decides.** A relay keeps nothing on disk, so every start is an empty start. It picks a random number, its *boot epoch*, and asks all six others for the mailboxes of which it is a primary. It becomes `ready` when they have all answered or failed, and after five seconds in any case.

```
 start ──► syncing ──► ready
           asks the other six for its share;
           ends when all have answered or failed, or after 5 s
```

It never waits longer and never exits for lack of peers. A relay that is alone, because it started first or is cut off, must still be able to serve the users who can reach it. Whatever it could not collect arrives later through repair.

**Why this design.** The epoch solves a problem that is easy to miss. Suppose a relay is restarted within two seconds, faster than the three seconds others need to notice that it is gone. To them nothing happened, and they still count it as holding copies that vanished with its memory. Because every response carries the epoch, the first contact after the restart shows a different number. The others then discard everything they believed about that relay and refill it.

**When something fails.** If the relay dies while collecting its share, the next start begins again with a new epoch. If some peers do not answer, the others usually have the same messages, since each is stored in three places.

### 3.11 Mailbox store

| | |
|---|---|
| Responsibility | Hold envelopes until they are acknowledged or expire |
| Placement | Relay process, in memory |
| Inputs and outputs | Envelopes, acknowledgements and tombstones in; envelopes and summaries out |
| State owned | A temporary copy of undelivered ciphertext, and tombstones |
| Dependencies | The clock |
| Protocol | Called by the server and by repair |

**How it decides.** An incoming envelope is checked in this order:

1. **Is it exactly 4 090 bytes, and is the id their hash?** If not, it is refused.
2. **Is there a tombstone for it?** Then it was already delivered, and nothing is stored.
3. **Has it expired, or does a client ask for it to live longer than seven days and five minutes?** Then it is refused. The five minutes allow for clocks that differ slightly. Copies from other relays passed this limit when they were first stored, so it is not applied to them again.
4. **Is it already here?** Then nothing changes, and the answer is success.
5. **Is there room?** The limits are 1 000 envelopes per mailbox and 50 000 per relay, about 200 MB.

An acknowledgement is accepted only with the recipient's signature. Each acknowledged envelope is replaced by a tombstone that lasts seven days and five minutes, slightly longer than any envelope it might have to refuse. A tombstone is written even for an envelope this relay never had, because a late copy may still be on its way from another relay.

Tombstones are limited to 2 000 per mailbox and 100 000 per relay, and the oldest go first. Dropping one early is safe for the user: at worst an old message is offered again and the recipient's client recognises it.

**Why this design.** Keeping everything in memory, with an expiry that needs nobody's cooperation, is how the system meets the requirement of not becoming an archive. A relay that never hears an acknowledgement still forgets.

Check 1 and the tombstone limit are corrections to part 1. Without the check, an outsider could store junk under a real message's id, and the relay would then turn the real one away as already present, or could store envelopes of any size. Without the limit, a user could fill every relay's memory by acknowledging ids that never existed.

**When something fails.** The store is lost with its process, by design; the copies on other relays are what make a message durable. If a relay's clock runs fast it discards messages early, and the copies elsewhere are unaffected.

### 3.12 Bundle store

| | |
|---|---|
| Responsibility | Keep each user's public keys, so that others can write to them while they are offline |
| Placement | Relay process, in memory |
| Inputs and outputs | Bundles in and out |
| State owned | One small bundle per user, on every relay |
| Dependencies | None |
| Protocol | `publish_prekeys`, `get_prekeys`, and inside `pull`, `digest` and `push` |

**How it decides.** A bundle holds the user's identity key, a second key used to start sessions, and a signature of the second by the first. It is accepted only if the identity key hashes to the user id it claims *and* the signature is valid. The first check stops anyone from publishing their own keys as Bob's. The second stops anyone from pairing Bob's identity key, which is public, with a made-up second key. The client repeats both checks and skips a bundle that fails.

When two relays compare bundles, each keeps those it has and takes those it lacks. Valid bundles for one user cannot conflict, because only that user can produce one and their keys do not change. A relay keeps at most 10 000 bundles, of at most 512 bytes each, and refuses new users beyond that.

Part 1's relays made only the first check. A forged bundle could then have made Bob unreachable to new contacts, though not have exposed any message.

**Why this design.** Losing someone's bundle would make them unreachable to new contacts, and a bundle is tiny, so every relay keeps all of them. Messages, by contrast, go to only three relays each.

**When something fails.** A restarted relay gets its bundles back in the initial `pull`, and each online user also republishes every minute. Bundles are never deleted, so someone who stops using LinkChat remains contactable. That is a known limit; bundles contain only public keys.

### 3.13 Prober

| | |
|---|---|
| Responsibility | Know which relays this relay can reach |
| Placement | Relay process |
| Inputs and outputs | Probe answers in; a reachable or unreachable verdict per relay, and a signal on every change, out |
| State owned | For each other relay: recent successes and failures, and its last epoch |
| Dependencies | Transport |
| Protocol | `probe` |

**How it decides.** Every second it probes the other six relays at once, allowing half a second each. Three failures in a row make a relay unreachable, and two successes in a row make it reachable again. Requiring several in a row prevents one slow answer from changing where messages are kept. A new epoch is reported as a restart even if no probe failed.

Each relay keeps its own verdicts and does not share them.

**Why this design.** Part 1's documents planned to use SWIM, a well-known protocol in which nodes probe a few others and spread the results. Its benefit is that each node's work stays constant as the system grows, which is irrelevant with seven relays and 42 probes a second. Its cost appears in a partition: a rumour that a relay is dead can reach nodes for which it is alive. It also stops probing nodes it has declared dead, so it needs extra machinery to notice that a partition has healed. Direct probing answers the question we have, "can *I* reach it?", and because it never stops, it notices recovery by itself. SWIM would be the right choice for a much larger system.

**When something fails.** The verdict can be wrong, and nothing unsafe follows. Confirmations are counted from actual answers, readers ask everyone, and copies are removed only after explicit confirmation. A mistaken "unreachable" creates an unnecessary copy; a mistaken "reachable" wastes a call. This separation lets us tune the detector for speed.

### 3.14 Repair

| | |
|---|---|
| Responsibility | Keep every message on its target set: replace lost copies, merge after a partition, remove surplus copies |
| Placement | Relay process |
| Inputs and outputs | Comparisons with other relays in; copies sent, received and removed out |
| State owned | Which relays recently confirmed holding which messages |
| Dependencies | Mailbox and bundle stores, prober, roster, transport |
| Protocol | `digest`, `push`, `fetch_ids` |

This component replaces Ray's supervision, and it is where most of the correctness argument lies.

**How it copies.** Every two seconds a relay picks the next reachable relay in turn, so it visits all of them in about twelve seconds. When the prober reports a change, it immediately visits any relay that has just entered one of its target sets. In one visit from relay X to relay P:

1. X takes the mailboxes it holds something for and for which P is in the target set, and sends a hash summarising each one's contents.
2. P compares these with its own. It names the mailboxes that match, and returns its list of ids for each one that differs. Each tombstone in the list comes with its expiry, which X keeps. If X chose a new one, relays would keep renewing each other's tombstones and none would ever expire.
3. X sends P the envelopes and tombstones P lacks. It adopts any tombstones it did not know about, and requests envelopes it lacks itself if it belongs to the target set.

If the hashes match, nothing else is sent, so an idle system exchanges only summaries.

**How it removes.** After failures and partitions, some relays hold copies they no longer need to. Relay X deletes its copy of a message only when all of these hold:

- X is not in its own target set for that mailbox.
- The target set has three members.
- All three have confirmed, within the last 15 seconds, that they hold the message or its tombstone, and none has restarted since.
- The target set has not changed for 10 seconds.

A relay that can reach fewer than three others therefore never deletes a copy this way.

**Why this design.** Part 1 had two mechanisms: a restarted relay collected its share, and a substitute returned what it had kept for an absent relay. Both assumed that Ray would bring the absent relay back. Neither replaces copies lost for good, and neither merges the two sides of a partition. The single rule "messages belong on the first three reachable relays" covers all of these cases: a relay dying, returning, or reappearing after a partition simply changes the target set, and the same procedure moves copies towards it.

Merging is a union of sets. Two sides of a partition can hold *different* messages but never different *versions* of one, because an envelope's id is its content. The only conflicting situation is a message deleted on one side and present on the other, and there the tombstone always wins.

Systems such as Dynamo and Cassandra compare data with deep hash trees, since they reconcile very large key ranges on disk. We have a few thousand messages in memory, already grouped by mailbox, so one hash per mailbox is enough.

**When something fails.** An unreachable relay ends the visit normally, and the next visit tries again. If a target is full, it does not confirm, so nobody deletes their copy. If the relay running repair dies, the other holders of the same messages are doing the same work.

### 3.15 Expiry sweeper and loop supervisor

| | |
|---|---|
| Responsibility | Remove expired messages and tombstones, and keep the background tasks running |
| Placement | Relay process |
| Inputs and outputs | The clock and task errors in; removals, restarts and log events out |
| State owned | When each background task last succeeded |
| Dependencies | Mailbox store, the clock |
| Protocol | None |

**How it decides.** The sweeper runs every second and takes expired entries from a queue sorted by expiry time, so its cost does not grow with the store. The supervisor wraps every background task (prober, repair, sweeper), logs any error and runs the task again. After ten consecutive errors it ends the process.

**Why this design.** An `asyncio` task that raises an error stops silently while the rest of the program carries on. A relay whose repair had stopped would look healthy and quietly fail its duty. Ending the process turns a hidden partial failure into an ordinary one that the other relays already handle.

**When something fails.** Failing to reach another relay is not counted as an error. If it were, a long partition would make every relay end itself.

### 3.16 Status and logs

| | |
|---|---|
| Responsibility | Provide the evidence of what a relay is doing |
| Placement | Relay process |
| Inputs and outputs | Internal state in; a status answer and log lines out |
| State owned | None |
| Dependencies | All relay components |
| Protocol | `status`; one JSON object per log line |

**What it reports.** `status` gives the relay's state, epoch, roster fingerprint, which relays it can reach, its counts of messages and tombstones, when each background task last succeeded, and `under_replicated`: how many of its messages are not yet confirmed on three targets. It also gives the last epoch seen from each of the other relays. Repair has finished when every relay has noticed the failure and that number is zero on all of them. Zero alone is not enough, because just after a failure nobody has noticed it yet.

Log events have fixed names (`probe.unreachable`, `probe.epoch_changed`, `sync.done`, `ae.push`, `ae.drop` and others), so a test can check the sequence of events after a failure.

**Why this design.** A central collector would be one more component to run and to lose. Logs never contain a mailbox id: a permanent record of which mailboxes were active would undo the care taken to forget messages.

**When something fails.** It fails with its relay, and the absence of an answer is itself the information. The client's view shows such a relay as `unreachable`.

### 3.17 Outside the running system

**Fault injection.** The transport can be told, when a container starts, to drop, delay or duplicate calls between chosen pairs of processes. It is how we test slow and lossy links and one-way failures. It cannot be changed while running, because an operation that breaks links on request would be a weakness in itself. When not configured, it does nothing.

**Operator scripts.** Scripts on the host start and stop each container, issue certificates, split and rejoin the network, and run the test scenarios. No running process depends on them. Starting a dead relay again is an operator's action and only restores capacity: the messages were already copied elsewhere.

---

## 4. One request, end to end

**Alice writes "hola" to Bob, whose container is stopped. Later he starts it and reads the message.** This is the case LinkChat exists for. It is their first conversation, and Bob has been online at least once before, so relays have his public keys.

For Bob's mailbox from Alice, which we call *m*, suppose the preference list is `r4, r1, r6, r0, r2, r5, r3`. The primaries are r4, r1 and r6.

### 4.1 Alice's client accepts the message

**1. The request arrives.** The browser sends `POST /api/conversations/{bob}/messages`.
*Decision:* Bob is a contact, but there is no encrypted session with him yet, so his public keys are needed.

**2. Bob's keys are fetched.** The client sends `get_prekeys` to all relays.
*Decision:* it takes the first bundle whose identity key hashes to Bob's id and whose signature is valid. Relays need not be trusted for this.

**3. The message is sealed and saved.** The client creates the session, numbers the message (its first, having seen none of Bob's), pads and encrypts it, and computes its id.
*State change, in one database transaction:* the message as `pending`, its outbox entry, and the session. Only then does the browser receive `201`. From here on, stopping Alice's container cannot lose the message.

### 4.2 The message reaches three relays

**4. The sender calls the three primaries at once.** To r4, r1 and r6:

```
{ v: 1, op: "store", id: 7, from: "client",
  body: { mailbox_id: m, envelope_id: "5f2c...", envelope: <4090 bytes>, expires_at: <now + 7 days> } }
```

**5. Each relay checks and stores.**
*Decision:* the size is right and the id matches the bytes, there is no tombstone, the expiry is acceptable, the message is new, and there is room.
*State change:* the envelope is in the relay's memory and queued for expiry. The answer is `stored`.

**6. Three confirmations arrive.**
*Decision:* they come from three different relays, so the message is durable against two failures.
*State change:* the outbox entry is deleted and the message becomes `sent`, in one transaction. A WebSocket event tells the browser, and Alice sees the change.

**7. The relays keep watch.** Each holder regularly compares *m* with the other two. The summaries match, so nothing moves.

### 4.3 Bob returns

**8. Bob's client starts.** It publishes his keys to all relays and sends `fetch` for *m* to all seven.
Three return the envelope and four return nothing.

**9. The message is opened.**
*Decision:* the three copies have the same id and correct bytes, so they are one message. It has not been seen before. It carries the session's opening keys, and their identity key hashes to Alice's id, so it is from her. It depends on nothing earlier, so it can be shown.
*State change, in one transaction:* the message as `received`, its id as seen, and the session. Bob sees "hola".

**10. Bob's client asks for deletion.** It sends `ack` to every relay that answered, with Bob's signature over the mailbox and the id. The request also names Alice, so that a relay can check that *m* is indeed the mailbox from Alice to the signer.
*Decision at each relay:* the signature is valid and the signer is this mailbox's recipient.
*State change:* r4, r1 and r6 replace the envelope with a tombstone. The other four record a tombstone too, and will refuse any late copy.

**11. Bob's client waits for more** on r4, r1 and r6. They hold nothing it does not know about, so the calls stay open until something arrives or 25 seconds pass.

**12. The relays forget.** After seven days and five minutes the tombstones expire. Nothing about the message remains outside the two users' own devices.

---

## 5. Two failures and recovery

### 5.1 What can fail

Two of the following failing at the same moment must not lose a `sent` message, or stop any user whose own node is running from sending and receiving:

- any of the seven relay processes;
- any of the seven relay nodes;
- a background task inside a relay or a client;
- any client process or client node.

Losing a node takes every process on it. Each of our nodes runs one process, so losing a relay node and losing its process have the same effect.

The components of section 3 are not extra items on this list, because apart from their background tasks they do not fail separately. Those of the client (3.1 to 3.5, and its use of 3.6 to 3.8) fail together with the client process, except the history on disk, which survives it. Those of the relay (3.6 to 3.16) fail together with the relay process. A pair of components is therefore always one of the pairs below.

Four things are outside the model: the machine running Docker, relays that deliberately lie, the loss of a user's disk, and clocks that differ by more than five minutes. In our deployment all nodes share one machine's clock.

### 5.2 Every pair, in four groups

**Two relays** (two processes, two nodes, or one of each). These behave alike because a relay keeps nothing on disk. However it dies, its memory is gone, and if it returns it is empty with a new epoch. Which two relays they are does not matter either:

- *Nothing is lost.* A `sent` message had three copies, so at least one remains. Section 5.3 shows that repair cannot have removed the others.
- *It can be read.* The reader asks every relay, so it finds the remaining copy.
- *Sending continues.* Five relays remain and three are needed.
- *The margin is restored.* The survivors detect the loss and make new copies.

**A relay and a client.** These are independent, because neither holds state the other needs to recover.

- If the *sender* dies, the outbox resumes on restart. Any relay that already stored the message recognises it.
- If the *recipient* dies after saving a message and before acknowledging it, the message is fetched again and recognised.
- The relay's failure is the previous case with only one relay lost.

**Two clients.** Each recovers from its own disk. Messages between them wait on the relays. No other user is affected.

**A background task and anything else.** In a relay, the supervisor runs the task again, and if it keeps failing the relay ends itself, which makes the pair one of the first two groups. In a client, the outbox, the receiving loops and the publishing of keys each log the error and continue. All they need is on disk, so a pause only delays that user's messages.

### 5.3 Why repair never removes the last copies

Relays delete surplus copies on their own judgement, and their views of the network may be out of date or contradict each other. It has to be shown that they cannot, between them, delete too many.

**Claim.** Apart from acknowledgement, expiry and failures, a `sent` message never has fewer than three copies.

**Argument.**

1. A relay always considers itself reachable. If X is not in its own target set, the three relays that are must come *before* X on the preference list; otherwise X would have been chosen ahead of one of them.
2. X deletes its copy only after those three have each confirmed holding the message. So every deletion rests on confirmations from three relays ranked higher.
3. If no relay has deleted its copy, the three original copies are still there, apart from failures. Otherwise, among the relays whose most recent action was to delete their copy, take the one ranked highest, D. The three relays that D relied on all rank above it, and each held the message when it confirmed.
4. None of those three can have deleted its copy after confirming and be without it now, because it would then be a deleter ranked above D. So all three still have the message, unless they failed after confirming.

At least three copies therefore remain, minus one for each relay that failed. Two failures leave at least one. ∎

The argument never assumes that views are current or agree with each other, or that a confirmation is recent. It needs two things: that all relays rank the same way, which is why the roster is fixed, and that a confirmation is genuine, which is why ids are checked against content. A relay that restarts has failed, in this count, and its new epoch cancels what it had confirmed. It also rules out the most worrying case, two relays each deleting because the other has a copy, since each would have to rank above the other.

### 5.4 One pair traced: two of the three primaries fail during the send

This is the request of section 4. As Alice presses send, one command kills **r4's container** and **r1's process**, a node and a process, both primaries of Bob's mailbox. Bob is offline. An older message to Bob is also waiting on r4, r1 and r6.

| Time | What happens | What the users see |
|---|---|---|
| 0 s | Alice's client calls r4, r1 and r6. Only r6 confirms | `pending` |
| Within 5 s | The calls to r4 and r1 fail or time out. The client moves down the list to r0 and r2, and both confirm. Three different relays have the message | **`sent`** |
| About 3 s | The other relays have each missed three probes and mark r4 and r1 unreachable. The target set of the mailbox becomes r6, r0, r2 | The relay view shows two relays `unreachable` |
| Moments later | r6 is the only holder of the older message. Since r0 and r2 have just entered the target set, r6 contacts them at once and copies it to them. It has three copies again | Nothing |
| From here on | The system could lose two more relays without losing either message. New messages go to r6, r0 and r2 | Sending works. A message sent more than 3 s after the last failed call may again take up to 5 s, because the client tries r4 and r1 once more |

**Recovery of r1.** The operator starts r1 again. It comes up empty, with a new epoch, and collects its share from the others, including both messages. After two successful probes the others consider it reachable, and the target set becomes r1, r6, r0. Relay r2 no longer belongs to it. Once r1, r6 and r0 have all confirmed holding both messages, and ten seconds have passed without change, r2 deletes its copies. By design this takes between 10 and 25 seconds. When r4 returns, the same happens, and r0 gives up its copies in turn.

**Bob starts his client**, at any point in this sequence. It asks every relay, receives both messages from whichever hold them, and shows each one once, in order. His acknowledgement leaves tombstones on all the relays that answered. A relay that was unreachable at that moment and still holds a copy learns of the deletion through repair.

**If r1 had returned within two seconds**, the probes would not have shown it as missing. Its new epoch does. The others stop counting it as a holder of anything, and refill it.

**In short,** Alice sees the message become `sent` a few seconds later than usual. While relays are down, Bob's messages may also arrive up to five seconds late, because each round waits for every relay to answer or time out. Neither sees an error, a duplicate or a missing message.

### 5.5 Partitions

A relay that does not answer may be dead, or running on the other side of a split and accepting messages there. The two cannot be distinguished, so the design behaves correctly in either case.

| Relays a user can reach | Sending | Receiving |
|---|---|---|
| Three or more | Normal | Everything held on this side |
| One or two | Messages stay `pending`. Copies are placed on the relays available | Everything held on this side, including those messages |
| None | Messages stay `pending`. A first message to a new contact is refused with `503` | Nothing new |

Both sides keep working because availability costs us nothing in correctness: with content that never changes, the sides cannot make contradictory changes. In terms of the CAP theorem, we choose availability. What a user gives up is seeing, during the split, messages sent on the other side.

The second row can look odd. Someone on a side with two relays may *receive* a message that its sender still sees as `pending`. Both are true: it was delivered, and it is not yet safe against two failures. After the network heals, the sender's next attempt reaches relays holding tombstones for it, they count as confirmations, and it becomes `sent`.

**Healing needs no special procedure.** Probes succeed again, target sets return to normal and repair exchanges what each side lacks. Deletions made on one side reach the other as tombstones.

**Why seven relays.** With two failed, five remain. However those five split in two, one side has at least three and can keep sending. With six relays, the remaining four could split two and two, and nobody could. If the five survivors split into three groups, it is possible that none has three; all messages then wait as `pending` until some of the network heals.

### 5.6 How we verify it

**Scenarios on real containers.** Each kills or separates nodes with one command and then checks the outcome.

| Scenario | What is done |
|---|---|
| `two-nodes`, `two-processes`, `one-of-each` | Two relays killed during a burst of messages, in the three combinations the methodology names |
| `restart-fast` | A relay killed and started again before the others can notice |
| `recipient-offline`, `client-mid-send` | A client stopped before receiving, or during a burst |
| `relay-and-client` | A primary relay and the sender's client killed together during a burst; repeated with the recipient's client |
| `task-failure` | A relay's repair task made to fail repeatedly while another relay is killed |
| `unauthorized` | A container without a certificate calls `push` and tries to answer as a relay |
| `long-backlog` | 1 000 messages sent to a user who is offline, then collected |
| `minority-partition`, `symmetric-partition` | The network split 2 to 5 and 3 to 4, with a user on each side, then healed |
| `two-down-then-split` | Two relays killed, then the remaining five split 3 to 2, then healed |
| `churn-same-names` | Relays repeatedly killed and replaced while messages flow |
| `slow-and-lossy`, `duplicate-and-replay`, `overload` | Delayed, lost and repeated calls; mailboxes filled to their limit |
| `wipe-all-relays` | Every relay replaced at once; both histories must be intact |

After each one, a script checks that:

- both users' histories contain the same messages in the same order, with no duplicates;
- every message reported as `sent` was received;
- `under_replicated` returned to zero on every relay;
- after Bob's acknowledgement and one round of repair, no relay still holds the messages.

Network splits are real ones: the containers of one side are moved to a second Docker network. Each relay has a fixed address on both networks, listens on both, and the roster lists the two, so relays on the same side still find each other.

**Randomised testing.** A simulated network runs the same store, repair and client code through thousands of messages, with random pairs of failures, partitions of several shapes, one-way links and restarts. After the network heals, every `sent` message must have been delivered exactly once. Every deletion must have followed confirmations from three relays ranked above the one deleting. Each run is determined by a seed, so a failure can be replayed.

**A test of the test.** We deliberately weaken the deletion rule to require one confirmation where it needs three, and require the randomised test to fail. In part 1 the same technique proved the test capable of finding a planted error.

**Measurements.** Time to detect a failure, time to restore three copies, time to converge after a partition, and the distribution of sending times, compared with those of part 1.

### 5.7 Known limits

- **More than two failures before repair completes** can lose messages. The time to repair, a few seconds by design, is therefore the period of reduced safety, and we measure it.
- **Outsiders can use up capacity,** because storing needs no authorisation. Someone who knows two users' ids can fill the mailbox between them. Someone with more resources can fill whole relays, with invented mailboxes, bundles or connections. The limits keep relays running, nothing already `sent` is lost, and new messages wait as `pending`, but delivery is blocked until the junk expires. Requiring authorisation would mean telling relays who is sending. Deriving mailbox ids from the users' shared secret would protect a chosen conversation, since outsiders could not compute the id. Protecting whole relays needs a cost or a quota per sender. We have done neither.
- **A relay is trusted not to lie.** One that invented tombstones could delete messages. Carrying the recipient's signature along with each tombstone would prevent it.
- **A lasting one-way link failure** can make a copy move back and forth, because one relay keeps sending it to another that keeps deleting it. This wastes traffic and is visible in `status`. The proof in 5.3 still holds.

---

## 6. The seventeen architectural decisions

**Communication.** Processes exchange length-prefixed `msgpack` messages over TCP, one request per connection, always with a timeout. Browsers use HTTP and WebSocket to reach their own client process. (3.7)

**Identity.** A user is the hash of their public key. A relay is a fixed name, plus an epoch for each time it starts. A mailbox is the hash of the sender's and recipient's ids. A message is the hash of its encrypted bytes, checked by every relay and by the reader. Operations need no lasting identity: what must not be repeated is recognised by the message's id. (3.2, 3.6, 3.10)

**Discovery and bootstrap.** Every process starts with the list of relays and their addresses. A relay that is not yet running is just one that does not answer, so there is no start order and no process that must come first. (3.6)

**Membership.** Two separate notions. *Which relays exist* is the fixed roster, identical everywhere and verified with a fingerprint. *Which are reachable* is each relay's own observation and is never shared. (3.6, 3.13)

**State ownership.** The users' own nodes are authoritative for everything lasting: identity, keys, history. A message belongs to the sender's outbox until it is `sent`, and to the recipient's history once received. Relays are authoritative for nothing. They hold temporary copies, and no relay is the owner of a mailbox. (3.5, 3.11)

**Durability.** A message is acknowledged as `sent` when three relays hold it in memory. That is truthful with respect to any two failures, and it is all it claims; it does not cover losing all relays at once. On the user's side, a message is on disk before the interface answers. (1.3, 3.3)

**Replication.** Undelivered messages are kept on three relays, because that is the least that survives two failures. Tombstones are on every relay the recipient could reach, and repair brings them to the target set and to any relay still holding a copy. Public key bundles are on all seven, because they are tiny and needed to start any conversation. History and private keys are never copied anywhere. (3.12, 3.14)

**Consistency.** The histories a client may observe are these:
- Messages of a conversation appear in causal order. A reply is shown without the message it answers only when that message has been missing for 30 seconds, and the gap is marked.
- Two clients holding the same messages display the same sequence, including for messages written at the same moment.
- No message appears twice.
- A message that arrives late, or was written at the same time as others, may be inserted above ones already displayed.
- After a message is permanently lost, a gap marker is shown, and the two clients may differ in where they place what follows.

There is no guarantee of real-time order, and none across different conversations. (3.5)

**Retries.** Every operation may be repeated. Storing is recognised by the message id, deleting something already deleted succeeds, and the rest only read or merge. The relay detects duplicates by id and tombstone, and the client by its table of seen ids. The outbox, the receiver and repair all rely on this to try again after a failure; the transport never retries by itself. (3.3, 3.7)

**Failure detection.** Three missed probes in a row, about three seconds, make a relay unreachable for the relay that probed it. The effect is that new copies are made elsewhere. No message is deleted, and none is reported as `sent`, because of a suspicion. Clients rely on timeouts alone. (3.13)

**Partition policy.** Every side continues. A side with three or more relays gives full service; a smaller one receives, and holds outgoing messages as `pending`. No side has exclusive authority, because no operation needs it: adding messages cannot conflict, and a deletion carries the recipient's signature, valid wherever it is presented. (5.5)

**Recovery.** A returning relay is empty. It takes a new epoch, collects its share from the others within five seconds and starts serving. Anything missing arrives through repair. A returning client continues from its disk. (3.10)

**Reconciliation.** Relays compare a hash per mailbox in turn, and immediately when reachability changes, then exchange what differs. The result is the union of both sides with deletions applied. (3.14)

**Scheduling.** Not needed. There are no jobs to assign: each node runs one fixed process, chosen when it is started. Where a *message* goes is a calculation that any process can do alone. Ray's scheduler had only one task in part 1, putting one relay on each node, and starting one container per relay achieves the same.

**Backpressure.** These bounds keep overload from growing without limit:
- *Memory:* a fixed envelope size; limits on messages and tombstones per mailbox and per relay, and on bundles; and a maximum life for a message.
- *Concurrency:* a limit for each kind of work in a relay, and on open connections.
- *Network:* a maximum message size, and repair with one relay at a time.
- *Retries:* random waits that grow to 30 seconds.

When a mailbox is full the sender keeps the message and tries later. Overload produces delay and never loss. (3.3, 3.9, 3.11)

**Observability.** Each relay reports its state, its view of the others and how many of its messages lack three confirmed copies. Structured logs record every change of reachability, copy and deletion. (3.16)

**Security.** Trust is limited as follows:

| Who | Trusted to | Enforced by |
|---|---|---|
| Users | Read their own conversations, and delete their own incoming mail | End-to-end encryption; signed deletion requests |
| Relays | Store and forget messages, and pass on deletions | Certificates prove which relay is which. They hold no keys, so they cannot read |
| Anyone else | Store and fetch ciphertext | Ids checked against content; size and count limits |

What this does not cover is listed in sections 1.5 and 5.7.

---

## 7. Decision table

Alternatives are compared, with sources, in the linked records.

| Requirement | Ray, part 1 | Native candidates | Selected | Reason and trade-off |
|---|---|---|---|---|
| Communication | Actor calls | TCP with `msgpack` / HTTP with JSON / gRPC | TCP with `msgpack`, one request per connection ([0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) | No connection outlives a partition. Costs a handshake per call |
| Discovery | Head node | Static / registry / gossip / DHT | Static ([0021](../decisions/0021-static-relay-roster.md)) | A registry could fail, and gossip could diverge in a partition. Relays cannot join freely |
| Failure detection | Head node (31 s to recover) | SWIM / direct probing / phi accrual | Direct probing, about 3 s ([0022](../decisions/0022-all-to-all-reachability-probing.md)) | Each relay needs to know only what *it* can reach. Cost grows with the square of the number of relays |
| Placement | Hashing over 5 fixed names | Ring / rendezvous / jump hash | Rendezvous over 7 names ([0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) | Best measured balance, and one ranking for everyone |
| State | Actor memory | Local disk / primary / replicated log / CRDT | Clients on disk; relays a replicated set in memory | Messages never change, so sets merge without coordination. Relays forget on restart |
| Replication | 3 copies | Fixed owners / first reachable / majority | First three reachable ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Available with any three relays. Copies must later be moved back |
| Reading | 3 relays | 3 / 5 / all | All ([0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) | Needs no agreement between reader and writer. Seven requests per round |
| Retry | Runtime policy | Idempotency / deduplication / none | Idempotent operations and a persistent outbox | An unknown outcome is resolved by repeating |
| Failover | Restart on a spare node | Restart / election / reroute | Reroute to the next relay, then re-copy ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) | Nothing needs to come back. No leader to elect |
| Recovery | Restart, then refill | Checkpoint / refill from peers | Refill from peers, with boot epochs ([0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) | A checkpoint would be the forbidden archive |
| Reconciliation | None needed | Hash per mailbox / hash trees / full exchange | Hash per mailbox ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) | Enough for thousands of messages; trees would suit millions |
| Partition policy | Excluded | Majority side only / both sides | Both sides ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Messages cannot conflict. The other side's messages arrive after healing |
| Scheduling | Custom resource | Scheduler / none | None | No work to assign |
| Observability | Dashboard | JSON logs / tracing system | JSON logs and `status` ([0028](../decisions/0028-structured-logs-and-inspection.md)) | Nothing extra to run. No single view of all relays |
| Security | Isolated network | Shared key / TLS certificates / signed data | TLS between relays, signed deletions ([0027](../decisions/0027-mutual-tls-between-relays.md)) | Stops outsiders. Relays still trust one another |
