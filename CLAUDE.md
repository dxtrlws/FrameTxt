# FrameTxt: notes for Claude Code

Self-hosted Docker app that adds designed episode-title text to Plex per-episode thumbnails.
Owner: Dexter. Read `docs/STATUS.md` (where things stand) and `docs/FrameTxt-Plan.md`
(architecture and the locked decisions table) before changing behaviour. Git ignores both: `.worktreeinclude` copies them
into a new worktree, and the real ones are in the main checkout, so `STATUS.md` changes go there.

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
  - `plex_apply.py`: send a card to Plex (backup original → upload → lock), restore (re-upload original → unlock), and
    `check_applied` after each sync (cards changed in Plex go back to review as stale; one replaced again after being
    sent again is `taken_over`: out of Review, not checked or sent in bulk, only sent again one by one). `what_replaced`
    reads which Plex picture is selected (another app's upload, media folder, agent). Jobs `apply` / `restore` run in
    `worker.py` next to `layout`. API in `api_plex.py`.
  - `kometa.py` + `api_kometa.py`: Settings → Media server → Kometa and labels (Plex only, off by default). A send takes
    the `Overlay` label off and adds `FrameTxt` (`card.label_changes`, `episode_link.label_changes`), Restore undoes it,
    and the change check keeps a card Kometa drew its badges on as sent (`kometa_redrawn`). docs/Kometa-Plan.md.
  - `aura.py` + `api_aura.py`: Settings → AURA (off by default; off changes nothing). Reads which episodes have an artist's
    title card from AURA (read only; API as in its v1.2.0 source) after each sync, into `artist_card` and `show.aura_sets`.
    Ask everything through `Cover`: *covered* = the server really shows the artist's card, not `episode.own_card` (someone
    picked or worked on FrameTxt's) and not `show.aura_off`; *waiting* = the show has a set, no card yet, still in the wait
    since `first_seen_at`. Bulk layouts, approvals and sends leave both alone (`worker._layout_skip`); one by hand works and
    sets `own_card`. An artist's card over a sent one: status `artist` (FrameTxt's kept, out of Review), or `stale` for a
    pick in Ask me each time and whenever FrameTxt's was picked before. *To pick* (`Cover.to_pick`, `artist_pick` in the
    API) = in Review while the server shows the artist's, whatever `own_card` says: only `/api/cards/{id}/pick` (or a send
    of that one card) settles it. Approve answers 409, everything done in bulk skips it (`Cover.hands_off`; a send queued
    earlier or tried again stops too), and editing or laying out isn't picking. `aura.arrived` looks once more right before
    a send without review; if AURA can't be read then, the card waits in Review. AURA not answering keeps what was last known and never fails a sync.
    Other servers (`servers/links.py`, link state `artist`): AURA doesn't say where it put a card, so the server's picture
    is compared with the artist's image and FrameTxt's card (`_is_artists`, `plex_apply.part_diff`). Only the main server
    decides *covered*; another one showing the artist's card never sends a card to Review, and only a send of that one
    card by hand goes over it. When it can't be told, everything stays as it was. That send backs the artist's card up
    in place of an older original (`in_original`, None when AURA couldn't be asked; nothing is sent when it can't be), and
    Restore brings it back (on Tofa uploaded again unless it shows by itself; it can be tried again while another
    server still has FrameTxt's, whatever its status: `worker.restorable`). A show that ignores AURA gets the same backup; its Use AURA again
    offers to put the artist's cards back (`worker.over_artists`). Episodes AURA has a card for are looked at where nothing was sent too, for
    the show page's badges (`artist_there`, `main_artist_state`); a long look says how far it is (`aura.show_progress`).
    Frontend: `artist.tsx` (shared bits), `PickCard.tsx` (the choice, in place of the editor), `SettingsAura.tsx`,
    `ArtistCard.tsx` (the card's page while its status is `artist`), `MatchArtist.tsx` (`/shows/:id/match`: `ai/style_ai.match_style`, always one AI request, only on the button).
  - `local_thumbs.py`: Settings → Files next to the video (`media.save_thumbs`, off by default). Each card sent to Plex is
    also saved next to the video as `<video>-thumb.jpg` (Jellyfin / Emby / Kodi), and Restore removes it. A file
    FrameTxt didn't write is copied into `/assets` first and put back; one changed since is left alone. Problems never
    fail the Plex job (`episode.local_thumb_error`). Needs `/media` mounted read-write.
  - `imaging/check.py`: the layout rules (margins, top limit, width: 40%, up to 50% for a long title, faces) and contrast.
    A hand edit is checked against them and always saved; the editor only shows what it breaks.
  - API routers: `api.py`, `api_layout.py`, `api_settings.py`, `api_style.py`, `api_cards.py` (editor drafts, checks,
    versions, approve, review list, fonts/stills/art for the browser preview), `api_storage.py`.
  - `auth.py` + `api_auth.py` + `cli.py`: sign-in (one owner account, Argon2id, session cookie, home-network
    bypass, `frametxt reset-password`). `main.guard` locks every /api route except `OPEN`; changes need the
    `X-FrameTxt: 1` header (the frontend's `api.ts` sends it; raw `fetch` calls must add `FRAMETXT_HEADER`).
    Tests run with `auth.ENFORCE` off except `test_auth.py` and `test_oidc.py`.
  - `oidc.py` + `api_oidc.py`: Settings → Sign-in and security → Single sign-on, the one sign-in provider (words in
    `GLOSSARY.md`, decisions in issue #99). Settings under `oidc.`, never in the settings file (nor is
    anything under `auth.`: `data_io._left_out`). Changes need the password
    (`api_auth.confirm_password`). `check_issuer` allows `http://` only on private addresses; provider errors are
    `ProviderError` (plain message to the page, reason to the log, short code when the browser comes back, turned into
    a sentence by `PROBLEMS` in `SettingsSingleSignOn.tsx` or `SignIn.tsx`). Tests use `tests/fakeoidc.py`.
  - `oidc_flow.py`: the trip to the provider and back (code flow with PKCE), for linking (`attempt.user_id` set) and
    signing in. Anyone can start a sign-in (`/api/auth/oidc/start` is open), so those are limited per address, at once,
    and in rows. An attempt (`sign_in_attempt`) is used up and committed before the provider is asked anything, and every
    check on the ID token is in `_signed_claims` / `_checked`. Linking also ends when the password changes meanwhile
    (`still_allowed`). `linked_identity` is the owner's one identity: issuer and subject, the label is only shown. Never
    log a code, a token or the provider's own words (except a refused account's label, which History names, and an issuer
    that doesn't match the saved one).
    `/api/auth/oidc/callback` is open, and only ever goes on to Settings or the sign-in page. Both ways in start their
    session in `api_auth.let_in`; `auth_session.signed_in_with` says which it was, and the
    session and its `signed_in` / `sign_in_refused` event keep the provider's name as it was then (`provider_name`, `provider`). Refusals have lines of
    their own in Recent sign-ins (`_recent`), so strangers can't push real sign-ins out.
    Single sign-on only works at the saved `oidc.address`: at another one the sign-in page goes to `<address>/?sign-in=start`
    (which starts right away) and setup saves, then goes on there. Never build an address from the request.
    What ends the link: Disconnect (forgets the details too), another issuer or client ID, and `reset-password` (keeps the
    details). The first two sign out the browsers that came in with it, except the one in use. Whatever starts a session
    or a link after looking something up does it under `db.write_alone` (after a password check: `auth.still_holds`).
  - `notify.py` + `api_notify.py`: Settings → Notifications (Apprise). Services are one encrypted setting
    (`notify.targets`); `notify.send(event, …)` sends in a thread to each, only for events that are on. Problems use
    `problem(key)` / `fixed(key)` (once each); new cards from a sync wait for the last layout (`note_ready`,
    `flush_ready`). Tests patch `notify.deliver` (`conftest.notifications_stay_here`).
  - `backups.py`: copies of the database in `/config/backups` (SQLite backup API): one at start-up before migrations
    when the database is behind (`update`), one a day (`daily`, `BackupScheduler`), and "Back up now" (`manual`) in
    Settings → Storage and stats; the newest 5 / 7 / 5 are kept. Restoring is by hand (stop, copy, start).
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

- Tests (full, in Docker): `docker build -t frametxt:test . && docker run --rm -e PUID= frametxt:test sh -c "pip install -q pytest httpx pytest-xdist && pytest -q -n auto"`
  (`-e PUID=` keeps it root so pip can install; `docker/entrypoint.sh` otherwise drops to `PUID:PGID`. Not
  `docker compose run`: the compose file makes the container read-only, so pip can't install there.)
- Backend tests without FastAPI installed skip the API/pipeline tests (`test_api.py`, `test_pipeline.py`, `test_imports.py`).
  Run the full suite before saying something works.
- Lint: `ruff check backend/app backend/tests` (rules in `ruff.toml`)
- Frontend: `cd frontend && npm run typecheck && npm run build`
- Release: `docs/RELEASE.md`; pushing a `v*.*.*` tag publishes the image (ask Dexter first).
- Preview-vs-render pixel test (the Phase 3 gate): `cd frontend && npm run test:pixels` (first time:
  `npx playwright install chromium`; `--images` keeps pictures in `frontend/pixel-diffs/`). Uses `backend/.venv`
  or `FRAMETXT_PYTHON`.
- Browser tests (sign-in only so far): `cd frontend && npm run test:browser` (same first-time step and Python). It builds
  the web UI and runs each journey in `frontend/journeys/` in headless Chromium on its own empty FrameTxt
  (`backend/tests/browser_server.py`: sign-in guard on, a fake sign-in provider next to it, can't reach anything but
  this machine). Shared steps are in `frontend/journeys/steps/`. A failed one leaves a screenshot in
  `frontend/journey-failures/`.
- Real Plex, Jellyfin, Emby, Tofa and Dex to test against: `testenv/README.md`. After changing `servers/`, `plex/client.py`
  or `plex_apply.py`, in `testenv/`: `docker compose build frametxt && docker compose run --rm tools check` (it tests
  the built image, so build first). It sends a card to each server and restores it. Dex, a real sign-in provider for
  single sign-on, is there too: tried by hand, with the steps in that README.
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
- A new /api route is signed-in only by default; add it to `main.OPEN` only if it must work signed out.
- UI copy: short, plain English, no jargon.
- Violet (`artist` in the theme) always means "made by an artist"; green is FrameTxt's, amber is missing.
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
