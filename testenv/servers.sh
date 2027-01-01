#!/usr/bin/env bash
# The test media servers, shared by every checkout and worktree, and FrameTxt built from this one.
#
#   testenv/servers.sh up [server...]          start and set up the servers and AURA, and FrameTxt at http://localhost:8790
#   testenv/servers.sh check [server...]       send a card to each test server through FrameTxt and put it back, and try artists' cards
#   testenv/servers.sh check home [server...]  the same on your own servers, on the one episode in HOME_EPISODE
#   testenv/servers.sh put-back [server...]    put that episode's original back after a home check that was cut off
#   testenv/servers.sh status                  which servers are up, and their versions
#   testenv/servers.sh down                    stop the servers and this checkout's FrameTxt, keep the data
#   testenv/servers.sh reset                   start over: delete the data, but not Tofa's
#   testenv/servers.sh claim-tofa              sign the test Tofa in to a tofa.tv account, once
#   testenv/servers.sh forget-tofa             delete the test Tofa's data, and its claim with it
#
# Servers: plex, jellyfin, emby, tofa, and aura for artists' cards. None named means all of them. Guide: testenv/README.md.
set -euo pipefail
cd "$(dirname "$0")/.."
. testenv/shared.sh

usage() { sed -n '2,/^set /p' testenv/servers.sh | sed '$d; s/^# \{0,1\}//'; }

command=${1:-help}
[ $# = 0 ] || shift
case $command in
  up | check | put-back) ;;
  status | down | reset | claim-tofa | forget-tofa) [ $# = 0 ] || { usage >&2; exit 2; } ;;
  help | -h | --help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac
for name in "$@"; do
  case $command:$name in
    *:plex | *:jellyfin | *:emby | *:tofa) ;;
    up:aura | check:aura) [ "$1" != home ] || { usage >&2; exit 2; } ;;
    check:home) [ "$1" = home ] || { usage >&2; exit 2; } ;;
    *) echo "Unknown server: $name" >&2; usage >&2; exit 2 ;;
  esac
done

docker info >/dev/null 2>&1 || { echo "Docker isn't running, or this shell may not use it." >&2; exit 1; }
prepare_shared

id=$(printf %s "$PWD" | cksum | cut -d' ' -f1)
branch=$(git branch --show-current 2>/dev/null || true)
export TESTENV_SHARED=$shared TESTENV_WORKTREE=$PWD TESTENV_IMAGE=frametxt:testenv-$id
app_project=frametxt-app-$id
busy=frametxt-testenv-busy
tofa_volume=frametxt-testenv_tofa-data

servers() { COMPOSE_IGNORE_ORPHANS=true docker compose --env-file "$shared/.env" -f testenv/compose.yml "$@"; }
app() { docker compose --env-file "$shared/.env" -p "$app_project" -f testenv/app.yml "$@"; }
build() {
  echo "Building this checkout"
  app build -q frametxt
}

# One command at a time uses the servers. A container with a fixed name is the turn: Docker makes only one of those, also
# when the others are in another worktree. It goes away by itself after four hours if this was killed.
take_turn() {
  local out who said=
  until out=$(docker run -d --rm --name "$busy" --network none --label "frametxt.who=${branch:-$PWD} ($1)" busybox:1 sleep 14400 2>&1); do
    if ! who=$(docker container inspect "$busy" --format '{{index .Config.Labels "frametxt.who"}}' 2>/dev/null); then
      case $out in
        *"already in use"*) sleep 1; continue ;;  # it finished just now
        *) echo "$out" >&2; exit 1 ;;
      esac
    fi
    if [ "$who" != "$said" ]; then
      echo "Waiting: the test servers are in use by $who. If that was killed: docker rm -f $busy"
      said=$who
    fi
    sleep 5
  done
  turn=$(tail -1 <<<"$out")  # by its id: after four hours the name can be someone else's turn
  trap 'trap "" INT TERM; end_check_auras || true; docker rm -f "$turn" >/dev/null 2>&1' EXIT
  trap 'exit 130' INT TERM
}

# The media servers among the names, or all of them without names.
start_servers() {
  local name media=()
  for name in "$@"; do [ "$name" = aura ] || media+=("$name"); done
  [ $# != 0 ] || media=(plex jellyfin emby tofa)
  docker volume inspect "$tofa_volume" >/dev/null 2>&1 || docker volume create "$tofa_volume" >/dev/null
  [ ${#media[@]} = 0 ] || servers up -d --quiet-pull "${media[@]}"
}

wants_aura() { [ $# = 0 ] || [[ " $* " == *" aura "* ]]; }

# The newest one, unless AURA_TAG says which. Without internet, the one that's here.
pull_aura() { servers pull -q aura || echo "Couldn't look for a newer AURA, so this uses the one that's here."; }

# The one to try by hand, after `setup` wrote its settings. Made anew so it reads them; what's saved in it stays.
start_aura() {
  [ -f "$shared/data/aura/config.yaml" ] || return 1  # `setup` said why; AURA would wait for it forever
  pull_aura
  servers up -d --quiet-pull --force-recreate aura && app run --rm tools aura
}

# The ones only a check uses. Before it starts, with the turn taken, every worktree's are removed: one that was killed leaves its
# own, and a check would find those by the same name. Afterwards only this one's, as the turn can be someone else's by then.
auras_started=
start_check_auras() {
  remove_check_auras
  auras_started=1
  pull_aura
  app up -d --quiet-pull aura-plex aura-jellyfin || echo "The checks with artists' cards can't run: their AURA didn't start."
}
end_check_auras() { [ -z "$auras_started" ] || remove_check_auras --filter "label=com.docker.compose.project=$app_project"; }
remove_check_auras() {
  local left
  left=$(docker ps -aq --filter label=frametxt.aura-check "$@") || return 0
  # shellcheck disable=SC2086 # one word for each
  [ -z "$left" ] || docker rm -f -v $left >/dev/null 2>&1 || true
  volume_gone "${app_project}_aura-check" 2>/dev/null || true
}

# FrameTxt to click around in. Only one can have the port, so say who does instead of failing with Docker's error.
start_app() {
  local port taken
  port=$(setting FRAMETXT_TEST_PORT 8790)
  taken=$(docker ps --filter "publish=$port" --format '{{.Names}} {{.Label "com.docker.compose.project"}}' | awk -v own="$app_project" '$2 != own { print $1 }')
  if [ -n "$taken" ]; then
    echo "The servers are up, but not FrameTxt: $taken has port $port. Run \`docker stop $taken\` and this again. \`check\` works either way." >&2
    return 1
  fi
  app up -d --quiet-pull || return 1
  echo "FrameTxt: http://localhost:$port"
}

started() { docker network inspect frametxt-testenv_default >/dev/null 2>&1; }
volume_gone() { ! docker volume inspect "$1" >/dev/null 2>&1 || docker volume rm "$1" >/dev/null; }

# What worktrees that were deleted since left in Docker. One Git still lists, or whose parent folder is gone as well, may
# be on a disk that isn't there now.
clean_up_after_worktrees() {
  local listed name path
  listed=$(git worktree list --porcelain 2>/dev/null) || return 0
  deleted() { [ ! -d "$1" ] && [ -d "$(dirname "$1")" ] && ! grep -qxF "worktree $1" <<<"$listed"; }
  docker volume ls -q --filter label=frametxt.worktree | while read -r name; do
    path=$(docker volume inspect "$name" --format '{{index .Labels "frametxt.worktree"}}')
    deleted "$path" || continue
    docker ps -aq --filter "volume=$name" | while read -r container; do docker rm -f "$container" >/dev/null; done
    docker volume rm "$name" >/dev/null && echo "Removed $name (of $path, which is gone)"
  done
  docker images --filter label=frametxt.worktree --format '{{.Repository}}:{{.Tag}}' | grep '^frametxt:testenv-' | while read -r name; do
    path=$(docker image inspect "$name" --format '{{index .Config.Labels "frametxt.worktree"}}')
    deleted "$path" || continue
    docker rmi "$name" >/dev/null && echo "Removed $name (of $path, which is gone)"
  done || true
}

case $command in
  up)
    if [ "$*" = aura ] && ! started; then
      echo "AURA needs a media server: testenv/servers.sh up" >&2
      exit 1
    fi
    build
    take_turn "starting the servers"
    start_servers "$@"
    failed=0
    app run --rm tools setup "$@" || failed=1
    if wants_aura "$@"; then start_aura || failed=1; fi
    start_app || failed=1
    exit $failed
    ;;
  check)
    build
    if [ "${1:-}" != home ] && ! started; then
      echo "Start the servers first: testenv/servers.sh up" >&2
      exit 1
    fi
    if [ "${1:-}" = home ]; then
      shift
      take_turn "checking home servers"
      app run --rm home check "$@"
    else
      take_turn "running a check"
      if wants_aura "$@"; then start_check_auras; fi
      app run --rm tools check "$@"
    fi
    ;;
  put-back)
    build
    take_turn "putting a picture back"
    app run --rm home put-back "$@"
    ;;
  status)
    build
    started || { echo "Not started yet: testenv/servers.sh up"; exit 1; }
    take_turn "looking at the servers"  # it signs in to Jellyfin, which signs a running check out
    app run --rm tools status
    ;;
  down)
    take_turn "stopping the servers"
    app down
    servers stop
    ;;
  reset)
    take_turn "starting over"
    app down -v
    servers rm -s -f -v jellyfin emby plex aura
    for kind in jellyfin emby plex aura; do volume_gone "frametxt-testenv_$kind-config"; done
    clean_up_after_worktrees
    echo "Deleted the test servers' data and this checkout's FrameTxt. Tofa is as it was. Start again: testenv/servers.sh up"
    ;;
  claim-tofa)
    build
    take_turn "claiming Tofa"
    start_servers tofa
    app run --rm tools tofa
    app run --rm tools setup tofa
    ;;
  forget-tofa)
    take_turn "forgetting Tofa"
    servers rm -s -f -v tofa
    volume_gone "$tofa_volume"
    rm -f "$shared/data/tofa.key" "$shared/data/tofa.sign-in"
    sed 's/^TOFA_API_KEY=.*/# TOFA_API_KEY=/' "$shared/.env" >"$shared/.env.new"  # its key went with it
    chmod 600 "$shared/.env.new"
    mv "$shared/.env.new" "$shared/.env"
    echo "The test Tofa's data is gone. It's still listed in the tofa.tv account it was claimed with: remove \"FrameTxt test\" there."
    ;;
esac
