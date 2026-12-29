#!/usr/bin/env bash
# Break the system in one of the ways it must survive, and check that nothing was lost.
#
#   scripts/native/scenario.sh                 lists the scenarios
#   scripts/native/scenario.sh two-nodes       runs one, or several
#   scripts/native/scenario.sh all             runs all of them
#
# Each starts seven relays and two clients of its own, called linkchat-test-..., and
# removes them at the end. What up.sh started, and your conversations, are not touched.
# While one runs, its two pages are on http://localhost:8200 and 8201.
#
# The image is built first, so that what is tested is the code as it is now.
# LINKCHAT_SKIP_BUILD=1 uses the image that exists.
# Exit code: 0 if all passed, 1 if one failed.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })"

export LINKCHAT_PREFIX=linkchat-test
export LINKCHAT_NETWORK=linkchat-test-net
export LINKCHAT_NETWORK_B=linkchat-test-side-b
export LINKCHAT_SUBNET_PREFIX=10.78
export LINKCHAT_CLIENT_BASE_PORT=8200
source "${HERE}/env.sh"
export LINKCHAT_FAULTS_DIR="${REPO_ROOT}/data/scenario-faults"
export LINKCHAT_CERTS_ROOT="${REPO_ROOT}/data/scenario-certs"

# Only the standard library is used, so any Python 3.11 or newer will do.
if command -v uv >/dev/null 2>&1; then
  python=(uv run --no-project python)
else
  python=(python3)
fi

if [ $# -gt 0 ]; then
  require_docker
  if [ -z "${LINKCHAT_SKIP_BUILD:-}" ]; then
    echo "building the image..."
    "${HERE}/../build.sh" >/dev/null
  fi
fi
exec "${python[@]}" "${HERE}/scenarios.py" "$@"
