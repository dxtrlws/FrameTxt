# Sending cards to media servers

Plex, Jellyfin, Emby and Tofa sit behind one interface in `servers/`. One is the main server; `servers/links.py` keeps
the others up to date, each with its own state per episode (`episode_link`). `servers/switch.py` changes the main one and
keeps the cards. `api_servers.py` connects every server but Plex, which has its routes in `api.py`; `api_server_edit.py`
changes one that's connected. The `library` table has every server's libraries, but only the main one's have shows: a query
for "the libraries" has to ask for the main server's.

## Send, restore, check

`plex_apply.py`, with its API in `api_plex.py`. Jobs `apply` / `restore` run in `worker.py` next to `layout`.

- **Send:** back up the original, upload, lock.
- **Restore:** upload the original again, unlock.
- **Check** (`check_applied`, after each sync): cards changed on the server go back to review as `stale`. One replaced
  again after being sent again is `taken_over`: out of Review, not checked or sent in bulk, only sent again one by one.
- `what_replaced` reads which Plex picture is selected (another app's upload, media folder, agent).

Artists' cards change what may be sent and restored: `aura.md`, next to this file.

## Kometa and labels

`kometa.py` + `api_kometa.py`: Settings → Media servers → Kometa and labels (Plex only, off by default). A send takes the
`Overlay` label off and adds `FrameTxt` (`card.label_changes`, `episode_link.label_changes`), Restore undoes it, and the
change check keeps a card Kometa drew its badges on as sent (`kometa_redrawn`).

## Files next to the video

`local_thumbs.py`: Settings → Files next to the video (`media.save_thumbs`, off by default). Each card sent to Plex is
also saved next to the video as `<video>-thumb.jpg` (Jellyfin / Emby / Kodi), and Restore removes it. A file FrameTxt
didn't write is copied into `/assets` first and put back; one changed since is left alone. Problems never fail the Plex
job (`episode.local_thumb_error`). Needs `/media` mounted read-write.

## Checking on real servers

After changing `servers/`, `plex/client.py` or `plex_apply.py` (guide: `testenv/README.md`):

```bash
testenv/servers.sh up       # if they aren't running
testenv/servers.sh check
```

It builds this checkout, sends a card to each test server and restores it. `check home` does that on the owner's own servers:
only when they ask for it. Never run `claim-tofa` or `forget-tofa` for them: each claim adds a server to their Tofa account.
