#!/bin/sh
# Container entrypoint for SentrioPulse on Render (see Dockerfile.render).
#
# Render mounts a persistent disk (here /var/data) owned by root and typically
# *not* writable by a non-root app user. The container therefore starts as root,
# creates the data directory, hands it to the app user (uid 1000), and only then
# drops privileges to run the server. Running the server itself as non-root keeps
# the blast radius small; root is used solely for this one-time chown.
set -e

DATA_DIR="${DATA_DIR:-/var/data}"
APP_UID="${APP_UID:-1000}"
APP_GID="${APP_GID:-1000}"

if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR" "$DATA_DIR/backups"
  # Best effort: a chown failure (e.g. a read-only or already-correct mount) must
  # not stop the boot.
  chown -R "$APP_UID:$APP_GID" "$DATA_DIR" 2>/dev/null || true

  if command -v setpriv >/dev/null 2>&1; then
    exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --clear-groups "$@"
  fi
  # Fallback when util-linux' setpriv is unavailable.
  exec su -s /bin/sh -c "$(printf '%s ' "$@")" "$APP_UID"
fi

# Already running as a non-root user (e.g. a local `docker run --user`).
exec "$@"
