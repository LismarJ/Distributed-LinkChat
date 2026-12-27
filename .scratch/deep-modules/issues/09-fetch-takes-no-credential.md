# 09: Reading a mailbox takes no credential

**What to build:** Reading needs no proof (ADR-0018) and the wire has never carried one, but the port still asks for it. Remove it, so that nobody believes that reading is protected.

**Blocked by:** 06 (same class). Changes a frozen port: freeze §10, rule 2, needs Lianet's agreement.

**Status:** ready-for-agent

- [ ] The port, the fake, the client and the freeze agree that `fetch` takes a mailbox and what to skip
- [ ] Nothing on the wire changes
