# Artists' cards from AURA

`aura.py` + `api_aura.py`: Settings → AURA. Off by default, and off changes nothing. Decides when FrameTxt leaves an
episode to an artist's title card.

## What it knows

After each sync it reads which episodes have an artist's title card from AURA (read only; API as in its v1.2.0 source),
into `artist_card` and `show.aura_sets`. FrameTxt never changes anything in AURA: every call is a GET, which the tests' fake
AURA and the real one's check both insist on. AURA not answering keeps what was last known and never fails a sync.

Ask everything through `Cover` (what the words mean to people is in `GLOSSARY.md`):

- **Covered:** the server really shows the artist's card, not `episode.own_card` (someone picked or worked on
  FrameTxt's) and not `show.aura_off`.
- **Waiting:** the show has a set, no card yet, still in the wait since `first_seen_at`.
- **To pick** (`Cover.to_pick`, `artist_pick` in the API): in Review while the server shows the artist's, whatever
  `own_card` says.

Whether the main server shows the artist's card: Plex and Tofa say whether a picture was uploaded, which
counts as the artist's card when AURA has one (they don't say who uploaded it). Jellyfin and Emby can't, so there the
pictures are compared (`aura.seen`), as on other servers. AURA's dates prove nothing: a set that's only saved gets one too. They only
count while the artist's image can't be read (`judged_image` is empty then), and the next check looks again. Once it's known to be
theirs it stays so until the server's picture changes, also when the artist has a newer version.

## What leaves an episode alone

- Bulk layouts, approvals and sends leave covered and waiting ones alone (`worker._layout_skip`). One by hand works and
  sets `own_card`.
- An artist's card over a sent one: status `artist` (FrameTxt's kept, out of Review), or `stale` for a pick in Ask me each
  time and whenever FrameTxt's was picked before.
- Only `/api/cards/{id}/pick` (or a send of that one card) settles a pick. Approve answers 409, everything done in bulk
  skips it (`Cover.hands_off`; a send queued earlier or tried again stops too), and editing or laying out isn't picking.
- `aura.arrived` looks once more right before a send without review; if AURA can't be read then, the card waits in Review.

## Other servers

`servers/links.py`, link state `artist`. AURA doesn't say where it put a card, so the server's picture is compared with
the artist's image and FrameTxt's card (`_is_artists`, `plex_apply.part_diff`). When it can't be told, everything stays
as it was.

- Only the main server decides *covered*. Another one showing the artist's card never sends a card to Review, and only a
  send of that one card by hand goes over it.
- That send backs the artist's card up in place of an older original (`in_original`, None when AURA couldn't be asked;
  nothing is sent when it can't be). A show that ignores AURA gets the same backup.
- Restore brings it back (on Tofa uploaded again unless it shows by itself). It can be tried again while another server
  still has FrameTxt's, whatever its status: `worker.restorable`.
- Use AURA again, on a show that ignored it, offers to put the artist's cards back (`worker.over_artists`).
- Episodes AURA has a card for are looked at where nothing was sent too, for the show page's badges (`artist_there`,
  `main_artist_state`). A long look says how far it is (`aura.show_progress`).

## Libraries and making another server the main one

AURA's sets name a library by its title on the server. A main library is found by its own name, or by one of a library mapped to
it (`_library_names`), so they're still found after Make main when the names differ. A card for an
episode AURA has one for only stays ready to send when the new main server shows one of FrameTxt's, or its picture was looked at
and isn't the artist's (`swap._on_new_main`). The rest go to Review.

## Checking on a real AURA

After changing `aura.py`, or what other code does with artists' cards: `testenv/servers.sh check aura` (`testenv/README.md`,
Artists' cards). `testenv/artists.py` has the cases.

## Frontend

- `artist.tsx`: shared bits. `SettingsAura.tsx`: the settings page.
- `PickCard.tsx`: the choice, in place of the editor.
- A covered episode without a card from FrameTxt: its picture on the show page asks to make one (`askAndLayOut`), which goes
  to the choice.
- `ArtistCard.tsx`: the card's page while its status is `artist`.
- `MatchArtist.tsx` (`/shows/:id/match`): `ai/style_ai.match_style`, always one AI request, only on the button.
