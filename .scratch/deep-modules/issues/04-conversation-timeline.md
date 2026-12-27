# 04: A long conversation opens at once, and a held message is always announced

**What to build:** The client works out a conversation's order in one pass, and the same pass says when the next held message becomes visible. The browser is told at that moment, also after the client restarts, and never a moment too early (K6). A backlog of 1 000 messages no longer spends most of its time sorting.

The shape came from a prototype that matched today's order in 30 000 random histories:

```python
def timeline(messages, *, me, peer, now, hold_timeout_s) -> Timeline: ...
class Timeline(NamedTuple):
    shown: list[DisplayMessage]
    next_release_at: float | None   # when a held message will be shown, if any
```

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] The same order as before for every existing ordering test and for random histories with gaps, conflicts and duplicates
- [ ] 1 000 messages are ordered in under 50 ms
- [ ] A message held when the client stopped is announced after it starts again
- [ ] The announcement never comes before the message can be shown
- [ ] One timer per conversation, not one per message
