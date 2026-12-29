# Review of S2a: wire protocol, transport, server, fault table

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed.

**In short:** S2a meets its exit criteria, and nothing is critical or high. Fix the two medium
findings: anyone who can connect can make a relay use very large memory, and one bad number in the
fault file stops the relays that read it.

## Pull request of this step

| PR | What it brought | Merge |
|---|---|---|
| [22](https://github.com/LismarJ/Distributed-LinkChat/pull/22) | msgpack frames, one TCP connection per call, server with its limits, relay-to-relay client, fault file | `ea8d0ef` |

## Tasks and exit criteria

| Item | Result |
|---|---|
| Task 1, codecs | Met. 120,000 changed messages raised no unexpected error |
| Task 2, transport | Met. The time limits come from `contracts.OPS`, as freeze §5.3 says |
| Task 3, fault table | **Partly**: "a file with a mistake keeps the last good rules" fails for two kinds of mistake (finding 2) |
| Task 4, server | Met without TLS. With TLS, handshakes are not counted (finding 4) |
| Tasks 5 and 6, limits of 128 records and two addresses | Met |
| Tests to add, and both exit criteria | Met |

## Findings

### Should fix

#### 1. MEDIUM: small requests make a relay use very large memory

- **Where:** `src/linkchat/native/server.py`, `_converse`; `native/wire.py`.
- **What happens:** unknown fields are ignored, and the decoded body is kept until the call ends. A
  1 MiB request with a field `"junk": [{}, {}, ...]` becomes about 75 MiB of Python objects. Up to
  256 calls run at once. Any client can do it, with no credential, also with TLS.
- **How we know:** reproduced against a real relay process. 1 request: 114 MiB. 5 at once: 408 MiB.
  The review agent measured 1,874 MiB for 25. About 18 GB for 256 is a calculation, not a run.
- **Fix:** decode the body right after the `busy` check, before any `await`, and keep only the
  checked dataclass. Tried on a copy: 25 requests went from 1,874 to 141 MiB. The tests were not run
  on that copy.
- **Test:** while a call is held open, nothing still refers to the raw body.

#### 2. MEDIUM: a bad number in the fault file stops a running relay

- **Where:** `src/linkchat/native/faults.py`, `parse_rules` and `_refresh`.
- **What happens:** a number such as 1 followed by 400 zeros raises `OverflowError`, and JSON nested
  very deeply raises `RecursionError`. Neither is caught. At start, the user gets a traceback and
  not one line with exit code 2. While running, every call fails, although the last good rules
  should stay.
- **How we know:** both errors reproduced, at start and while running. The review agent saw a relay
  exit with code 1 after 10.6 s.
- **Fix:** in `parse_rules`, turn both errors into `BadFaults`. One place covers both cases.
- **Test:** both inputs, at start and while running.

### Nice to have

#### 3. LOW: `close` can still serve a connection that was just arriving

- **Where:** `server.py`, `close` and `_accept`.
- **What happens:** TCP accepted it, but `_accept` had not run. It is served after `close` began:
  an idle one delays the stop by 5 s, and one with a `store` runs it. `c6d24b2` fixed only the case
  where the task already existed.
- **How we know:** reproduced by the review agent.
- **Fix:** set `_closing` at the start of `close`, and abort in `_accept` when it is set.

#### 4. LOW until S2b: with TLS, `MAX_CONNECTIONS` does not count handshakes

`server.py`, `_accept` runs after the handshake: 20 silent connections count as 0. No program passes
TLS today. Decide it in S2b, or write the limit down in `contracts.py`.

#### 5. LOW: changes that no test notices

The review agent made 32 small changes; nine test files caught 20. The ones that matter:

- the certificate check is switched off, or the client checks it against the address and not the
  relay's name. S2b will switch these lines on;
- a value exactly at a limit is refused (cursor of 256 characters, bundle of 512 bytes, 8,000 ids
  in a digest answer). Refusing the last one would mean that mailbox is never compared.

The code is right today. **Fix:** one table test with the values at each limit, and in S2b one
test with a real certificate.

## Checked and found correct

- Nine limits, just below, at and just above. The largest legal message is 727,086 bytes, so every
  full batch fits in 1 MiB.
- Deep nesting, huge list lengths, bad UTF-8 and bad timestamps from the network are refused.
- The order of the checks of freeze §5.4, the count of `busy` places, and timeouts and cancellation
  in the transport.
- `c6d24b2` fixes a connection cancelled before it ran. An empty `LINKCHAT_FAULTS` still stops the
  process, now on purpose (freeze §6.1).

## Not checked

Linux, Docker and a full TLS exchange (there are no certificates before S2b).

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 2 |
| LOW | 3 |

**Verdict:** warning. Fix 1 and 2.
