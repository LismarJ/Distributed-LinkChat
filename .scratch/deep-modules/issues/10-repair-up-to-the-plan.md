# 10: Repair between running relays, up to the plan

**What to build:** Everything of blueprint S5 except the graded functions. A relay answers `digest`, `push` and `fetch_ids`, visits the other relays in turn, visits at once those whose reachability changed, and logs what it did. Handing copies back, and the note that asked for it, are gone. The plan's functions have a signature, a docstring and failing tests, and the partition fuzz is ready to run.

**Blocked by:** 03.

**Status:** ready-for-agent

- [ ] Two relays on real sockets compare, push and fetch by the rules of freeze §5.3
- [ ] An unreachable relay ends a visit normally and is never counted as a loop failure
- [ ] A change of reachability starts a visit without waiting for the next turn
- [ ] The hand-back mechanism is gone from the port, the freeze, the fake and the store
- [ ] The partition fuzz covers the four shapes, and one that fills a mailbox on both sides
- [ ] A test fails if repair refills nothing, which the two-failure fuzz does not notice
