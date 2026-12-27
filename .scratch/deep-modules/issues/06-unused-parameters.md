# 06: Remove two parameters nobody uses

**What to build:** The three-copy send takes a clock it never reads, and the receiver takes a credential that nobody passes and an optional signature that is always given. A caller should not have to wonder what they do.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] The three-copy send takes no clock
- [ ] The receiver always signs its acknowledgements
