# ADR-0036: The client uses the cryptography, and each program loads only its own code

**Status:** proposed 2026-12-30. The code and its tests are written. The other developer accepts it by approving the pull request · **Date:** 2026-12-30 · **Deciders:** both developers
**Applies to:** phase 2 · **Refines:** [ADR-0013](0013-ray-free-core-for-phase-2.md) (what the core may import) · **Keeps:** row 6 of [ADR-0034](0034-one-home-for-each-rule.md) (one module reads the settings)
**Changes no guarantee, no message format, no setting and no stored data.**

## Context

ADR-0013 says what `core` may not import, and a test checks it. Nothing said which parts of our
own code may import which, and two problems had appeared:

- **`core/client` and `core/crypto` imported each other.** `SessionRow` was in `history.py` only to
  avoid an import cycle.
- **Each program loaded the other.** A relay loaded the history and the receiver of the client, and
  Python's `sqlite3`. A client loaded the relay, its store and its repair. A mistake in one could
  stop the other from starting.

## Decision

1. **`core/client` may import `core/crypto`, and never the other way round.** What joins the
   cryptography to the history belongs to the client.
2. **`core` imports neither `native` nor `client_app`.**
3. **A relay loads no code of the client, and a client loads no code that only relays use.**
4. **`tests/test_import_boundaries.py` checks the three.** It reads the imports, and it starts each
   program and looks at what was loaded.

| What | Was in | Is in |
|---|---|---|
| `mailbox_for` | `core/client/mailbox_ids.py` | `core/mailbox_ids.py`, because relays use it to check an `ack` |
| `SecureChannel` | `core/crypto/channel.py` | `core/client/channel.py` |
| `load_or_create_identity` | `core/crypto/identity.py` | `core/client/identity.py`. `user_id_of` stays |
| `SessionRow` | `core/client/history.py` | `core/crypto/sessions.py`, whose code creates and reads it |

`native/settings.py` still reads every setting. `for_relay` and `for_client` now import their default
timings inside the function, so that calling one does not load the code of the other.

**The store of a relay still imports the cryptography**, to refuse a false key bundle. A bundle
arrives from a client, from the repair of another relay and from the refill at the start, and all
three go through `MailboxStore.put_bundle`. A check in `native/relay.py` would miss the third.

## Alternatives

- **All the default timings in one new module.** Every import would stay at the top of its file. But a
  timing that one side tunes alone lives next to the code that uses it, and six would have moved.
- **The timings in `core/constants.py`.** That file is frozen, and only for numbers that two processes
  or both developers must agree on.
- **One settings module for each program.** It goes against row 6 of ADR-0034 and §6.1 of the
  [freeze](../design/phase-2-interface-freeze.md).

## Evidence

| Question | Before | Now |
|---|---|---|
| Modules of `core/client` that a relay loads | `history`, `mailbox_ids`, `receiver` | None |
| Does a relay load `sqlite3`? | Yes | No |
| Does a client load `native/relay.py`, `core/mailbox.py` or `core/repair.py`? | Yes | No |

Three boundaries were broken on purpose in a copy of the code, and each time one test failed.

## Consequences

- **Whoever adds a default timing** imports it inside the function of the program that uses it, and not at
  the top of `settings.py`. Otherwise the test fails.
- A relay still loads the Double Ratchet library, because `core/crypto/suite.py` holds the parameters
  of both protocols.
- The test does not see an import made with `importlib`. No code of ours uses it.

## Assumptions and open questions

| # | Assumption or question | Owner | By |
|---|---|---|---|
| 1 | The other developer agrees with the rules and the new places | Dev B | The review |
| 2 | The scenarios give the same results on containers. They have not run on this change | Both | Before the merge |
