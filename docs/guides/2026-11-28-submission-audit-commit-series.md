# The phase 1 submission audit: a commit-by-commit walkthrough

**Date:** 2026-11-28 · **Branch:** `docs/phase-1-submission-audit` · **Six commits** · **For:** anyone on the team, including someone who has not read the code

Three days before the phase 1 submission we re-audited the whole project
against the examiners' *Final Project Methodology*. We ran everything that
could be run rather than trusting the previous audit. This series records what
we found and fixes the documents that no longer matched the system.

**No behaviour changed.** The only source edits are docstrings, and the full
check suite is green before and after (507 passed, 20 skipped).

---

## Background you need first

**What gets graded on 1 December.** Phase 1 is a *submission*, not a live
demo: a working Ray implementation plus five written artifacts (a diagram, a
behavioural contract, a middleware dependency map, an initial experiment, and
the prototype itself). A grader will read the documents next to the code.
So a document that contradicts the code costs marks, even when the code is
right.

**What an ADR is.** An *Architecture Decision Record* is a short file in
`docs/decisions/` that records one decision: the context, the options, what
we chose and what it costs. Its **status** line says whether the decision is
settled. "Proposed" means "not yet decided", and that is what three of our
most important ADRs still said, although the system was built on them weeks
ago.

**What "the spike" was.** In mid-November we had read how Ray behaves but
had not watched it happen. The spike was a set of experiments to measure it.
Much of the documentation was written before the spike and still said "to be
confirmed by the spike" long after it had been confirmed.

---

## Commit 1: `docs(decisions)`, settle every phase 1 ADR

**Files:** `docs/decisions/0004`, `0005`, `0006` (new), `0007`, `0008` (new), `0011`, `0015`, `0019` (new)

**Accepting 0004, 0005 and 0011.** These are the three decisions phase 1
stands on:

- **0004**: Ray, not our code, finds nodes and knows who is alive.
- **0005**: a message counts as `sent` only when three different relays
  confirm it, so any two can fail without losing it.
- **0011**: relays are named Ray actors that Ray restarts when they die.

Each one said "proposed, pending the spike". We changed the status to
accepted and added an **Accepted** section listing the measurements that
settled it: a relay re-placed onto a spare node in about 31 s; a killed
process back in about 1.3 s; 820 of 820 messages delivered exactly once in
the randomized test; and 7 of 7 container scenarios passing today. *Why add
the evidence instead of just flipping the word:* at the defence, "why do you
believe this works?" has to point at something.

**Closing 0007 and 0015.** These said "accepted, pending team review". The
review is done and the code ships, so the phrase is removed.

**Writing 0006 and 0008.** These numbers were reserved in the first week and
cited everywhere (in other ADRs, in the reports, even in code docstrings)
but never written. Rather than drop them, we wrote them up from the code,
because the decisions exist; they had just never been recorded:

- **0006, message lifetime:** every message lives seven days on the relays.
  The *tombstone* (the marker that says "this was already acknowledged, do
  not bring it back") lives at least as long, because a tombstone that dies
  first would let a stale copy reappear.
- **0008, the relay interface and envelope:** the four interfaces in
  `core/ports.py`, and the rule that every envelope is exactly 4 090 bytes,
  so its size reveals nothing.

**Writing 0019, Python for every phase.** The methodology says phase 2
"should normally use Go". The examiners allowed us to stay in Python. That
matters because all our application logic lives in a Ray-free Python package
(ADR-0013), which carries into phase 2 untouched only if phase 2 is Python.
*Action for the team:* archive the examiners' reply, because the
methodology's rule is that permission you cannot show counts as a no.

---

## Commit 2: `docs(design)`, make the design documents true

**Files:** `docs/design/behavioral-contract.md`, `fault-tolerance.md`, `technology-stack.md`, `middleware-dependency-map.md`, `ray-architecture.md`

Writing ADR-0006 from the code exposed two places where the documents
described a system we did not build.

**1. What `not_delivered` means.** The behavioural contract said: if a
message expires on the relays before the recipient picks it up, the sender
sees `not_delivered`. The code does something narrower. Look at
`core/client/outbox.py`, in `_attempt`:

```python
if now >= item.expires_at:
    self._history.give_up(item.envelope_id)
```

and `give_up` in `history.py` changes the state only if it is still
`pending`. So `not_delivered` means **"the message never reached three
relays before it expired."** A message that *did* reach them (`sent`) and
then expired unread stays `sent`, and the sender is never told. Telling them
would need a "delivered" receipt from the recipient, and receipts were cut
from phase 1 (ADR-0014).

We corrected the documents, not the code. The code is consistent and safe;
the document promised more than was built. The contract is "frozen", and
its own change-control section says how to change it: write down what
changed, when and why. That entry is at the bottom of the contract.

**2. Cluster authentication.** Five documents said the Ray cluster uses
*token authentication* (a shared secret that every node must present). It
does not. No script sets `RAY_AUTH_MODE`, and on our Ray version (2.60.0) it
is off by default. The cluster is protected only by being on a private
Docker network. We corrected every document to say so, and recorded it as a
limit. We did not enable it today, because doing so changes how every
container starts, one day before submission, for a property phase 1 does not
claim.

**Also in this commit:**

- **A second architecture diagram** (`ray-architecture.md` §2.1). The
  methodology wants the diagram to show the Ray machinery our code depends
  on. The old one showed our components and the head only. The new one shows
  the GCS (Ray's directory and failure detector on the head), the raylet on
  every node, the worker process that *is* a relay, and the key fact that a
  client calls a relay **directly**, asking the head only for its address.
- **Stale structure:** §11 listed a `metrics.py` that never existed (the
  counters went into `status()` instead), and §14 "Open items" listed
  questions answered weeks ago. Both fixed.
- **`technology-stack.md`** listed `delivered` and `read` states that do not
  exist. The real four are `pending`, `sent`, `received` and `not_delivered`.

---

## Commit 3: `docs(src)`, docstrings that stopped telling the truth

**Files:** `src/linkchat/core/mailbox.py`, `src/linkchat/ray_runtime/__init__.py`, `bootstrap.py`, `gateway.py`, `relay_actor.py`

Four module docstrings opened with **"Status: pre-spike. Not run against
Ray."** That was true on 15 November. Someone reading the code before the
defence would conclude the Ray layer was untested. Each now says it was
written pre-spike and has been verified since, and how.

`mailbox.py` said the tombstone lifetime was "kept comfortably longer than
the longest record TTL". In fact the two are the *same constant*. The
property still holds, for a reason worth understanding: a tombstone is
created when the message is **acknowledged**, which is always after it was
**sent**. Both last seven days, so the tombstone starts later and therefore
ends later. The docstring now says that.

Comments only, so no test changes, and the suite is unchanged.

---

## Commit 4: `docs(reports)`, bring the reports to the submission

**Files:** `docs/reports/Report2-Architecture-and-Design.md`, `Report1-State-of-the-Art.md`

Report 2 was dated 11 November, before anything was built. A grader opening
it would read "the design rests on Ray behaviour we have read about and not
yet run" and "phase 2's failure requirement: not yet stated". The changes:

- **A banner at the top** saying the system is built and verified, and
  pointing to the five artifact documents as the authoritative record.
- **§9** shows three phases (15/50/35) instead of two, with Python for
  phase 2.
- **§11** gains a "Measured, not assumed" paragraph with the real numbers.
- **§12** fixes two edge cases. The expiry case now matches commit 2. The
  "two senders get the same one-time prekey" case was moot: ADR-0015 removed
  one-time prekeys precisely so that case cannot happen.
- **§14** shows the real versions, the real observability (our own counters,
  not Ray metrics), and no token authentication.
- **§15** goes from "decisions still open" to a complete index of accepted
  decisions.

Report 1 gets an updated revision note and the ADR-0005 status.

Sections 1 to 8 of Report 2 (the comparison of five architectures) are left
as written. They are a historical argument, and the report already says
which of their numbers phase 1 changed.

---

## Commit 5: `docs(planning)`, the audit and its evidence

**Files:** `docs/planning/methodology-compliance.md`, `phase-plan.md`, `docs/README.md`, `README.md`, `docs/experiments/runs/2026-11-28-scenario-all.log`

**The run log is the most valuable file in the series.** Until today every
claim of "7 of 7 scenarios pass" pointed at a command for the reader to
re-run. Now it points at a saved output. To make it count we first
**rebuilt the Docker image**, because the old one predated the last merges
(signed acks, bundle checks) and would have tested older code.

**The audit** is §0 of `methodology-compliance.md`. It lists what was run,
re-reads the five artifacts against the methodology's exact wording, and
ranks what is still missing. What still decides whether we have submitted
at all is the **GitHub issue** with the topic, every member's name and class
group, and the repository link. The methodology says the project "counts as
submitted once your team opens" it.

**The root README** gains a **Configuration** table: every `LINKCHAT_*`
variable, its default and which script reads it. It was built from the
scripts and is marked `AUTO-GENERATED`, so the next `/update-docs` run
regenerates it rather than someone editing it by hand. The methodology's
baseline asks for "configurable deployment parameters", and now a grader can
see them without reading shell scripts.

**The docs index** gets the corrected ADR statuses and the two new ADRs. It
also loses a stray blank line that had split the decisions table in two when
rendered.

---

## Commit 6: `docs(guides)`, this file, and the AI disclosure

**Files:** this guide, `ai_use.yml`

`ai_use.yml` is the AI-use disclosure the methodology requires. Its commit
counts had drifted (it said 111 commits, 41 AI-assisted). It now counts this
series, and lists the model used for it.

---

## What is still open after this series

From `methodology-compliance.md` §0.4:

1. **Open the GitHub submission issue.** Binary; nothing else matters if
   it is missing.
2. **Merge and push this branch** before 1 December.
3. Rehearse the defence by presenting each other's track.
4. Measure send-latency percentiles while the Ray cluster still exists;
   phase 3 compares against them.
5. Tag the submitted commit, for example `phase-1-submission`.

## How to check this series yourself

```bash
scripts/check.sh                      # 507 passed, 20 skipped
scripts/up.sh --build && scripts/scenario.sh all    # 7 of 7, about 3 min after the build
grep -rn "pre-spike\|pending the spike" src docs/decisions   # nothing left
```
