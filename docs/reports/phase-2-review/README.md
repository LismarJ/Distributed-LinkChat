# Phase 2 code review, step by step

The code is `main` at `3686878` (after pull request 31).

One record per step of the [blueprint](../../planning/phase-2-blueprint.md), reviewed in order. Each
record says which pull requests brought the step in, whether its exit criteria are met, and what to
change.

## The records

| Order | Step | Pull requests | Merge commits | Record | Findings |
|---|---|---|---|---|---|
| 1 | S0: design, freeze, latent defects | [17](https://github.com/LismarJ/Distributed-LinkChat/pull/17), [18](https://github.com/LismarJ/Distributed-LinkChat/pull/18), [19](https://github.com/LismarJ/Distributed-LinkChat/pull/19), [20](https://github.com/LismarJ/Distributed-LinkChat/pull/20), [21](https://github.com/LismarJ/Distributed-LinkChat/pull/21) | `1b5b469`, `61fff1a`, `84cc9e3`, `a29556f`, `4e2bb32` | [`S0-review.md`](S0-review.md) | 3 high, 4 medium, 1 low |
| 2 | S1: roster, placement, Ray removed | [24](https://github.com/LismarJ/Distributed-LinkChat/pull/24) | `2b6b662` | [`S1-review.md`](S1-review.md) | 1 medium, 4 low |
| 3 | S2a: wire, transport, server, faults | [22](https://github.com/LismarJ/Distributed-LinkChat/pull/22) | `ea8d0ef` | [`S2a-review.md`](S2a-review.md) | 2 medium, 3 low |
| 4 | S3: relay node | [25](https://github.com/LismarJ/Distributed-LinkChat/pull/25) | `2edc146` | [`S3-review.md`](S3-review.md) | 1 medium, 4 low |
| 5 | S4: client directory, image, scripts | [26](https://github.com/LismarJ/Distributed-LinkChat/pull/26), [30](https://github.com/LismarJ/Distributed-LinkChat/pull/30) | `b4664f4`, `0f843fb` | [`S4-review.md`](S4-review.md) | 2 medium, 7 low |
| 6 | S5: repair, with S5f and the refactor | [28](https://github.com/LismarJ/Distributed-LinkChat/pull/28), [29](https://github.com/LismarJ/Distributed-LinkChat/pull/29) | `9e5cf6a`, `9ee1986` | [`S5-review.md`](S5-review.md) | 2 medium, 10 low |
| 7 | S6: partitions, scenarios, workload | [31](https://github.com/LismarJ/Distributed-LinkChat/pull/31) | `3686878` | [`S6-review.md`](S6-review.md) | 2 high, 4 medium, 7 low |

S2b (TLS) came in a later pull request, [32](https://github.com/LismarJ/Distributed-LinkChat/pull/32),
and its record is [`S2b-review.md`](S2b-review.md): 3 medium, 2 low. The
totals below do not include it. S7 and S9 belong to phase 3.

## What mattered most

No critical finding, 5 high, 16 medium and 36 low. One medium of S1 is a high of S0 seen again.

| Order | What | Where | Why first |
|---|---|---|---|
| 1 | An outsider can make a `sent` message disappear, and every relay reports that all is well | [S0](S0-review.md) 1 | It breaks the main promise |
| 2 | Scenarios print PASS when what they test failed or never happened | [S6](S6-review.md) 1, 2, 3, 6 | The evidence of the system comes from them |
| 3 | New messages wait behind messages already read | [S0](S0-review.md) 2, [S1](S1-review.md) 1 | Seen without any attacker |
| 4 | A client that restarts floods the relays | [S4](S4-review.md) 1 | One line |
| 5 | The definition of "repaired" says yes with two copies, and tests of the counter cannot fail | [S5](S5-review.md) 1, 2 | The defence rests on them |
| 6 | Small requests use very large memory, and a bad number in the fault file stops relays | [S2a](S2a-review.md) 1, 2 | Anyone who can connect |
| 7 | One relay can count as three copies; no test notices if expired mail stays | [S0](S0-review.md) 3, [S3](S3-review.md) 1 | Small |

**Fixed:** row 1 and the part of row 3 from S0
([ADR-0035](../../decisions/0035-relays-name-a-copy-by-its-expiry-too.md)), and row 2. The scenarios
passed on containers with TLS as well, in four complete runs.

**Rows 1 and 3 go together.** The fix of the first makes the second worse on its own.

The fifth high finding, [S0](S0-review.md) 8, came up while comparing fixes. It was K33 in
[KNOWN-ISSUES](../../KNOWN-ISSUES.md), and it is fixed. The open medium findings are K34 to K42 there, and some low
ones are K45 to K50.

## How each step is reviewed

1. The diff of each pull request is read, with the code around it and the exit criteria of the step.
2. Each finding is checked again on `main`. One that a later pull request fixed is listed as fixed,
   with its commit.

Problems that [KNOWN-ISSUES](../../KNOWN-ISSUES.md) already lists are not repeated. Nothing in the
code was changed by this review.
