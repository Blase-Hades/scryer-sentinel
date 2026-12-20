#!/bin/sh
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if [ "$(id -u)" = "0" ]; then
  if [ "$(id -g cleaner)" != "$PGID" ]; then
    groupmod -o -g "$PGID" cleaner
  fi
  if [ "$(id -u cleaner)" != "$PUID" ]; then
    usermod -o -u "$PUID" cleaner
  fi
  mkdir -p /config
  chown -R "${PUID}:${PGID}" /config
  exec gosu cleaner "$@"
fi

exec "$@"
