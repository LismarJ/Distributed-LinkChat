# 05: One way to write a message into the history

**What to build:** The history has two ways to write a message and only one runs in production, so the test that kills the process at random moments checks the other one. Remove the unused way and point the tests at the one that ships.

**Blocked by:** 04 (same tests).

**Status:** done

- [x] Every method of the history that writes a message is called by the client
- [x] The random-kill test covers the methods that production uses
- [x] The outbox has no method that only tests call
