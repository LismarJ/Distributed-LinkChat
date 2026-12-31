#!/usr/bin/env bash
# Draw the C4 views again, after a change in workspace.dsl. It needs only Docker.
set -euo pipefail

# Git Bash on Windows rewrites arguments that look like Unix paths. This turns that off.
export MSYS_NO_PATHCONV=1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })"

VIEWS=(Architecture ClientDesign RelayDesign RunningSystem CodeDependencies)
STRUCTURIZR=structurizr/structurizr:2026.10.26
PLANTUML=plantuml/plantuml:1.2026.10

build="${HERE}/build"
mkdir -p "${build}"
trap 'rm -rf "${build}"' EXIT

docker run --rm --volume "${HERE}:/c4" "${STRUCTURIZR}" \
  export -workspace /c4/workspace.dsl -format plantuml -output /c4/build
docker run --rm --volume "${build}:/build" "${PLANTUML}" -tsvg "/build/*.puml"
for view in "${VIEWS[@]}"; do
  mv "${build}/structurizr-${view}.svg" "${HERE}/${view}.svg"
done
echo "drew ${#VIEWS[@]} views in ${HERE}"
