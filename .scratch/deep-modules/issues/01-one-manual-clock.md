# 01: One manual clock for every test

**What to build:** The tests have two classes that do the same thing: a clock that moves only when the test moves it. Keep one, so that a test can use the fixtures and the cluster together without converting between them.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] One class, used by the fixtures and by the cluster
- [ ] No test changes what it checks
