# LinkChat: the architecture without Ray

**Architecture report, part 2** · P08, Mensajería segura descentralizada · Sistemas Distribuidos 2026, Universidad de La Habana
**Authors:** Jocdan Lismar López Mantecón, Lianet Soto Aguirre
**Version:** 2026-12-29

LinkChat is one-to-one messaging for people whose devices may be switched off, with no server that keeps their conversations. This report explains how it works once Ray is removed: which processes exist, what each one is responsible for, how they cooperate, and why any two of them can fail together, or the network can split, without losing a message that was reported as sent.

**How to read the times.** Those marked as *measured* come from our own tests. The others are design values.

**Companion documents.** Each decision has a record with its alternatives and sources in [`../decisions/`](../decisions/), numbered 0020 to 0035 for this part. The exact messages between processes are in the [interface document](../design/phase-2-interface-freeze.md).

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

| Operation | Route | On success |
|---|---|---|
| Learn my id | `GET /api/me` | The user id |
| Add a contact | `POST /api/contacts` | `201` |
| List contacts | `GET /api/contacts` | The list |
| Send a message | `POST /api/conversations/{peer}/messages` | `201`, state `pending` |
| Read a conversation | `GET /api/conversations/{peer}` | Messages in order, once each |
| Watch for changes | `WS /api/ws` | One event per change |
| Inspect the relays | `GET /api/relays` | Each relay's state and counts |

When an operation cannot be done, the answer says why:

| On doing this | If this happens | The answer is |
|---|---|---|
| Add a contact | The id is not valid | `422` |
| Add a contact | The id is the user's own | `400` |
| Send a message | That person is not a contact | `404` |
| Send a message | The message is empty | `422` |
| Send a message | The message is longer than about 3 900 bytes | `413` |
| Send the first message to a contact | Relays answered, but none has their keys | `409` |
| Send the first message to a contact | No relay answered | `503` |
| Read a conversation | That person is not a contact | `404` |

`409` and `503` can appear only with the first message to a contact. Starting a conversation needs their public keys, and the relays keep them. Later messages do not need them any more: they are accepted as `pending` even if no relay answers.

Inspecting the relays does not fail when one is down: it appears as `unreachable`. If the connection for events is cut, the browser connects again and asks for everything once more.

The client process in turn needs six operations from a relay: `store`, `fetch`, `ack`, `publish_prekeys`, `get_prekeys` and `status`. No operation returns history. A relay cannot be asked for history, so it cannot become the central archive the project forbids.

### 1.3 What a user observes

Every message has one delivery state.

| State | Whose copy | Meaning |
|---|---|---|
| `pending` | Sender | Saved on the sender's disk. It will be retried, across restarts, until it is `sent` or expires |
| `sent` | Sender | Three different relays have confirmed that they hold it |
| `not_delivered` | Sender | Seven days passed before three relays confirmed it |
| `received` | Recipient | It is in the recipient's own history |

`sent` is the claim the rest of this report defends. It means that three distinct relays confirmed the message in one attempt. **It is not a vote:** the relays do not talk to each other to accept it. Each one answers on its own, and the client counts three answers. No consensus protocol is needed, because a message never changes and nothing competes with it.

### 1.4 What the system promises

1. **Delivery to someone who is away.** A message sent while the recipient is offline reaches them when they return, within seven days.
2. **Two failures.** Once a message is `sent`, no two simultaneous failures of relay processes or relay nodes lose it. No component is exempt.
3. **No duplicates.** A message is never shown twice, whatever is retried, repeated or restarted. The network may *deliver* it many times. Its *effect* happens once.
4. **One order.** Two clients that hold the same messages of a conversation show them in the same order, and a reply appears after the message it answers. If that message is still missing after 30 seconds, the reply is shown with a visible gap marker, and the order corrects itself if the message arrives.
5. **Confidential content.** Relays hold fixed-size ciphertext and never have a key.
6. **Only the recipient can delete.** Emptying a mailbox needs the recipient's signature.
7. **History belongs to the users.** If every relay is wiped, both users still have their conversation.
8. **Partitions.** While the network is split, a user who can reach at least three relays can send and see `sent`. A recipient on the same side receives normally. A recipient on the other side receives after the network heals, within the seven days.

Two promises change from part 1, because part 2 asks for more. Promise 8 is new: partitions used to be excluded. Promise 2 no longer has an exception: it used to leave out Ray's head node. Removing Ray, on the other hand, forced no change, because the promises say what a user sees and not how the system is built inside.

### 1.5 What it does not promise

- **Delivery after seven days.** "Deliver to people who are offline" and "do not become an archive" conflict, so a limit has to be chosen.
- **Telling the sender that a message was collected.** The sender sees `sent`, and that does not change when the recipient collects it. If the message expires before anyone collects it, it also stays `sent`.
- **That `not_delivered` always means that it did not arrive.** It means that three relays did not confirm it within seven days. If one or two had it, the recipient may have collected it from them, for example during a partition longer than seven days.
- **Survival of a total power loss.** Relays keep messages in memory. Losing all seven at once loses undelivered mail, though no history. In our deployment the seven containers share one laptop, so losing the laptop is such a loss. What we tolerate is the failure of processes and containers.
- **Immediate deletion everywhere.** When the recipient acknowledges a message, the relays they can reach delete it. One they cannot reach keeps its copy until the recipient's client reaches it again, or until it expires.
- **`sent` on a side of a partition with fewer than three relays.** Messages wait as `pending` there.
- **Hiding who talks to whom from the relays.** A deletion request names both users, and the first messages of a conversation carry the sender's public key, so relays learn who the pair is. They never learn what was said.
- **The same order after a permanent loss.** If a message never arrives, the recipient sees a gap marker. Messages that the two wrote at the same time may then be in a different order on each screen.

---

## 2. Architecture without Ray

### 2.1 Language

The methodology recommends Go for native services, and accepts another language when the problem gives a strong reason. LinkChat uses Python, and its reason is the end-to-end encryption ([ADR-0019](../decisions/0019-python-for-every-phase.md)). The client core already integrates and tests maintained Python libraries for its two protocols, X3DH and the Double Ratchet, together with the storage that keeps their state consistent. Porting that code to another language was the riskier choice, because an error in it would not show in a demonstration. No framework hides a distributed mechanism. The runtime is `asyncio` over TCP, and membership, failure detection, placement, replication, retry and repair are our own code. Between processes, libraries only serialize messages (`msgpack`) and encrypt (`cryptography`, `ssl` and the two protocol libraries). Inside the client node, FastAPI serves the user's own browser and SQLite stores their data.

### 2.2 Nodes, processes and paths

A node is one container, started by its own `docker run` command.

```mermaid
flowchart TB
    subgraph CB["Client node (Bob)"]
        BP["One process:<br/>the same program"]
        BD[("SQLite on a volume:<br/>keys, history, outbox")]
        BP --- BD
    end

    subgraph CA["Client node (Alice)"]
        AP["One process:<br/>HTTP interface, encryption,<br/>outbox, sender, receiver"]
        AD[("SQLite on a volume:<br/>keys, history, outbox")]
        AP --- AD
    end

    AB["Alice's browser"] <-->|"HTTP, WebSocket"| AP
    BB["Bob's browser"] <-->|"HTTP, WebSocket"| BP

    subgraph RN["Seven relay nodes, one process each, all running the same program"]
        R0["r0: server, prober, repair,<br/>expiry sweeper.<br/>Mailboxes and key bundles,<br/>in memory only"]
        R1["r1 to r6:<br/>the same"]
        R0 <-->|"TCP, every pair of relays:<br/>probe, pull, digest,<br/>push, fetch_ids"| R1
    end

    AP --->|"TCP, to all seven relays:<br/>store, fetch, ack, status,<br/>publish_prekeys,<br/>get_prekeys"| RN
    BP --->|"TCP, to all seven relays:<br/>the same operations"| RN
```

There are three communication paths:

1. **Browser to client process**, over HTTP and WebSocket, on the user's own machine.
2. **Client process to relays**, over our TCP protocol. A client talks to all seven relays directly, and always starts the conversation: it *pulls* its mail. No relay forwards for another.
3. **Relay to relay**, over the same protocol, with a separate set of operations. Every relay probes every other one each second and exchanges missing data with them.

Clients never talk to each other. No relay is special: there is no head, leader, coordinator or registry. Each runs with the same configuration, so nodes can start in any order and any of them can be killed. A process reads its settings once, when it starts, and a wrong one stops it with a line that names the variable. A process that does not start is easier to notice than one that runs with a value nobody meant.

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
| Restarting a dead relay, possibly elsewhere | Repair (3.14) | Nothing restarts it. The relays that are still alive copy the messages that the dead one held onto others |
| One relay per node | Deployment | One relay process per container |
| Retrying calls across a restart | Outbox (3.3) | Retry with random back-off. Every operation can safely be repeated |
| Concurrency limits inside a relay | Relay server (3.9) | One event loop and one limit on calls in progress. Over the limit, the answer is `busy` |
| Access control between nodes | TLS (3.8) | Relays prove their identity to each other and to clients with certificates |
| Dashboard and state commands | Status and logs (3.16) | Each relay reports its own state, and logs are machine-readable |
| Creating the set of relays | Relay lifecycle (3.10) | Each relay starts by itself, fetches its share from the others and begins serving |
| The head node itself | Nothing | It was the single point of failure of part 1, and no component now plays that role |

The largest change is the sixth row. In part 1, Ray kept the *relays* alive and we kept the data alive. Now nobody keeps relays alive, and the data moves to wherever relays are.

---

## 3. Component profiles

Sections 3.1 to 3.5 are the client process, 3.6 to 3.8 are used by both kinds of process, and 3.9 to 3.16 are the relay process. Section 3.17 covers two pieces outside the running system.

Three terms recur:

- A **mailbox** holds the messages from one user to another. Each conversation has two, one per direction.
- A mailbox's **preference list** is all seven relays in an order computed from the mailbox's id. Every process computes the same order.
- A mailbox's **target set** is the first three relays on its preference list that a given process can currently reach. That is where the mailbox's messages belong. A relay judges what it can reach by probing (3.13), and a client by whether its recent calls succeeded.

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

A message's id is the BLAKE2b hash of its envelope's bytes. Relays use a second id, which also covers the expiry time. Much of the distributed design rests on this: storing the same copy twice is the same as storing it once, and nobody can attach a known id to different content without being noticed. The expiry is included because anyone may store in a mailbox. Otherwise an outsider could store a real envelope again to expire in a minute, and that copy would count as one of the three.

**How it decides.** Messages need not arrive in the order they were written, so the second message of a session may be read before the first. The initiator therefore attaches the session's opening keys to every envelope until it has seen a reply, and any of them can open the session. If both users start a session at the same moment, both are kept, and both sides send on the one started by the smaller user id.

**Why this design.** Relays must store a message without being able to read it, so encryption has to happen before it leaves the sender's machine. We adopted library implementations of the protocols because an incorrect one looks the same as a correct one in a demonstration.

**When something fails.** The session state is written in the same database transaction as the message that advanced it, so a crash can never leave one without the other. An envelope that cannot be opened is never acknowledged. It stays on the relays, and the receiver keeps it out of the way of the others (3.4) until it expires.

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

A relay that already has the message also counts as a confirmation. One that is full, or that finds the message expired, does not.

**Why this design.** Surviving two failures needs three copies, and all three must exist *before* the user is told `sent`; with two, those could be the two that fail. We do not need a majority vote. Majorities let nodes agree on one value among competing ones, and an envelope never changes, so nothing competes. Requiring the three *preferred* relays would be simpler, but then a single dead relay would block sending for three mailboxes in seven.

A relay answers once the message is in its memory, before any disk. That is safe for what we claim, because losing the message would need all three to fail, and we tolerate two.

**When something fails.** If the client dies during a send, the outbox row is still there and the send resumes on restart. Relays that already stored the message recognise it. If relays fail, the sender works down the list, so a failure costs time and not the message. A relay that just failed is skipped for three seconds, so that a burst of messages does not wait for it repeatedly. After that, a separate question checks whether it is back, and no message waits for the answer.

### 3.4 Receiver

| | |
|---|---|
| Responsibility | Collect incoming messages, have them decrypted and stored, then ask relays to delete them |
| Placement | Client process, one loop per contact |
| Inputs and outputs | Relay answers in; stored messages and deletion requests out |
| State owned | In memory only: a list of the envelopes it could not open |
| Dependencies | Transport, secure channel, history store |
| Protocol | `fetch`, `ack` |

**How it decides.** Once a second it runs a round of three steps:

1. **Ask every relay** for the mailbox, at once. Each answers immediately with at most 128 messages, the oldest first. Any copy whose bytes and expiry do not match its id is discarded, and the rest are merged by id.
2. **Commit** each new message to the local database, decrypted. Ids seen before are skipped. If a relay sent a full 128, it may hold more, and all of that is newer than what it sent. So anything newer waits for the next round.
3. **Acknowledge** to every relay that answered, with one signature covering all the ids, including those already seen, since an earlier acknowledgement may have been lost.

If a relay sent a full 128, and the round brought something new or that relay took the acknowledgement, the next round starts at once. A long backlog therefore arrives without pauses, and so does a new message behind many that were already read.

**Why newer messages wait.** When a mailbox holds more than 1 000 messages, the first ones are on some relays and the later ones on others, so one round brings the beginning and the middle together. To open a message out of turn, the client must keep the key of every message it jumps over, and it keeps at most 1 000. Jumping further would throw away keys of messages that are `sent` and still on the relays, and nobody could ever open them. The wait has an end. A full mailbox takes 63 rounds to empty, so after 63 full answers in a row somebody is most likely filling the relay, and the receiver stops waiting.

**Envelopes that cannot be opened.** The receiver never acknowledges what it could not read, so such an envelope stays on the relays. Left alone, 128 of them would fill every answer and hide the good messages behind them. This is the *poison message* problem of message queues. The receiver therefore keeps a list of them and sends it with each request, and relays leave them out. Some of them may only have arrived before another that they depend on, so the list is emptied from time to time and they are all tried again. This happens when the receiver has reached the end of the mailbox, and at most every 20 seconds. Waiting for the end matters: otherwise the oldest unreadable envelopes would return before it got past the others, and the messages behind them would never arrive.

**Why this design.** Two choices matter.

*Reading from every relay.* Part 1 read from three and relied on the reader's three overlapping the writer's three. That needs both sides to agree on which relays are down, and in a partition they do not. A message is on three relays, and with two failed a reader still reaches five of the seven. Since 5 + 3 > 7, at least one of the relays it asks has the message. Beyond roughly fifteen relays we would ask only those likely to hold the mailbox.

*Asking once a second.* Part 1 parked a call on a relay until something arrived. That is up to a second faster, but calls stay open, need a limit of their own, and are woken for ever by a message that cannot be read. Asking on a timer has none of these problems. It costs seven small calls per second for each conversation of a user who is online: about 0.7 ms of processor time each, or 4.7 ms with TLS, measured in a separate test with both ends on one laptop.

**When something fails.** The order "commit, then acknowledge" is what makes a crash harmless. If the client dies between the two, the message is fetched again, recognised and acknowledged. A failed relay adds nothing to the merge, and one that goes silent delays one round by its time limit, two seconds. Later rounds already skip it (3.3). An unexpected error in the loop is logged, and the loop continues after a second.

### 3.5 History store and ordering

| | |
|---|---|
| Responsibility | The permanent copy of every conversation, each message once, in a consistent order |
| Placement | Client node, SQLite on a persistent volume |
| Inputs and outputs | Decrypted messages in; the ordered conversation out |
| State owned | Identity, contacts, sessions, messages, outbox, and the ids already seen |
| Dependencies | The local disk |
| Protocol | SQL, in the same process |

**How it decides.** Duplicates are stopped by a table of seen ids: a message is stored in the same transaction that records its id, and an id already present stores nothing. The table is never trimmed, because a relay may offer an old copy again.

Order comes from the messages themselves. Each carries two counters, one per participant, saying how many messages from each side its author had seen when writing it, and the id of the author's previous message. A message is shown once everything it depends on has been shown. When two messages are independent, because both users wrote at the same time, the smaller id goes first. Both clients apply the same rule, so they arrive at the same order without exchanging anything.

If a dependency does not arrive, the message is held for 30 seconds and then shown with a gap marker. Should the missing message come later, it takes its proper place above.

The order is one pure function of the stored messages and the time. It returns what the user sees, and also the moment at which time alone will show one more message. The client waits for that moment and tells the browser to read the conversation again. Nothing about the wait is saved: it follows from the stored messages, so a client that restarts looks once at each conversation and waits for what is left. One pass is enough for a conversation of any length. For 5 000 messages it takes 12 ms (measured).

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

**How it decides.** For a given mailbox, each relay gets a score: the hash of the mailbox id combined with the relay's name. Sorting by score gives the preference list. This is rendezvous hashing. We measured it with the five relays of part 1: each was the first choice for 19.6% to 20.3% of mailboxes, against 15.8% to 24.8% with a consistent-hashing ring. With seven relays the range is 13.8% to 14.7%, where a perfect balance is 14.3%. The first three entries are the mailbox's *primaries*, and the first three *reachable* entries are its target set.

The preference list depends only on the mailbox and the names, so all processes compute the same one, on both sides of any partition. Only the target set depends on what a process can reach. For the same reason a list never becomes out of date, so each process remembers the ones it calculated, up to 65 536. A full relay holds at most 50 000 mailboxes.

**Why this design.** We compared three ways of deciding who the members are. *Discovering relays by gossip* lets relays join at will, but in a partition the two sides could end up with different member lists and store a message where nobody looks for it. *Placing over the relays currently alive* has the same problem, and moves data at every brief failure. *A fixed list* cannot diverge. Dynamo makes the same separation: failures are temporary and handled locally, while membership changes are explicit.

**When something fails.** The library cannot fail at run time. Its failure is wrong configuration: a relay with a different list would misplace messages. Relays compare roster fingerprints in every call between them and refuse any exchange with one that differs. A client reads the fingerprint in each relay's `status` and, if it differs from its own, records it in its log.

### 3.7 Transport

| | |
|---|---|
| Responsibility | Turn "call this operation on that relay" into bytes on the network, and any problem into a clear error |
| Placement | Every process |
| Inputs and outputs | Relay name, operation, arguments and time limit in; a result or an error out |
| State owned | None. In clients, a note of the relays that did not answer, until they answer again |
| Dependencies | Roster, TLS |
| Protocol | Described below |

**The protocol.** One TCP connection carries one request and one response. Each message is a four-byte length followed by a `msgpack` map:

```
request    { v: 2, op: "store", id: 7, from: "client", body: { ... } }
response   { v: 2, id: 7, epoch: 9183..., ok: true,  body: "stored" }
       or  { v: 2, id: 7, epoch: 9183..., ok: false, err: "full", msg: "..." }
```

`epoch` identifies the running instance of the relay that answered (3.10). A message may not exceed 1 MiB, about 250 envelopes, while a mailbox may hold thousands. No message therefore carries more than 128.

A relay may be listed with two addresses, one per network, which our network-split test uses. The caller then connects to both at once and keeps the first connection that succeeds. Trying them in turn would spend the whole time limit on an address that no longer exists.

| Called by | Operations |
|---|---|
| Clients | `store`, `fetch`, `ack`, `publish_prekeys`, `get_prekeys`, `status` |
| Relays only | `probe`, `pull`, `digest`, `push`, `fetch_ids` |

**How it decides.** Very little, on purpose. A refused connection, a timeout or a broken message all become "relay unreachable". The transport does not retry or choose another relay, because those decisions depend on what the caller is doing. It is also the only place that limits how long a call can take: two seconds to read or to ask for the status, half a second for a probe, five to store. Components do not add limits of their own.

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
| Dependencies | Python's `ssl` module, and `cryptography` to check its own certificate when it starts |
| Protocol | TLS under the transport's protocol |

**How it decides.** Between relays, both ends present a certificate, and the name on it must be in the roster and be the one the caller says. A client checks the relay's certificate against the name it meant to call. Clients present none, because relays do not need to know who is storing or fetching.

A script on the operator's machine creates an authority of our own, and one key and certificate for each relay, valid for a year. A relay's container sees only its own folder, and a client's only the certificate of the authority. Programs trust that authority and no other, and speak only TLS 1.3. The name proves a relay whatever address it is reached at, so a program that takes the address of a dead relay gains nothing.

**Why this design.** Two attacks matter. An outsider who could answer in a relay's place could confirm a `store` it never made, so that `sent` would be false. An outsider who could call `push` could fill relays past the limits that apply to senders. A password shared by all relays would stop the second and not the first, since clients cannot be given it without becoming able to act as relays.

**What it costs.** Each call is a new connection, so each one pays for a handshake. *Measured* on one laptop, half of the messages reach three relays within 46 ms, against 23 ms without TLS. At rest, the nine containers use about half of one processor core, against a sixth.

**When something fails.** A relay with missing or invalid certificates refuses to start and counts as one failed node. The authority's private key stays on the operator's machine and is needed only to issue certificates. If the system is run without TLS, the protection is only the isolation of the Docker network, as in part 1.

### 3.9 Relay server

| | |
|---|---|
| Responsibility | Accept calls, check that they are allowed, pass them to the right component and answer |
| Placement | Relay process |
| Inputs and outputs | Requests in; responses out |
| State owned | How many calls are in progress |
| Dependencies | The other relay components |
| Protocol | The transport's |

**How it decides.** A relay answers at most 256 calls at once. To the next one it answers `busy` immediately, and the caller goes to another relay or tries later. It never queues, because a queue would hide the overload until every caller timed out. This is our *backpressure*.

Probes are the one exception. A relay that is only busy must not look dead, or the others would start copying its messages and add to the load. The relay also accepts at most 512 connections, and closes one that takes more than five seconds to send its request or to read its answer.

Relay-to-relay operations require a relay's certificate and a matching roster. While the relay is still collecting its share after a start, it accepts `store` and refuses `fetch`. A stored copy is real from the first moment, but an answer of "nothing here" would be misleading.

**Why this design.** The whole relay runs in a single event loop, so no two pieces of code ever modify the same data at the same time and no locks are needed. In part 1, Ray gave each class of work its own thread and loop. A wake-up sent from one to another was silently lost, which we found only by experiment. With one loop that error cannot occur.

**When something fails.** If a handler raises an unexpected error, the caller receives an explicit failure and goes to another relay. If the loop is blocked for several seconds, other relays will consider this one unreachable, which costs some extra copying and nothing else.

### 3.10 Relay lifecycle and epoch

| | |
|---|---|
| Responsibility | Bring a relay from an empty start to serving, and let others notice that it restarted |
| Placement | Relay process |
| Inputs and outputs | Data from the other relays in; a filled store and a state out |
| State owned | The epoch, and the state `syncing` or `ready` |
| Dependencies | Transport, stores, the other relays |
| Protocol | `pull`; the epoch travels in every response |

**How it decides.** A relay keeps nothing on disk, so every start is an empty start. It picks a random number, its *epoch*, that identifies this run of the relay, and asks all six others for the mailboxes of which it is a primary. It becomes `ready` when they have all answered or failed, and after five seconds in any case.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> syncing : start, empty,<br/>with a new epoch
    syncing --> ready : the other six have all<br/>answered or failed,<br/>or 5 s have passed
    ready --> [*] : the process dies, and<br/>its memory with it
```

It never waits longer and never exits for lack of peers. A relay that is alone, because it started first or is cut off, must still be able to serve the users who can reach it. Whatever it could not collect arrives later through repair.

**Why this design.** The number solves a problem that is easy to miss. Suppose a relay is restarted within two seconds, faster than the three seconds others need to notice that it is gone. To them nothing happened, and they still count it as holding copies that vanished with its memory. Because every response carries the epoch, the first contact after the restart shows a different one. The others then discard everything they believed about that relay and refill it.

**When something fails.** If the relay dies while collecting its share, the next start begins again with a new epoch. If some peers do not answer, the others usually have the same messages, since each is stored in three places.

### 3.11 Mailbox store

| | |
|---|---|
| Responsibility | Hold envelopes until they are acknowledged or expire |
| Placement | Relay process, in memory |
| Inputs and outputs | Envelopes and acknowledgements in; envelopes and summaries out |
| State owned | A temporary copy of undelivered ciphertext |
| Dependencies | The clock |
| Protocol | Called by the server and by repair |

**How it decides.** An incoming envelope is checked in this order:

1. **Is it exactly 4 090 bytes, and is the id the hash of those bytes and of the time it expires?** If not, it is refused. So a copy stored with another expiry gets another id, and cannot take the place of the real one ([0035](../decisions/0035-relays-name-a-copy-by-its-expiry-too.md)).
2. **Has it expired, or does a client ask for it to live longer than seven days and five minutes?** Then it is refused. The five minutes allow for clocks that differ slightly. Copies from other relays passed this limit when they were first stored, so it is not applied to them again.
3. **Is it already here?** Then nothing changes, and the answer is success.
4. **Is there room?** The limits are 1 000 envelopes per mailbox and 50 000 per relay, about 200 MB.

**The limit of 1 000 applies to senders and not to repair.** After a partition, the two sides of a full mailbox can hold different messages, all of them already `sent`. If the relays refused each other's copies at 1 000, some would never regain three copies. A simulation of exactly this case lost 1 000 messages of 2 000. Seven relays that each took 1 000 different messages bring 7 000 together, and stand-ins that restart can take more, so repair stops at 8 000 per mailbox, or when the whole relay is full.

**How it deletes.** An envelope leaves in two ways: the recipient acknowledges it with a valid signature, or it expires. The relay keeps no note of what it deleted. A relay that missed the acknowledgement still offers the envelope, and may copy it back to others. The recipient's client recognises it and acknowledges it again.

**What it gives to another relay.** A relay that starts asks for its share in pages of 128 envelopes. The store works out the share itself, from the placement of 3.6, and sends it in order of mailbox and id. Each page ends with the last key it sent and not with a position, so nothing is missed when envelopes are acknowledged or expire between two pages. A full relay (50 000 envelopes in 10 000 mailboxes) produces the share of another, 171 pages, in 0.09 s (measured, without a network).

**Why this design.** Keeping everything in memory, with an expiry that needs nobody's cooperation, is how the system meets the requirement of not becoming an archive. A relay that never hears an acknowledgement still forgets. Relays do not tell each other about deletions, because the client must recognise repeated messages in any case and so already does that work.

Check 1 is a correction to part 1. Without it, an outsider could store junk under a real message's id, and the relay would then turn the real one away as already present.

**When something fails.** The store is lost with its process, by design; the copies on other relays are what make a message durable. If a relay's clock runs fast it discards messages early, and the copies elsewhere are unaffected.

### 3.12 Bundle store

| | |
|---|---|
| Responsibility | Keep each user's public keys, so that others can write to them while they are offline |
| Placement | Relay process, in memory, in the same module as the mailbox store |
| Inputs and outputs | Bundles in and out |
| State owned | One small bundle per user, on every relay |
| Dependencies | None |
| Protocol | `publish_prekeys`, `get_prekeys`, and inside `pull`, `digest` and `push` |

**How it decides.** A bundle holds the user's identity key, a second key used to start sessions, and a signature of the second by the first. It is accepted only if the identity key hashes to the user id it claims *and* the signature is valid. The first check stops anyone from publishing their own keys as Bob's. The second stops anyone from pairing Bob's identity key, which is public, with a made-up second key. The client repeats both checks and skips a bundle that fails.

When two relays compare bundles, each keeps those it has and takes those it lacks. Valid bundles for one user cannot conflict, because only that user can produce one and their keys do not change. A relay keeps at most 10 000 bundles, of at most 512 bytes each, and refuses new users beyond that.

**Why this design.** Losing someone's bundle would make them unreachable to new contacts, and a bundle is tiny, so every relay keeps all of them. Messages, by contrast, go to only three relays each.

**When something fails.** A restarted relay gets its bundles back in the initial `pull`, and each online user also republishes every minute, or every second while fewer than three relays have it. Bundles are never deleted, so someone who stops using LinkChat remains contactable. That is a known limit; bundles contain only public keys.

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

**Why this design.** The usual alternative is SWIM, in which nodes probe a few others and spread the results. It keeps each node's work constant as the system grows, which does not matter with seven relays and 42 probes a second. In a partition, though, a rumour that a relay is dead can reach nodes for which it is alive. Direct probing answers the question we have, "can *I* reach it?", and because it never stops, it notices recovery by itself.

**When something fails.** The verdict is a suspicion and can be wrong, and nothing unsafe follows. Confirmations are counted from actual answers, readers ask everyone, and no copy is ever removed because of a verdict. A mistaken "unreachable" creates an unnecessary copy; a mistaken "reachable" wastes a call. This separation lets us tune the detector for speed.

### 3.14 Repair

| | |
|---|---|
| Responsibility | Keep every message on its target set: replace lost copies, and merge the two sides after a partition |
| Placement | Relay process |
| Inputs and outputs | Comparisons with other relays in; copies sent and received out |
| State owned | Which relays confirmed holding which messages, only to report progress |
| Dependencies | Mailbox and bundle stores, prober, roster, transport |
| Protocol | `digest`, `push`, `fetch_ids` |

This component replaces Ray's supervision. The technique is *anti-entropy*: relays compare what they hold in pairs, and copy what is missing.

**How it copies.** Every two seconds a relay picks the next reachable relay in turn, so it visits all of them in about twelve seconds. When the prober reports a change (a relay lost, back, or restarted), it visits all of them right away, one after another. In one visit from relay X to relay P:

1. X takes the mailboxes it holds something for and for which P is in the target set, and sends a hash summarising the ids in each one.
2. P compares these with its own. It names the mailboxes that match, and lists its ids for each one that differs.
3. X sends P the envelopes P lacks. It also requests those it lacks itself, if it belongs to the target set.

If the hashes match, no envelope is sent, so an idle system exchanges only summaries and the list of users whose keys it has. Key bundles travel in the same visit: X lists the users whose bundle it has, P names those it lacks, and X sends them.

**How it knows that it has finished.** Each relay remembers what the others confirmed, and in which run (epoch) of theirs. A message is safe when the first three reachable relays of its list hold it, counting only confirmations of their present run. `status` reports how many are not safe yet. Nothing else uses that number: a mistake in it would mislead an observer and lose nothing. It lags behind the copies. A relay that has just received one counts it after its own next visits, up to twelve seconds later.

**What it costs.** On a full relay (50 000 envelopes in 10 000 mailboxes) a visit in which nothing differs takes 50 to 110 ms of processing (measured, without a network). That is 2 to 5% of the time between two visits.

**What it never does.** It never removes a copy. After a relay returns or a partition heals, some relays hold copies that are no longer needed. They stay until the recipient acknowledges the message or it expires. That costs memory for at most seven days. In exchange, no relay ever has to judge whether a copy is surplus from a view of the network that may be out of date, and no two relays can each delete a copy because the other has one.

**Why this design.** Part 1 had two mechanisms: a restarted relay collected its share, and a stand-in returned what it had kept for an absent relay. Both assumed that Ray would bring the absent relay back. Neither replaces copies lost for good, and neither merges the two sides of a partition. The single rule "messages belong on the first three reachable relays" covers all of these cases. A relay dying, returning, or reappearing after a partition simply changes the target set, and the same procedure copies messages to it.

Merging is a union of sets. Two sides of a partition can hold *different* messages but never different *versions* of one, because an id is the hash of the content and its expiry. A copy with another expiry is simply another record. That is why relays need neither a leader nor a consensus protocol. One hash per mailbox is enough for a few thousand messages in memory. The hash trees of Dynamo and Cassandra pay off with millions.

**When something fails.** An unreachable relay ends the visit normally, and the next visit tries again. If a target is full it refuses the copy. The relay that offered it keeps its own, and offers it to the next relay on the list, until the full one takes a copy again. If the relay running repair dies, the other holders of the same messages are doing the same work.

### 3.15 Expiry sweeper and loop supervisor

| | |
|---|---|
| Responsibility | Remove expired messages, and keep the background tasks running |
| Placement | Relay process |
| Inputs and outputs | The clock and task errors in; removals, restarts and log events out |
| State owned | When each background task last finished a round |
| Dependencies | Mailbox store, the clock |
| Protocol | None |

**How it decides.** The sweeper runs every second and looks at every message the relay holds. That takes about 4 ms when the relay is full (50 000 messages, measured). A queue sorted by expiry time would be faster, but it would keep an entry for every message already acknowledged, and nothing would limit its size. The supervisor wraps every background task (prober, repair, sweeper), logs any error and runs the task again. After ten consecutive errors it ends the process.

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

**What it reports.** `status` gives the relay's state, epoch, roster fingerprint, which relays it can reach, how many messages it holds, when each background task last finished a round (for repair, a visit that got no answer counts too), and `under_replicated`: how many of its messages are not yet confirmed on three targets. It also gives the last epoch seen of each of the other relays. Repair has finished when every relay has noticed the failure and that number is zero on all of them. Zero alone is not enough, because just after a failure nobody has noticed it yet.

Log events have fixed names (`probe.unreachable`, `probe.epoch_changed`, `sync.done`, `ae.push` and others), so a test can check the sequence of events after a failure.

`status` must be cheap, because every open relay panel asks for it every two seconds and the relay answers nobody else meanwhile. A full relay, with 50 000 envelopes in 10 000 mailboxes, takes about 45 ms, nearly all of it to count the messages that are not on three relays yet (measured).

**Why this design.** A central collector would be one more component to run and to lose. Logs never contain a mailbox id: a permanent record of which mailboxes were active would undo the care taken to forget messages.

**When something fails.** It fails with its relay, and the absence of an answer is itself the information. The client's view shows such a relay as `unreachable`.

### 3.17 Outside the running system

**Fault injection.** The transport of every process reads one *fault file*, which says for each pair of processes whether calls between them are blocked, delayed, lost or repeated. It reads the file again when it changes, so a test can split the network and heal it without restarting anything. The file is mounted read-only from the host. No network operation can change it, because an operation that breaks links on request would be a weakness in itself. Without a file, it does nothing.

**Operator scripts.** Scripts on the host start and stop each container, issue certificates, split and rejoin the network, and run the test scenarios. No running process depends on them. Starting a dead relay again is an operator's action and only restores capacity: the messages were already copied elsewhere.

---

## 4. One request, end to end

**Alice writes "hola" to Bob, whose container is stopped. Later he starts it and reads the message.** This is the case LinkChat exists for. It is their first conversation, and Bob has been online at least once before, so relays have his public keys.

For Bob's mailbox from Alice, which we call *m*, suppose the preference list is `r4, r1, r6, r0, r2, r5, r3`. The primaries are r4, r1 and r6.

The numbers in the diagram are those of the steps below it.

```mermaid
sequenceDiagram
    actor A as Alice
    participant CA as Alice's client
    participant P as r4, r1, r6<br/>(the primaries)
    participant O as r0, r2, r5, r3
    participant CB as Bob's client

    Note over CB: stopped
    A->>CA: 1. "hola", for Bob
    CA->>P: 2. get_prekeys
    CA->>O: 2. get_prekeys
    P-->>CA: Bob's public keys
    O-->>CA: Bob's public keys
    Note over CA: 3. seal it and save it on disk
    CA-->>A: pending
    CA->>P: 4. store, to all three at once
    Note over P: 5. check it and keep it in memory
    P-->>CA: stored, three times
    Note over CA: 6. three relays have it
    CA-->>A: sent
    Note over P: 7. compare copies regularly
    Note over CB: 8. Bob starts his client
    CB->>P: 8. fetch
    CB->>O: 8. fetch
    P-->>CB: the envelope, three times
    O-->>CB: nothing
    Note over CB: 9. open it, save it, show it once
    CB->>P: 10. ack, signed by Bob
    CB->>O: 10. ack, signed by Bob
    Note over P: 11. the envelope is deleted
```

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
{ v: 2, op: "store", id: 7, from: "client",
  body: { mailbox_id: m, envelope_id: "5f2c...", envelope: <4090 bytes>, expires_at: <now + 7 days> } }
```

**5. Each relay checks and stores.**
*Decision:* the size is right, the id matches the bytes and the expiry, the expiry is acceptable, the message is new, and there is room.
*State change:* the envelope is in the relay's memory, with its expiry time. The answer is `stored`.

**6. Three confirmations arrive.**
*Decision:* they come from three different relays, so the message is durable against two failures.
*State change:* the outbox entry is deleted and the message becomes `sent`, in one transaction. A WebSocket event tells the browser, and Alice sees the change.

**7. The relays keep watch.** Each holder regularly compares *m* with the other two. The summaries match, so nothing moves.

### 4.3 Bob returns

**8. Bob's client starts.** It publishes his keys to all relays and sends `fetch` for *m* to all seven.
Three return the envelope and four return nothing.

**9. The message is opened.**
*Decision:* the three copies have the same id and match it, so they are one message. It has not been seen before. It carries the session's opening keys, and their identity key hashes to Alice's id, so it is from her. It depends on nothing earlier, so it can be shown.
*State change, in one transaction:* the message as `received`, its id as seen, and the session. Bob sees "hola".

**10. Bob's client asks for deletion.** It sends `ack` to every relay that answered, with Bob's signature over the mailbox and the id. The request also names Alice, so that a relay can check that *m* is indeed the mailbox from Alice to the signer.
*Decision at each relay:* the signature is valid and the signer is this mailbox's recipient.
*State change:* r4, r1 and r6 delete the envelope. The other four have nothing to delete, and answer that all is well.

**11. Nothing remains.** The relays keep no note that the message existed. It is now only on the two users' own devices. Bob's client asks again a second later, and finds the mailbox empty.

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

A failed process stops. It does not continue with wrong behaviour, and what was in its memory is gone.

Four things are outside the model: the machine running Docker, relays that deliberately lie, the loss of a user's disk, and clocks that differ by more than five minutes. The first deserves a plain statement. Our seven containers run on one laptop, so they are independent when a process or a container dies, and not when the laptop does. On seven machines the same design would tolerate the loss of any two.

### 5.2 Every pair, in four groups

**Two relays** (two processes, two nodes, or one of each). These behave alike because a relay keeps nothing on disk. However it dies, its memory is gone, and if it returns it is empty, with a new epoch. Which two they are does not matter either:

- *Nothing is lost.* A `sent` message had three copies, so at least one remains (5.3).
- *It can be read.* The reader asks every relay.
- *Sending continues.* Five relays remain and three are needed.
- *The margin is restored.* The survivors detect the loss and make new copies.

**A relay and a client.** These are independent, because neither holds state the other needs to recover. If the *sender* dies, the outbox resumes on restart. If the *recipient* dies after saving a message and before acknowledging it, the message is fetched again and recognised. The relay's failure is the previous case with only one relay lost.

**Two clients.** Each recovers from its own disk. Messages between them wait on the relays.

**A background task and anything else.** In a relay, the supervisor runs the task again, and if it keeps failing the relay ends itself, which makes the pair one of the first two groups. In a client, each loop logs the error and continues. All it needs is on disk, so a pause only delays that user's messages.

### 5.3 Why a `sent` message survives

1. When a message becomes `sent`, three different relays hold it.
2. A copy disappears in only three ways: the recipient acknowledges it, it expires, or its relay fails. The recipient acknowledges only what is already on their own disk, and expiry is the seven-day limit we state. Only failures are left.
3. Two failures remove at most two of the three copies. The reader asks every relay, so it finds the one that remains.
4. Repair then copies it until three relays hold it again. From that moment the system can lose two more.

This argument does not depend on what any relay believes about the others. A relay with a wrong or outdated view of the network can make an unnecessary copy, and it cannot remove a necessary one. It does depend on a confirmation being genuine, which is why ids are checked against content and relays prove who they are. The limit is also visible in it: a third failure before step 4 completes can lose a message.

### 5.4 One pair traced: two of the three primaries fail during the send

This is the request of section 4. As Alice presses send, one command kills **r4's container** and **r1's process**, a node and a process, both primaries of Bob's mailbox. Bob is offline. An older message to Bob is also waiting on r4, r1 and r6.

| Time | What happens | What the users see |
|---|---|---|
| 0 s | Alice's client calls r4, r1 and r6. Only r6 confirms | `pending` |
| Within 5 s | The calls to r4 and r1 fail or time out. The client moves down the list to r0 and r2, and both confirm. Three different relays have the message | **`sent`** |
| About 3 s | The other relays have each missed three probes and mark r4 and r1 unreachable. The target set of the mailbox becomes r6, r0, r2 | The relay view shows two relays `unreachable` |
| Moments later | r6 is the only holder of the older message. Its prober has just reported a change, so r6 visits every relay it can reach right away, and copies it to r0 and r2. It has three copies again | Nothing |
| From here on | The system could lose two more relays without losing either message. New messages go to r6, r0 and r2 | Sending works as before. Every few seconds the client asks r4 and r1 whether they are back, and no message waits for the answer |

**Recovery of r1.** The operator starts r1 again. It comes up empty, with a new epoch, and collects its share from the others, including both messages. After two successful probes the others consider it reachable, and the target set becomes r1, r6, r0. Relay r2 no longer belongs to it and keeps its copies, so each message is now on four relays. When r4 returns, on five.

**Bob starts his client**, at any point in this sequence. It asks every relay, receives both messages from whichever hold them, and shows each one once, in order. His acknowledgement deletes them on all the relays that answered. Suppose one relay was unreachable at that moment and still has a copy. When it is back, Bob's client asks it like any other, finds the message, recognises it and acknowledges it again. Bob sees nothing.

**If r1 had returned within two seconds**, the probes would not have shown it as missing. Its new epoch does. The others stop counting it as a holder of anything, and refill it.

**In short,** Alice sees `sent` a few seconds later than usual. Bob's messages may also arrive up to two seconds later, once: the round in which a relay goes silent waits for it to time out, and the next ones already skip it. Neither sees an error, a duplicate or a missing message.

### 5.5 Partitions

A relay that does not answer may be dead, or running on the other side of a split and accepting messages there. The two cannot be distinguished, so the design behaves correctly in either case.

| Relays a user can reach | Sending | Receiving |
|---|---|---|
| Three or more | Normal | Everything held on this side |
| One or two | Messages stay `pending`. Copies are placed on the relays available | Everything held on this side, including those messages |
| None | Messages stay `pending`. A first message to a new contact is refused with `503` | Nothing new |

In terms of the CAP theorem, we choose availability. It costs nothing in correctness here: with content that never changes, the sides cannot contradict each other. What a user gives up is seeing, during the split, messages sent on the other side.

On a side with two relays, someone may *receive* a message that its sender still sees as `pending`. Both are true: it was delivered, and it is not yet safe against two failures. After the network heals, the sender's next attempt places it on three relays and it becomes `sent`. The recipient's client recognises it and has it deleted again.

**Healing needs no special procedure.** Probes succeed again, target sets return to normal and repair exchanges what each side lacks. A message that was read and deleted on one side may still be held on the other. It is then offered to its recipient once more, recognised, and deleted.

**Why seven relays.** With two failed, five remain. However those five split in two, one side has at least three and can keep sending. With six relays, the remaining four could split two and two, and nobody could. If the five survivors split into three groups, it is possible that none has three; all messages then wait as `pending` until some of the network heals.

### 5.6 How we verify it

**Scenarios on real containers.** Almost all of them kill or separate nodes with a command, and all of them check the outcome afterwards.

| Scenario | What is done |
|---|---|
| `baseline` | Nothing is broken: ten messages each way |
| `two-nodes`, `two-processes`, `one-of-each` | Two relays killed during a burst of messages, in the three combinations the methodology names |
| `send-while-down` | Two relays killed, and then both users write. Each gets the other's messages while the two are still dead |
| `restart-fast` | A relay killed and started again before the others can notice |
| `recipient-offline`, `client-mid-send` | A client stopped before receiving, or during a burst |
| `relay-and-client` | A primary relay and the sender's client killed together during a burst; repeated with the recipient's client |
| `task-failure` | A relay's repair task made to fail repeatedly while another relay is killed |
| `unauthorized` | A stranger calls `pull` and `push` as if it were a relay, with no certificate and with a forged one. Then it answers at the address of a dead relay |
| `long-backlog` | 1 000 messages sent to a user who is offline, then collected with two of their relays dead |
| `two-and-then-two` | Two relays killed; the others repair; two more killed. The three that took the messages are then dead |
| `minority-partition`, `symmetric-partition` | The network split 2 to 5 and 3 to 4, with a user on each side, then healed |
| `heal-and-reconcile` | Messages sent on a side with only one of their three relays. After the heal, the other two must get them by themselves |
| `two-down-then-split` | Two relays killed, then the remaining five split 3 to 2, then healed |
| `churn-same-names` | Relays repeatedly killed and replaced while messages flow |
| `slow-and-lossy`, `duplicate-and-replay`, `overload` | Delayed, lost and repeated calls, and old messages stored again by a stranger; 3 100 messages for one user, more than all the relays accept |
| `mailbox-spam` | A stranger fills a mailbox with junk on every relay. Messages wait, and arrive when the junk expires |
| `wipe-all-relays` | Every relay replaced at once; both histories must be intact |

After each one, a script checks that:

- both users' histories contain the same messages in the same order, with no duplicates;
- every message reported as `sent` was received;
- `under_replicated` returned to zero on every relay;
- once Bob has been online for one full round of repair, no relay still holds the messages.

**How the network is split.** In `symmetric-partition` and `heal-and-reconcile` the split is a real one: the containers of one side are moved to a second Docker network. Each relay has a fixed address on both networks, listens on both, and the roster lists the two, so relays on the same side still find each other. The other partition scenarios block links with the fault file (3.17), and the report of each run says so. It also records which pairs could talk, taken from what each relay said it could reach.

**Randomised testing.** Seven real relays and two real clients run in one process. The network and the clock are simulated, and the test decides when each relay probes and when it repairs. The clients exchange thousands of messages, with random pairs of failures, partitions of several shapes, one-way links and restarts. After the network heals, every `sent` message must have been shown exactly once, and every message that nobody has read must be on three relays. Each run is determined by a seed, which also gives the keys, so a failure can be replayed.

**A test of the test.** We deliberately make repair stop at two copies where it needs three, and require the randomised test to fail. It does, in 37 of its 48 runs. If the test is not allowed to count copies, 9 still fail because a `sent` message is really gone: the test destroys two holders of the scarcest message as soon as the relays report that repair has finished. If the senders' limit is applied to repair, 47 of 48 fail. In part 1 the same technique proved the test capable of finding a planted error. It also found a weakness in the tests of part 2. They used a simplified copy of the relay, so a real relay that kept nothing passed all of them. Now they run the real relay, and the same planted error makes every one of the 41 tests with random failures fail.

**What we will measure in part 3.** Time to detect a failure, time to restore three copies, time to converge after a partition, and the distribution of sending times, compared with those of part 1.

### 5.7 Known limits

- **More than two failures before repair completes** can lose messages. The time to repair, a few seconds by design, is therefore the period of reduced safety, and we will measure it.
- **Outsiders can use up capacity,** because storing needs no authorisation. Someone who knows two users' ids can fill the mailbox between them. Someone with more resources can fill whole relays, or keep all 256 places of a relay busy with slow calls. The limits keep relays running. When a mailbox is full of junk, what is already `sent` still arrives, because the receiver skips the junk (one case remains, with more than 1 000 messages waiting and somebody who refills a relay without pause: [KNOWN-ISSUES](../KNOWN-ISSUES.md), K52), and new messages wait as `pending` until it expires. While relays are kept busy, both wait. Requiring authorisation would mean telling relays who is sending. Deriving mailbox ids from the users' shared secret would protect a chosen conversation, since outsiders could not compute the id. Protecting whole relays needs a cost or a quota per sender. We have done neither.
- **A relay is trusted to keep what it confirms.** One that lied could confirm a message and discard it. It could not delete the copies of others, because only the recipient's signature does that.
- **Extra copies use memory** until the message is acknowledged or expires. In the worst case a message is on all seven relays for seven days.
- **A relay that only answers `busy` keeps its place during repair.** One that is full is replaced, but one that stays overloaded is not. Until it answers, its messages have one copy less, and `under_replicated` shows it.
- **Only two partition scenarios use a real network split.** In the others our own transport refuses to make the call. That tests how the system reacts to a split, and not how Docker's network behaves during one.

---

## 6. The seventeen architectural decisions

**Communication.** Length-prefixed `msgpack` messages over TCP, one request per connection, always with a timeout. Browsers use HTTP and WebSocket to reach their own client process. (3.7)

**Identity.** A user is the hash of their public key. A relay is a fixed name, plus an epoch, a new random number each time it starts. A mailbox is the hash of the sender's and recipient's ids. A message is the hash of its encrypted bytes. Its copies on the relays are named by the hash of those bytes and their expiry, checked by every relay and by the reader. Operations need no lasting identity, because what must not be repeated is recognised by the message's id. (3.2, 3.6, 3.10)

**Discovery and bootstrap.** Every process starts with the list of relays and their addresses. A relay that is not yet running is just one that does not answer, so there is no start order. (3.6)

**Membership.** *Which relays exist* is the fixed roster, identical everywhere and verified with a fingerprint. *Which are reachable* is each relay's own observation and is never shared. (3.6, 3.13)

**State ownership.** The users' own nodes are authoritative for everything lasting: identity, keys, history. A message belongs to the sender's outbox until it is `sent`, and to the recipient's history once received. Relays hold temporary copies and are authoritative for nothing. (3.5, 3.11)

**Durability.** A message is acknowledged as `sent` when three relays hold it in memory. That is truthful for any two failures, and does not cover losing all relays at once. On the user's side, a message is on disk before the interface answers. (1.3, 3.3)

**Replication.** Undelivered messages are kept on three relays, the least that survives two failures. After failures there may be more copies, which stay until the message is acknowledged or expires. Public key bundles are on all seven, because they are tiny and needed to start any conversation. History and private keys are never copied anywhere. (3.12, 3.14)

**Consistency.** The histories a client may observe are these:
- Messages of a conversation appear in causal order. A reply is shown without the message it answers only when that message has been missing for 30 seconds, and the gap is marked.
- Two clients holding the same messages display the same sequence, including for messages written at the same moment.
- No message appears twice.
- A message that arrives late, or was written at the same time as others, may be inserted above ones already displayed.
- After a message is permanently lost, a gap marker is shown, and the two clients may differ in where they place what follows.

There is no guarantee of real-time order, and none across different conversations. (3.5)

**Retries.** Every operation may be repeated. Storing is recognised by the message id, deleting something already deleted succeeds, and the rest only read or merge. The relay detects duplicates by id. The client does so with its table of seen ids, which is on disk and is what guarantees that a message takes effect once. The outbox, the receiver and repair all rely on this to try again after a failure; the transport never retries by itself. (3.3, 3.7)

**Failure detection.** Three missed probes in a row, about three seconds, make a relay *suspected* by the relay that probed it. The only effect is that new copies are made elsewhere. No message is deleted, and none is reported as `sent`, because of a suspicion. Clients rely on timeouts alone. (3.13)

**Partition policy.** Every side continues. A side with three or more relays gives full service; a smaller one receives, and holds outgoing messages as `pending`. No side has exclusive authority, because no operation needs it: adding messages cannot conflict, and a deletion that did not reach the other side is simply repeated after the network heals. (5.5)

**Recovery.** A returning relay is empty. It collects its share from the others within five seconds and starts serving. Anything missing arrives through repair. A returning client continues from its disk. (3.10)

**Reconciliation.** Relays compare a hash per mailbox in turn, and immediately when reachability changes, then exchange what differs. The result is the union of both sides. Messages already read are deleted again by their recipient. (3.14)

**Scheduling.** Not needed. There are no jobs to assign: each node runs one fixed process, chosen when it is started. Where a *message* goes is a calculation that any process can do alone. Ray's scheduler had only one task in part 1, putting one relay on each node, and starting one container per relay achieves the same.

**Backpressure.** These bounds keep overload from growing without limit:
- *Memory:* a fixed envelope size; limits on messages per mailbox and per relay, and on bundles; and a maximum life for a message.
- *Concurrency:* 256 calls at once in a relay, which answers `busy` to the next, and a limit on open connections.
- *Network:* a maximum message size, at most 128 envelopes in a call, and repair with one relay at a time.
- *Retries:* random waits that grow to 30 seconds.

When a mailbox is full the sender keeps the message and tries later. Overload delays the sender. A full relay gives up its place during repair, so copies stay missing only if no other relay has room (5.7). (3.3, 3.9, 3.11)

**Observability.** Each relay reports its state, its view of the others and how many of its messages lack three confirmed copies. Structured logs record every change of reachability and how many copies each visit makes. (3.16)

**Security.** Trust is limited as follows:

| Who | Trusted to | Enforced by |
|---|---|---|
| Users | Read their own conversations, and delete their own incoming mail | End-to-end encryption; signed deletion requests |
| Relays | Keep the messages they confirm, and copy them to each other | Certificates prove which relay is which. They hold no keys, so they cannot read, and they cannot delete another relay's copies |
| Anyone else | Store and fetch ciphertext | Ids checked against content; size and count limits |

Sections 1.5 and 5.7 list what this does not cover.

---

## 7. Decision table

The *reason* is why we chose it, and the *cost* is what we lose in exchange. Alternatives are compared, with sources, in the linked records.

| Requirement | Ray, part 1 | Native candidates | Selected | Reason | Cost |
|---|---|---|---|---|---|
| Communication | Actor calls | TCP with `msgpack` / HTTP with JSON / gRPC | TCP with `msgpack`, one request per connection ([0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) | Each call opens its own connection, so a partition leaves none hanging | A connection handshake on every call |
| Discovery | Head node | Static / registry / gossip / DHT | Static ([0021](../decisions/0021-static-relay-roster.md)) | A registry could fail, and with gossip the two sides of a partition could end with different lists | Relays cannot be added while the system runs |
| Failure detection | Head node (31 s to recover) | SWIM / direct probing / phi accrual | Direct probing, about 3 s ([0022](../decisions/0022-all-to-all-reachability-probing.md)) | Each relay needs to know only what *it* can reach | The number of probes grows with the square of the number of relays |
| Placement | Hashing over 5 fixed names | Ring / rendezvous / jump hash | Rendezvous over 7 names ([0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) | Better balanced than the ring (measured), and every process computes the same order. Jump hash chooses a single relay, and here several are needed, in order | All seven relays must be scored for each mailbox, though the result is remembered |
| State | Actor memory | Local disk / primary / replicated log / CRDT | Clients on disk; relays a replicated set in memory | Messages never change, so sets merge without coordination | A relay forgets everything when it restarts. If the three that hold a message fail at once, it is lost |
| Replication | 3 copies | Fixed owners / first reachable / majority | First three reachable ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Sending works while any three relays can be reached | After a failure, extra copies remain |
| Reading | 3 relays | 3 / 5 / all | All ([0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) | The reader does not need to know where the writer stored | Seven requests per round in each conversation, and the same message is downloaded about three times |
| Receiving | Parked call | Parked call / relay pushes / pull on a timer | Pull, once a second ([0033](../decisions/0033-simplify-the-phase-2-design.md)) | No call stays open | Up to a second of delay, and it asks even when there is nothing |
| Deletion | Signed `ack`, and tombstones | Tombstones copied between relays / signed `ack` only | Signed `ack` only ([0033](../decisions/0033-simplify-the-phase-2-design.md)) | Relays do not have to agree on anything | A copy that missed the `ack` is offered again, and the client recognises it |
| Surplus copies | Returned to their owner | Remove after three confirmations / keep | Keep ([0033](../decisions/0033-simplify-the-phase-2-design.md)) | No relay can delete the last copy by mistake | They use memory until the message is acknowledged or expires |
| Overload | Ray concurrency groups | One limit per kind of call / one limit | One limit, answering `busy` ([0033](../decisions/0033-simplify-the-phase-2-design.md)) | One number to explain | One kind of call can crowd out another. Probes are spared, because they do not count towards the limit |
| Retry | Runtime policy | Idempotency / deduplication / none | Idempotent operations and a persistent outbox | If it is not known whether a call worked, repeating it is safe | Repeats must be recognised: the client keeps the ids it has seen on disk, and never deletes them |
| Failover | Restart on a spare node | Restart / election / reroute | Reroute to the next relay, then re-copy ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) | Nothing needs to come back, and there is no leader to elect | Sending takes a few seconds longer while the failure is noticed, and what was lost must be copied again |
| Recovery | Restart, then refill | Checkpoint / refill from peers | Refill from peers, with an epoch ([0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) | A checkpoint on disk would be the archive that the project forbids | A relay that returns must ask for its share over the network, and takes up to five seconds to serve |
| Reconciliation | None needed | Hash per mailbox / hash trees / full exchange | Hash per mailbox ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) | It is simple, and enough for thousands of messages | Each visit compares one hash per mailbox, even if nothing changed. If a mailbox differs in a single message, the whole list of its ids is sent. Trees would suit millions |
| Partition policy | Excluded | Majority side only / both sides | Both sides ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Messages cannot conflict, so both sides can accept them | Messages from the other side do not arrive until the partition heals. On a side with fewer than three relays, what is sent stays `pending` |
| Scheduling | Custom resource | Scheduler / none | None | There is no work to assign | Nobody moves the relay of a failed node to another one |
| Observability | Dashboard | JSON logs / tracing system | JSON logs and `status` ([0028](../decisions/0028-structured-logs-and-inspection.md)) | No other program to keep running | The logs are spread out, one per relay, and must be joined to follow a failure. `status` shows only how each relay is now |
| Security | Isolated network | Shared key / TLS certificates / signed data | TLS between relays, signed deletions ([0027](../decisions/0027-mutual-tls-between-relays.md)) | Nobody outside can pass for a relay or delete the messages of others | Relays still trust one another, and with TLS a send takes about twice as long (measured, 3.8) |
