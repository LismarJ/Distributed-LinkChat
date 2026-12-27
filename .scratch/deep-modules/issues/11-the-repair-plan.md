# 11: The repair plan

**What to build:** Write the bodies of the three functions that decide what repair does: which mailboxes to compare with a relay, what to give and what to ask for after its answer, and which confirmations still count. Written by Jocdan, who defends them (blueprint §2). The tests of ticket 10 say when they are right.

**Blocked by:** 10.

**Status:** done
**Changed, 2026-12-26:** Jocdan decided that an agent writes them, as an exception to blueprint §2. They are in `core/repair_plan.py`.


- [x] The tests of the plan and the partition fuzz pass over at least 40 seeds
- [x] Planted bug: repair stops at two copies. The fuzz fails. The seeds are in the pull request
- [x] Planted bug: the sender's limit applies to repair. The fuzz fails
- [x] Seven relays in one process: a killed relay's share is copied again and `under_replicated` returns to 0
- [ ] Lianet reviews it line by line
