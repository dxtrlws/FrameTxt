#!/usr/bin/env bash
# A copy of this checkout to try by hand for longer: http://localhost:8790. Run it again after changing code. The copy
# is replaced and keeps its database and pictures. If the new one doesn't start, the old one comes back.
#
#   testenv/copy.sh
#   COPY_NAME=frametxt-sso testenv/copy.sh     replace a container made another way, with the volumes it has
#   COPY_BIND=0.0.0.0 testenv/copy.sh          open it to the network (default: only this machine)
#
# COPY_PORT changes the port. Only the volumes carry over from the old container, not its other options.
# To remove it all: docker rm -f frametxt-copy && docker volume rm frametxt-copy-config frametxt-copy-assets
set -euo pipefail
cd "$(dirname "$0")/.."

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

if exists "$old"; then
  echo "$old is left from an earlier run. Look at it, then remove it: docker rm $old" >&2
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

echo "Building this checkout"
docker build -q -t "$image" . >/dev/null

if exists "$name"; then
  docker stop "$name" >/dev/null
  docker rename "$name" "$old"
fi

put_back() {
  echo "The new copy didn't start:" >&2
  docker logs "$name" 2>&1 | tail -30 >&2 || true
  docker rm -f "$name" >/dev/null 2>&1 || true
  if exists "$old"; then
    docker rename "$old" "$name"
    docker start "$name" >/dev/null
    echo "The old copy is running again. If the database was updated already, the one from before is in /config/backups." >&2
  fi
  exit 1
}

docker run -d --name "$name" --restart unless-stopped -v "$config:/config" -v "$assets:/assets" \
  -p "$bind:$port:8789" "$image" >/dev/null || put_back
for _ in $(seq 60); do
  if docker exec "$name" python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8789/api/auth/status')" 2>/dev/null; then
    if exists "$old"; then docker rm "$old" >/dev/null; fi  # without -v: its volumes are the new one's
    echo "ok      http://localhost:$port (config: $config, assets: $assets)"
    exit 0
  fi
  sleep 1
done
put_back
