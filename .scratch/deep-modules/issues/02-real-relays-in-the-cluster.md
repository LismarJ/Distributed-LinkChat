# 02: The tests' cluster runs real relays

**What to build:** The in-process cluster answers every call with the same relay code that runs in production. Only the network around it is fake: links, faults and the clock. Today the cluster has its own copy of what a relay does, so a relay that keeps nothing passes the whole two-failure fuzz.

**Blocked by:** 01 (same file).

**Status:** done

- [x] A relay changed to keep nothing makes the two-failure fuzz fail in every seed
- [x] The relay takes its clock from whoever creates it
- [x] Partitions, drops, delays, duplicates, kill and restart behave as section 8 of the freeze says
- [x] The cluster has no copy of a relay's rules: no admission check, paging or digest
