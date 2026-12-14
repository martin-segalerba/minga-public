#!/bin/sh
# Entrypoint of the server image and the way to run one-off commands on it,
# e.g. `fly ssh console -C "/app/run python -m minga init"`. It sets the data
# paths, makes sure the volume is writable by the app user, and runs the
# command as that user, so files created by a one-off command don't end up
# owned by root.
set -eu
DATA="${MINGA_DATA_DIR:-/data}"
export MINGA_DB="${MINGA_DB:-$DATA/minga.db}"
export MINGA_STORAGE_DIR="${MINGA_STORAGE_DIR:-$DATA/files}"
export MINGA_PUBLISH_DIR="${MINGA_PUBLISH_DIR:-$DATA/published}"
export MINGA_OUTBOX_DIR="${MINGA_OUTBOX_DIR:-$DATA/outbox}"
mkdir -p "$DATA" "$MINGA_STORAGE_DIR" "$MINGA_PUBLISH_DIR" "$MINGA_OUTBOX_DIR"
if [ "$(id -u)" = "0" ]; then
  chown -R minga:minga "$DATA"
  exec setpriv --reuid=10001 --regid=10001 --init-groups "$@"
fi
exec "$@"
