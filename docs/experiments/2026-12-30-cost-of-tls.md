# What TLS costs

**Date:** 2026-12-30
**Used by:** [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), section 3.8

**Question.** Each call opens a new connection, so each one pays for a TLS handshake. How much
later is a message `sent`, and how much more work do the containers do when nobody writes?

**Configuration.** One laptop (AMD Ryzen 5 240, Windows 11, Docker Desktop 4.103.0 with 12
processors). Seven relays and two clients, one container each, from the same image, built from
commit `a1b1959`. The only difference is the variable `LINKCHAT_CERTS_DIR`: without it, the
programs speak plain TCP. A connection to relay 0 confirmed in every run which of the two it was.

**Workload.** `scripts/workload.py` with `--messages 100`: each client writes 100 messages to the
other, ten a second. `sent` is the time from asking the client to send a message until its page is
told that three relays have it. Then, with the two clients still in contact but nobody writing, the
processor time of the nine containers is read from their `cpu.stat`, twice, 12 seconds apart.

**Result.** Six runs, one after another, in the order in which they are listed. No message was
refused or lost.

| Run | TLS | `sent`, half within | `sent`, 95% within | At rest, of one core |
|---|---|---|---|---|
| 1 | on | 20 ms | 40 ms | 0.32 |
| 2 | off | 16 ms | 37 ms | 0.15 |
| 3 | off | 15 ms | 28 ms | 0.16 |
| 4 | on | 18 ms | 39 ms | 0.35 |
| 5 | off | 17 ms | 25 ms | 0.16 |
| 6 | on | 20 ms | 41 ms | 0.32 |

**Conclusion.** With TLS, half of the messages are `sent` within 20 ms, against 17 ms without it,
and the system at rest uses about a third of one core, against a sixth. The handshakes of the
probes explain most of the second difference: 42 probes a second, at 4 ms more each
([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md), Evidence), are 0.17 of a core.

**What remains uncertain.** All the containers share one machine, so the network adds almost
nothing. Between machines, a handshake also costs round trips. An earlier version of Report 4 gave
46 ms against 23 ms, and half a core against a sixth. How those were measured was not written down,
and this laptop does not reproduce the first pair.
