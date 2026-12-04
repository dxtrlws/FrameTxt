# FrameTxt: status (Dec 4, 2026)

## Where things stand

- **Phase 1 (foundations):** done, tested by Dexter, merged to `main`.
- **Phase 2 (stills + AI layout + title art):** done (title art was taken out again on Nov 26). Dexter tested every round through Nov 21 (AI badges,
  poster-matched styles, gentle shadows, title art with OpenAI including the S/E line) and approved it;
  `phase-2-stills-layout` merged to `main` on Nov 21. The roadmap's 50-episode face gate wasn't recorded as a
  separate check; Dexter accepted the phase from his own testing.
- **Phase 3 (editor and review):** done. Gate (browser preview and server JPG match) passes: `npm run test:pixels`,
  14 cases, mean difference 0.01–0.11 of 255. Dexter tested it on his library (Nov 21) and approved it;
  `phase-3-editor-review` merged to `main` on Nov 21.
- **Phase 4 (Plex apply and log):** done. Gate passed on Dexter's server (Nov 21): a locked FrameTxt thumbnail
  survived "Refresh All Metadata". `phase-4-plex-apply` merged to `main` on Nov 21.
- **Phase 5 (polish and release):** done. Dexter tested it and approved it; `phase-5-release` merged to `main` on
  Nov 21. `v1.0.0` was tagged and its image built on Nov 21 (no GitHub release written); the first published
  release is `v1.1.0` (Nov 26), with everything merged up to #35. **`v1.1.0` deleted every card when upgrading an
  older database** (see "Upgrades deleted cards" below); `v1.1.1` fixes it the same day.
- **`v1.4.0` (Nov 27):** a Logs page (`/logs`, `/config/logs/frametxt.log`) and an end to the loop where another
  app (Kometa, Title Card Maker…) kept replacing sent cards: replaced again after a re-send, a card is "Replaced by
  another app" (`taken_over`) and stays out of Review (#42).
- **`v1.5.0` (Dec 1):** the Graphite redesign (#43). Neutral grey theme with white main buttons, a grouped sidebar,
  the Library as a poster wall with a progress bar per show, and a show page tinted with its poster's main colour
  (read in the browser from the poster, glowing from the window's top-left corner). Frontend only.
- **`v1.6.0` (Dec 1):** Settings → About in the style of Tautulli's (#45): version and a daily GitHub update
  check, the configuration (folders, database, log, backups, port, workers, time zone, what it runs on) with
  "Copy for a bug report", the scheduled tasks with last and next run, and the TMDB credit. A "What's new"
  window after an update, from `backend/app/changelog.md` (an entry per release from now on).
- **`v1.7.0` (Dec 4):** media servers (#47, docs/MediaServers-Plan.md). Plex sits behind a server interface
  (`backend/app/servers/`); Jellyfin, Emby and Tofa connect as the main server; switching servers keeps cards
  (`servers/switch.py`); other servers get every card too (`servers/links.py`, `episode_link`, migration 0009),
  each with its own sent state, backup and change check. Ids are never reused (migration 0010) so cached card
  pictures can't show another card.
- **`v1.7.1` (Dec 4):** what's missing on other servers (#48, MediaServers-Plan step 6). Every copy of a show on another
  server gets the card (Tofa's TV and 4K libraries are two shows; `episode_link` per item, migration 0011); the TV
  library's card wins over a 4K library's; Settings lists shows with cards not found there, with why and a match by
  hand; episodes new on a server since the last sync get cards already on the main server (up to 50 a sync).
- **Not released yet (Dec 4, branch `keep-theirs-on-servers`):** "Keep theirs" for other servers. When something
  replaced a card on another server (`stale` / `taken_over`), the editor's "Also on" line offers **Keep theirs**
  (`POST /api/servers/{id}/keep`): that episode's items there become `kept`, so they aren't checked, sent (not
  even one by one) or restored there, and the card leaves Review if that server was the only reason it was there
  (not when the main server changed it too). **Send ours again** undoes it (`keep: false` → `stale`) and sends.
  No migration: `kept` is a new value of `episode_link.state`. History logs `server_kept_theirs` /
  `server_keep_undone`. Design for the pills and fix panels: Paper, page "08 Where it's sent (servers)".
- **Not released yet (Dec 4, branch `servers-concept-b`, on top of the one above):** where each card is, on the
  show page (Paper "08", Concept B and B2). Only with other servers; with the main server alone the page looks as
  before. Under each episode with a card, one pill per server (main first, names spelled out): sent (green dot),
  not sent / older version, changed there, replaced again, couldn't send, no episode there (dashed), keeping theirs
  (grey), and "TV · 4K" when an episode has two copies there. A problem pill opens a small panel with the reason
  and one main button: Send to <server>, Send ours again / Keep theirs, Try again (+ settings), Sync now, or Match
  by hand (Settings → Media server, opened at that server's missing list with `?missing=<id>`). The show header
  gets one box per other server with problems ("Jellyfin is 2 behind · Send 2 to Jellyfin", "Emby: 1 couldn't
  send · Try again", "1 episode isn't on Jellyfin"). API: `GET /api/shows/{id}` adds `servers` and, per episode,
  `main` / `others` / `applied_version_id` (`links.show_states` / `links.main_states`: a few queries per show, no
  N+1). `POST /api/servers/{id}/send` takes `{episode_id}` (that card, also where replaced again) or `{show_id}`
  (that show's cards the server still needs) and sends to that server only, never the main server or another one
  (`worker.enqueue_server_send`, job option `server_id`; a card still changed elsewhere stays in Review,
  `links.settled_status`). Not done: the panel's "ours vs theirs" pictures (no route reads another server's
  picture yet), and the episode's busy overlay still says "Sending to <main server>" during a send to another one.

### Latest round (commits `86c8c88` … `452088d`)

1. **"Database is locked" errors and slow image loading.** Fixed with short write transactions,
   a 30 s busy timeout and stills downscaled to 1920 px. SQLite stays.
2. **Shadow behind the text.**
   - It no longer escalates into a band; it's sized to the text with a long, gentle fade and no visible edge.
   - It uses only as much darkness as the title needs.
   - Hard-to-read spots are avoided; otherwise there's a soft letter shadow and a `low_contrast` flag.
3. **Title style from the poster.**
   - The AI model reads the title lettering off the show poster from
     Plex (season posters dropped Nov 21), and copies the Google Font, colour, case, spacing and effect. (Since the follow-up below,
     this only happens from the Title style window.)
   - The "Title style" window on the show page shows free previews, has "Read the poster again",
     and keeps hand controls under "Adjust by hand".
   - "Use for all episodes" saves and re-lays out the show; "Reset to automatic" clears the style.
4. **Claude/Gemini wrongly marked "can't read images".**
   - A failed test (timeout, rate limit, billing) no longer marks them that way.
   - Claude and Gemini models are always used for layout; a card that still fails falls back to rules and says why.
5. **Start-up crash** (wrong import name in `style_auto.py`): fixed. `tests/test_imports.py` now imports every module.

### After Dexter's test (Nov 20)

1. **Lay out no longer reads the poster.** Only "Read the poster now" in the Title style window
   uses the AI model to style the lettering. Without a saved style, cards use the poster colour and
   the genre font. The AI model still picks each card's spot, so AI badges stay.
2. **Fresh TMDB stills on any show.** The show page always has a third button: "Lay out with fresh
   TMDB stills" (or "Redo with fresh TMDB stills" once cards exist). "Redo all" still appears once
   cards exist.

### Title art (Nov 20, after Dexter's second test)

Dexter asked for titles drawn like the show's logo, not typed in a font, and chose AI-generated title art
(this changes the locked "no AI image generation" decision; plan doc updated).

1. **Image model** in Settings: OpenAI (gpt-image-1, transparent background, quality low/medium/high) or
   Google (Gemini image, background keyed out). A blank key reuses a saved AI model's key from the same company.
   "Check and save" only checks the key and model name (free).
2. **Title style window:** "Typed in a font" / "Drawn like the logo". "Draw a sample" draws the first episode's
   title (shown on its still); "Use for all episodes" turns it on and draws every episode with the poster and
   the sample as references. "Draw title art for N episodes" covers new episodes.
3. **Spelling:** the AI model reads the art back; one retry; then the typed title and `title_art_failed`.
4. **Lay out** never draws art. It reuses an episode's art if the title and sample are unchanged; otherwise
   the typed title and `title_art_missing`.
5. Also: the "Ready to review" pill on card thumbnails has a solid dark backing.
6. **Local image models** (Dexter asked): Ollama (`/api/generate`, experimental, text-to-image only; default
   model `x/z-image-turbo`) and "Other local server" (OpenAI-style `/v1/images/generations`). Because they can't
   see the poster, the AI model describes the logo in words once per show (shown in Title style), and episodes
   use that description plus a fixed per-show seed. Settings now says the AI model looks at images (placement,
   poster reading, spelling) and only the image model draws.

### Consistency fix (Nov 21, after Dexter's OpenAI test)

Dexter: OpenAI title art works well, but each episode's art differed slightly from the last.
- Episodes now **edit the approved sample** (sample sent first, posters only as a fallback reference),
  with `input_fidelity: high` on OpenAI (dropped automatically if the model rejects it).
- New "Redraw every episode from this sample" button in Title style (existing art is otherwise reused).
- **Show poster only** (Dexter, Nov 21): title style and title art come from the show's own poster, never a season
  poster, so titles look the same in every season (latest season poster only if the show has none).
- **Same for every image provider:** Google gets the same sample-first edit (it has no fidelity setting). Ollama and
  OpenAI-style local servers now also get the sample as an input image when they accept one (Ollama `images`,
  local `/v1/images/edits`), falling back to text only with the same description and per-show seed.

### S/E line in the title art (Nov 21)

Dexter: with title art, the "S01 · E01" line was still typed in the label font and didn't match.
- The image request now asks for the S/E line too, in the same style family as the logo, above (or below, per the
  style's label position) the title. Same wording; the spelling check reads both; the typed label is hidden.
- Applies to every provider (cloud prompt, sample edit prompt, local prompt). Existing art without the line is
  kept until "Redraw every episode from this sample" or a new sample.

### Phase 3: editor and review (Nov 21, branch `phase-3-editor-review`)

1. **Card editor** (`/cards/:id`, layout "C · Season flow"). Show page tiles open it.
   - Plex now and the new card side by side; one settings bar: the four spots plus "Best spot", shadow style and
     strength, letter shadow, typed title or title art, live contrast badge, face boxes.
   - Drag the text block; it stays inside the 5% margins and below the top 30% of the card.
   - Season strip with ← →; **A** saves, approves and goes to the next episode; **S** next still; **L** lay out again
     (AI); **E** more settings; Ctrl+Z / Ctrl+Shift+Z undo and redo; Ctrl+S saves.
   - More settings: layers, title and S/E wording, versions (use an older one), why the card looks this way, stills,
     fresh TMDB stills, lay out again.
   - Font, colour and size stay show-wide (Title style). Changed Nov 21: one episode can now change them by hand
     (see "Per-episode style" below).
2. **Review** (`/review`): every card waiting for review, show by show, one at a time with the Plex thumbnail as an
   inset, same keys (→ skips). Approving only marks the card approved; nothing goes to Plex (Phase 4).
3. **Versions:** every save is a new `card_version` (`layout_source = user`, logged as `card_edited`); going back
   to one is logged as `card_version_restored`; `card_approved` / `card_unapproved` are logged too.
4. **Rules on the server:** saving checks margins, the top limit, the 40% width and faces, and refuses with a
   plain reason. Drafts (spot buttons, stills, wording) are laid out by the same rules code, with no AI call.
5. **One renderer, two places.** `frontend/src/card/render.ts` copies `imaging/render.py` step for step. To make them
   match, the server renderer changed slightly:
   - letters are placed at the font's design (unhinted) advances, from a baseline both sides agree on;
   - letters are drawn 4× larger and averaged down on both sides, which removes FreeType hinting and browser
     anti-aliasing differences (server letter edges get a little smoother);
   - basic text layout everywhere, so Windows and the Linux image draw the same.
   Existing cards keep their layer documents; their renders only differ by fractions of a pixel when redrawn.
6. **Pixel test:** `npm run test:pixels` renders 14 fixture cards with Pillow (`backend/tests/pixel_fixtures.py`)
   and in headless Chromium, and fails on any real difference. In the running app the preview is within 0.5 of
   255 of the saved JPG on average (checked against the fake Plex).

### After Dexter's first Phase 3 test (Nov 21)

1. **Stills on the card page:** the stills strip is always shown under the settings bar. "Fresh TMDB still" (or **T**)
   downloads the episode's TMDB stills again (no layout, no AI) and puts the first new one on the card (unsaved).
2. **Delete a still:** the × on a still hides it for good (`still.hidden`, migration 0003); TMDB doesn't bring it
   back. The still on the saved card can't be deleted until another one is picked.
3. **Approve all** on the show page approves every card of the show that's ready to review (asks first; nothing goes
   to Plex).

### Phase 4: Plex apply and log (Nov 21, branch `phase-4-plex-apply`)

1. **Send to Plex** (editor, show page "Send N to Plex", Series review per season or show). Only approved cards
   go, unless the library has auto-apply on. Each send is a background job:
   back up the Plex thumbnail (`original_thumb`, saved before anything is uploaded; no readable backup, no
   upload) → upload the card (`POST /library/metadata/{id}/posters`) → lock the thumbnail field
   (`PUT /library/sections/{lib}/all?type=4&id=…&thumb.locked=1`) → card "On Plex", `card_applied` logged.
2. **Restore original** (editor, show page): re-uploads the backup and unlocks; the card goes back to approved.
3. **Change check after every sync** (every 6 h by default, rather than nightly): if Plex's thumbnail path for a
   card on Plex changed and the picture is different, the card goes back to review as "Changed in Plex"
   (`plex_changed`) and "Send again" puts it back. It doesn't re-send by itself.
4. **Auto-apply** libraries approve and send new cards right after layout (`card_auto_approved`).
5. Plex sign-in errors (401) on send/restore aren't retried until Plex is reconnected; a failed send leaves the
   card approved. Once a card is on Plex, the "Plex" still and the editor's left picture use the backed-up original.
6. **Series review** (`/shows/:id/series`): contact sheet per season, size slider, new cards or originals,
   "only cards with something to check", approve or send per season or for the whole show.
7. **History**: filter by show and type, show/episode and card thumbnail on each row, Export CSV.
8. **About** (link at the bottom of the sidebar): TMDB notice; the official logo needs adding as
   `frontend/public/tmdb-logo.svg` (TMDB's site refused the automated download; a text badge shows until then).
9. Kometa: sending an episode with Kometa's "Overlay" label asks first.

### Gate checklist for Dexter (real Plex)

1. Send one approved card to Plex. In Plex, the episode shows the new thumbnail and its poster field is locked
   (Edit → Poster shows the lock).
2. In Plex: the library's "…" → **Refresh All Metadata**. Wait for it to finish. The thumbnail is still FrameTxt's.
3. **Scan Library Files** (or add a new episode). The thumbnail is still FrameTxt's.
4. In FrameTxt, **Restore original**: Plex shows the old thumbnail again and the field is unlocked.
5. Change a sent thumbnail by hand in Plex, then run a sync in FrameTxt: the card shows "Changed in Plex" and
   **Send again** fixes it.

### Phase 5: polish and release (Nov 21, branch `phase-5-release`)

1. **Fix:** two workers laying out a new show no longer fail on its title style (UNIQUE theme.show_id).
2. **Settings:** auto-apply per library (asks first), cards on Plex / locked / changed in Plex, "Check Plex now"
   (runs a sync, which ends with the change check), link to Fonts.
3. **Fonts** (`/fonts`): bundled, Google-fetched and your own fonts with live samples and the genres they're for.
4. **Export** (editor → More settings): layered PSD (built in the browser with ag-psd 34.1.0) or a ZIP of
   full-size transparent layer PNGs + card.jpg + layers.json. Hidden layers (typed title behind title art) included.
5. **Release:** README rewritten for the published image; Unraid template (`docker/unraid-frametxt.xml`);
   `.github/workflows/release.yml` (tests, then builds amd64 + arm64 and pushes to `ghcr.io/dxtrlws/frametxt`,
   only on a `v*.*.*` tag or when run by hand); `docs/RELEASE.md` checklist; `package-lock.json` committed and
   the image built with `npm ci`. The TMDB logo comes from the image build (Dockerfile).

### Per-episode style (Nov 21, branch `per-episode-style-overrides`)

1. **Editor → More settings → "Style for this episode":** title colour, title font, title size and the S/E colour.
   The card is redrawn a moment after each change (rules, no AI call). Saving keeps the change on the card
   (`card.style_overrides`, migration 0005; logged as `card_style_changed`). Undo/redo bring the matching style back.
2. **Kept on re-layout:** **L**, "Redo all" and a new Title style save all lay the card out again with its own changes.
3. **"Show style"** next to a changed setting drops it. **"Use for whole show"** saves the card, moves that setting into
   the show's Title style (`style_promoted`) and lays out every episode again (asks first: hand-moved text on other
   episodes is redone). Episodes with their own change to that setting keep theirs.
4. New episodes always get the show's Title style. The review list marks cards with their own changes
   (`custom_style`); no badge in the UI yet.
5. Title art isn't changed by these settings (the editor says so when the art is shown).

### Still fallback for episodes TMDB doesn't list (Nov 21, branch `fix-still-fallback`)

Dexter's Firefly S01 E12–E14 (aired only on DVD) failed with "No usable still found · TMDB has no still yet":
Plex thumbnails and frame grabs were skipped by Settings without saying so.

1. When nothing gave a still, `stills.gather` now grabs frames even if frame grabs are off, then uses Plex's
   thumbnail even if Plex thumbnails are off (never for a spoiler-safe show: Plex may show any moment).
2. Such a card is flagged `plex_still_fallback` / `frame_still_fallback` ("Not on TMDB: …"), and the reason says so.
3. A card that still fails lists every source that was skipped: no TMDB key, TMDB has no still for this episode,
   Plex thumbnails off, spoiler-safe, frame grabs off, video file not under /media, and so on.

### Same title size across a show (Nov 21, branch `wide-title-block`)

Dexter saw different title sizes in one show with "Matched to the poster". `layout.fit_title` shrank any
title that didn't fit two lines in 40% of the width, card by card.

1. A title that won't fit two lines in 40% now keeps the show's size in up to 50% of the width. The title
   layer's `max_width` says which. The save check allows up to 50%.
2. That fixes condensed fonts (e.g. "HEARTBREAKER" in Anton, ~46%). In a wide poster font one long word
   can still be too wide for 50% (Montserrat ~75%); that card shrinks and is flagged "Title made smaller
   to fit", for review. (A 70% limit with face-clearing was tried and dropped at Dexter's call.)
3. Title art is unchanged (at most 40% wide). Neither renderer reads `max_width`, so preview and JPG still match.

Tests: `test_imaging.py` (40/50% at the show's size; a long word in Montserrat / Archivo Black shrinks with
the flag), `test_pipeline.py` (one size across a laid-out show). Existing cards change on "Redo all".

### Rules-only placement, free hand edits (Nov 21, branch `rules-placement-free-edits`)

Dexter asked for text placement by the rules only, and for hand edits to save even when they break a rule
(a Grey's Anatomy card couldn't be saved because the text touched a face box).

1. **Placement:** lay out no longer asks the AI model for a spot (`choose_zone` and its prompt are gone from
   `ai/layout_ai.py`); the rules' top spot is used. The AI model is still used to read the poster for
   Title style and to check title art. Library, show page, Setup and Settings say placement is by the rules.
   Older cards placed by AI keep their AI badge until they're redone.
2. **Hand edits:** `/check` returns `warnings` (was `problems`) and saving never refuses for them; only a
   card with no title is refused. The editor shows "Outside the usual layout rules" and Save/Approve stay on.
   A saved edit that covers a face gets the `covers_face` flag ("Text may touch a face").

3. **Settings → AI model:** the intro says what the model does now (reads the poster, checks title art; the
   rules place the text, so a cheap vision model is enough). The test line says "Answers in the right format".
   A saved model has **Edit** (`PUT /api/ai-models/{id}`): change the provider, server or model; a blank API key
   keeps the saved one for the same provider. The change is tested and logged (`ai_model_changed`).

Tests: `test_cards.py` (edits past the left/bottom edge, into the top part, too wide all save with warnings;
an empty card is refused), `test_imaging.py` (`check.covers_face`), `test_pipeline.py` (changing a saved model keeps its key).

### AI model picker and "which model answered" (Nov 21, branch `model-picker-full-list`)

1. **Full model list:** the Model box was a datalist, which only suggests names matching what's typed, so
   with `claude-opus-5-5` in it just three showed. After "List" it's a real dropdown with every model, plus
   "Type a name…". Anthropic and Google lists are fetched in one page (`limit` / `pageSize` 1000).
2. **Which model answered:** `ask_vision(..., meta)` returns the model the server says answered (`model`,
   or Google's `modelVersion`). The Test result shows "Answered by …", and warns when it isn't the model
   picked (an alias answered by its dated version counts as the same). After "Save changes": "Saved.
   FrameTxt now uses … for every AI request." Title style names the model that actually read the poster
   (`style.model`).

### New episodes laid out automatically, Plex webhook (Nov 21, branch `plex-webhook-auto-layout`)

1. **Automatic layout:** each sync collects episodes that are new, or whose placeholder title just became real
   (`SyncCounts.fresh`). `sync.queue_new_episodes` lays out those whose show already has a card, with the show's
   style; shows never laid out are left alone. Logged `auto_layout`; the sync's message says "N new episodes
   queued". Setting `sync.auto_layout` (on by default) in Settings → New episodes.
2. **Plex webhook** (`api_webhook.py`, off by default): `POST /api/plex/webhook?code=…` reads Plex's multipart
   `payload` (stdlib `email` parser, no new dependency). On `library.new` for an episode/season/show it waits
   20 s and starts one sync (`start_sync(..., again_if_running=True)` runs once more if a sync is already
   going). Wrong code → 403; other events are recorded and ignored.
3. **Settings → New episodes:** the automatic layout switch; the webhook switch; the FrameTxt address the Plex
   server can reach (warns on localhost); the full address with Copy; three steps for Plex Web → Settings →
   Webhooks; "Last heard from Plex"; "Make a new code".

Checked in the browser against the fake Plex: the section renders, the localhost warning shows, a real
multipart webhook shows up under "Last heard from Plex", and a wrong code gets 403. Dexter confirmed it works
with his real Plex server (Nov 22). Tests: `tests/test_webhook.py`.

### Editor: Fresh TMDB still replaces the card's still; upload a still (Nov 21, branch `editor-still-upload`)

1. **Fresh TMDB still** puts a TMDB still on the card in place of the one there now: a new one first, else
   one downloaded earlier that isn't on the card. The endpoint also returns `tmdb` (every TMDB still it has)
   and `reason` when there's none, so the editor says why in plain words: TMDB has no still for that
   episode yet, TMDB doesn't know the show, the only TMDB still was deleted earlier, or TMDB didn't answer;
   then suggests uploading one. (Was: "TMDB has no other stills" for all of these.)
2. **Upload still** in the editor's still strip (`POST /api/episodes/{id}/stills/upload`, the file is the
   request body; JPG, PNG or WebP up to 25 MB). Same quality check as other stills (at least 640 px wide,
   not black or flat). Source `upload`, shown as "yours"; it gets a +0.5 bonus so it's used when the card is
   laid out again. The same file twice is one still; a deleted upload comes back if you upload it again.
   It goes on the card as a draft; Save keeps it.
3. "Lay out again" tooltip says the built-in rules (not the AI model).

Tests: `test_cards.py` (TMDB reasons, TMDB stills listed on a second fetch, upload: source, preferred, save,
duplicate, PNG, bad file, too small, empty, unknown episode). Not clicked through in a browser yet.

### Plex stills in the editor (Nov 21, branch `plex-stills`)

1. `PlexClient.thumb_choices` lists what Plex Web shows under Edit → Poster for an episode; `uploaded` marks ones
   an app sent (`upload://`). `PlexClient.image_url` downloads any of them through `/photo/:/transcode`, so
   FrameTxt never calls the agents' servers itself.
2. `stills.fetch_plex_choices` stores up to 8 that aren't uploads (source `plex`, usual quality check and dedupe).
3. `POST /api/episodes/{id}/stills/plex`: 409 without Plex or for spoiler-safe shows; returns `added`, `plex`,
   and a `reason` when there's none ("Plex only has thumbnails that apps uploaded").
4. Editor: a "Plex stills" button next to "Fresh TMDB still" puts a new one on the card; the "no TMDB still"
   message now points to it.

Tested against the fake Plex (`tests/test_cards.py`); Dexter confirmed it works with his real Plex server (Nov 22).

### Title art uses the 50% width rule (Nov 21, branch `art-width`)

`layout.art_size` used to scale title art down to fit 40% of the width. It now follows the typed-title rule:
art that fits 40% keeps the show's size, wider art keeps that size in up to 50%, and only art wider than 50% is
scaled down to 50%. `measure` lets the text block be 50% wide for such art. Test:
`test_art_width_follows_the_title_rule`. Cards already laid out change on their next layout.

### Upload your own fonts (Nov 21, branch `font-upload`)

1. Fonts page: "Upload fonts" (several files at once). `POST /api/fonts/upload?name=…` with the file as the body.
2. `fonts.install_upload` checks it's a .ttf/.otf PIL can read, reads the family and weight from inside the font,
   refuses italics and bundled family names, saves `/config/fonts/uploads/<family>-<weight>.<ext>` (replacing
   the same weight) and calls `fonts.reload_fonts()`, so it's usable without a restart (Google Fonts use it too).
3. Fonts copied into /config/fonts by hand still need a restart.
4. **Name on upload** (optional): the files you upload together are grouped under that name (e.g. "Grey's
   Anatomy title"), else the family name inside the font. Saved as `uploads/<slug>/` with `family.txt`.
5. **Reading the poster looks at your fonts:** `style_auto.own_font_samples` draws the show's title in each of
   your own fonts (uploaded or copied in; not bundled or Google, at most 12), each under its name, below the
   poster in the image sent to the AI. The prompt lists the names and says to use one only if it matches the
   lettering better than any Google font. `gfonts.fetch` already returns a font FrameTxt has, so no download.

Tests: `tests/test_font_upload.py`. Not tried in Docker or with a real AI model yet.

### Title style fixes, bold season or episode number (Nov 21, branch `style-fixes`)

1. **Fonts in the menu:** the sidebar has a Fonts entry (the page existed but was only linked from Settings).
2. **Font lists show every font:** the Font fields in Title style were a `<datalist>`, which the browser filters
   by the current value, so only that font showed. Now a list that shows every font when opened, narrows as you
   type, and still takes any Google Fonts name.
3. **Custom format works:** choosing "Custom…" did nothing because the menu was worked out from the format
   (still a preset). It now opens a "Your format" box filled with the current line.
4. **Bold season or episode number** (`label_bold`: none / season / episode, a show style and per-episode
   override). `layout.label_bold_span` finds the part of the S/E line ("S01 · E05" → "S01" / "E05";
   "SEASON TWO ▸ EPISODE ONE"; "S01E05"; a line with one part is the episode). The label layer gets
   `bold: [start, end]` and `bold_weight` (`FontFamily.heavier`: a weight the font really has, about 300
   heavier). Both renderers (`render.py`, `export.py`, `card/render.ts`) and the width checks draw/measure
   those letters in that weight. Pixel test: `bold_episode_number`, `bold_season_number` (16/16 match).
   Not applied to title art that draws the S/E line itself.

Checked in the browser against the fake Plex: Fonts in the menu, the full font list, Custom opens the box, and
the preview draws "E01" bolder.

### Reading the poster: "reply didn't contain valid JSON" (Nov 21, branch `poster-json`)

Reported on 1883 with "Read the poster now". The model's exact reply wasn't kept, so the cause isn't known;
this covers the usual ones:
1. `layout_ai.extract_json` drops `<think>…</think>` and, when plain parsing fails, repairs curly quotes,
   `//` comments and trailing commas.
2. Anthropic `max_tokens` 600 → 1500 (a model that describes the poster first could be cut off). Google
   replies skip `thought` parts. Each provider sets `meta["cut_off"]` from its stop reason.
3. `style_ai.design_style` asks once more ("Reply with the JSON object only") when the first reply has no
   JSON. If that fails too, the error says why (empty reply / cut off / not the style) and quotes the first
   160 characters of what the model said.

Tests: `test_extract_json_repairs_common_slips`, `test_reading_the_poster_asks_again_then_says_what_the_model_said`.
Not tried with the real model yet.

### Delete your own fonts (Nov 22, branch `font-delete`)

The Fonts page has a Delete button on your fonts (uploaded or copied into `/config/fonts`). `DELETE /api/fonts?family=`
(`fonts.remove_own`) removes every weight and reloads the list; bundled and Google fonts can't be deleted. The confirm
names the shows using it (`used_by` in `/api/fonts/library`); they fall back to their automatic font on the next layout.

### A picture between the season and episode (Nov 22, branch `label-icon`)

Title style → Season and episode line → "Picture between the numbers": upload a PNG (e.g. a show's mark, as in
"S01 ⋈ EPISODE FOUR"). It replaces the first separator (`·`, `|`, `▸`…) in the line, about as tall as the capitals,
centred on them. Options: colour (same as the text, or its own colours) and size (50–200% of the capitals).
1. Style keys `label_icon` (asset id, kind `label_icon`), `label_icon_aspect`, `label_icon_size`, `label_icon_tint`
   (show-wide; not a per-episode override). Upload: `POST /api/shows/{id}/style/label-icon` trims the transparent
   margin and caps it at 512 px tall; it's only used once the style is saved.
2. `layout.label_sep_span` finds the separator; the label layer gets `icon: {asset_id, start, end, w, h, mid, tint}`
   (w, h, mid as fractions of the text size). `render.line_width`/`letter_positions` take the icon in place of those
   letters; `icon_box` places it. Shadow includes it; the outline doesn't. A picture that can't be loaded falls back
   to the typed separator. The browser gets it resized by `GET /api/label-icons/{id}?w=&h=` (same Lanczos resize).
3. Pixel test: `label_icon_tinted`, `label_icon_own_colours` (18/18 match). Tests: `tests/test_label_icon.py`.

### Title style: widest title, shadow type and strength, bold fix (Nov 22, branch `title-style-controls`)

1. **Widest title** (`max_width`, 30–80%, default 50%): how wide a long title may spread before it shrinks.
   `fit_title`/`art_size`/`_art_max` take it; the doc keeps it (`doc["max_width"]`) so the editor's width check
   (`check.problems(..., max_width)`) uses the show's limit.
2. **Shadow behind the text** (`scrim_style`: soft / vignette / gradient / auto / none, default **soft** "Soft side";
   `scrim_strength`: null = automatic, or 0.1–0.9 used as is). `layout.build(scrim_style=None)` uses the show's; the
   editor's pick for one card still wins. Soft side's cap is now the oval's (0.62, 0.74 on bright stills); tests that
   check the automatic oval/corner choice set `scrim_style="auto"`.
3. **Bold did nothing on a heavy S/E line**: with the line at 800–900 there was no heavier weight, so the "bold" part
   looked the same. `FontFamily.bold_pair` now draws the rest lighter in that case (e.g. 900 → rest 600, number 900).
   The S/E line has a Weight control now too.

Tests: `tests/test_title_style_controls.py`. Full suite 171 passed; pixel test 18/18.

### Text size for the title and the S/E line (Nov 22, branch `text-size`)

Title style → Title → "Text size" now goes from 8% to 22% of the card height (was 10–17%); Season and episode
line → "Text size" is new (`label_scale`, 2.5–8%, default 4.5%, was the fixed `LABEL_SCALE`). Both are also
per-episode overrides in the editor. `Theme.label_scale` feeds the label layer's `size` and the block measure.
Test: `test_text_sizes`.

### Bottom centre, and where the text goes per show (Nov 22, branch `text-position`)

1. **Bottom centre** (`bottom_center`): a fifth spot, the lines centred (`align: "center"`, x = 0.5). Every shadow
   follows it: Soft side becomes a low glow that rises highest behind the middle; the oval sits under the text
   without leaning; the gradient fades out evenly to both sides. Both renderers, the PSD/ZIP export, the editor's
   checks and dragging (a bottom block centred within 3% counts as bottom centre) handle it. The automatic layout
   still picks from the four corner spots only.
2. **Title style → "Where the text goes"** (`text_position`: auto / one of the five spots, show-wide): Automatic is
   the rules as before. Any other choice is used on every episode, still following the rules
   (`pipeline.run_card`): it looks at up to 8 of the episode's stills for one where that spot is clear of faces
   and readable. If none, it pulls new stills (TMDB again, every Plex thumbnail that an app didn't upload,
   `_more_stills`), flagged `position_new_still` "New still pulled to fit the text position" with the source in
   the reason. A still that's clear of faces but hard to read gets the usual letter shadow. If every still has a
   face there, the rules pick the spot: `position_moved`, and the reason says why. A still picked by hand isn't
   swapped.
3. Previews always show the text in the chosen spot. When the card's still has a face there, the preview tries the
   episode's other stills it already has (no downloads) and uses the first with room ("Another still of this
   episode has room there", `position_other_still`); if none has room, it keeps that still and says "A face is in
   that spot: a new still will be pulled" (`position_needs_still`). (Fixed after Dexter's test on Bel-Air: the
   preview used to fall back to the rules' spot, so picking a spot looked like it did nothing.) The editor has a
   Bottom centre button.

Tests: `tests/test_text_position.py`, `test_pipeline.py` (a new Plex still is pulled when a face is in the way;
the rules take over when every still has one). Pixel test: 6 bottom-centre cases (24/24 match). Checked in the
browser against the fake Plex: the picker, previews, "Use for all episodes" and the editor. Not tried with
real stills, faces or TMDB yet.

### Settings in groups, Storage and stats (Nov 22, branch `settings-storage`)

Layout "A" from the Paper file (page "05 Settings").

1. **Settings sub-pages** (`/settings/<section>`, `pages/Settings.tsx`): a second column with three groups.
   Connections: Plex, TMDB, AI models (with the image model). Cards: New episodes, Stills (with the media folder),
   Placement and fonts. System: Storage and stats, About. `/settings` opens Plex.
2. **Plex page** (`pages/SettingsPlex.tsx`): the library toggles (Included / Spoiler-safe / Auto-send) save as you
   change them. A sync starts 1.5 s after the last change, so a few quick changes share one. There's no "Save and
   sync" button any more.
3. **Storage and stats** (`pages/SettingsStorage.tsx`, `GET /api/storage`, `storage.py`, `api_storage.py`): the
   total used and the space free on the disk, plus a bar and one row per kind of file. Sizes are measured from
   the files on disk, not the `asset` table. The rows:
   - Stills, by source.
   - Card pictures: current and on Plex, vs older versions.
   - Plex originals.
   - Title art.
   - Database: file plus WAL, with version and history counts.
   - Fonts: Google and yours.
   - Previews and small copies (`previews/` and `thumbs/`).

   It also shows the last 30 days: cards laid out, sent to Plex, average layout time, AI requests and failed
   layouts. All-time counts are listed too.
4. **Freeing space** (`POST /api/storage/free {what}`):
   - Deleted stills that no version uses.
   - Older card pictures: never the current version or the one on Plex.
   - Title art that no version or show style points at.
   - Clear previews and small copies.
   - Compact the database: drops finished jobs older than 30 days, then `VACUUM`.

   Freeing a file keeps its `asset` row. An older card picture is drawn again from its layers when it's opened,
   restored, sent or exported (`storage.render_path`). A deleted still whose file was freed still doesn't come
   back from TMDB or Plex: `stills._store` checks the fingerprint first. Plex originals are never offered. Each
   clean-up is logged as `storage_freed`.

Tests: `tests/test_storage.py`. In the browser with the fake Plex, the Storage page, Clear, the Plex page
auto-save and the AI models page all worked. Not tried yet on a big real library, where measuring walks every
file: check how long the page takes to load.

### Sign-in and security (Nov 23, branch `sign-in`)

Designs: Paper page "06 Sign-in and security". Dexter's choices: one owner account; whoever opens FrameTxt
first makes it (no setup code); a Settings switch to skip sign-in at home, off by default.

1. **Setup step 1, "Make your account"** (`pages/Setup.tsx` `AccountStep`; six steps now): username, password with
   a strength bar and Show, password again. At least 10 characters; very common passwords and the username
   are refused. Existing installs are locked until the account is made. After that they go straight to the app.
2. **Sign in** (`pages/SignIn.tsx`) with "Keep me signed in for 30 days" (otherwise until the browser closes, or
   12 hours without use). Sign out is at the bottom of the sidebar.
3. **Settings → System → Sign-in and security** (`pages/SettingsSecurity.tsx`):
   - Change the password (signs out the other browsers).
   - "Skip sign-in at home", with the home networks (private ranges by default) and whether this browser is
     at home.
   - Signed-in browsers, each with Sign out, plus "Sign out everywhere else".
4. **Backend** (`auth.py`, `api_auth.py`, `cli.py`, migration 0006: `app_user`, `auth_session`):
   - Passwords: Argon2id (`argon2-cffi`). A wrong username takes as long as a wrong password.
   - Sessions: random token in an HttpOnly, SameSite=Lax cookie, Secure over HTTPS. Only the token's SHA-256
     is stored.
   - `main.guard`: every /api route needs signing in, the API docs included. Open: `/api/health`, sign-in and
     setup, and the Plex webhook (its own code).
   - Forged requests: anything that changes something needs the `X-FrameTxt: 1` header. `api.ts` sends it on
     every request.
   - Guessing: after 5 wrong tries per address or username, waits double from 30 s, up to 15 min (in memory;
     reset on restart).
   - Security headers: CSP (self, plus Google Fonts for the UI fonts), `X-Frame-Options: DENY`, nosniff,
     `Referrer-Policy`. JSON replies are `no-store`.
   - Home check: loopback never counts. `X-Forwarded-For` is believed only from `FRAMETXT_TRUSTED_PROXIES`;
     proxy headers from any other proxy mean nobody skips sign-in. The Dockerfile runs uvicorn with
     `--no-proxy-headers` so FrameTxt does this itself.
   - Home networks must be private, or 100.64.0.0/10 for Tailscale.
   - `frametxt reset-password` (`docker exec -it frametxt frametxt reset-password`) sets a new password and
     signs out every browser.
   - Logged to History: `account_created`, `signed_in`, `sign_in_failed`, `password_changed`, `password_reset`,
     `home_sign_in_changed`.

Tests: `tests/test_auth.py` (8). The other tests run with the guard off (`conftest.signed_in_everywhere`).
Checked in the browser with fake Plex:
- making the account on a fresh install;
- the Security page;
- Sign out everywhere else;
- Sign out from the sidebar;
- a wrong password, then signing back in;
- a POST without the header being refused.

Not tried yet: see "Still to test" below.

Follow-ups worth doing:
- Serve the UI fonts from FrameTxt instead of Google Fonts. The browser fetches them from Google today, which
  leaks the visit and needs the CSP exception.

### Review count, Library filters, clearing failed jobs (Nov 23)

1. **Review in the sidebar** shows how many cards are waiting (`review_count` in `/api/status`, the same cards
   `/api/review` lists). The Library subtitle has "N to review", linking to Review. With nothing waiting, Review
   says so and links back to the Library.
2. **Library filters:** All shows · Laid out · Not laid out · To review · Failed (only when something failed), each
   with a count. They combine with the library chips and search. Cards changed in Plex (`stale`) count as laid out
   and to review.
3. **Queue → Clear:** per failed job, or "Clear all failed" (asks first). `POST /api/queue/clear {job_ids?}`
   (`worker.clear_failed`) marks them `cleared`; a card left "failed" goes back to "ready to review", or to not
   started if it never had a layout. Logged as `queue_cleared`. When the same card's job later succeeds, its older
   failures are cleared on their own, so fixed cards drop off the list. Compacting the database removes cleared
   jobs after 30 days.

Test: `test_clear_failed_jobs_and_the_review_count`. Checked in the browser with fake Plex: the badge, the
filters, Clear and Clear all, and the empty Review page.

### Ready to send (Nov 24, branch `ready-to-send`)

Dexter: after approving the last card in Review nothing happened, and nothing showed which shows had approved
cards waiting to go to Plex.

1. **Review, when nothing is left** (including right after approving the last card): "All done: you approved N
   cards", then **Approved, not on Plex yet** (`pages/ReadyToSend.tsx`, `GET /api/ready`): each show with its
   count, seasons, up to 8 cards, "Look them over in Series review" and **Send N to Plex**; "Send all N to Plex"
   when more than one show has some (`POST /api/ready/send`). The confirm warns about Kometa labels.
2. **Sidebar:** when nothing is waiting for review but cards are approved, Review shows that count in green.
3. **Library:** "N ready to send" in the subtitle turns on the new **Ready to send** filter (shown only when
   something matches), which has a "Send all" bar. Show rows get "N to review" and "N ready to send" pills.
4. `/api/status` has `ready_to_send`.

Test: `test_cards_ready_to_send_across_shows`. Checked in the browser with fake Plex: approving the last card
shows the list, Send for one show, the Library filter, and the Kometa warning in Send all.

### Video frames by hand, libraries in other folders (Nov 25, branch `video-frames`)

Dexter mounted his media: frames came for some episodes and not others, with no way to see why or ask for them.
Two causes: frames are only grabbed during layout when TMDB and Plex have no good still (and never for an episode
that already has stills), and the media mapping swapped one Plex prefix, so a library in another folder was missed.

1. **`media.locate`**: tries the prefix swap, then the end of Plex's path under /media (folder + file at least),
   so several libraries mounted under /media are all found. Used by layout and the editor.
2. **Editor → "Video frames"** (`POST /api/episodes/{id}/stills/frames`, `stills.grab_frames`): grabs frames now,
   even with frame grabs off in Settings; the clearest new one goes on the card. Each click samples other moments.
   When it can't, it says why: no path from Plex, nothing mounted, the file isn't under /media (with Plex's path),
   ffmpeg missing, or ffmpeg's error.
3. **Queue:** a layout that grabs frames shows "Grabbing frames from the video".
4. **Settings → Stills → Media folder:** per library, how many of 8 random episodes' files were found, with one
   that wasn't, and how to mount a missing library.

Tests: `test_locate_finds_files_in_other_library_folders`, `test_grab_video_frames_by_hand`. Checked in the browser
(no ffmpeg on the dev PC): the per-library check and the editor's "can't find the video file" message. Not tried:
real frame grabs in Docker.

### AI placement, opt-in (Nov 25, branch `ai-placement-plan`)

Agreed with Dexter (see the plan's "AI placement"): the AI model can pick each card's still and spot, per show
with a global default; the built-in rules stay the default and decide what's allowed.

1. **Setting.** Settings → AI models → "Where the text goes": Built-in rules (default) or AI model (needs a default
   model that reads images). Title style → "Where the text goes" → "Who picks the spot", when the spot is Automatic:
   Use the default, Built-in rules or AI model. Stored as `placement.default` and the show style's `placement`.
2. **Layout** (`pipeline._ai_pick`, `placement.py`): every still (up to 8) × every spot (bottom centre included)
   that's clear of faces and readable at full contrast, at most 3 per still and 12 in all, best first. Each is drawn
   in the show's style, they go on one numbered contact sheet, and the model answers `{"pick", "reason"}`: one
   request per card. The card says "AI (model): spot, option n of N. reason" with the AI badge.
3. **Falls back to the rules, flagged:** no model (`ai_no_model`, or `ai_model_cannot_read_images`), nothing that
   passes the rules (`ai_nothing_to_pick`), a failed request or a number not on the sheet (`ai_failed`). With one
   option only, it's used without asking. A hand-picked still keeps its still; a show's fixed spot skips the AI.
4. **Cost first.** Redo all, Lay out N, fresh TMDB stills, "Use for all episodes" and drawing title art ask "that's
   N requests to your AI model (name). Continue?" when the show uses AI (`GET /api/shows/{id}/layout/count`;
   the art route takes `count_only`). Settings → New episodes says how many shows send a request per new episode.
5. **Editor → "Ask AI"**: lays the card out with the AI whatever the show's setting, after saying it's 1 request.
6. **Show page:** "Where the text goes: …" says rules, AI model (name) or the show's fixed spot.
7. **Storage and stats:** AI requests show how many were for placement (`placement_asked` events).

Tests: `tests/test_placement.py` (contact sheet and replies, rules stay the default, AI pick per card, per-show
off and fixed spot, bad answer, no model, Ask AI). Previews in Title style stay free (rules only).

### Default title style (Nov 26, branch `default-title-style`)

A new show starts with your own defaults instead of the built-in ones: Settings → Cards → **Default title style**.

1. **What it covers** (`style.DEFAULT_KEYS`): where the text goes (Automatic or one of the five spots, never the
   top), the title's text size (% of the card height) and widest title (`max_width`, 30–80%), the shadow behind the
   text (type, default Soft side, and strength, default automatic), and the S/E line: format (`S02 · E01` stays the
   built-in default), text size, weight and what's bold (nothing, the season number or the episode number).
   The title font and colour are not part of it: they still come from each show's poster and genres (or the poster
   reading in Title style).
2. **How it applies** (`theme.effective_style`): the built-in style, then your defaults, then the show's saved
   style, then an episode's hand edits (`card.style_overrides`). So:
   - a show with no style of its own follows the defaults, and "Reset to automatic" in Title style goes
     back to them (not the built-in ones);
   - a show whose style was saved in Title style (by hand or from the poster) keeps the values it was saved with,
     including these fields: reading the poster may set the S/E weight, the rest is taken from the defaults at
     the time;
   - saving the defaults lays nothing out again and sends no AI request. Cards change only the next time they're
     laid out (Lay out, Redo all, new episodes).
3. **Stored** as `style.defaults` (JSON, only the values that differ from the built-in ones, checked by
   `style.clean_defaults`). API: `GET/PUT/DELETE /api/settings/title-style` (`api_style_defaults.py`).
4. **Sample card**: laid out on the server by the built-in rules (`POST /api/settings/title-style/sample`, nothing
   saved, no AI request) and drawn in the browser by the card renderer (`CardStage`). It uses a made-up picture
   (`GET /api/settings/title-style/sample.jpg`, drawn by Pillow, no bundled file) or, with "Try one of your
   stills", the stills of your latest cards. You can type the sample title to see how a long one wraps. The
   sample uses the built-in title font and colour. The renderer itself is unchanged.

Tests: `tests/test_style_defaults.py` (only the allowed fields and values are kept, defaults over the built-in
style, settings round trip, new shows follow them while saved styles and episode edits win, saving queues no
layout, sample card on the made-up picture and on a still with no AI request).

### Fonts in Settings (Nov 26, PR #32, branch `fonts-in-settings`)

Fonts no longer has its own page in the sidebar: it's Settings → Cards → **Fonts and placement**, together with
face detection (the old "Placement and fonts" section). Old `/fonts` links, and the old Settings address, open the
new section. Nothing about fonts changed: upload, delete, samples and genres work as before.

### Video frames first (Nov 26, branch `video-frames-first`)

Settings → Stills → Still sources → **Try first** has a third choice, **Video frames**, next to TMDB stills and
Plex's thumbnails (stored as `stills.prefer` = `frame`).

1. **What a layout does** (`stills.gather`): frames are grabbed from the episode's video file first. TMDB, then
   Plex, are only asked when no file was reachable (no path from Plex, not under /media, no ffmpeg) or no frame
   scored as good (`GOOD_ENOUGH`). New frames get the "preferred source" bonus, so they win over a slightly sharper
   TMDB or Plex still. The usual last resort still applies when nothing gave a still.
2. **Episodes that already have stills** but no frames (stills fetched before the switch, or by a Title style
   preview) get frames on their next layout (Lay out, Redo all, new episodes). Frames it already has are reused, not
   grabbed again. Frames grabbed before the switch keep the score they were stored with.
3. **The "Grab frames from video files" toggle**: picking Video frames turns it on; turning it off while Video frames
   is picked goes back to TMDB stills first (`PUT /api/settings/media`). The toggle's hint says so. The two cards on
   the Stills page reload each other.
4. **Not mounted**: the choice is greyed out with "Mount your TV folders at /media first", and the API refuses it
   (409).
5. **Spoiler-safe shows** are unchanged: frames come from the first third of the episode, and Plex's thumbnail is
   never used, even as the fallback.
6. **Title style previews** now fetch stills with the same settings as a layout (`pipeline.still_sources`). Before,
   they built their own sources and ignored a spoiler-safe show (Plex's thumbnail could be used) and the frame-grab
   toggle. They still only fetch stills for an episode that has none, for up to 3 sample episodes, and save no card.

Tests: `tests/test_pipeline.py` (`test_video_frames_first_*`: the setting and the toggle, frames first with no Plex
request when a frame is good, Plex fallback when the file isn't in /media, frames added to an episode that had Plex
stills, spoiler-safe frame times, no second grab; `test_title_style_preview_stills_respect_spoiler_safe`).
### Title art taken out (Nov 26, branch `remove-title-art`)

Dexter: the image model hasn't been reliable, so the title art feature is gone.

1. **Settings → AI models:** the "Image model (title art)" card is gone, and the copy no longer mentions title
   art (page subtitle, the AI model card, a model's "Used to…" line, setup step 5).
2. **Title style:** the "Title lettering" box ("Typed in a font" / "Drawn like the logo", Draw a sample, Draw title
   art for N episodes, Redraw every episode) and the art sample preview are gone. "Use for all episodes" just lays
   the show out again.
3. **Card editor:** the Typed / Title art switch is gone. A card that already shows title art says "Old title art";
   moving the text keeps it, and any other change (spot, still, shadow, text, style) uses the typed title.
4. **Backend:** removed `title_art.py`, `ai/image_gen.py`, `/api/settings/image-model*`, `/api/shows/{id}/style/art/*`,
   `/api/title-art/{id}`, `art` in `GET/PUT /api/shows/{id}/style` (an old client sending it is ignored), the
   `image_model` capability and the `draw_art` job option (an old queued job carrying it just lays out).
5. **Old cards (decision):** the renderers keep drawing what's saved. A version with an `art` layer looks the same in
   the editor, in Review, as the JPG and in Plex, and `/api/art/{id}` still serves its PNG; `imaging/render.py` and
   `card/render.ts` are unchanged (so is `imaging/layout.py`, whose art support the pixel test uses to build its
   title art cases). Laying the card out again (Redo all, Use for all episodes, new episodes, an editor draft)
   uses the typed title, even if the show had title art on. No migration: the old `image.*` settings (including an
   encrypted image API key, if one was saved) and `label_style["art"]` stay in the database unused. Settings →
   Storage can still free title art files no card uses, and the all-time count of title art drawings shows only
   when it isn't 0.

Tests: `tests/test_title_art.py` removed. `tests/test_old_title_art.py`: a card saved with an art layer still
renders it (JPG, `/api/art`, the editor check); an editor draft and a re-layout use the typed title with no
title art flags; the removed routes are gone.

### Cards next to the video, for other media servers (Nov 26, branch `save-cards-next-to-video`)

Dexter: other media services should be able to use the cards. Decisions (Dexter, Nov 26): the file is
`<video name>-thumb.jpg` (Jellyfin, Emby and Kodi all read it); it's written when a card is sent to Plex and removed
on Restore; a thumbnail already there is backed up and replaced, and put back on Restore.

1. **Settings → Other media servers** (Connections): "Save cards next to the video" (setting `media.save_thumbs`,
   off by default), an example file name from your library, whether FrameTxt can write in `/media`, "N of M cards
   on Plex saved", the last problem, **Save N cards now** (cards already on Plex) and **Remove saved files** (asks
   first). It can't be turned on when nothing is mounted or `/media` is read-only, and says how to fix it.
2. **`local_thumbs.py`:** finds the video with `media.locate`, writes through a temporary file in the same folder,
   and records what it wrote on the episode (`local_thumb_path`, `local_thumb_sha256`, migration 0007). A file that
   isn't FrameTxt's is copied byte for byte into `/assets/original_thumb/local` (`local_original_asset_id`) before
   it's replaced. Remove deletes the file only if it is still the one FrameTxt wrote (or puts the copy back); a
   file something else changed since is left alone (`local_thumb_removed` event, outcome `changed`). A video that
   was renamed gets its old file tidied up on the next save.
3. **With Plex:** `apply_card` saves the file after the upload and lock; `restore_card` removes it after the original
   is back, whether or not the setting is still on. A problem here (no video under `/media`, read-only, permissions)
   never fails or undoes the Plex job: it's kept on the episode (`local_thumb_error`), logged as
   `local_thumb_failed`, and shown in Settings. Removing the files doesn't touch Plex.
4. **Bulk:** `POST /api/settings/local-thumbs/save` and `/remove` run a `local_thumbs` job in a thread (one at a
   time; a restart marks it stopped). A read-only error stops it at the first file.
5. **Docker:** `/media` stays read-only by default in docker-compose.yml and the Unraid template; both, the README and
   the setting say to drop `:ro` (Unraid: Read/Write) for this.

Tests: `tests/test_local_thumbs.py` (fake Plex, temp `/media`): off by default; saved on send and removed on
Restore; an existing file backed up and put back byte for byte; a changed file left alone; a missing video doesn't
stop the send; Save now / Remove for cards already on Plex; read-only and nothing-mounted messages.

### Upgrades deleted cards (Nov 26, v1.1.1, branch `fix-migration-cascade`)

Dexter updated a test install from 1.0.0 to 1.1.0: every card was gone, though the files in `/assets` were there.

1. **Cause:** migrations ran with `PRAGMA foreign_keys=ON` (`migrations/env.py` used `db.make_engine`). SQLite batch
   mode changes a table by copying it and dropping the old one, and that drop cascaded (`ON DELETE CASCADE`):
   0005 rebuilt `card` (taking `card_version` and card jobs), 0007 rebuilt `episode` (taking `still`, `card`, and
   through it everything else). Every earlier upgrade that rebuilt a table (0002, 0003, 0004) did the same.
2. **Fix:** `make_engine(url, foreign_keys=False)` for migrations only; the app still runs with foreign keys on.
3. **Not recoverable from the database:** the image's SQLite has `secure_delete` on, so `.recover` finds nothing.
   What survives: shows, episodes (with the backed-up original Plex thumbnail), themes (title styles), events and
   every file in `/assets`. A copy of `/config/frametxt.db` (with `-wal`) from before the update, started on 1.1.1,
   brings everything back; without one, lay the shows out again.

Tests: `test_database.py::test_upgrading_keeps_cards` upgrades a database with a card from every earlier revision
and checks no row is lost (fails on 1.1.0's `env.py`).

### Database backups (Nov 26, branch `db-backups`)

After 1.1.0 deleted the cards on Dexter's test install, there was no copy to go back to. Now:

1. **`backups.py`:** copies `/config/frametxt.db` with SQLite's backup API to
   `/config/backups/frametxt-<kind>-<YYYYmmdd-HHMMSS>-<revision>.db` (written as a hidden temp file, then renamed).
   - `update`: at start-up, before migrations, when the database's revision is behind this version. A new install
     (no database or no tables) makes none. A failed copy is logged and start-up goes on.
   - `daily`: `BackupScheduler` checks a minute after start-up, then every hour; one when the newest is a day old.
   - `manual`: **Back up now** on Settings → Storage and stats (`POST /api/storage/backups`).
   - The newest 5 `update`, 7 `daily` and 5 `manual` are kept.
2. **Settings → Storage and stats:** a "Database backups" row (size, count, newest) with **Back up now**, and a list
   of backups under the rows with "How to put a backup back" (stop the container, copy it over `frametxt.db`, delete
   `-wal` / `-shm`, start it; keep `secret.key`). Restoring from the page isn't offered: the running app has the
   database open.
3. README: `/config` holds the backups; a "Database backups" section.

Tests: `tests/test_backups.py`: none for a new install; one before an update (with the old revision and the data),
none once current; only the newest of each kind kept; daily due after a day; Back up now and the Storage row.

### PUID and PGID (Nov 26, branch `puid-pgid`)

Dexter asked for the usual `PUID` / `PGID` settings, so the files FrameTxt writes belong to you, not root.

1. `docker/entrypoint.sh` (the image's ENTRYPOINT): with `PUID` set, it runs the app as `PUID:PGID` (`PGID`
   defaults to `PUID`) with `setpriv`. It first gives `/config` and `/assets` to that user, but only when something
   in them belongs to someone else (the first start after an update from a version that ran as root). `/media` is
   never changed. Without `PUID` it runs as root, as before. A value that isn't a number stops the start with a
   message.
2. `frametxt reset-password` goes through the same script, so it never leaves root-owned files in `/config`.
3. `docker-compose.yml` sets `PUID=1000` / `PGID=1000`; the Unraid template has `PUID` 99 and `PGID` 100.
4. The test command in Docker is now `docker compose run --rm --no-deps -e PUID= frametxt sh -c "…"` so `pip install`
   still runs as root.

Checked in Docker (WSL): root-owned files in /assets handed to 1000:1000 on start, the app and the CLI run as 1000,
health OK; no PUID runs as root; `PUID=abc` refuses to start; 211 tests passed, 1 skipped.

## Still to test

### PUID and PGID (branch `puid-pgid`)

- [ ] **Update a real install** that ran as root: the first start hands `/config` and `/assets` over (it may take a
      moment on a big library), and everything still works.
- [ ] **Unraid** with 99:100, and saving cards next to the videos when the TV share is writable by that user.
- [ ] **Docker Desktop on Windows/macOS**: bind mounts there don't keep Linux owners, so it should simply work.

### Database backups (branch `db-backups`)

- [ ] **Update a real install** from 1.1.1 to this: `/config/backups` gets an `update` copy only if the database
      changed; a day later a `daily` one.
- [ ] **Put a backup back** following the steps on the Storage page: the cards from that time come back.
- [ ] **Unraid:** backups in appdata are included in your appdata backup plugin, if you use one.

### Upgrades (v1.1.1)

- [ ] **Restore the test install's pre-update database** (if there is a copy) and start 1.1.1: the cards are back.
- [ ] **Before every release that adds a migration,** upgrade a copy of a real database and check the card count.

Everything built but not yet tried for real, newest first. Tick items off (or move them into their section) as
they're checked. Automated tests cover all of these against fakes; what's missing is the real thing.

### Cards next to the video (branch `save-cards-next-to-video`)

- [ ] **Mount `/media` read-write** and turn it on: send a card, check `<video>-thumb.jpg` appears beside the video
      and Jellyfin / Emby / Kodi show it after refreshing the episode's images.
- [ ] **An episode that already has a `-thumb.jpg`** (e.g. one Jellyfin saved): the card replaces it, Restore puts
      the old one back.
- [ ] **Save N cards now** on a whole library: how long it takes, and whether anything fails (permissions on
      Unraid shares: the container runs as root by default).
- [ ] **Read-only `/media`:** the setting says so and won't turn on; sending to Plex still works.
- [ ] Does the other server pick up a changed card by itself, or does it need "Refresh metadata" each time?

### Video frames first (branch `video-frames-first`)

- [ ] **Pick Video frames** with your real /media: a show laid out again uses frames from the files; an episode whose
      file isn't reachable still gets a TMDB or Plex still. How long does a whole show take with ffmpeg?
- [ ] **Are the frames good enough** as the first choice (sharpness, faces, black or blurry moments), compared with
      TMDB stills on the same show?
- [ ] **A spoiler-safe show** with Video frames first: only frames from the first third, never Plex's thumbnail.
- [ ] **Turn "Grab frames" off** while Video frames is picked: Try first goes back to TMDB stills.
### Title art taken out (branch `remove-title-art`)

- [ ] **Settings → AI models** shows only the AI model and Where the text goes; nothing mentions title art.
- [ ] **A show that had title art on:** Title style has no title art options; "Use for all episodes" lays it out
      with the typed title.
- [ ] **A card that shows title art:** it still looks the same in Review, the editor and Plex; moving the text keeps
      the art; changing the spot or the still switches to the typed title.

### Default title style (branch `default-title-style`)

- [ ] **The sample card on your library**: does it look like the real cards with "Try one of your stills"; is the
      made-up picture good enough to judge sizes and the shadow.
- [ ] **A new show** (or one reset in Title style) lays out with your defaults; a show you styled before keeps
      its look; nothing changes on existing cards until they're laid out again.
- [ ] **New episodes** of a show with no style of its own, after the defaults changed: they follow the new
      defaults, so they can differ from the show's older cards until Redo all. Decide if that's what you want.

### AI placement (branch `ai-placement-plan`)

- [ ] **A real vision model** (Claude Haiku, GPT, Gemini, an Ollama vision model): does it read the numbered
      contact sheet and pick sensibly; are its reasons useful; how long a card takes.
- [ ] **How often it's asked at all** on real stills: if few spots reach full contrast, most cards say "No spot
      passed the rules for the AI" and the rules pick.
- [ ] **The cost warnings** on Redo all, Lay out N, fresh TMDB stills, Use for all episodes and Ask AI, and the
      New episodes note in Settings.
- [ ] **A model that fails** (no key, rate limit): the card is flagged "AI model failed, used rules".

### Sign-in and security (PR #23, branch `sign-in`)

- [ ] **Upgrading an existing install:** migration 0006 on the real database; the app is locked until the account
      is made, then the library, cards and settings are all still there.
- [ ] **The Docker image:** builds with `argon2-cffi` (done Nov 25: it built on Dexter's Mac and the sign-in tests
      passed in it); `docker exec -it frametxt frametxt reset-password` works and
      signs every browser out; uvicorn starts with `--no-proxy-headers`.
- [ ] **The Plex webhook with sign-in on:** a new episode in real Plex still starts a sync (the webhook is open, with
      its own code, and doesn't need the `X-FrameTxt` header).
- [ ] **A real reverse proxy** (e.g. Nginx Proxy Manager, Traefik, SWAG):
  - without `FRAMETXT_TRUSTED_PROXIES`: Security shows "through a proxy FrameTxt doesn't trust" and nobody skips
    sign-in;
  - with the proxy's address in it: the browser's real address shows, and "Skip sign-in at home" works for it;
  - an outside address through the proxy still has to sign in.
- [ ] **HTTPS:** through a proxy with HTTPS, the cookie is marked Secure and sign-in still works.
- [ ] **Skip sign-in at home** on the real home network (off by default; the Security page says "at home").
- [ ] **A phone:** setup, sign in, "Keep me signed in", the Security page and Sign out on a small screen; the
      browser offers to save the password.
- [ ] **Google Fonts with the new security policy** in the built image: the UI fonts load, no CSP errors in the
      console.
- [ ] **Session length:** without "Keep me signed in", closing the browser signs you out; with it, you stay
      signed in after a restart of FrameTxt.

### Recent features (Nov 21–22)

- [ ] **Storage and stats** on a big real library: how long the page takes to load (it measures every file).
- [ ] **Where the text goes** (`text_position`) with real stills, faces and TMDB: a fixed spot pulls a new still
      when a face is in the way, and falls back to the rules when every still has one.
- [ ] **Upload a still** and **Fresh TMDB still** clicked through in the editor (tested through the API only).
- [ ] **Per-episode style** clicked through in the editor (tested through the API only).
- [ ] **Uploaded fonts** in Docker, and reading the poster with your own fonts using a real AI model.
- [ ] **Fonts in Settings** (Nov 26): Settings → Fonts and placement shows, uploads and deletes fonts; an old
      `/fonts` bookmark opens it.
- [ ] **"Reply didn't contain valid JSON"** fix with the real model that failed on 1883.

### Stills and layout

- [ ] The last-resort frame grab with frame grabs switched off (no /media in the tests; the Plex fallback is tested).
- [ ] Season posters via Plex `/library/metadata/{show}/children` (only a fallback when a show has no poster).
- [x] Face detection works in Docker against a real Plex (checked by Dexter, Nov 25).
- [ ] The face detector on defocused or side-on faces (lowering the YuNet threshold was considered, not done), and a
      recorded face check on ~50 episodes.
- [ ] Editor speed on a slow machine: dragging redraws the whole card.

### Docker and release

- [x] The full test suite inside Docker (Nov 25, on Dexter's Mac, Python 3.12): 201 of 202 passed. The one failure
      was the test expecting "no face detection", but the image has the face model; the test now checks against
      whether the model is there, and all 202 pass in Docker. Again on Nov 26 in WSL (Ubuntu, Docker Engine) on
      `main` after #34: 193 passed, none skipped.
- [ ] The pixel test inside Docker (Chromium isn't in the image; it runs on the dev PC).
- [ ] Google Fonts download from the container (needs internet).
- [x] The release workflow on GitHub: `v1.0.0`, `v1.1.0` and `v1.1.1` built and published (amd64 and arm64);
      `v1.1.0` and `v1.1.1` have GitHub releases.
- [ ] The arm64 image on a real arm64 machine.
- [ ] The Unraid template on a real Unraid server.

## Next steps

1. After `v1.1.0` (Nov 26): make the GHCR package public (GitHub → Packages → frametxt → Package settings) if it
   isn't yet, so `docker compose pull` and Unraid work without signing in. Still private when checked late on Nov 26
   (ghcr.io refused an anonymous pull).
2. Decide: should a thumbnail changed in Plex be re-sent automatically? The Decisions table says the check
   "re-applies changes"; the build flags it and offers "Send again" instead (the plan text's "offers to re-apply").
3. Known bug from Phase 2: two workers laying out the same new show at once can both create its theme
   (`UNIQUE constraint failed: theme.show_id`); Retry fixes the card. Not fixed in Phase 3.
4. Still open from Phase 2 (see "Still to test"): a recorded face check on ~50 episodes. (Ollama image generation
   no longer applies: title art was taken out on Nov 26.)

## Dexter's preferences (from feedback)

- Text only bottom/middle, left/right; no top placements; side chosen per episode.
- Same title colour, font and size on every episode of a show; colour/style copied from the poster. New episodes
  must pick up the show's style without restyling. One episode may be changed by hand in the editor (Nov 21).
- No heavy or harsh shadows; gradual and easy on the eyes.
- No extra wording (e.g. "Season Two ▸ Episode One"): keep `S02 · E01`.
- Make AI usage visible (AI / Rules badges) and never fall back silently.
- Skip placeholder titles ("Episode 5", "TBD").
