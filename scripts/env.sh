#!/usr/bin/env bash
# Shared settings, sourced by build.sh. Not meant to be run.

# Git Bash on Windows rewrites arguments that look like Unix paths into
# C:/... before docker sees them. This turns that off for the whole script.
export MSYS_NO_PATHCONV=1

IMAGE="${LINKCHAT_IMAGE:-linkchat:dev}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

require_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "docker is not on PATH." >&2
    echo "On Windows, start Docker Desktop and make sure its CLI is exposed to" >&2
    echo "this shell, then try again." >&2
    exit 127
  fi
}
