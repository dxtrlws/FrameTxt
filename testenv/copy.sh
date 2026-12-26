#!/usr/bin/env bash
# A copy of this checkout to try by hand for longer: http://localhost:8790. Run it again after changing code. The copy
# is replaced and keeps its database and pictures. If the new one doesn't start, or you stop this halfway, the old one
# comes back with the database it had.
#
#   testenv/copy.sh
#   COPY_NAME=frametxt-sso testenv/copy.sh     replace a container made another way, with the volumes it has
#   COPY_BIND=0.0.0.0 testenv/copy.sh          open it to the network (default: only this machine)
#
# It signs in to Plex as the same device as every other test copy (shared.sh), so your account keeps one "FrameTxt".
# COPY_PORT changes the port. Only the volumes carry over from the old container, not its other options.
set -euo pipefail
cd "$(dirname "$0")/.."
. testenv/shared.sh

name=${COPY_NAME:-frametxt-copy}
port=${COPY_PORT:-8790}
bind=${COPY_BIND:-127.0.0.1}
old=$name-old
image=$name:$(date +%Y%m%d-%H%M%S)

exists() { docker container inspect "$1" >/dev/null 2>&1; }

# What a folder is mounted from in the copy there is now, also a volume Docker named itself.
mounted() {
  exists "$name" || return 0
  docker container inspect "$name" --format \
    "{{range .Mounts}}{{if eq .Destination \"$1\"}}{{if eq .Type \"volume\"}}{{.Name}}{{else}}{{.Source}}{{end}}{{end}}{{end}}"
}

in_config() { docker run --rm --entrypoint sh -v "$config:/config" "$image" -c "cd /config && $1"; }

answers() {
  for _ in $(seq 60); do
    docker exec "$1" python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8789/api/auth/status')" \
      >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

if exists "$old"; then
  # Killed halfway last time. The old container is the only record of which volumes the copy uses: never drop it unseen.
  echo "$old is left from a run that was cut off. Its database from before is in before-copy/ in its /config." >&2
  echo "If $name works: docker rm $old" >&2
  echo "If it doesn't, or isn't there: docker rm -f $name; docker rename $old $name; docker start $name" >&2
  exit 1
fi
if exists "$name" && [ "$(docker container inspect "$name" --format '{{.HostConfig.AutoRemove}}')" = true ]; then
  echo "$name was started with --rm, so stopping it would delete its unnamed volumes. Copy its data out first." >&2
  exit 1
fi

config=$(mounted /config)
assets=$(mounted /assets)
config=${config:-$name-config}
assets=${assets:-$name-assets}

prepare_shared
echo "Building this checkout"
docker build -q -t "$image" . >/dev/null

replacing=false
if exists "$name"; then replacing=true; fi
saved=false

put_back() {
  trap - EXIT
  trap '' INT TERM
  set +e
  echo "The new copy isn't running." >&2
  if [ "$replacing" = false ]; then
    docker logs "$name" 2>&1 | tail -30 >&2
    docker rm -f "$name" >/dev/null 2>&1
    docker rmi "$image" >/dev/null 2>&1
    exit 1
  fi
  if exists "$old"; then
    docker logs "$name" 2>&1 | tail -30 >&2
    docker rm -f "$name" >/dev/null 2>&1
    docker rename "$old" "$name"
  fi
  if [ "$saved" = true ]; then
    # The new one may have updated the database already, and older code can't open that.
    in_config 'rm -f frametxt.db frametxt.db-wal frametxt.db-shm && cp -p before-copy/* . && rm -r before-copy' ||
      echo "Couldn't put its database back: it's in before-copy/ in /config." >&2
  fi
  docker start "$name" >/dev/null
  docker rmi "$image" >/dev/null 2>&1
  if answers "$name"; then
    echo "The old copy is running again, as it was." >&2
  else
    echo "The old copy doesn't answer either: docker logs $name" >&2
  fi
  exit 1
}
trap put_back EXIT
trap 'exit 1' INT TERM

if [ "$replacing" = true ]; then
  docker stop "$name" >/dev/null
  in_config 'rm -rf before-copy && mkdir before-copy && for f in frametxt.db*; do [ ! -f "$f" ] || cp -p "$f" before-copy/; done
    [ -f before-copy/frametxt.db ]'
  saved=true
  docker rename "$name" "$old"
fi
docker run -d --name "$name" --restart unless-stopped -v "$config:/config" -v "$assets:/assets" \
  -e "FRAMETXT_PLEX_CLIENT_ID=$(setting FRAMETXT_PLEX_CLIENT_ID)" -p "$bind:$port:8789" "$image" >/dev/null
answers "$name"

trap - EXIT INT TERM
if [ "$replacing" = true ]; then
  before=$(docker container inspect "$old" --format '{{.Config.Image}}')
  docker rm "$old" >/dev/null  # without -v: its volumes are the new one's
  case $before in "$name":*) docker rmi "$before" >/dev/null 2>&1 || true ;; esac  # one this script built
  in_config 'rm -rf before-copy'
fi
echo "ok      http://localhost:$port (config: $config, assets: $assets)"
