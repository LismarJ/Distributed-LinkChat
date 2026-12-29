#!/usr/bin/env bash
# Start relays, one container each.
#
#   scripts/native/up-relay.sh          all of them
#   scripts/native/up-relay.sh 3 5      only those two
#
# Any order works: a relay that cannot find another yet just tries again. One that is
# not running is replaced by a new, empty container with the same name and address.
#
# There is no --restart: a dead relay stays dead until someone runs this. Docker
# bringing it back would be Docker doing the recovery (ADR-0026).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

indices=("$@")
if [ ${#indices[@]} -eq 0 ]; then
  mapfile -t indices < <(seq 0 $((RELAY_COUNT - 1)))
fi
for index in "${indices[@]}"; do
  if ! [[ "${index}" =~ ^[0-9]$ ]] || [ "${index}" -ge "${RELAY_COUNT}" ]; then
    echo "'${index}' is not a relay: use 0 to $((RELAY_COUNT - 1))" >&2
    exit 64
  fi
done

"$(dirname "${BASH_SOURCE[0]}")/net-up.sh"
"$(dirname "${BASH_SOURCE[0]}")/certs.sh"
require_image
fault_options

for index in "${indices[@]}"; do
  name="$(relay_name "${index}")"
  if container_running "${name}"; then
    echo "${name} is already running"
    continue
  fi
  docker rm --force "${name}" >/dev/null 2>&1 || true
  certs_options "${name}"
  # --init: a small first process that passes signals on, so that stopping the
  # container stops the relay properly.
  # --user: only the user who made its key can read it. A relay writes no file, so it
  # needs nothing from the user of the image.
  docker run --detach --init \
    --name "${name}" \
    --hostname "${name}" \
    --label "${LABEL}" \
    --network "${NETWORK}" \
    --ip "$(relay_ip "${index}" 1)" \
    --user "$(id -u):$(id -g)" \
    "${FAULT_OPTIONS[@]}" \
    "${CERTS_OPTIONS[@]}" \
    --env "LINKCHAT_RELAYS=$(roster)" \
    --env "LINKCHAT_NODE_NAME=${name}" \
    --env "LINKCHAT_RELAY_PORT=${RELAY_PORT}" \
    "${IMAGE}" relay >/dev/null
  echo "started ${name} at $(relay_ip "${index}" 1)"
done
