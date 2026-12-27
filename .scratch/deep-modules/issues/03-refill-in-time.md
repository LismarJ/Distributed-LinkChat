# 03: A full relay refills in time, and `status` is quick

**What to build:** A relay that restarts next to a full one gets its whole share before the five seconds end (K3), and a relay with many mailboxes answers `status` without keeping others waiting (K7). The mailbox store keeps the key bundles too, gives its own pages, and the place of each mailbox is calculated once.

**Blocked by:** 02, or the cluster's copy of the paging would have to change too.

**Status:** done

- [x] 50 000 records in 10 000 mailboxes: the whole share is read in under a second, without a network
- [x] 50 000 records in 10 000 mailboxes: `status` takes under 20 ms, except the first time (about 70 ms), when the place of each mailbox is not known yet
- [x] No record is missed or repeated when others are acknowledged, expire or arrive between two pages
- [x] A relay keeps at most the limit of key bundles, with the rule written once
- [x] The public functions of the ring keep their signatures
