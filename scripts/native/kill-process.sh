#!/usr/bin/env bash
# Kill the program inside containers at the same time, as a crash would.
#
#   scripts/native/kill-process.sh 1 3                  relays 1 and 3
#   scripts/native/kill-process.sh 1 linkchat-client-0  a relay and a client
#
# A node runs one program, so its container stops with it, and nothing starts either
# again. For the other nodes it differs from kill-nodes.sh in one thing: here the
# system is still up for a moment and can say that the connections are closed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
require_docker

if [ $# -eq 0 ]; then
  echo "usage: $(basename "$0") <relay number or container name> [more...]" >&2
  exit 64
fi
our_nodes "$@"

# -1 is every process but the container's first one, which --init put there. That one
# then ends by itself, with the exit code of the program.
for node in "${NODES[@]}"; do
  docker exec "${node}" sh -c 'kill -KILL -1' >/dev/null 2>&1 &
done
wait

for node in "${NODES[@]}"; do
  for _ in {1..50}; do
    container_running "${node}" || continue 2
    sleep 0.1
  done
  echo "${node} is still running: its program was not killed." >&2
  exit 1
done
echo "killed at $(date -u +%H:%M:%S) UTC, only the program: ${NODES[*]}"
echo "They stay dead until up-relay.sh or up-client.sh starts them again."
