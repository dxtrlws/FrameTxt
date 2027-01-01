#!/usr/bin/env bash
# Updates a new install of a published FrameTxt to another image, as people do, and checks that they can still
# get in and that nothing is lost.
#
#   testenv/upgrade.sh                        the latest release to this checkout
#   testenv/upgrade.sh 2.3.1                  that release to this checkout
#   testenv/upgrade.sh 2.3.1 <image>          that release to an image that's already built or published
#
# Runs in its own container and volumes and removes them afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."

published=ghcr.io/dxtrlws/frametxt
from=$published:${1:-latest}
to=${2:-}
name=frametxt-upgrade-$$
work=$(mktemp -d)
owner='{"username":"owner","password":"upgrade-check-1"}'

clean_up() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker volume rm "$name-config" "$name-assets" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap clean_up EXIT

fail() {
  echo "FAILED  $1"
  docker logs "$name" 2>&1 | tail -30 || true
  exit 1
}

# As docker-compose.yml runs it: read-only, few rights, not root.
start() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker run -d --name "$name" --read-only --tmpfs /tmp --cap-drop ALL --cap-add CHOWN --cap-add SETUID --cap-add SETGID \
    --security-opt no-new-privileges:true -e PUID=1000 -e PGID=1000 -e FRAMETXT_UPDATE_CHECK=0 \
    -e FRAMETXT_SYNC_HOURS=0 \
    -v "$name-config:/config" -v "$name-assets:/assets" -p 127.0.0.1::8789 "$1" >/dev/null
  url=http://$(docker port "$name" 8789/tcp 2>/dev/null | head -1) || fail "$1 didn't start"
  for _ in $(seq 60); do
    curl -sf "$url/api/auth/status" >/dev/null && return
    sleep 1
  done
  fail "$1 didn't start"
}

send() { curl -sf -H 'X-FrameTxt: 1' -H 'Content-Type: application/json' -d "$owner" "$@" >/dev/null; }
about() { curl -sf -b "$work/cookies" "$url/api/about"; }
version() { about | sed -E 's/^\{"version":"([^"]+)".*/\1/'; }

# A show with a card, written straight into the database, whatever columns that version has. And an artist's card (from AURA) on
# three servers, if that version knows about those: the main one, one that was it before, and one that never was.
add_card() {
  docker exec -i -u 1000:1000 "$name" python - <<'PY'
import sqlite3

con = sqlite3.connect("/config/frametxt.db", timeout=30)


def insert(table, **values):
    for _, column, kind, required, default, key in con.execute(f"pragma table_info({table})"):
        if key or column in values or not required or default is not None:
            continue
        kind = kind.upper()
        values[column] = (
            0 if any(k in kind for k in ("INT", "BOOL", "FLOAT")) else
            "2026-01-01 00:00:00" if "DATE" in kind else "{}" if "JSON" in kind else "x"
        )
    marks = ",".join("?" * len(values))
    return con.execute(f"insert into {table} ({','.join(values)}) values ({marks})", list(values.values())).lastrowid


library = insert("library", server_id=insert("media_server", kind="jellyfin", name="Main"))
show = insert("show", library_id=library)
insert("theme", show_id=show)
episode = insert("episode", show_id=show, remote_id="101")
insert("still", episode_id=episode, source="tmdb")
card = insert("card", episode_id=episode, status="approved")
insert("card_version", card_id=card, version_no=1)

if "in_original" in {column[1] for column in con.execute("pragma table_info(episode_link)")}:  # 2.3.0
    judged = {"judged_thumb": "t", "judged_image": "img@2026-12-01T00:00:00", "in_original": 1}
    insert("artist_card", episode_id=episode, image_id="img", modified_at="2026-12-01 00:00:00.000000", on_server=1, **judged)
    for name in ("Was main", "Never main"):
        server = insert("media_server", kind="jellyfin", role="extra", name=name)
        insert("episode_link", episode_id=episode, server_id=server, remote_id="1", state="artist", artist_there=1, **judged)
        insert("event", entity_type="plex_server", entity_id=server, action="server_connected" if name == "Was main" else "server_added")
con.commit()
PY
}

# How many rows each table with something of the owner's has.
rows() {
  docker exec -i -u 1000:1000 "$name" python - <<'PY'
import sqlite3

con = sqlite3.connect("/config/frametxt.db", timeout=30)
there = {name for (name,) in con.execute("select name from sqlite_master where type = 'table'")}
for table in "app_user media_server library show theme episode still card card_version artist_card episode_link".split():
    if table in there and (count := con.execute(f"select count(*) from {table}").fetchone()[0]):
        print(table, count)
PY
}

# What it knows about the artist's card on each server. `expected`: what that should be after the update. Migration 0032 has what
# was guessed while a server was the main one looked at again (empty), and keeps the rest.
artists() {
  docker exec -i -u 1000:1000 "$name" python - "$@" <<'PY'
import sqlite3
import sys

con = sqlite3.connect("/config/frametxt.db", timeout=30)
if "in_original" in {column[1] for column in con.execute("pragma table_info(episode_link)")}:
    again = "expected" in sys.argv and con.execute("select version_num from alembic_version").fetchone()[0] < "0032"
    for server, shows, image, original in con.execute(
        "select 'Main', on_server, judged_image, in_original from artist_card union all "
        "select name, artist_there, judged_image, in_original from episode_link join media_server on media_server.id = server_id"
    ):
        if again and server != "Never main":
            image = original = None
        print(f"{server}: shows={shows} image={image} original={original}")
PY
}

if [ -z "$to" ]; then
  to=frametxt:upgrade-check
  echo "Building this checkout"
  docker build -q -t "$to" . >/dev/null
fi
docker pull -q "$from" >/dev/null

start "$from"
send -c "$work/cookies" "$url/api/auth/setup" || fail "couldn't make an account"
add_card || fail "couldn't add a card"
before=$(version)
had=$(rows)
expected=$(artists expected)

start "$to"
# Not grep -q: it stops reading at the first match, and pipefail then counts what wrote to it as failed
curl -sf -b "$work/cookies" "$url/api/auth/status" | grep '"signed_in":true' >/dev/null || fail "the browser was signed out"
send "$url/api/auth/login" || fail "the password doesn't work any more"
about | grep '"up_to_date":true' >/dev/null || fail "the database wasn't updated"
has=$(rows) || fail "couldn't read the database"
[ "$has" = "$had" ] || fail "rows were lost or added. Before: $(echo $had). After: $(echo $has)"
knows=$(artists) || fail "couldn't read the artist's cards"
[ "$knows" = "$expected" ] || fail "the artist's cards are wrong. Expected: $(echo $expected). Now: $(echo $knows)"
curl -sf "$url/" >/dev/null || fail "the web page doesn't open"
if docker logs "$name" 2>&1 | grep -E ' ERROR |Traceback'; then fail "errors in the log"; fi

echo "ok      $before to $(version): still signed in, the password works, the database is up to date, the card is there${expected:+, and the artist cards too}"
