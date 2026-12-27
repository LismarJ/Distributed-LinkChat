#!/usr/bin/env bash
# Remove every container of the native system. The networks and the clients' data stay.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
require_docker

mapfile -t containers < <(docker ps --all --quiet --filter "label=${LABEL}")
if [ ${#containers[@]} -eq 0 ]; then
  echo "nothing to remove"
  exit 0
fi
docker rm --force "${containers[@]}" >/dev/null
echo "removed ${#containers[@]} container(s)"
