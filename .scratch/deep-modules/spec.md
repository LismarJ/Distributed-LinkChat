# Deepen the modules around relays, history and settings

**Status:** in progress · **Date:** 2026-12-26 · **For:** both developers

Two reviews of the design on 26 December looked for shallow modules: places where a
caller has to know almost as much as the code it calls. They found the same few, and
some of them hide real defects (K3, K6, K7, the second half of K5, K23).

## What changes

| Module | Before | After |
|---|---|---|
| The tests' cluster | A second copy of what a relay does | Seven real relays; only links and faults are fake |
| Mailbox store | Key bundles and paging live outside it | It holds and pages everything a relay keeps |
| Conversation order | Sorted again for every message, with one timer per message | One linear pass that also says when to look again |
| Client history | Two ways to write a message, one of them only for tests | One way |
| Settings | Checked by hand in two programs | One module, and errors that name the variable |
| Calls to a relay | Two time limits for each call | One, kept by the gateway |
| Repair | Not written (blueprint S5) | One module that hides the rules of freeze §4 |

## What does not change

The wire protocol, `Transport.call`, `SecureChannel`, `RelayService`, the seams
`RelayGateway` and `RelayPeers`, and the split between relays and clients.

## Decisions made in the breakdown

- **Two pull requests.** Tickets 01 to 09 are the refactor, on `refactor/p2-deep-modules`.
  Tickets 10 and 11 are blueprint S5, on a branch that starts from it.
- **Lianet has to agree to three tickets explicitly.** 07 is in files she owns and removes
  `Roster.from_env`. 08 and 09 change frozen text. Freeze §10 asks for a pull request with
  only that change, and the first plan gave 08 and 09 a branch each.
- **Ticket 11 is for a person.** The blueprint (§2 and S5, task 1) says that the sweep
  plan, the diff and the confirmation book are written by the developer who defends
  them. Ticket 10 gives them a signature, a docstring and failing tests.

## Order

| # | Ticket | Blocked by |
|---|---|---|
| 01 | One manual clock for every test | — |
| 02 | The tests' cluster runs real relays | 01 |
| 03 | A full relay refills in time, and `status` is quick | 02 |
| 04 | A long conversation opens at once, and a held message is always announced | — |
| 05 | One way to write a message into the history | 04 |
| 06 | Remove two parameters nobody uses | — |
| 07 | Settings are read in one place, and errors name the variable | — |
| 08 | A call to a relay ends by itself | 06 |
| 09 | Reading a mailbox takes no credential | 06 |
| 10 | Repair between running relays, up to the plan | 03 |
| 11 | The repair plan | 10 |
