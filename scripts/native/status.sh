#!/usr/bin/env bash
# Show every relay: its state, how many of the others it sees, how much it holds.
#
#   scripts/native/status.sh                    asked from any node that is running
#   scripts/native/status.sh 5                  asked from relay 5
#   scripts/native/status.sh linkchat-client-0  asked from that container
#   scripts/native/status.sh --json             for other scripts
#
# During a partition the answer depends on who asks: a node shows only its own side.
# Exit code: 0 if all the relays answered, 1 if one did not.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
require_docker

options=()
from=""
for argument in "$@"; do
  case "${argument}" in
    --json) options+=(--json) ;;
    -*)
      echo "usage: $(basename "$0") [--json] [relay number or container name]" >&2
      exit 64
      ;;
    [0-9]) from="$(relay_name "${argument}")" ;;
    *) from="${argument}" ;;
  esac
done

if [ -z "${from}" ]; then
  from="$(docker ps --filter "label=${LABEL}" --format '{{.Names}}' | sort | head -n 1)"
  if [ -z "${from}" ]; then
    echo "nothing is running. Start it with scripts/native/up.sh" >&2
    exit 1
  fi
elif ! container_running "${from}"; then
  echo "${from} is not running" >&2
  exit 1
fi

[ ${#options[@]} -gt 0 ] || echo "as seen from ${from}:"
docker exec "${from}" python -m linkchat.native inspect "${options[@]}"
