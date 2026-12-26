# FrameTxt: notes for Claude Code

Self-hosted Docker app that adds designed episode-title text to Plex per-episode thumbnails.
Owner: Dexter. Read `docs/STATUS.md` (where things stand) and `docs/FrameTxt-Plan.md`
(architecture and the locked decisions table) before changing behaviour. `docs/local/` has the longer notes `STATUS.md` links
to (history, what's still to test, designs, drafts that can't be public yet). Git ignores all of these: `.worktreeinclude`
copies them into a new worktree, and the real ones are in the main checkout, so changes to them go there.

## Layout

- `backend/app/`: FastAPI + SQLAlchemy 2 + Alembic, SQLite (WAL, `busy_timeout` 30 s).
  - `pipeline.py` lays out one card (`run_card`): stills, show theme/title style, faces/zones,
    readability per spot, rules pick the spot, render, save `CardVersion`. If the show uses AI placement
    (`placement.py`, opt-in per show with a Settings default), the AI picks the still and spot among the options the
    rules allow (one contact sheet, one request per card); the rules take over, flagged, when it can't.
  - `worker.py`: DB-polled job threads (`FRAMETXT_WORKERS`, default 2); options in `job.message` as `opts:{json}`.
  - `stills.py`: TMDB → Plex thumb (optional) → ffmpeg frames. Settings → Stills → Try first can put Plex first, or
    video frames first (`stills.prefer` = `frame`: frames, then TMDB / Plex only when no file or no good frame).
    A server picture that's a card (an artist's, FrameTxt's own, another app's upload) is never the still, nor one
    saved earlier (`_without_cards`; `episode.original_uploaded` says whether the original was one); an unknown upload only when nothing else exists, flagged `plex_still_fallback`.
  - `style.py`, `style_auto.py`, `ai/style_ai.py`, `gfonts.py`: per-show title style. The AI reads the
    lettering off the show's own poster (not season posters) only when asked in the Title style window (never during layout), and Google Fonts are fetched on demand to `/config/fonts/google`.
  - `theme.py`: show theme row; the style lives in `theme.label_style["style"]`. `effective_style` puts the user's
    defaults (Settings → Default title style, setting `style.defaults`, fields in `style.DEFAULT_KEYS`) under it.
    `api_style_defaults.py`: those defaults and the Settings sample card (rules only, no AI).
  - `imaging/layout.py` (text block, scrim, contrast), `imaging/render.py` (Pillow renderer), `imaging/zones.py`, `imaging/faces.py` (YuNet).
  - `ai/providers.py` (OpenAI-compatible / Anthropic / Google), `ai/layout_ai.py` (JSON helpers + model Test), `ai/default.py`.
  - Title art (an image model drawing the title like the show's logo) was taken out on Nov 26, 2026. Both renderers
    still draw an `art` layer saved on an older card (`/api/art/{id}` serves the PNG); any new layout or editor draft
    uses the typed title. Old `image.*` settings and `label_style["art"]` stay in the database unused.
  - `sync.py`: Plex → DB, then `queue_new_episodes` lays out new episodes of shows that have cards (`sync.auto_layout`).
    New episodes get `first_seen_at`: the server's added date (Plex `addedAt`, Jellyfin/Emby `DateCreated`), filled in
    for older episodes too; Library's New this week lists the last 7 days.
  - `new_episodes.py`: episodes of laid-out shows with no card (a sync didn't lay them out) and new shows; Review's
    New episodes bar (`/api/new-episodes`), Library's "N new" and the sidebar count (`status.new_episodes`).
    `api_webhook.py`: the Plex webhook (`/api/plex/webhook?code=…`, Plex Pass) starts a sync; Settings → New episodes.
    Settings → New episodes, "When a new episode arrives": off / review / send (`sync.auto_layout` + `library.auto_apply`).
    Sending without review (`worker._auto_apply`) is only for layouts a sync queued for new episodes (`auto`), never ones
    started by hand.
  - Media servers: `servers/`, `plex/client.py`, `plex_apply.py`, `kometa.py`, `local_thumbs.py`. Read
    `docs/dev/media-servers.md` before changing any of them; it has the check on real servers to run afterwards.
  - Artists' cards: `aura.py`. Read `docs/dev/aura.md` before changing it, and before adding anything done in bulk (lay
    out, approve, send) or a card status: those must leave artists' cards alone.
  - `imaging/check.py`: the layout rules (margins, top limit, width: 40%, up to 50% for a long title, faces) and contrast.
    A hand edit is checked against them and always saved; the editor only shows what it breaks.
  - API routers: `api.py` and one `api_<area>.py` per area; the docstring at the top says what it's for.
  - Sign-in: `auth.py`, `oidc.py`, `oidc_flow.py`, `cli.py`. Read `docs/dev/sign-in.md` before changing them, and before
    adding anything that changes how people sign in.
  - `notify.py` + `api_notify.py`: Settings → Notifications (Apprise). Services are one encrypted setting
    (`notify.targets`); `notify.send(event, …)` sends in a thread to each, only for events that are on. Problems use
    `problem(key)` / `fixed(key)` (once each); new cards from a sync wait for the last layout (`note_ready`,
    `flush_ready`). Tests patch `notify.deliver` (`conftest.notifications_stay_here`).
  - `backups.py`: copies of the database in `/config/backups`, before an update, daily and by hand (its docstring has the
    kinds). `api_data.py` + `data_io.py`: Settings → Backups and data (going back to a backup, the settings file, Restore
    all, Start over).
  - `applog.py` + `api_logs.py`: the app log (Settings → Logs, `/settings/logs`; old `/logs` links redirect). Everything logged goes to `docker logs` and
    `/config/logs/frametxt.log` (2 MB × 5, no request lines); every `events.log` is also a log line with its details.
    History is the short record; log *why* there (e.g. `check_applied` logs each card's path and picture difference).
  - `about.py` + `api_about.py`: Settings → About (version, folders, database revision, what it runs on, and each
    background task's last and next run; "Copy for a bug report"). `updates.py` asks GitHub for the latest release
    once a day (`updates.check`, `FRAMETXT_UPDATE_CHECK=0` turns it off; tests set it to 0; FrameTxt never updates
    itself). `changelog.py` reads `changelog.md` (an entry per release, docs/RELEASE.md): the "What's new" window
    after an update lists versions newer than `whats_new.seen` (a new install starts at its own version).
  - `storage.py`: Settings → Storage and stats (sizes on disk, freeing space, 30-day counts). Freed files keep their
    `asset` row; an older card picture is drawn again on demand (`storage.render_path`), so read renders through it.
- `frontend/src/`: React 19 + Vite + TypeScript + Tailwind v4, with a small custom router (`router.tsx`).
  Pages are in `pages/`; the API client and types are in `api.ts`.
  - Phone and tablet (`Sidebar.tsx`): the sidebar shows from `xl` (1280px); `md`–`xl` get a rail of icons (`Rail`),
    phones tabs along the bottom (`TabBar`, height in `--tabbar`; the card editor's Approve bar sits above it).
    Settings is a list then a page below `lg`, side by side from `lg`. Designs: Paper, page "09 Mobile and tablet".
  - `card/`: the browser card renderer (`render.ts`, `scrim.ts`, `fonts.ts`), a copy of `imaging/render.py`; keep the two
    in step and run `npm run test:pixels` after touching either. `CardStage.tsx` is the react-konva canvas.
  - `pages/CardEditor.tsx` (editor, `/cards/:id`) and `pages/Review.tsx` (`/review`) share one workspace.
  - `pages/SeasonGrid.tsx`: a season's cards as tiles with ticks (`useTicks`, `TickedBar` approves the ticked ones),
    shared by Series review and Review's Whole season view (`&view=season`, G switches).
  - `pages/ShowPicker.tsx`: Library's Pick shows (`usePicks`, `ShowPickBar`): lay out, approve, send, restore or skip
    several ticked shows at once through `api_bulk.py` (`/api/shows/bulk`, counts from `/api/shows/bulk/count`).

## Commands

- Every check GitHub runs: `scripts/check.sh`, or some of them: `scripts/check.sh lint backend` (lint, backend, typecheck,
  build, pixels, browser). One line each, output only on failure. Run them all before saying something works.
  - First time: `npx playwright install chromium` in `frontend/`. Python is `backend/.venv` or `FRAMETXT_PYTHON`; without
    FastAPI in it the API and pipeline tests are skipped.
  - `pixels`: the browser preview against the server's picture. `npm run test:pixels -- --images` keeps pictures in
    `frontend/pixel-diffs/`.
  - `browser`: the journeys in `frontend/journeys/` (sign-in, backups and saved keys so far), each on its own empty FrameTxt with a fake
    sign-in provider (`backend/tests/browser_server.py`). A failed one leaves a screenshot in `frontend/journey-failures/`.
- Backend tests in Docker: `docker build -t frametxt:test . && docker run --rm -e PUID= frametxt:test sh -c "pip install -q pytest httpx pytest-xdist && pytest -q -n auto"`
  (`-e PUID=` keeps it root so pip can install. Not `docker compose run`: that container is read-only.)
- Real servers and a real sign-in provider, an update from a published version (`testenv/upgrade.sh`), and a copy to try by
  hand that keeps its data (`testenv/copy.sh`): `testenv/README.md`.
- Release: `docs/RELEASE.md`; pushing a `v*.*.*` tag publishes the image (ask Dexter first).
- Dev: `uvicorn app.main:app --reload --port 8789` in `backend/`; `npm run dev` in `frontend/`.

## Conventions

- Keep write transactions short: commit before any network call (TMDB, Plex, AI), or SQLite locks.
- Layer docs use fractions of a 1920×1080 canvas; layers are `bg` / `scrim` / `label` / `title`.
- Text only goes in five spots: `bottom_left`, `bottom_right`, `middle_left`, `middle_right`, and `bottom_center`. The
  automatic layout picks from the first four; `bottom_center` only when the show's style (`text_position`), the editor
  or AI placement picks it. Never the top.
- Any button that sends AI requests says how many first (e.g. Redo all with AI placement on).
- The scrim never escalates into a band or big shadow. It is the lightest that reaches ~5:1 contrast;
  otherwise the layout picks another spot, or flags `low_contrast` and adds a soft letter shadow. Its type is the
  show's `scrim_style` (default `soft`, "Soft side"); a strength picked in Title style (`scrim_strength`) is used as is.
- Text blocks are 40% wide; a title that won't fit two lines in 40% keeps the show's size in up to 50% (the show's
  `max_width`, 30–80%) instead of shrinking. Only a title too wide even for that shrinks, flagged `title_shrunk`.
- The title colour, font and size are the same on every episode of a show, unless one episode was changed by hand
  in the editor (`card.style_overrides`, merged by `theme.card_style`; kept on every re-layout).
- A show's style is: built-in style < Settings → Default title style < the show's saved Title style < an episode's
  hand edits. Changing the defaults never lays cards out again by itself; font and colour aren't defaults.
- The AI styles the lettering only; the label wording stays `S02 · E01` unless the user changes it.
- Nothing on a card is AI-generated: the still is real and the title is typed in a font. The AI model only looks at
  images (reads the poster, AI placement).
- Tests use `tests/fakeplex.py` and `tests/fakehttp.py`; never call real services in tests.
- Migrations run with foreign keys off (`migrations/env.py`): a batch table rebuild with them on deletes every row
  pointing at that table. A new migration needs `test_upgrading_keeps_cards` to cover its revision.
- A new /api route is signed-in only by default; add it to `main.OPEN` only if it must work signed out. Changes need the
  `X-FrameTxt: 1` header (the frontend's `api.ts` sends it; raw `fetch` calls must add `FRAMETXT_HEADER`). One that
  changes something also goes in a list in `tests/test_password_asked.py`: does it ask for the password again?
- A saved key only goes to the address it was saved for: anything that tests, saves or imports another address asks for
  the key again (`tests/test_saved_keys.py`; a notification field that says where to send is `address=True`). After
  asking another server something, read what was saved again before writing (`db.write_alone_afresh`).
- UI copy: short, plain English, no jargon.
- Violet (`artist` in the theme) always means "made by an artist"; green is FrameTxt's, amber is missing.
- Before every `git commit` and `git push`, run the `pii-secret-audit` skill. This repo is public. On BLOCK, stop and show Dexter the findings; don't commit or push until they're fixed and the audit has been run again.
- Git: work on a feature branch. When it's finished, run the `code-review` skill on it and fix what it finds, then Dexter
  tests, then it merges to `main`. End commit messages with a
  `Co-Authored-By:` line for the model you are.

## Agent skills

### Issue tracker

Issues and specs are GitHub issues on `dxtrlws/FrameTxt` (public), through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The default names: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
