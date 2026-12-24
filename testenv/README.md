# Test servers

Real Plex, Jellyfin, Emby and Tofa servers in Docker, with sample shows, to check that FrameTxt works with each.
The normal tests (`backend/tests`) use fake servers. This is for what fakes can't show: a new server version, a
changed API, how a server really handles a picture.

Nothing here touches your own servers. Only Docker is needed.

## Start

```bash
cd testenv
docker compose build frametxt            # FrameTxt from this checkout; run it again after changing code
docker compose up -d                     # everything, in the background
docker compose run --rm tools setup      # sample videos, first-run setup, TV libraries (safe to run again)
```

## Check every server

```bash
docker compose run --rm tools check           # all of them
docker compose run --rm tools check jellyfin  # just one
```

For each server it connects, syncs, lays out a card, approves and sends it, and compares the picture the server
shows with the card. Then it syncs again (the card must still count as sent), replaces the picture as another app would
(the card must go back to Review), and restores (the first picture must be back). Last, `together` connects one main
server with the rest as other servers, sends one card to all of them and restores it.

It uses its own empty FrameTxt, so the one in your browser stays as it is. If a check fails, FrameTxt's log is in
`data/logs/`. A server that isn't ready says `SKIPPED`, which is not a pass.

## Try it by hand

FrameTxt is at <http://localhost:8790>. Make an account, then connect servers with the address in the last column.

| Server | In your browser | Sign in | Address to give FrameTxt |
|---|---|---|---|
| Jellyfin | <http://localhost:18096> | `frametxt` / `frametxt-test` | `http://jellyfin:8096` |
| Emby | <http://localhost:18097> | `frametxt` / `frametxt-test` | `http://emby:8096` |
| Plex | <http://localhost:18400/web> | none | `http://172.31.79.10:32400`, any token (by hand) |
| Tofa | <http://localhost:13333> | your tofa.tv account | `http://tofa:33333` and the API key |

## Tofa

Tofa has to be claimed with a tofa.tv account, once:

```bash
docker compose run --rm tools tofa    # prints a link: open it, sign in and approve
docker compose run --rm tools setup
```

The command then adds the TV library and makes an API key ("Metadata and artwork edits" access), saved in
`data/tofa.key`. That's also the key to give FrameTxt when you connect Tofa by hand.

To use a key you made yourself (Tofa: Settings → API → API keys), copy `.env.example` to `.env` and put it in
`TOFA_API_KEY`. Each claim adds a server to your Tofa account; remove the old one there after starting over.

## Good to know

- **Plex** isn't signed in to an account. It then only answers private addresses, and only by IP address
  (`http://plex:32400` gets a 401). Signing in with Plex, and webhooks (Plex Pass), need a real server.
- **Plex pictures:** Plex downloads a video decoder from plex.tv before it can make its own. If that fails, `setup`
  gives the episodes a sample picture instead and says so.
- **Tofa's Restore** only takes away FrameTxt's own card. A picture another app uploaded since stays, so the check
  removes the one it uploaded itself.
- **Not checked:** webhooks, AURA, Kometa, TMDB stills, AI placement, and files next to the video.
- Passwords here are public. Keep the ports on your own machine (`TESTENV_BIND`).

## Stop

```bash
docker compose down       # stop, keep the servers' data
docker compose down -v    # start over: also deletes these servers' data (Tofa has to be claimed again)
```

The sample videos are in `data/media` (about 90 MB).
