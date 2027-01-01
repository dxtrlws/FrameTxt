# Sending cards to media servers

Plex, Jellyfin, Emby and Tofa sit behind one interface in `servers/`. One is the main server; `servers/links.py` keeps
the others up to date, each with its own state per episode (`episode_link`). The `library` table has every server's libraries,
but only the main one's have shows: a query for "the libraries" has to ask for the main server's.

## Connecting and changing servers

- `api_servers.py` connects every server but Plex, which has its routes in `api.py`. Setup connects the main one, and only
  while no library is on and no show is in FrameTxt (`servers.can_connect`): after that these routes would be a way around the
  password.
- Another server is added in two steps: signing in only keeps it in memory (`keep_sign_in`), and `POST /api/servers/adding/{id}`
  adds it with what was chosen for its libraries.
- `api_server_edit.py` changes a connected one. It has to stay the same server (`server_uid`), and a new address or sign-in
  asks for the FrameTxt password. A new sign-in ends the one in use, so everything that can refuse the save runs before it.
- A route that looks at a server's role before it writes starts with `write_alone`: Make main can be changing the roles. The tests
  catch the usual way to get this wrong (`tests/roles.py`), if one of them gets as far as the write. Its docstring says what they
  can't see, such as writes to cards and jobs: check those by reading.
- So does a route that decides which cards to send, restore or try again: a card's status is about the main server. Where
  someone chose a card (Approve, a pick), use `servers.hold_main`, which refuses when another server became the main one.
- Only the version someone approved goes to a server (`Card.approved_version_id`, asked through `Card.reviewed`). The status alone
  isn't proof: a restart, a Restore, an artist's card or two things at once change it too. Approve with `Card.approve()`.

## Which library gets whose cards

A library on another server has `enabled` and `source_id`: the main library it gets cards from, or None for any of them
(then a show that's in two main libraries keeps the card that's there, or gets the one of the library that shares more shows
with it, or else was added first). `links.find_items` is the one place that decides which card an item gets. `servers/pairs.py`
suggests the pairs by the shows they share. Nothing goes by what a library is called.

- Several shows there with the same title and no ids are one show when each is in another library and all of those are mapped to
  the show's (`links._one_show`). FrameTxt doesn't guess about any others, and never by what a library is called.
- Turned off, or mapped to another library: cards already there stay, and Restore still works. A card is only replaced once
  another one is sent in its place, and Save asks how many that is (`links.replace_changed`).
- A mapped main library that goes away sets `source_lost`. That never turns into "any library" by itself.

**Held servers** (`MediaServer.held`, set by `servers.hold_sending`) get nothing until someone checks the mapping: not by hand,
in bulk or automatically. Syncs still read them and Restore works. `servers.mapping_checked` ends it, and the cards that waited
are for the Send button, never sent by the next sync. A new way to send has to ask for `held` too.

## Make main

`servers/swap.py` makes another server the main one, and the main one another server. What's known about each changes places:
the main server's is on `episode` / `card`, another's in `episode_link`. A new column in one of them that's about a server
needs its counterpart there.

- Everything is read before, and written in one transaction with nothing else running (`swap.quiet`). `make` plans again, and the
  route refuses when it isn't about the cards the owner agreed to (`digest`), or it's another server (`added_at`: ids are used again).
- A library there is included when it's like one that was. One that was off stays off, and its shows and cards are kept.
- "Keep theirs" goes along: the card waits in Review, and `episode.keeps_theirs` makes it kept again if its server goes back to
  being another one before anything is sent.
- An item there with a card FrameTxt sent is that card's episode, also when the show can't be matched any more.
- Each item on the new main server becomes an episode of its own. A TV and a 4K copy with the same card each get a copy of
  it (`_copy`), so both stay sent and can be restored.
- The first sync afterwards finds nothing new, so it lays out nothing. Every other server is held.
- `servers/finish.py` is the "Finish switching" list on the page.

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

`local_thumbs.py`: Settings → Media servers → Files next to the video (`media.save_thumbs`, off by default). Each card sent to Plex is
also saved next to the video as `<video>-thumb.jpg` (Jellyfin / Emby / Kodi), and Restore removes it. A file FrameTxt
didn't write is copied into `/assets` first and put back; one changed since is left alone. Problems never fail the Plex
job (`episode.local_thumb_error`). Needs `/media` mounted read-write.

## Checking on real servers

After changing `servers/`, `plex/client.py` or `plex_apply.py` (guide: `testenv/README.md`):

```bash
testenv/servers.sh up       # if they aren't running
testenv/servers.sh check
```

It builds this checkout, sends a card to each test server and restores it, makes each one the main server in turn, and tries
artists' cards with a real AURA. `check home` does that on the owner's own servers:
only when they ask for it. Never run `claim-tofa` or `forget-tofa` for them: each claim adds a server to their Tofa account.
