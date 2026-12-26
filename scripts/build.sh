#!/usr/bin/env bash
# Build the one image every role runs from.
set -euo pipefail
source "$(dirname "$0")/env.sh"
require_docker

cd "${REPO_ROOT}"
docker build --tag "${IMAGE}" .

echo
echo "built ${IMAGE}"
docker image inspect "${IMAGE}" --format 'size: {{.Size}} bytes'
