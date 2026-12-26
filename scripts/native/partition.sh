#!/usr/bin/env bash
# Split the network in two: the nodes named here on one side, all the others on the
# other. Nobody dies. The two sides just stop hearing each other.
#
#   scripts/native/partition.sh 0 1 linkchat-client-1
#   scripts/native/partition.sh --network 0 1 2 linkchat-client-1
#
# Without --network, the programs lose the calls between the two sides themselves, by
# the rules this writes in the fault file. With it, the containers move to another
# Docker network, so the split is real. `heal.sh` ends either.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

usage() {
  echo "usage: $(basename "$0") [--network] <relay number or container name> [more...]" >&2
  exit 64
}

move=false
if [ "${1:-}" = "--network" ]; then
  move=true
  shift
fi
[ $# -gt 0 ] || usage

relays=()
clients=()
for ((index = 0; index < RELAY_COUNT; index++)); do relays+=("$(relay_name "${index}")"); done
for index in {0..9}; do clients+=("$(client_name "${index}")"); done

# has <wanted> <name>...
has() {
  local wanted="$1" name
  shift
  for name in "$@"; do [ "${name}" != "${wanted}" ] || return 0; done
  return 1
}

here=()
for node in "$@"; do
  if [[ "${node}" =~ ^[0-9]+$ ]]; then node="$(relay_name "${node}")"; fi
  if ! has "${node}" "${relays[@]}" "${clients[@]}"; then
    echo "${node} is not a relay or a client. Nothing was changed." >&2
    usage
  fi
  here+=("${node}")
done

if "${move}"; then
  require_docker
  our_nodes "${here[@]}"
  move_nodes "${NETWORK}" "${NETWORK_B}" 2 "${NODES[@]}"
else
  # Only relays are called, so only they appear as the end of a call.
  here_relays=()
  there=()
  there_relays=()
  for node in "${relays[@]}"; do
    if has "${node}" "${here[@]}"; then
      here_relays+=("${node}")
    else
      there+=("${node}")
      there_relays+=("${node}")
    fi
  done
  for node in "${clients[@]}"; do has "${node}" "${here[@]}" || there+=("${node}"); done

  names() { printf '"%s"\n' "$@" | paste -sd, -; }
  # A rule is for one direction, so a split takes two.
  rules=()
  if [ ${#there_relays[@]} -gt 0 ]; then
    rules+=("{\"from\": [$(names "${here[@]}")], \"to\": [$(names "${there_relays[@]}")], \"drop\": true}")
  fi
  if [ ${#here_relays[@]} -gt 0 ]; then
    rules+=("{\"from\": [$(names "${there[@]}")], \"to\": [$(names "${here_relays[@]}")], \"drop\": true}")
  fi
  write_faults "[$(printf '%s\n' "${rules[@]}" | paste -sd, -)]"
fi

echo "split at $(date -u +%H:%M:%S) UTC. Alone on one side: ${here[*]}"
echo "See each side with: status.sh <container name>. End it with: heal.sh"
