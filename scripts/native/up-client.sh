#!/usr/bin/env bash
# Start clients, one container each. A client is one user: its keys and its history.
#
#   scripts/native/up-client.sh 0 1
#
# Both live on a volume, which outlives the container: a client that was killed comes
# back as the same user, with its messages and with what it still had to send.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

if [ $# -eq 0 ]; then
  echo "usage: $(basename "$0") <number> [number...]" >&2
  exit 64
fi
for index in "$@"; do
  if ! [[ "${index}" =~ ^[0-9]$ ]]; then
    echo "'${index}' is not a client: use 0 to 9" >&2
    exit 64
  fi
done

"$(dirname "${BASH_SOURCE[0]}")/net-up.sh"
"$(dirname "${BASH_SOURCE[0]}")/certs.sh"
require_image
fault_options
certs_options clients

for index in "$@"; do
  name="$(client_name "${index}")"
  port=$((CLIENT_BASE_PORT + index))
  if container_running "${name}"; then
    echo "${name} is already running on http://localhost:${port}"
    continue
  fi
  docker rm --force "${name}" >/dev/null 2>&1 || true
  # Published on this machine only: whoever opens the page reads and writes as the
  # user, and it asks for no password. Inside its container it must listen on every
  # address, or nothing could be published.
  # The volume is not phase 1's, so that the two systems never share a history.
  docker run --detach --init \
    --name "${name}" \
    --hostname "${name}" \
    --label "${LABEL}" \
    --network "${NETWORK}" \
    --publish "127.0.0.1:${port}:8000" \
    --volume "${PREFIX}-native-client-${index}:/data" \
    "${FAULT_OPTIONS[@]}" \
    "${CERTS_OPTIONS[@]}" \
    --env "LINKCHAT_RELAYS=$(roster)" \
    --env "LINKCHAT_NODE_NAME=${name}" \
    --env "LINKCHAT_DATA_DIR=/data" \
    --env "LINKCHAT_PORT=8000" \
    --env "LINKCHAT_HOST=0.0.0.0" \
    "${IMAGE}" client >/dev/null
  echo "started ${name} on http://localhost:${port}"
done
