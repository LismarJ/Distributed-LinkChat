#!/usr/bin/env bash
# Build the one image every role runs from.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/native/env.sh
require_docker

docker build --tag "${IMAGE}" .

echo
echo "built ${IMAGE}"
docker image inspect "${IMAGE}" --format 'size: {{.Size}} bytes'
