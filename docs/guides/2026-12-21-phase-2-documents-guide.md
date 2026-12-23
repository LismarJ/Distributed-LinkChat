# Guide to the phase 2 documents

> **Simplified on 2026-12-22, after this guide was written**
> ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)). Ignore what it says about
> tombstones, the drop rule, parked `wait` calls and work classes: they are gone. Report 3
> is history. Read [Report 4](../reports/Report4-Phase-2-Architecture-Report.md) instead.

**Updated:** 2026-12-22 · **Branch:** `docs/phase-2-native-design`
**For:** the other half of the team. It assumes you know the phase 1 code and have read none of the new documents.

Phase 2 is LinkChat without Ray. There is a design, a plan and a draft of the report we submit. **The interfaces are agreed and written as code ([guide](2026-12-22-interface-freeze-guide.md)); no phase 2 feature exists yet.** This guide tells you what to read, explains the ideas you will meet, and lists what we have to decide together before coding.

## 1. The short version

**Dates**

| Date | What |
|---|---|
| 1 January | We submit the architecture report (Report 4, already drafted) |
| 17 January | Proposed: the system is complete, nothing new after this |
| 25 January | Proposed: fault tests recorded, comparison with Ray done |
| 1 February | First oral defence. Each of us defends the whole system alone |

**What we need from you, before anyone writes code**

1. Read the documents in section 2, about two hours.
2. Object to anything you disagree with. The twelve decisions are marked as accepted, but nothing depends on them yet, so today it is cheap to change one.
3. Choose a track with me: relays, or client and infrastructure (section 7).
4. ~~Agree on the interfaces, so that we can work in parallel.~~ Done on 22 December.
5. Say how much time you have in January.

## 2. What to read, in order

| # | Read | Why | Time |
|---|---|---|---|
| 1 | This guide, sections 3 to 5 | The vocabulary | 20 min |
| 2 | [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), all of it | The best single explanation of the system, and what the examiners will grade. If something is unclear to you, it will be unclear to them: tell me | 50 min |
| 3 | [Blueprint](../planning/phase-2-blueprint.md), sections 1 to 5a | The plan, the two tracks and the dates | 20 min |
| 4 | [Design document](../reports/Report3-Native-Software-Design-Document.md), section 7.14 only | The bugs we have to fix | 15 min |
| 5 | [Interface freeze](../design/phase-2-interface-freeze.md) | What the two of us agreed on, before you write code | 25 min |

The design document has 1 600 lines. Do not read it from start to end. It is where you look up a detail while you build.

**What the other documents are for**

| Document | Open it when |
|---|---|
| [ADR-0020 to 0031](../decisions/) | You ask "why did we choose this?" Each takes a few minutes and lists what was rejected |
| [Behavioural contract](../design/behavioral-contract.md) | You need to know what the user is promised. Six things changed; its section 7 lists them |
| [Research note 08](../research/08-native-runtime-options.md) | You need a source for the defence |
| [Council record](../design/phase-2-council-2026-12-21.md) | You want the arguments for and against the four closest decisions |
| [Report template](../planning/methodology-phase-2-report-template.md) | You want the examiners' exact wording |
| [Review against the methodology](../reports/Report4-review-against-methodology-2026-12-21.md) | You want to know what we checked. It reviews an older version of Report 4 |

## 3. The system in one page

The client stays almost the same. What changes is everything under the relays.

**Seven relays, all equal.** There is no head node. Each relay is one Python process in its own container, and it keeps messages only in memory, as before.

**Every process has the same list of relays**, with fixed addresses. We call it the *roster*. Nobody discovers anybody.

**Every mailbox has its own ranking of the seven relays**, computed with the same hashing we used in phase 1. Since everyone has the same list, everyone computes the same ranking.

> **The rule to remember:** a message belongs on the first three relays of its ranking *that can be reached right now*.

Almost everything else follows from it:

- **Sending.** The client stores on those three. If one does not answer, it tries the next in the ranking. Three confirmations mean `sent`, as today.
- **Reading.** The client asks all seven relays and merges the answers. In phase 1 it asked three.
- **Noticing failures.** Every relay checks the other six once a second. Three misses in a row mean "I cannot reach it".
- **Repair.** When a relay dies, the "first three reachable" change. The relays that still have the message copy it to the new ones. **Nobody restarts the dead relay**, and nobody needs to.
- **A split network.** Each side applies the same rule with the relays it can reach. When the network heals, both sides exchange what they are missing. This cannot create conflicts, because a message never changes.

**An example.** Bob's mailbox ranks the relays 4, 1, 6, 0, 2, 5, 3. A message is on 4, 1 and 6. Then 4 and 1 die together. Relay 6 still has it. Within a few seconds it notices, sees that the first three reachable are now 6, 0 and 2, and copies the message to 0 and 2. There are three copies again.

## 4. Words you will meet

| Word | Meaning |
|---|---|
| **Roster** | The fixed list of the seven relays and their addresses |
| **Preference list** | A mailbox's ranking of all seven. The same for everyone |
| **Primaries** | The first three of the preference list, reachable or not |
| **Target set** | The first three *reachable* ones. It can differ between two relays |
| **Tombstone** | "This message was delivered." It stops a late copy from coming back. You know it from phase 1 |
| **Boot epoch** | A random number a relay picks each time it starts. If it changes, that relay restarted and lost its memory |
| **Anti-entropy** | The regular comparison between two relays that finds missing messages. Report 4 calls it *repair* |
| **Drop rule** | When a relay may delete a copy it no longer needs: only after three higher-ranked relays confirm that they have it |
| **Partition** | The network splits into groups that cannot reach each other |

## 5. The twelve decisions in one line each

| ADR | Decision | Main reason |
|---|---|---|
| 0020 | In a split, every side with three relays keeps working | Messages never change, so merging is safe |
| 0021 | A fixed roster with fixed addresses | If two relays disagreed on who exists, they would put messages in different places |
| 0022 | Every relay checks every other relay | With seven it is cheap, and each needs to know only what *it* can reach |
| 0023 | Our own TCP protocol, one request per connection | After a split, an old connection can look alive and be useless |
| 0024 | Repair moves copies to the target set, with the drop rule | One rule for a death, a return and a healed split |
| 0025 | Seven relays, and read from all of them | After two failures, however the other five split in two, one side has three |
| 0026 | Nothing restarts a relay; boot epochs reveal a restart | Correctness must not depend on something coming back |
| 0027 | TLS certificates between relays | Otherwise anyone on the network could delete mail |
| 0028 | Logs as JSON, never with a mailbox id | A log of mailbox activity would be a permanent record |
| 0029 | Test splits with real Docker networks, delays with our own code | The kernel tools for delays may not work on our machines |
| 0030 | Six changes to the behavioural contract | Four are new requirements. Two correct sentences that were wrong |
| 0031 | Tag phase 1, then delete Ray from `main` | Phase 3 compares both versions. The tag `phase-1-submission` exists already |

**Two questions the examiners will probably ask**

*Why do we still have relays, if Ray is gone?* Relays were never part of Ray. We chose them the day before Ray was required, because someone has to keep a message while Bob is offline. Ray only ran them.

*What restarts a dead relay?* Nothing. The messages recover by themselves, and starting a relay again only restores capacity. We also avoid two Docker features, its name lookup and its automatic restarts. The methodology forbids infrastructure that does distributed work for us unless the examiners approve it, and says that no reply means no.

## 6. What happens to the code you know

| Phase 1 file | What changes |
|---|---|
| `ray_runtime/` | Deleted. A new package, `native/`, takes its place |
| `core/ring.py` | Same hashing, but over a roster it receives. The five fixed names go away |
| `core/mailbox.py` | New checks on what it accepts, and a limit on tombstones |
| `core/replication.py` | Almost the same. The client no longer writes hints |
| `core/repair.py` | Mostly rewritten |
| `core/client/receiver.py` | Reads from all relays, in pages, and waits differently |
| `core/crypto/bundle.py` | Checks the signature inside a bundle |
| `client_app/__main__.py` | Starts the client with the new network code |
| Encryption, outbox, ordering, history, HTTP API, React UI | Unchanged, apart from small fixes |

When step S1 is merged, `main` stops running until step S4. To run phase 1 during that time, use the tag:

```bash
git fetch --tags
git worktree add ../linkchat-phase1 phase-1-submission
```

**Five bugs in the code we already submitted.** The reviews found them. None of them exposes a message and none appears in the demo, but we should both know them before the defence. The fixes are in the plan.

| Bug | What can happen |
|---|---|
| Relays do not check that a message's id matches its content | Someone can store junk under a real id and block the real message |
| Relays accept envelopes of any size | One stored a 900 KB envelope in our test, so the limit on the number of messages does not limit memory |
| Tombstones have no limit | A user can fill the relays' memory by acknowledging ids that never existed |
| `wait_for_mail` returns at once while anything is in the mailbox | One unreadable message makes the client ask again without pause |
| Relays do not check the signature in a key bundle | Someone can publish Bob's identity key with a false second key, and new contacts may be unable to write to him |

## 7. How the work is divided

| | Relay track | Client and infrastructure track |
|---|---|---|
| You build | Placement, the relay process, failure detection, repair | The network protocol, the client's connection to it, Docker and scripts, TLS, the fault tests, the measurements |
| Steps | S1, S3, S5 | S2a, S4, S2b, S5f, S6, S9 |
| Planned time | 10.5 days | 10.5 days |
| What it is like | Few steps, and the hardest reasoning. The other track waits for it at times | More steps, more variety, and less spare time |

S0, S7 and S8 are for both. Whoever does not write a step reviews it, because at the defence each of us must explain all of it.

**What to decide together at S0**

- Who takes which track.
- ~~The interfaces.~~ Done: [interface freeze](../design/phase-2-interface-freeze.md).
- Two optional improvements. With the defence on 1 February, both should fit:
  - **X3:** the client deletes junk that did not come from the sender. Without it, someone can fill a mailbox and block it for a week. With it, they have to keep refilling it.
  - **X2:** tombstones carry the recipient's signature. Without it, a dishonest relay could delete messages.

**Still unknown:** our availability in January, whether the oral defence is in Spanish, and whether part 2 is also submitted through a GitHub issue. The report can be in English; that is confirmed.

## 8. If something does not match

The design changed several times in one day. If two documents disagree, trust the one higher in this list and tell me:

1. The ADRs, including the lines that start with "Amended".
2. The interface freeze.
3. The design document.
4. Report 4.
5. The blueprint.

Phase 1 documents describe phase 1. Some of them guessed that phase 2 would use gossip, or a protocol called SWIM. We chose neither.

You will also see references to a *council* and to *reviews*. Those were AI agents that we asked to argue about the close decisions and to attack the design. Their arguments are evidence, and the decisions are ours. The examiners may ask us to explain an AI suggestion that we accepted or rejected, and the council record has several of both.

## 9. Check yourself

Try to answer without looking. Report 4 has the answers, in the sections shown.

1. Why three copies, and why must all three exist before we say `sent`? (3.3)
2. What is the difference between the preference list and the target set? (3)
3. A relay restarts in one second. What goes wrong without boot epochs? (3.10)
4. Why can the repair rule never delete the last copies? (5.3)
5. On a side with only two relays, Alice writes to Bob. What does each of them see? (5.5)
6. Why seven relays and not six? (5.5)
7. Why do we not need a scheduler? (6)
