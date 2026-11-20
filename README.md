# FrameTxt

Designed episode thumbnails for Plex. FrameTxt takes a real still of each episode and
adds the episode title and number in the show's own colours, keeping the text off faces.
The full plan is in [docs/FrameTxt-Plan.md](docs/FrameTxt-Plan.md).

## What works now (Phase 1 of 5)

- **Plex sign-in:** plex.tv sign-in (PIN) or a server address + token entered by hand.
- **Library choice:** pick which TV libraries FrameTxt reads.
- **Sync:** reads every show and episode from those libraries. It runs on demand and
  every 6 hours, and retries after 15 minutes if Plex is down.
- **Library screen:** read-only, with one row per show and its current Plex thumbnails.
  Episodes whose title is still a placeholder ("Episode 5", "TBD") are marked and skipped.
- **Show screen:** each show's seasons and episodes.
- **History:** a log of everything FrameTxt has done.
- **Settings:** Plex connection and library choice.

FrameTxt doesn't change anything in Plex yet. Card layout, review and uploading come in
the next phases.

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
| `FRAMETXT_LOG_LEVEL` | `INFO` | `DEBUG` for more detail in `docker logs frametxt` |

## Project layout

```
backend/app/        FastAPI app, database models, Plex client, sync
backend/app/migrations/   database schema versions (applied on start)
backend/tests/      pytest suite with a fake Plex server
frontend/src/       React + Tailwind web UI
docs/               plan and decisions
```
