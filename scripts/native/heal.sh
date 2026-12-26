#!/usr/bin/env bash
# End every partition and every injected fault. What was killed stays dead.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"

# "[]" is no rules. An empty file would be a mistake, and the old rules would stay.
write_faults "[]"

require_docker
mapfile -t moved < <(docker ps --filter "label=${LABEL}" --filter "network=${NETWORK_B}" --format '{{.Names}}')
[ ${#moved[@]} -eq 0 ] || move_nodes "${NETWORK_B}" "${NETWORK}" 1 "${moved[@]}"
echo "healed at $(date -u +%H:%M:%S) UTC"
