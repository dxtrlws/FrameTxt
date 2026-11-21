# FrameTxt

Designed episode thumbnails for Plex. FrameTxt takes a real still of each episode and
adds the episode title and number in the show's own colours, keeping the text off faces.
The full plan is in [docs/FrameTxt-Plan.md](docs/FrameTxt-Plan.md).

## What works now (Phases 1–2 of 5)

- **Plex:** sign in with Plex (PIN) or a server address and token, pick your TV libraries,
  and sync shows and episodes on demand and every 6 hours.
- **Stills:** each episode gets a background from TMDB's episode stills (with a TMDB key),
  Plex's current thumbnail (can be switched off in Settings), or frames grabbed from the
  video file (with `/media` mounted), whichever is sharpest and has the most open space.
  Any card can fetch fresh TMDB stills or use a still you pick. Spoiler-safe libraries only use TMDB stills and
  frames from the first third of an episode.
- **Show theme:** the title colour comes from the show poster, and the font is picked from
  the show's genres. Colour, font and size are the same on every episode of a show.
- **Title style:** open "Title style" on the show page and click "Read the poster now" to have
  your AI model copy the title lettering from the poster (font, colour, capitals, spacing).
  It shows free previews and lets you adjust it by hand. Laying out cards never reads the poster.
- **Title art (optional):** add an image model in Settings: OpenAI or Google, or a local one (Ollama with an
  image model such as `x/z-image-turbo`, or another server with an OpenAI-style images endpoint). The AI model
  you set for placement only looks at images; the image model is the only one that draws. In a show's Title style,
  choose "Drawn like the logo", draw a sample, then "Use for all episodes": each episode title is drawn
  in the style of the show's logo (one image request per episode). Your AI model checks the spelling.
- **Fresh TMDB stills:** "Lay out with fresh TMDB stills" downloads new stills before laying
  out (shown as "Redo with fresh TMDB stills" once a show has cards).
- **Placement:** face detection rules out spots where a face would be covered. The rest are
  ranked by how calm and dark they are, and your own AI model (if you add one) makes the
  final pick. Each card shows an AI or Rules badge. Titles only go bottom-left, bottom-right, middle-left or middle-right.
- **Cards:** a soft, gradual shadow around the text (gradient on bright frames), only as dark as the title needs. Spots
  where the title would be hard to read are avoided; the shadow never grows over the
  picture. Long titles wrap onto a second line.
- **Screens:**
  - **Library:** one row per show, showing finished cards.
  - **Show page:** a "Lay out" button and a preview of each card with the face and text boxes drawn on.
  - **Queue:** what's running and waiting, plus failures with Retry.
  - **History** and **Settings.**
- **Placeholder titles:** episodes titled "Episode 5", "TBD" and similar are skipped until
  the real title arrives.

Nothing is sent to Plex yet. Review, approving and uploading come in the next phases.

## Run it with Docker

You need Docker Desktop (Windows/macOS) or Docker Engine (Linux, Unraid, NAS).

```bash
docker compose up -d --build
```

Then open <http://localhost:8789> and follow the setup.

- Your data lives in `./data/config` (database + `secret.key`) and `./data/assets`.
  Back them up together: the key decrypts the saved Plex sign-in.
- The container must be able to reach your Plex server. If **Sign in with Plex**
  can't connect, use **Enter the server address by hand** with the LAN address,
  e.g. `http://192.168.1.10:32400`.
- To change the port, edit `ports` in `docker-compose.yml` (left side only).
- For frame grabs, uncomment the `/media` line in `docker-compose.yml` and point it at
  your TV folders (read-only). Then use **Settings → Media folder → Detect** so FrameTxt
  learns how Plex's paths map to `/media`.
- The image build downloads extra fonts, the face-detection model and TMDB's logo. If any
  download fails the build still finishes; **Settings** shows whether face detection is on.

Update after pulling new code: `docker compose up -d --build`.

## Run the tests

```bash
docker compose run --rm --no-deps frametxt sh -c "pip install -q pytest httpx && pytest -q"
```

The tests use a built-in fake Plex server, so they don't touch your real one.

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
npm install
npm run dev        # http://localhost:5173, API calls go to :8789
npm run typecheck
```

API docs: <http://localhost:8789/api/docs>.

## Settings (environment variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `FRAMETXT_SYNC_HOURS` | `6` | Hours between automatic syncs; `0` turns them off |
| `FRAMETXT_PORT` | `8789` | Port inside the container |
| `FRAMETXT_PLEX_TIMEOUT` | `15` | Seconds to wait for Plex |
| `FRAMETXT_WORKERS` | `2` | Cards laid out at the same time |
| `FRAMETXT_LOG_LEVEL` | `INFO` | `DEBUG` for more detail in `docker logs frametxt` |

## Project layout

```
backend/app/        FastAPI app, database models, Plex client, sync, pipeline, worker
backend/app/imaging/  stills quality, faces, placement spots, layout rules, renderer
backend/app/ai/     bring-your-own model adapters and the layout prompt
backend/fonts/      bundled title fonts (SIL OFL) + list of fonts fetched at build time
backend/app/migrations/   database schema versions (applied on start)
backend/tests/      pytest suite with a fake Plex server
frontend/src/       React + Tailwind web UI
docs/               plan and decisions

## Credits

This product uses the TMDB API but is not endorsed or certified by TMDB. Fonts are under
the SIL Open Font License (see each font folder). Face detection uses OpenCV's YuNet model.
```
