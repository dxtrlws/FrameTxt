# FrameTxt

Designed episode thumbnails for Plex, Jellyfin, Emby and Tofa. FrameTxt takes a real still of each episode,
puts the episode title and number on it in the show's own colours, keeps the text off faces, and, once you
approve it, sends it to your media servers as the episode thumbnail. The original thumbnail is backed up first
and can always be put back.

![A finished card: the episode number and title in the show's lettering, to the right, clear of faces](docs/screenshots/card.jpg)

## What it does

- **Media servers:** connect Plex, Jellyfin, Emby or Tofa, pick your TV libraries, and FrameTxt keeps a copy of
  your shows and episodes (synced on demand and every 6 hours, or within a minute with the optional webhook: Plex
  Pass, or Jellyfin's Webhook plugin).
- **Several servers:** run Plex and Jellyfin (or any mix) on the same files? Add the others under **Settings → Media
  servers**. Your main server is where shows and stills come from; every card you send goes to all of
  them. Their episodes are matched on each sync, and each server keeps its own backup and change check. Every copy of a
  show there gets the card (a TV and a 4K library, say), and **See what's missing** lists any show that wasn't found, with
  why and a way to match it by hand. Or choose which of the main server's libraries each of their libraries gets cards
  from; the names may differ, and FrameTxt suggests a match by the shows they share.
- **New episodes:** **Settings → New episodes and schedules** picks what happens when your server adds an episode to a show you've
  already laid out: nothing, lay it out in that show's style and wait in Review, or lay it out and send it straight to
  your server (for the libraries you tick). Anything you lay out yourself always waits in Review. Episodes still without
  a card are listed at the top of Review, with **Lay out** to do them all.
- **Library:** your shows as posters, sorted A to Z, most to review, newest episodes or least laid out. **New this
  week** shows the episodes your server added in the last 7 days. **Skip** a show or a season and it gets no new cards,
  not even from a sync. **Pick shows** to tick several and lay them out, approve, send, restore or skip them together;
  each step says how many cards (and AI requests) first.
- **Stills:** each card starts from a real still: TMDB's episode stills (free TMDB key), Plex's
  current thumbnail, or a frame from the video file. **Settings → TMDB and stills → Try first** picks which comes first.
  Nothing on a card is AI-generated: the still is real and the title is typed in a font.
- **Placement:** built-in rules pick the spot: face detection rules out spots that would cover a face, and
  the text only goes bottom or middle, left or right (or bottom center, if you pick it). Optionally, your AI model
  picks the still and spot among the ones the rules allow (Settings → AI models, or per show in Title style); every
  button that would send AI requests says how many first. You can move the text by hand in the editor (it saves even
  outside the rules, with a note).
- **Title style:** color, font and size come from the show poster and are the same on every
  episode, new ones included. **Settings → Title style and fonts** sets what a new show starts with (where the text
  goes, sizes, the shadow, the S/E line), with a sample card. Change it later and the cards you already have can follow,
  except the ones you changed by hand. You can still change one episode by hand in the
  editor, or use that change for the whole show. Your AI model can copy the lettering off the poster.
- **Review:** an editor per episode (drag the text, change the still, wording, shadow; undo; versions),
  a Review page with keyboard shortcuts, whole seasons at once on the show's page, and "Approve all". In the editor, **Pick a
  frame** scrubs through the video for the exact moment you want, **R** shows the card at real size (a phone list, a
  TV row), and **C** compares two versions side by side. In Review, **G** shows a whole season as tiles: tick the ones
  that look right and approve them together.
- **Send:** backs up the original, uploads the card and locks the thumbnail where the server can (Plex's
  "Refresh all metadata" leaves it alone). "Restore original" undoes it, on every server. Every sync checks whether
  something else changed a card on any server; if a server refuses a card, the card says why.
- **Artists' cards first:** use [AURA](https://github.com/mediux-team/aura) for MediUX title cards? Connect it under
  **Settings → AURA**: FrameTxt leaves episodes with an artist's card alone, fills in the ones they haven't made (after a
  wait you pick), and steps aside when their card arrives. It only reads from AURA.
- **Switch servers without losing work:** add the new one, open it and choose **Make main**. FrameTxt says first which
  cards are kept and which go. Cards, versions and title styles stay, the old server stays connected, and **Restore**
  works on both. The other servers get no cards until you've checked their libraries.
- **History** of everything FrameTxt did (CSV export), and **export** of any card as a layered PSD
  or a ZIP of layers.
- **Keeping it running:** **Settings → Health and logs** checks everything FrameTxt needs every half hour (media server, TMDB,
  AI model, media folder, database, disk space) and says how to fix a problem. The **logs**, **Storage and backups**, and
  **About** (version, what's new, a diagnostics file for bug reports) are in Settings too. FrameTxt tells you when a new
  version is out; it never updates itself.
- **Signing in:** one account with a password, and if you like, [single sign-on](#single-sign-on-oidc) with Pocket ID,
  Authentik, Authelia, Keycloak or another OIDC provider. Your password keeps working.
- **Your way:** dark or light theme, bigger text, less motion and stronger contrast (Settings → Appearance), with your
  own date and time format. It works on phones and tablets too.

## Screenshots

**Library:** New this week at the top, then your shows as posters, each with how many episodes have cards.

![Library page with New this week's episode cards above a grid of show posters](docs/screenshots/library.png)

**Pick shows:** tick several shows and lay them out, approve, send or skip them together.

![Library with five shows ticked and a bar at the bottom offering Lay out, Approve, Send to Plex and More](docs/screenshots/pick-shows.png)

**A show:** every episode's card, which servers have it, and whether the rules or the AI model placed the text. The page
takes its colour from the show's poster.

![Show page for one series, tinted in the poster's colour, with its poster, buttons and episode cards](docs/screenshots/show.png)

**Title style:** the lettering read off the show's poster, previewed on a few episodes before you use it for all.

![Title style window with sample cards on the left and the style settings on the right](docs/screenshots/title-style.png)

**Editor:** the card, large, with the season beside it. Pick the spot, the shadow and the still, then approve.

![Card editor with the season's cards on the left, the card and its stills in the middle, and the spot, shadow and style on the right](docs/screenshots/editor.png)

**Real size:** the card as small as it shows in a phone list, a web episode list and a TV row, with a note when text gets
too small to read.

![The card editor's Real size view with the card at three sizes and a readability note under each](docs/screenshots/real-size.png)

**A show's page:** a whole season at once: tick and approve cards, then send them to your server.

![A season of cards in a grid, five of them ticked, with a bar at the bottom offering Approve 5](docs/screenshots/series-review.png)

**Settings → New episodes and schedules:** what happens when your server adds an episode, and the Plex webhook.

![New episodes and schedules with the three choices, how often to sync, and the Plex webhook](docs/screenshots/settings-new-episodes.png)

**Settings → Title style and fonts:** what a new show starts with, on a sample card.

![Settings page for the default title style with a sample card](docs/screenshots/settings-title-style.png)

**Settings → Media servers:** your main server and which of its libraries FrameTxt reads. Other servers you add are here too.

![Media servers with the main Plex server open, showing its name, address and TV libraries with a switch for each](docs/screenshots/settings-media-server.png)

**Settings → Health and logs:** everything FrameTxt needs, checked every half hour.

![Health page with a green dot next to each connection and each check on this server](docs/screenshots/settings-health.png)

## Run it with Docker

You need Docker (Docker Desktop on Windows/macOS, Docker Engine on Linux, Unraid or a NAS).

```bash
mkdir frametxt && cd frametxt
curl -LO https://raw.githubusercontent.com/dxtrlws/FrameTxt/main/docker-compose.yml
docker compose up -d
```

Open <http://localhost:8789> and follow the setup (your account → your media server → libraries → TMDB key →
AI model → media folder; only the first three are required).

**Make your account straight away.** Until it exists, whoever opens FrameTxt first can make it. After an
update from a version without sign-in, FrameTxt is locked until the account is made.

To build from source instead: clone the repository and run `docker compose up -d --build`.

### Folders

| In the container | What's in it | Back it up? |
| --- | --- | --- |
| `/config` | database, `secret.key`, database backups (`/config/backups`), your own fonts (`/config/fonts`, uploaded in Settings → Title style and fonts, or copied in) | Yes, together: the key unlocks the saved Plex sign-in and API keys |
| `/assets` | stills, rendered cards, the backed-up original Plex thumbnails | Yes (the originals are what Restore puts back) |
| `/media` | your TV folders: read-only for frame grabs; read-write if FrameTxt saves cards next to the videos (below) | No |

FrameTxt runs as the user and group in `PUID` and `PGID` (1000 in `docker-compose.yml`; `id` on the host shows
yours), so what it writes belongs to you. On start it gives `/config` and `/assets` to that user if anything in them
belongs to someone else, such as after an update from a version that ran as root. It never changes `/media`: to save
cards next to the videos, that user needs write access there. To run as root, leave out `PUID` and `PGID` and the
`cap_drop` / `cap_add` lines too: with them, root can't write to folders another user owns.

`docker-compose.yml` also makes the rest of the container read-only, drops the root privileges FrameTxt doesn't
need, and caps it at 2 GB of memory and 2 CPU cores. The comments there say what each line does.

### Unraid

Use the template in [docker/unraid-frametxt.xml](docker/unraid-frametxt.xml) (copy it to
`/boot/config/plugins/dockerMan/templates-user/`, then Docker → Add container → pick FrameTxt), or set it up by hand:

- Repository: `ghcr.io/dxtrlws/frametxt:latest`, Web UI port `8789`.
- Variables `PUID` = `99` and `PGID` = `100` (Unraid's nobody and users), already in the template.
- `/config` → `/mnt/user/appdata/frametxt/config`, `/assets` → `/mnt/user/appdata/frametxt/assets`.
- Optional `/media` → your TV share, **read-only** (e.g. `/mnt/user/media/tv`). Then
  **Settings → TMDB and stills → Media folder → Detect** so FrameTxt learns how Plex's paths map to `/media`.
  Set it to Read/Write instead if you want cards saved next to the videos (see below).

### Kodi, and cards as files

FrameTxt can also save each card next to the episode's video, as `<video name>-thumb.jpg`, the name Jellyfin,
Emby and Kodi read as the episode thumbnail. Mount `/media` read-write (no `:ro`), then turn on
**Settings → Media servers → Files next to the video**. Every card sent to your main server is saved there too; Restore takes it away. A thumbnail
that was already there is copied into `/assets` first and put back on Restore; a file FrameTxt didn't write is never
deleted. "Save N cards now" does the cards already on Plex. Then refresh the episode images in the other server.

### Database backups

FrameTxt copies its database to `/config/backups` before every update that changes it, and once a day (at 3:00 AM
unless changed in Settings → New episodes and schedules). It keeps the last 5 from updates, 7 daily ones and 5 made with **Back up now**
(Settings → Storage and backups). To go back to one, click **Restore** next to it on that page and type your FrameTxt
password: FrameTxt saves the database as it is first, then restarts by itself. Your password, signed-in browsers and
single sign-on setup go back to what they were in that backup too. If FrameTxt won't start, do it by hand: stop the
container, copy the backup over `/config/frametxt.db`, delete `frametxt.db-wal` and `frametxt.db-shm`, and start it
again. Keep `secret.key`: the backup needs it. The same page saves your settings and title styles to a file you can
load on another install. Saving it with your keys and tokens asks for your password too. These copies are on the same
disk, so still back up `/config` and `/assets` somewhere else.

### Notifications

Settings → Notifications sends a message to Discord, Telegram, Pushover, ntfy, Gotify, email, Slack, Home Assistant,
a webhook, or any service [Apprise](https://github.com/caronc/apprise/wiki) knows. Pick which events send one: new cards
are ready to review (one message per sync), something stopped working (a failed sync or backup, or a Health problem,
and again when it's fixed), a new browser signed in from outside your home, a sent card was replaced, or a new
version is out. Messages name the show and episode and link back to FrameTxt. The services' tokens are kept
encrypted with `secret.key`.

### Tips

- The container must reach your media server. If **Sign in with Plex** can't connect, choose
  **Enter the server address by hand** with the LAN address, e.g. `http://192.168.1.10:32400`. Jellyfin, Emby and
  Tofa always take the address (e.g. `http://192.168.1.10:8096`).
- **Emby with pictures next to the videos:** if an episode's picture is a `-thumb.jpg` file beside the video, Emby
  replaces that file, so it needs write access to the media folder. Otherwise the card isn't sent there and the
  card says why.
- **Settings → New episodes and schedules → Lay out and send to the server** (off by default) sends new episodes' cards to your server without
  review, for the libraries you tick.
- Kometa makes show and season posters; FrameTxt only changes episode thumbnails. If you use Kometa overlays,
  turn on **Settings → Media servers → Kometa and labels** (Plex only): sending a card then changes the episode's
  labels so Kometa draws on top of the card, or skips it. With it off, episodes with Kometa's "Overlay" label get a
  warning before sending.

### Signing in

- FrameTxt has one account, made in the first setup step. Passwords are stored only as Argon2id hashes.
- **Forgot the password?** `docker exec -it frametxt frametxt reset-password` sets a new one, signs out
  every browser, and ends the link with your sign-in provider if you use one. On Unraid the container is `FrameTxt`:
  `docker exec -it FrameTxt frametxt reset-password`. Going back to a backup and starting over in Settings ask for the
  password, so set a new one first, or put the backup back by hand with FrameTxt stopped
  ([Database backups](#database-backups)). A backup brings back the password it had then: if you don't know that one,
  run `reset-password` again afterwards.
- **Settings → Sign-in and security**: change the password, see the signed-in browsers and sign them out,
  and (off by default) **Skip sign-in at home** for browsers on your home network. Changing that, or which networks
  count as home, asks for your password. A browser that signs in from
  outside your home network for the first time puts a dot on that page until you say it was you (or sign it out),
  and **Recent sign-ins** lists the last 30 days, wrong passwords and refused accounts included.
- **Behind a reverse proxy** (Nginx Proxy Manager, SWAG, Traefik, Caddy): set `FRAMETXT_TRUSTED_PROXIES` to the
  proxy's address so FrameTxt sees each browser's real address. Until then, no one coming through the proxy
  skips sign-in. Serve FrameTxt over HTTPS when it's reachable from outside your home. `docker-compose.yml` has
  the lines for a proxy in Docker, commented out: FrameTxt joins the proxy's network, trusts it, and drops `ports`.

### Single sign-on (OIDC)

If you sign in to your other apps through Pocket ID, Authentik, Authelia, Keycloak or another OIDC provider, FrameTxt can
use it too. You link one account there, and only that one opens FrameTxt: everyone else is refused, even if your
provider lets them in. **Your FrameTxt password always keeps working**, so a provider that's down never locks you out.

With Pocket ID as the example (other providers ask for the same things):

1. Open FrameTxt at the address you always use, such as `https://frametxt.example.com` (not `localhost`), and go to
   **Settings → Sign-in and security → Single sign-on → Set up**. Check **FrameTxt's address**, because single sign-on
   only works there, then copy the **Return address**.
2. In Pocket ID, as an admin, add a client: name it FrameTxt, paste the return address as its **Callback URL**, and
   keep it a confidential client (one with a secret, not a public one). You can turn PKCE on; FrameTxt always uses it.
   Generate a client secret if it doesn't show one, and copy it: you only see it once. Under **Who can sign in**, allow a
   group you're in, or all users: newer versions of Pocket ID let nobody in until you do.
3. Back in FrameTxt, fill in the name for the button (`Pocket ID`), the **issuer address** (Pocket ID's own address, such
   as `https://id.example.com`), the **client ID** and the **client secret**. **Test** says whether FrameTxt can reach it.
4. Type your FrameTxt password, choose **Save and connect**, and sign in at Pocket ID with the account you want to link.

The sign-in page then has a **Sign in with Pocket ID** button above the password.

Good to know:

- **Something wrong?** Sign in with your password. Settings → Health and logs says why a sign-in with the provider failed.
- **Disconnect** (same page) forgets the provider's details and signs out the other browsers that came in with it.
- **`frametxt reset-password`** also ends the link and signs out every browser. The provider's details stay, so you only
  connect again.
- **The settings file** (Settings → Storage and backups) leaves out single sign-on and Skip sign-in at home, so loading one
  never changes who gets in. Database backups do include them.
- **An `http://` provider** only works on your own network, and what you send it isn't encrypted.

#### A provider with a certificate from your own authority

If your provider's certificate comes from a private certificate authority, FrameTxt says it doesn't trust it. Give it a
list with the public authorities and yours, not just yours, or TMDB and everything else online stops working:

1. Copy your authority's root certificate (PEM, starting with `-----BEGIN CERTIFICATE-----`) into the `/config` folder as
   `private-ca.crt`.
2. Make the list (on Unraid the container is `FrameTxt`, so start with `docker exec FrameTxt`):

   ```bash
   docker exec frametxt frametxt-entrypoint sh -c 'cat "$(python -m certifi)" /config/private-ca.crt > /config/ca-bundle.pem'
   ```

3. Only then add the variable `REQUESTS_CA_BUNDLE` = `/config/ca-bundle.pem`: under `environment` in
   `docker-compose.yml`, then run `docker compose up -d`. On Unraid, add it as a new variable and click Apply.

FrameTxt then uses that list for everything it connects to, except email notifications. Repeat step 2 now and then after an update, then restart
FrameTxt, so the public authorities stay current.

### Update

```bash
docker compose pull && docker compose up -d      # published image
docker compose up -d --build                     # built from source (after git pull)
```

Database changes apply themselves when the container starts.

## Settings (environment variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `FRAMETXT_TRUSTED_PROXIES` | `127.0.0.1,::1` | Reverse proxies (addresses or networks, comma-separated) whose `X-Forwarded-For` / `X-Forwarded-Proto` FrameTxt believes |
| `FRAMETXT_SYNC_HOURS` | `6` | Hours between automatic syncs (each also checks the cards on every server); `0` turns them off. Once it's picked in Settings → New episodes and schedules, that wins |
| `FRAMETXT_WORKERS` | `2` | Cards laid out (or sent to Plex) at the same time |
| `FRAMETXT_PORT` | `8789` | Port inside the container |
| `FRAMETXT_PLEX_TIMEOUT` | `15` | Seconds to wait for the media server |
| `FRAMETXT_LOG_LEVEL` | `INFO` | `DEBUG` for more detail in `docker logs frametxt` |
| `FRAMETXT_UPDATE_CHECK` | `1` | `0` stops the daily check for a new version (it can also be turned off in Settings → About) |
| `REQUESTS_CA_BUNDLE` | | A file with the certificate authorities to trust, for a private one of your own (see Single sign-on) |
| `PUID` / `PGID` | | The user and group FrameTxt runs as (1000 / 1000 in `docker-compose.yml`, 99 / 100 on Unraid); unset runs as root |
| `TZ` | | Your time zone, for the times in `docker logs frametxt` (Activity → History uses your browser's own time zone) |

Most of these are already in `docker-compose.yml` (the ones at their default are commented out: remove the `#`
to change one) and in the Unraid template under **Show more settings**. Add `FRAMETXT_UPDATE_CHECK` or `REQUESTS_CA_BUNDLE`
yourself if you want it. On Unraid, change the port mapping instead of `FRAMETXT_PORT`.

## Tests

```bash
scripts/setup.sh                 # once: installs what the checks need, and looks for keys in what you push
scripts/check.sh                 # everything GitHub checks, one line each
scripts/check.sh lint backend    # only these: secrets, lint, backend, typecheck, build, pixels, browser
```

This runs on macOS or Linux (on Windows, use WSL) and needs Python 3.12+ and Node 20+.

`pixels` checks that the editor's preview matches the finished card, and `browser` uses the web UI the way a person would.

The backend tests also run with only Docker:

```bash
docker build -t frametxt:test . && docker run --rm -e PUID= frametxt:test sh -c "pip install -q pytest httpx pytest-xdist && pytest -q -n auto"
```

This builds the source into its own `frametxt:test` image (your `latest` stays as it is). `-e PUID=` runs the tests as
root so `pip install` can add the test tools. It uses `docker run`, not `docker compose run`, because the compose file
makes the container read-only.

The tests use built-in fake Plex, Jellyfin, Emby and Tofa servers, so they never touch your real ones. To try FrameTxt with
real ones in Docker, check an update from a published version, or keep a test copy, see
[testenv/README.md](testenv/README.md).

## Develop without Docker

Backend (Python 3.12+):

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate   # Windows; use .venv/bin/activate elsewhere
pip install -r requirements-dev.txt
set FRAMETXT_CONFIG=../data/config               # PowerShell: $env:FRAMETXT_CONFIG="../data/config"
set FRAMETXT_ASSETS=../data/assets
uvicorn app.main:app --reload --port 8789
```

Web UI (Node 20+), in a second terminal:

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, API calls go to :8789
npm run typecheck
```

API docs: <http://localhost:8789/api/docs>. Releases: [docs/RELEASE.md](docs/RELEASE.md).

## Project layout

```
backend/app/          FastAPI app, models, sync, layout pipeline, worker, sending cards
backend/app/servers/  Plex, Jellyfin, Emby and Tofa clients; several servers; making another one the main one
backend/app/imaging/  stills quality, faces, spots, layout rules, renderer, rule checks, export
backend/app/ai/       bring-your-own model adapters (title style, AI placement)
backend/fonts/        bundled title fonts (SIL OFL) + fonts fetched at build time
backend/app/migrations/  database schema versions (applied on start)
backend/tests/        pytest suite with fake media servers
frontend/src/         React + Tailwind web UI; src/card is the browser copy of the renderer
docker/               container start script, Unraid template
scripts/              setup.sh, check.sh (every check) and the scan for keys and private files
testenv/              real media servers, AURA and a sign-in provider in Docker, to test with
docs/                 developer notes (docs/dev), release checklist, README screenshots
```

## Credits

This product uses the TMDB API but is not endorsed or certified by TMDB. Fonts are under the SIL
Open Font License (see each font folder). Face detection uses OpenCV's YuNet model. Notifications are sent
with Apprise (BSD licence). FrameTxt is not
affiliated with Plex Inc., Jellyfin, Emby or Tofa.

## License

MIT. See [LICENSE](LICENSE).
