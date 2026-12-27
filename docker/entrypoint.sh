#!/bin/sh
# One role per container. `exec` puts Python in the place of this shell, so that the
# signal that stops the container reaches the program.
set -eu

case "${1:-}" in
  relay) exec python -m linkchat.native relay ;;
  client) exec python -m linkchat.client_app ;;
esac

echo "usage: docker run <image> relay|client" >&2
exit 64
