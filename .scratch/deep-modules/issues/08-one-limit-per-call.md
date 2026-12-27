# 08: A call to a relay ends by itself

**What to build:** A caller no longer sets its own time limit on a call to a relay. The gateway promises that every call ends, with an answer or an error, within the limit of its operation. The client's directory no longer has to guess whether an abandoned call means a silent relay.

**Blocked by:** 06 (same functions). Changes frozen text (the ports, and the limit of `status`), so it needs Lianet's agreement: freeze §10, rule 2.

**Status:** ready-for-agent

- [ ] No module of the client sets a time limit on a relay call
- [ ] The relay panel still shows a silent relay as unreachable within two seconds
- [ ] A relay that does not answer is skipped after its first silent call, whichever operation it was
- [ ] The freeze says who limits a call
