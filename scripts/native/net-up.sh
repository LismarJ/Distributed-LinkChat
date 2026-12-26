#!/usr/bin/env bash
# Create the two networks. Safe to run again.
#
# Everything lives on the first. The second is empty until a partition test moves some
# containers to it, but it exists from the start: every relay lists an address there,
# and without the network the packets sent to it would leave this machine.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
require_docker

subnet_of() {
  docker network inspect "$1" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}' 2>/dev/null
}

# create <network> <1|2>
create() {
  local name="$1" subnet="${SUBNET_PREFIX}.$2.0/24" existing
  if existing="$(subnet_of "${name}")"; then
    if [ "${existing}" != "${subnet}" ]; then
      echo "network ${name} exists with the addresses ${existing}, not ${subnet}." >&2
      echo "Phase 1 left one like that. If nothing uses it, remove it and try again:" >&2
      echo "  docker network rm ${name}" >&2
      exit 1
    fi
    echo "network ${name} already exists (${subnet})"
    return
  fi
  # A container started without --ip gets an address from the upper half, so it can
  # never take the one of a relay that is down.
  if ! docker network create --subnet "${subnet}" \
    --ip-range "${SUBNET_PREFIX}.$2.128/25" "${name}" >/dev/null; then
    echo "could not create ${name}. If its addresses are in use, choose others:" >&2
    echo "  export LINKCHAT_SUBNET_PREFIX=10.78" >&2
    exit 1
  fi
  echo "created network ${name} (${subnet})"
}

create "${NETWORK}" 1
create "${NETWORK_B}" 2
