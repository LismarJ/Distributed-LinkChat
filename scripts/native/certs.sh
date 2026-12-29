#!/usr/bin/env bash
# Make the certificates of the seven relays, if they are missing. `up.sh` runs it.
#
# They stay on this machine, in certs/, which git ignores. They last a year. To replace
# them, stop the system with down.sh, delete the folder and run this again.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })" # for Python

names=()
missing=false
for ((index = 0; index < RELAY_COUNT; index++)); do
  names+=("$(relay_name "${index}")")
done
for file in ca/ca.key ca/ca.pem clients/ca.pem "${names[@]/%//relay.key}" "${names[@]/%//relay.pem}"; do
  [ -f "${CERTS_ROOT}/${file}" ] || missing=true
done
if ! "${missing}"; then
  echo "certificates already exist (${CERTS_ROOT})"
  exit 0
fi

# It needs the library `cryptography`, which the project already has.
if command -v uv >/dev/null 2>&1; then
  python=(uv run --quiet --project "${REPO_ROOT}" python)
elif [ -x "${REPO_ROOT}/.venv/bin/python" ]; then
  python=("${REPO_ROOT}/.venv/bin/python")
else
  python=(python3)
fi
"${python[@]}" "${HERE}/certs.py" "${CERTS_ROOT}" "${names[@]}"
