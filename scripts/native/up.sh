#!/usr/bin/env bash
# Start everything: the seven relays and two clients. Then wait until it can be used.
#
# All at the same time and in no order, on purpose: no node is special, and none has to
# be first. Safe to run again: what is already running stays as it is, so this is also how
# to bring back what a test killed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

HERE="$(dirname "${BASH_SOURCE[0]}")"
CLIENTS=2
WAIT_S=60

# Split, the relays would never find each other, and this would wait in vain.
if [ -f "${FAULTS_FILE}" ] && [ "$(cat "${FAULTS_FILE}")" != "[]" ]; then
  echo "a partition or another fault is still on. End it first: scripts/native/heal.sh" >&2
  exit 1
fi

"${HERE}/net-up.sh"
"${HERE}/certs.sh" # before several of them try to
require_image

nodes=()
for ((index = 0; index < RELAY_COUNT; index++)); do nodes+=("relay ${index}"); done
for ((index = 0; index < CLIENTS; index++)); do nodes+=("client ${index}"); done

fault_options # makes the fault file, before several of them try to
starting=()
while read -r role index; do
  "${HERE}/up-${role}.sh" "${index}" </dev/null | grep -v '^network \|^certificates ' &
  starting+=($!)
done < <(printf '%s\n' "${nodes[@]}" | shuf)
for process in "${starting[@]}"; do wait "${process}"; done

# How many relays are ready and see all the others.
relays_ready() {
  { "${HERE}/status.sh" --json || true; } | grep '"state": "ready"' | grep -vc ': false' || true
}

wait_for() {
  local what="$1" deadline=$((SECONDS + WAIT_S))
  shift
  until "$@"; do
    if [ "${SECONDS}" -ge "${deadline}" ]; then
      echo "waited ${WAIT_S} seconds for ${what}. Look at: docker logs <container>" >&2
      exit 1
    fi
    sleep 0.5
  done
}
all_relays_ready() { [ "$(relays_ready)" -eq "${RELAY_COUNT}" ]; }
client_answers() { curl --silent --fail --output /dev/null "http://127.0.0.1:$1/api/me"; }

echo "waiting for the relays to find each other..."
wait_for "the relays" all_relays_ready
for ((index = 0; index < CLIENTS; index++)); do
  wait_for "$(client_name "${index}")" client_answers "$((CLIENT_BASE_PORT + index))"
done

echo
"${HERE}/status.sh"
echo
for ((index = 0; index < CLIENTS; index++)); do
  echo "$(client_name "${index}"): http://localhost:$((CLIENT_BASE_PORT + index))"
done
