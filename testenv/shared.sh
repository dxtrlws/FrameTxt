# shellcheck shell=bash
# The folder every checkout and worktree shares, for servers.sh and copy.sh to source from FrameTxt's top folder:
#   .env     settings, keys and your own servers' addresses (.env.example says what can be in it)
#   data/    the test Tofa's key, the test AURA's settings, and the original picture while a test on your own servers runs
#   media/   the sample videos
# It's outside the repo, so git can't pick it up and deleting a worktree doesn't lose it.
shared=${TESTENV_SHARED:-$HOME/.config/frametxt-testenv}

# Makes the folder the first time, with what the main checkout's testenv has from before there was a shared one.
prepare_shared() {
  local main old new
  mkdir -p "$shared/data/home" "$shared/data/aura" "$shared/media"
  chmod 700 "$shared"
  if [ ! -f "$shared/.env" ]; then
    main=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || main=$PWD/.git
    old=$(dirname "$main")/testenv
    if [ -f "$old/data/tofa.key" ]; then cp -p "$old/data/tofa.key" "$shared/data/"; fi
    if [ -d "$old/data/media/TV" ]; then cp -Rp "$old/data/media/TV" "$shared/media/"; fi
    new=$shared/.env.$$
    (
      umask 077
      cp testenv/.env.example "$new"
      if [ -f "$old/.env" ]; then
        printf '\n# From %s\n' "$old/.env" >>"$new"
        grep -E '^[A-Z_]+=.' "$old/.env" >>"$new" || true
      fi
    )
    add_plex_id "$new"
    chmod 600 "$new"
    if ln "$new" "$shared/.env" 2>/dev/null; then echo "Made $shared"; fi  # not over one another worktree just made
    rm -f "$new"
  fi
  add_plex_id "$shared/.env"
  chmod 600 "$shared/.env"
}

# Plex lists a device for every ID that signs in. With one for all test copies there's one "FrameTxt" in the account.
add_plex_id() {
  if grep -q '^FRAMETXT_PLEX_CLIENT_ID=.' "$1"; then return; fi
  printf '\n# Made once: how Plex knows every test copy as the same device. Keep it.\nFRAMETXT_PLEX_CLIENT_ID=frametxt-test-%s\n' \
    "$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')" >>"$1"
}

# One setting: from the environment, else the shared .env, else the default.
setting() {
  local value=${!1:-}
  [ -n "$value" ] || value=$(sed -n "s/^$1=//p" "$shared/.env" | tail -1 | sed "s/^[\"']//; s/[\"']\$//")  # quotes, as Compose does
  printf '%s' "${value:-${2:-}}"
}
