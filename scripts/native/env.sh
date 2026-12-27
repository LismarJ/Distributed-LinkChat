#!/usr/bin/env bash
# Shared settings of the native system, sourced by the other scripts. Not run alone.
#
# The addresses are fixed and written here, so that nobody has to be asked where a
# relay is: Docker carries packets, and finds nothing for us (ADR-0021).

# Git Bash on Windows rewrites arguments that look like Unix paths into C:/... before
# docker sees them. This turns that off.
export MSYS_NO_PATHCONV=1

IMAGE="${LINKCHAT_IMAGE:-linkchat:native}" # phase 1 builds linkchat:dev
NETWORK="${LINKCHAT_NETWORK:-linkchat-net}"
NETWORK_B="${LINKCHAT_NETWORK_B:-linkchat-side-b}"

# The first half of every address. Change it if your own network uses 10.77.
SUBNET_PREFIX="${LINKCHAT_SUBNET_PREFIX:-10.77}"

# The names and the port are the defaults of src/linkchat/core/roster.py.
RELAY_PREFIX="linkchat-relay"
RELAY_COUNT=7
RELAY_PORT=7400

# Relay 0 ends in .10, relay 1 in .11, and so on.
FIRST_RELAY_HOST=10

CLIENT_PREFIX="linkchat-client"
# Client 0 is on http://localhost:8100, client 1 on 8101, and so on.
CLIENT_BASE_PORT="${LINKCHAT_CLIENT_BASE_PORT:-8100}"

# Every container of ours carries it, so that `down.sh` finds them all, on whichever
# network a test left them.
LABEL="linkchat.system=native"

relay_name() { echo "${RELAY_PREFIX}-$1"; }
client_name() { echo "${CLIENT_PREFIX}-$1"; }

# relay_ip <index> <1|2>: 1 is NETWORK, and 2 is NETWORK_B.
relay_ip() { echo "${SUBNET_PREFIX}.$2.$((FIRST_RELAY_HOST + $1))"; }

# The value of LINKCHAT_RELAYS, the same in every container. Each relay lists its
# address on both networks, because a partition test moves it to the second one and
# nobody can be told then.
roster() {
  local index entries=()
  for ((index = 0; index < RELAY_COUNT; index++)); do
    entries+=("$(relay_name "${index}")=$(relay_ip "${index}" 1):${RELAY_PORT}+$(relay_ip "${index}" 2):${RELAY_PORT}")
  done
  local IFS=,
  echo "${entries[*]}"
}

require_docker() {
  if ! docker version >/dev/null 2>&1; then
    echo "docker does not answer. Is it installed and running?" >&2
    exit 127
  fi
}

require_image() {
  if ! docker image inspect "${IMAGE}" >/dev/null 2>&1; then
    echo "image ${IMAGE} does not exist. Build it first: scripts/build.sh" >&2
    exit 1
  fi
}

container_running() {
  [ "$(docker inspect --format '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]
}

# our_nodes <relay number or container name>...  Sets NODES to the container names.
# All are checked before anything is done to one. Only ours count, so that a wrong
# name cannot kill something else on this machine.
our_nodes() {
  local node
  NODES=()
  for node in "$@"; do
    if [[ "${node}" =~ ^[0-9]+$ ]]; then
      node="$(relay_name "${node}")"
    fi
    if ! container_running "${node}"; then
      echo "${node} is not running. Nothing was killed." >&2
      exit 1
    fi
    if [ "$(docker inspect --format '{{index .Config.Labels "linkchat.system"}}' "${node}")" != "native" ]; then
      echo "${node} is not part of this system. Nothing was killed." >&2
      exit 1
    fi
    NODES+=("${node}")
  done
}
