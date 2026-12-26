#!/usr/bin/env bash
# Kill containers at the same time, with no warning, as a power cut would.
#
#   scripts/native/kill-nodes.sh 1 3                  relays 1 and 3
#   scripts/native/kill-nodes.sh 1 linkchat-client-0  a relay and a client
#
# All of them in one call to docker. One after another, the system could repair the
# first loss before the second, and that would not be two failures at once.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
require_docker

if [ $# -eq 0 ]; then
  echo "usage: $(basename "$0") <relay number or container name> [more...]" >&2
  exit 64
fi

our_nodes "$@"
docker kill "${NODES[@]}" >/dev/null
echo "killed at $(date -u +%H:%M:%S) UTC: ${NODES[*]}"
echo "They stay dead until up-relay.sh or up-client.sh starts them again."
