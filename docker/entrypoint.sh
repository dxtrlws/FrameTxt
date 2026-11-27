#!/bin/sh
# Runs FrameTxt as PUID:PGID when PUID is set (Unraid uses 99:100), so the files it writes in
# /config, /assets and /media belong to that user. Without PUID it runs as root, as before.
set -e

if [ "$(id -u)" = "0" ] && [ -n "${PUID:-}" ]; then
  PGID="${PGID:-$PUID}"
  case "$PUID:$PGID" in
    *[!0-9:]*) echo "FrameTxt: PUID and PGID must be numbers (got $PUID:$PGID)" >&2; exit 1 ;;
  esac
  # Give the app its own folders (not /media: that's yours). Only touches them when something
  # in them belongs to someone else, e.g. the first start after setting PUID.
  for dir in "${FRAMETXT_CONFIG:-/config}" "${FRAMETXT_ASSETS:-/assets}"; do
    mkdir -p "$dir"
    if [ -n "$(find "$dir" \( ! -user "$PUID" -o ! -group "$PGID" \) -print -quit)" ]; then
      echo "FrameTxt: giving $dir to $PUID:$PGID"
      chown -R "$PUID:$PGID" "$dir"
    fi
  done
  export HOME="${FRAMETXT_CONFIG:-/config}"
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi

exec "$@"
