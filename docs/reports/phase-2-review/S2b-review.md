# S2b: TLS between relays (pull request 32)

For Jocdan and Lianet. Reviewed on 29 December 2026, at `48f5c16` (branch `feat/p2-s2b-tls`),
before the merge. It merges into `main` at `3686878` without conflicts.

## What the change does

Each relay gets a key and a certificate from our own authority. A relay proves who it is to
clients and to the other relays, and relays accept calls meant only for relays from a caller with
the right certificate. Scripts make the files, and a new scenario, `unauthorized`, tries to pass
for a relay.

## Verdict

No critical and no high finding. **Fix finding 2 before the merge**, and run `up.sh` once on
Windows with Docker. Findings 1 and 3 can follow.

The certificate checks themselves are right. A wrong authority, another relay's certificate and a
program without TLS are all refused, and the tests notice if the server stops checking. The "one
test with a real certificate" that the [S2a review](S2a-review.md) asked for is there.

## Findings

### 1. MEDIUM: with TLS, the limit of 512 connections no longer limits them

`src/linkchat/native/server.py:97` and `:119`

This is finding 4 of the [S2a review](S2a-review.md), which said to decide it in S2b. It now has a
measurement, and TLS is about to be on.

- **What this is:** A relay closes any connection over `MAX_CONNECTIONS`.
- **Problem:** With `ssl=`, asyncio calls `_accept` only after the TLS handshake. A program that
  connects and sends nothing is never counted. Each such connection costs about 300 KB.
- **Measured:** 1,200 silent connections on one computer. Plain TCP kept 512, using 119 MB in the
  whole test. TLS kept all 1,200, using 485 MB. Each lasts up to 5 seconds, so the number held
  grows with how fast they are opened.
- **Who can do it:** Anyone who is already inside the Docker network. No certificate is needed.
  Before this change such a program could fill the 512 places, but not the memory.
- **Fix (not tried):** Listen without `ssl=`, and call `writer.start_tls(...)` in `_serve`, so
  that a connection is counted before its handshake. The smaller choice is to write the limit
  down in `contracts.py`.

### 2. MEDIUM: `up.sh` fails on Windows when run with an absolute path

`scripts/native/certs.sh:8` and `:31`

- **What this is:** `certs.sh` gives the path of `certs.py` to Python.
- **Problem:** `env.sh` turns off Git Bash's path rewriting, so Python gets `/c/Users/...` and
  looks for `C:\c\Users\...`. A relative path works.
- **Seen:** `bash /c/.../scripts/native/certs.sh` ends with `can't open file`, exit code 2. The
  `up` scripts run `certs.sh`, so run that way they stop there too.
- **Fix:** One line, as `scenario.sh` already does:
  `HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })"`.
  Python accepted a path of that form.

### 3. MEDIUM: no test notices if the programs stop using TLS

`native/__main__.py:50` and `:84`, `client_app/__main__.py:82`, `native/inspection.py:39`

- **What this is:** The four places that pass the certificates to the real programs.
- **Problem:** The new tests build their own connections.
- **Seen:** TLS was removed from each of the four places, one at a time, in a copy. The tests of
  the client program, the relay program, `inspect`, TLS and the settings passed every time.
- **Fix:** One test that starts `relay` with a certificate folder and checks that a plain call
  fails. The Docker scenarios would probably notice, but CI does not run them.

### 4. LOW: `certs.sh` says the certificates exist when a relay cannot start with them

`scripts/native/certs.sh:15`, `scripts/native/certs.py:53`

- **Problem:** Both look for the key and the certificate, but not for the relay's `ca.pem`, and
  neither looks at the expiry date.
- **Seen:** With `linkchat-relay-3/ca.pem` deleted, `certs.sh` prints "certificates already exist".
  The relay refuses to start without that file. After a year the same happens with all of them.
- **Fix:** Add each relay's `ca.pem` to both checks. For expiry, deleting `certs/` is the way out,
  as the script's comment says.

### 5. LOW (read, not tried): a strict `umask` on Linux stops the clients

`scripts/native/certs.py:154` and `:156`

- **Problem:** With `umask 077`, `clients/` and its `ca.pem` can be read only by their owner. A
  client container runs as the image's user, not as that owner, so it would stop with code 2.
- **Fix:** `chmod` the public files to 644 and their folders to 755, as `write_faults` does.

## Fixes

Pull request 32 was merged on 29 December without these. Findings 1, 2 and 3 are fixed on the
branch `fix/p2-s2b-review`, on top of `48f5c16`, and reach `main` after it. Findings 4 and 5 are
open.

- **1:** the relay listens without `ssl=`, pauses reading, counts the connection and then calls
  `start_tls`. Measured again: 512 of 1,200 silent connections kept, 255 MB.
- **2:** the line proposed above.
- **3:** tests for the relay, `inspect` and the client. Each fails if that program drops TLS.

Still not run on Docker.

## Checked

| What | Result |
|---|---|
| Whole suite on Windows | 1719 passed, 2 skipped, 1 failed. The failure is K8, which was already known |
| CI of the pull request | Passed |
| Certificates made from Git Bash | Works with a relative path, fails with an absolute one (finding 2) |

## Not checked

- Nothing ran on Docker: this computer has none. So `up.sh`, `--user`, the certificate mounts, the
  `unauthorized` scenario and the 23 scenarios the author reports were not run.
- The author's timing numbers were not measured again.

## After the merge

- `fix/p2-record-id` conflicts with this branch in `scripts/native/stranger.py` and
  `scripts/native/testbed.py`, and `fix/p2-scenario-false-pass` in `testbed.py`.
- The interface freeze changes (section 5.4 rule 3, section 6.1). Both developers must agree.
