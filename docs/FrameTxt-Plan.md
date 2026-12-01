# FrameTxt — Architecture & UI Plan

Locked in: Nov 20, 2026 · Owner: Dexter
Live version: https://claude.ai/artifact/8nUZ22GGUcevGaXJPpRrxq

## Overview

FrameTxt is a self-hosted Docker app that redesigns Plex **per-episode thumbnails**: it takes a real still of each episode, uses AI to decide where the episode title and number go and how they should look, and keeps the text off faces and the key parts of the scene. SQLite is the database, and every thumbnail is stored as an editable layer document rather than a flat image.

**Where the image comes from, in order:** the episode still from The Movie Database (TMDB) → the thumbnail Plex already has (optional; other apps may have changed it) → a frame grabbed from the video file. Plex thumbnails first, or video frames first (added Nov 26, 2026), can be chosen in Settings → Stills → Try first. If none of those gives a still (an episode TMDB doesn't list), frames and then Plex's thumbnail are used anyway, as a last resort. The still itself is never AI-generated. Optional AI **title art** (an image model drawing each title like the show's logo, added Nov 20, 2026) was **removed on Nov 26, 2026** because the image models weren't reliable; titles are always typed in a font.

Design principles:

- **Non-destructive.** The background, scrim and text are separate layers saved as JSON. The flat JPG sent to Plex is just a render of that document, so any card can be re-edited later.
- **Review before it touches Plex.** Layout is automatic; applying to Plex is a deliberate step. The original Plex thumbnail is always backed up so it can be restored.
- **Placement is computed, not guessed.** Faces and busy areas are detected, then the text goes to the candidate spot that covers the least.
- **Bring your own AI model.** Point FrameTxt at an API key you already have (OpenAI, Anthropic, Google) or a local model (Ollama, LM Studio, any OpenAI-compatible endpoint). If no vision model is set, placement still works using face and busy-area detection alone.
- **Simple to run.** One container, one database file, one assets folder. No Redis or Postgres needed for a home library.

## System architecture

A Python backend with a React front end: Python has the best libraries for Plex, image processing and face detection, and React has mature canvas tools for the layer editor.

```
                    ┌──────────── FrameTxt (Docker) ────────────┐
                    │  Web UI (React + Konva canvas editor)      │
                    │        │                                   │
Plex Media Server ◄─┼─► API server (FastAPI) ──► Job worker ◄────┼─► Your AI model (API key or local; vision layout)
 (episode metadata, │        │                    │              │
  thumbnails,       │   SQLite DB             Assets folder ◄────┼── TMDB (episode stills)
  webhooks, uploads)│ (episodes, cards, log)  (stills, renders)  │
                    └────────────────────────────────────────────┘
```

The API answers the UI and talks to Plex; long work (AI calls, rendering, uploading) goes to the job worker so the UI never blocks. Both read and write the same SQLite file.

| Layer | Choice | Why |
| --- | --- | --- |
| Front end | React + Vite + TypeScript, Tailwind + shadcn/ui | Fast to build, good dark-theme components |
| Card editor canvas | Konva.js (react-konva) | Real layers, drag handles, text editing, export to PNG |
| Backend API | Python 3.12, FastAPI | Async, typed, auto-generated API docs |
| Plex access | Plex HTTP API via `requests` (python-plexapi dropped in Phase 1) | One paged request per library for all shows or all episodes; uploads new thumbnails |
| Episode stills | TMDB API (user's own free API key) | Official episode stills, often several per episode |
| Frame grabs | ffmpeg, media folder mounted read-only | Clean frames from the video file when no good still exists |
| AI layout model | One adapter over OpenAI-compatible, Anthropic and Google APIs; Ollama / LM Studio for local | You bring the key or the local model; any vision-capable model works |
| Job queue | DB-polled worker threads over the `job` table (chosen in Phase 2) | Background jobs without running Redis; survives restarts; pause/retry |
| Live progress | Server-Sent Events | Push job progress to the Queue and Library screens |
| Image work | Pillow, OpenCV (YuNet face detection), NumPy | Palette extraction, saliency, face boxes, final render |
| Database | SQLite (WAL mode) via SQLAlchemy + Alembic | One file, zero admin; can move to Postgres later |
| Packaging | Docker image; volumes for /config and /assets, /media (read-only) | Runs beside Plex on Unraid, a NAS or any Docker host |

## Database design

Twelve tables built around the episode. Images never go in the database; it stores file paths and hashes, and the files live in the assets folder. SQLite fits a single-user home library; SQLAlchemy keeps a later move to Postgres a connection-string change.

| Table | Key columns | Purpose |
| --- | --- | --- |
| plex_server | id, name, base_url, token (encrypted), machine_id, last_sync_at | The connected Plex server |
| library | id, server_id, plex_key, title, enabled | Which TV libraries to watch |
| show | id, library_id, rating_key (unique), tmdb_id, tvdb_id, title, year, genres, poster_path, last_seen_at | Mirror of each Plex show; IDs for TMDB lookups |
| episode | id, show_id, rating_key (unique), season, number, title, air_date, plex_thumb_url, thumb_locked, kometa_overlay (for the warning), last_seen_at | The unit FrameTxt works on |
| still | id, episode_id, source (plex/tmdb/frame), asset_id, width, height, quality_score, chosen | Candidate background images; one chosen per card |
| theme | id, show_id, palette (json), title_font, label_style, mood_keywords, locked | The show's look, consistent across episodes |
| card | id, episode_id (unique), status, current_version_id, applied_version_id, applied_at | One thumbnail slot per episode |
| card_version | id, card_id, version_no, still_id, layers (json), safe_zones (json), layout_source (vision_model/rules/user), model_used, render_asset_id, created_at | Every layout and edit; the layer document lives here |
| asset | id, kind (original_thumb/still/render), path, sha256, width, height, bytes | Every file on disk, incl. backed-up originals |
| ai_model | id, name, provider (openai_compatible/anthropic/google/ollama), base_url, model, api_key (encrypted), supports_vision, is_default | Your own models; tested on save |
| job | id, type (sync/fetch_stills/layout/render/apply/restore), card_id, status, progress, attempts, error, started_at, finished_at | Work queue and history |
| event | id, ts, entity_type, entity_id, action, details (json) | Append-only activity log |

Plus a small `setting` key-value table (secrets encrypted with a key in the config volume).

**Card status:** none → queued → generating → needs_review → approved → applied, plus failed and stale (stale = Plex changed the episode or the theme was edited).

**The log:** `card` answers "which episodes have a FrameTxt thumbnail and in what state"; `event` answers "what happened, when".

`episode.rating_key` links to Plex; fall back to show TMDB/TVDB ID + season + episode number if a library is rebuilt.

## Thumbnail pipeline

1. **Sync the episode.** Title, season, episode number, show IDs from Plex. Back up the current Plex thumbnail as `original_thumb`.
2. **Collect candidate stills:** TMDB episode stills → Plex's current thumbnail (can be switched off; ≥640 px, not a placeholder) → ffmpeg frames from the read-only media mount. Any card can fetch fresh TMDB stills or use a still picked by hand.
3. **Pick the best still** by resolution, sharpness, brightness and open space. **Spoiler-safe stills** (setting per library, overridable per show): only TMDB stills and frames from the first third of the episode.
4. **Apply the show's theme** (palette, title font, label style), locked per show.
5. **Map safe zones:** face detection + saliency score bottom-left, bottom-right, middle-left, middle-right.
6. **AI designs the layout:** your vision model gets the still with face boxes, the zones and scores, title, label (e.g. S02 · E05) and theme; returns JSON (zone, alignment, size, font, colour, scrim). No vision model → best-scoring zone with default styling.
7. **Check, render, save:** reject overlaps with faces; prefer a spot where the title reaches 4.5:1 contrast, otherwise add a soft letter shadow and flag it (the scrim never grows). Render JPG, save `card_version`, set `needs_review`, log `event`. Nothing reaches Plex until approved.

| Setting | Default | Note |
| --- | --- | --- |
| Canvas | 1920×1080 (16:9) | Matches Plex episode thumbnails |
| Safe margin | 5% from each edge | Clear of overscan and Plex UI |
| Text block width | ≤ 40% of width; up to 50% for a title that won't fit two lines in 40% at the show's size (changed Nov 21, 2026). (Title art followed the same rule until it was removed on Nov 26, 2026.) | Leaves the scene the other 60% for almost every title; a long title keeps the show's size instead of shrinking |
| Episode title size | 13–17% of height | ~150–180 px at 1080p; two lines, shrinking to 9% only if needed; three lines at ≥8% is flagged (raised from 6–8% after Paper round 4) |
| Episode label | S02 · E05, ~4–5% of height, letter-spaced, above or below the title | Format, font and colour set in Title style |
| Placements | Bottom-left, bottom-right, middle-left, middle-right | Never in the top part of the card |
| Scrim (default): soft vignette | oval shadow from the text corner/edge, black 78% → 0% by 75% | Used automatically |
| Scrim (auto): black gradient | black 88% → 0% within 48%, along the bottom or text side | Switched in automatically when the area behind the text is too bright for the vignette |
| Scrim (manual): soft gradient | black 55% → 0% over 60%, from the text side | Pick by hand for dark, moody shows |
| Title colour | The actual accent colour from the show poster, same on every episode unless changed for one episode in the editor | A chosen Title style colour is used exactly; low contrast is handled by spot choice and a soft letter shadow, never a bigger scrim |
| Scrim tint | black or darkest palette colour | Keeps the show's mood |
| Text effect | 2 px drop shadow, 40% black | Only when contrast is borderline |

## Plex locks and Kometa

- **Locking:** after each upload FrameTxt locks the episode's thumbnail field so "Refresh all metadata" and new-episode scans leave it alone. A nightly check compares image hashes, flags changes and offers to re-apply. Restore unlocks after putting the original back.
- **Kometa:** no integration in v1. Kometa keeps to show and season posters; FrameTxt to episode thumbnails. FrameTxt warns if an episode carries Kometa's "Overlay" label.

## Layer model

```json
{
  "canvas": {"width": 1920, "height": 1080},
  "layers": [
    {"id": "bg", "type": "image", "still_id": 9031, "fit": "cover", "locked": true},
    {"id": "scrim", "type": "gradient", "style": "side", "side": "left",
     "color": "#000000", "from_opacity": 0.7, "to_opacity": 0, "extent": 0.45},
    {"id": "label", "type": "text", "text": "S02 · E05", "font": "Inter", "size": 0.028,
     "weight": 600, "color": "#C9B79C", "tracking": 0.2, "anchor": "bottom-left", "x": 0.05, "y": 0.84},
    {"id": "title", "type": "text", "text": "The Long Way Home", "font": "Bebas Neue", "size": 0.07,
     "weight": 400, "color": "#F2EEE6", "tracking": 0.04, "anchor": "bottom-left", "x": 0.05, "y": 0.95,
     "max_width": 0.4, "max_lines": 2, "shadow": null}
  ],
  "layout_source": "vision_model"
}
```

- Positions and sizes are fractions of the canvas (0–1).
- Text is always a live layer; editing it needs no AI call.
- One renderer: Pillow on the server, Konva preview in the browser with the same bundled fonts; pixel-diff test between them (`npm run test:pixels`).
  Both place letters one by one at the font's design advances from a shared baseline (`ascent × size` below `y`), draw them 4× larger and average them down, and use the same scrim maths and Gaussian blur, so the preview matches the JPG (built Phase 3, Nov 21, 2026).
- Exports: flat JPG/PNG for Plex; layered PSD (ag-psd) or ZIP of PNG layers + JSON.
- Fonts: curated 15–20 open-licence display fonts mapped to genres, plus a drop-in fonts folder.

## UI plan

Nine screens, left sidebar (Library: All shows · Not laid out · Laid out; Review: Queue · History · Logs; Settings), dark Graphite theme (Dec 1, 2026), with the show page tinted in its poster's colour. Navigation: Library (shows) → Show detail (seasons/episodes) → Editor (one episode).

| Screen | What's on it | Key interactions |
| --- | --- | --- |
| Setup wizard | Connect Plex → TV libraries → TMDB key → your AI model → defaults | plex.tv PIN sign-in; "Test" on each step; AI step checks image input + JSON output; media mount check |
| Library | Show posters with episode progress bar and status dot; filters; search | Multi-select → Lay out all, Review series, Apply, Restore originals |
| Show detail | Theme at top; seasons as tabs; 16:9 episode grid with status badges | Edit/lock theme, spoiler-safe toggle, open editor, compare with original |
| Series review | Every episode of a show on one page, one row per season (e.g. 13 seasons), zoomable contact sheet; show-wide style panel | Change style once → all episodes re-render (no AI call); before/after; flagged episodes; approve per season or whole series |
| Card editor | 16:9 canvas; layers left; inspector right; stills filmstrip (Plex/TMDB/frame); versions, Re-run AI layout, Approve, Apply | 4 placement presets + drag; face/busy-area overlay; contrast badge; model's "why" note; undo/redo |
| Review queue | One episode at a time with original inset | A approve, L re-layout, S next still, E edit, → skip |
| Queue | Running/waiting/failed jobs | Pause, cancel, retry |
| History (log) | Events: date, show, episode, action, version, who, thumbnail | Filter, export CSV |
| Settings + About | Plex, libraries, TMDB key, AI models, media mount, spoiler-safe default, label format, fonts, scrim, margins, automation | Re-sync, test model, verify Plex locks; About shows TMDB logo + notice |

States for every screen: empty, loading, in-progress, error, stale.

## Key workflows

1. **First run:** Connect Plex (PIN popup) → pick libraries → TMDB key + AI model with Test → defaults → first sync.
2. **Bulk lay out and review:** Library filter "Has missing episodes" → Lay out all → Series review per show → approve by season or series → "Apply N to Plex" (each upload locked).
3. **Fine-tune one episode:** preset or drag → inspector tweaks with live contrast → swap still or re-run AI layout → Approve → Apply.
4. **New episode arrives:** Plex webhook (Plex Pass) or scheduled sync → skipped while the title is a placeholder ("Episode 5", "TBD") → retries TMDB for a few days before frame grab → queued with locked theme → Review (or straight to Plex if the library has auto-apply on).
5. **Restore:** re-upload backed-up original, unlock; card returns to approved. A card saved next to the video is removed (or the file that was there before is put back).

Mobbin references: Copilot "Connecting to Drive", Spellbook "Connecting to OneDrive", Literal "Connecting to Goodreads" (setup); Midjourney "Edit Your Images", VEED Projects, Canva All projects (library/bulk); Midjourney editor, Givingli Customize, VEED image editor, Canva edit image (editor).

## Paper design iteration plan

| Round | Built in Paper | Artboards | Done when |
| --- | --- | --- | --- |
| 0. Foundations | Tokens: dark palette, status colours, type scale, spacing, radius | 1 token sheet | Tokens reused everywhere |
| 1. Wireframes | Library, Card editor, Review, Queue, Setup | 5 at 1440×900 | Navigation agreed |
| 2. Layout options | 2–3 variants of Library and Editor | 4–6 | One chosen per screen |
| 3. High fidelity | Chosen layouts, all states, Series review, History, Settings | 10–14 | Ready for front-end build |
| 4. Thumbnail templates | 4 placements × 3 scrims × 3 stills, title + S/E label | 36 tiles | Done: vignette default, black gradient auto on bright frames |

## Build roadmap

1. **Foundations** — Docker skeleton, SQLite + migrations, Plex sign-in and sync, read-only Library. Gate: Library matches Plex. ✓ Done, tested by Dexter.
2. **Stills and AI layout** — Plex + TMDB stills, frame grabs, BYO-model adapter, safe zones, AI layout, renderer. Gate: 50 test episodes keep text off every face. ✓ Done, tested by Dexter, merged Nov 21, 2026 (included optional AI title art, removed Nov 26, 2026; see `docs/STATUS.md`).
3. **Editor and review** — Konva editor, Review, versions, preview-vs-render test. Gate: preview and JPG match. ✓ Done, tested by Dexter, merged Nov 21, 2026 (the editor also fetches fresh TMDB stills, deletes stills and approves whole shows).
4. **Plex apply and log** — apply with backup/restore, Plex thumbnail locks, Series review, History, About + TMDB credit. Gate: locked thumbnails survive a full Plex metadata refresh. ✓ Done, gate checked by Dexter on his Plex server, merged Nov 21, 2026.
5. **Polish and release** — settings polish, PSD export, font library, docs, Docker release. ✓ Done, tested by Dexter, merged Nov 21, 2026 (the image is published when the first version tag is pushed; see `docs/RELEASE.md`).

## AI placement (agreed with Dexter Nov 25, 2026; built the same day, branch `ai-placement-plan`)

An option for the AI model to choose each card's still and where the text goes. The built-in rules stay the
default and stay in charge of what's allowed: the AI only chooses among the options the rules accept. This partly
reverses the Nov 21 change to rules-only placement, as an opt-in.

**The setting**
- A global default in Settings → AI models: "Where the text goes: Built-in rules (default) / AI model".
- Each show can override it in Title style → "Where the text goes": Use the default, Automatic (built-in rules),
  Automatic (AI model), or one fixed spot (as now).
- "AI model" needs a default AI model that passes the image test; otherwise the choice is greyed out and says why.

**What the AI decides, for each episode**
- Both the still and the spot, in one request per card.
- The rules first build the candidates: each of the episode's stills (up to 8) × each spot the rules allow on it.
  Allowed means: never the top; clear of faces; readable at ~5:1 contrast with the show's shadow. Any of the five
  spots is allowed, bottom centre included.
- Each candidate is drawn small with the show's style and numbered. They go to the AI as one contact sheet (one
  image, cheaper than many). The AI answers with the number of the best one and a short reason.
- The card shows the AI badge, the model's name and its reason ("AI: the hallway on the left is empty…").

**Falling back to the rules (always flagged, never silent)**
- No candidate at all (faces in every spot of every still): the rules do what they do today, including pulling
  new stills.
- The AI fails, times out, or answers a number that isn't on the sheet: the rules' best candidate, flagged
  `ai_failed` or `ai_choice_overridden`, shown on the card and in review.

**What wins**
1. A hand edit in the editor. Never redone by AI.
2. A still picked by hand in the editor: it's kept; the AI only picks the spot on it.
3. The show's fixed text position: the AI isn't asked; the rules pick the still, as now.
4. The AI's pick, among the candidates the rules allow.
5. The rules' best candidate.

**When it runs**
- Only when a card is laid out: Lay out N episodes, Redo all, "Use for all episodes" in Title style, Lay out with
  fresh TMDB stills, and new episodes from a sync or the Plex webhook.
- Editor: an "Ask AI" button lays out one card with the AI, whatever the show's setting.
- Never: on a hand edit, while dragging, for previews, or for Title style samples. Cards already laid out don't
  change until they're laid out again.

**Cost: always say so first**
- Any button that would send AI requests says how many, and to which model, before it starts. For example: "Redo
  all lays out 466 episodes. With AI placement on, that's 466 requests to your AI model (Claude Haiku). Continue?"
  This covers Redo all, Lay out N episodes, Use for all episodes, Lay out with fresh TMDB stills, and Ask AI.
- New episodes laid out automatically: one request each. Settings → New episodes says so next to the automatic
  layout switch.
- Storage and stats already counts AI requests over 30 days; it should split out placement requests.

**Decided when building**
- Up to 12 tiles on one sheet (4 across), at most 3 per still so several stills are shown, best first by still
  quality and calm background; more than that are left off. With only one candidate, it's used without asking.
- "Readable" means the full contrast target (`layout.TARGET_CONTRAST`) with the show's own shadow; a candidate that
  only works with the low-contrast letter shadow isn't offered.
- Only the drawn candidates are sent, not the plain stills.
- No monthly limit yet; the cost is said before every button that lays out cards.
- Fallback flags: `ai_no_model` (or `ai_model_cannot_read_images`), `ai_nothing_to_pick`, `ai_failed`.

## Decisions (locked Nov 20, 2026; Phase 2 additions the same day)

| Decision | Choice |
| --- | --- |
| Name | FrameTxt |
| Replaced in Plex | Per-episode thumbnails |
| Image source | TMDB still → Plex thumbnail (optional) → video frame; fresh TMDB stills and hand-picked stills per card; the still is never AI-generated (nor is anything else on the card since title art was removed, Nov 26, 2026). Last resort (Nov 21, 2026), for episodes TMDB doesn't list (e.g. released only on DVD): when nothing else gave a still, a frame is grabbed even if frame grabs are off, then Plex's thumbnail is used even if Plex thumbnails are off (never for a spoiler-safe show). The card is flagged (`plex_still_fallback` / `frame_still_fallback`) and says why. A failed card lists every source that was skipped and why |
| What the AI does | Only looks at images, and only when asked: reads the show poster to style the lettering (Title style window), and, with AI placement on, picks each card's still and spot among the ones the built-in rules allow. It draws nothing. (The original plan had it design the whole layout; the built-in rules took that over on Nov 21, 2026.) |
| AI model | Bring your own: cloud API key or local model |
| Deployment | Docker; media mounted read-only (read-write only to save cards next to the videos) |
| Other media servers | Optional (Nov 26, 2026): each card sent to Plex is also saved next to the video as `<video>-thumb.jpg` for Jellyfin, Emby and Kodi; Restore removes it; a thumbnail already there is backed up and put back; a file FrameTxt didn't write is never deleted |
| Database backups | (Nov 26, 2026, after v1.1.0's upgrade bug) A copy of the database in `/config/backups` before every update that changes it, once a day, and with "Back up now" in Settings → Storage and stats; keeps the last 5 from updates, 7 daily and 5 by hand. Putting one back is by hand (stop, copy over `frametxt.db`, start); it needs the same `secret.key` |
| Review | Review first by default; Series review for whole shows |
| Spoilers | Spoiler-safe stills setting (per library, per-show override) |
| Plex overwrites | Lock thumbnails; nightly check re-applies changes |
| Kometa | No integration in v1; Kometa does show/season posters only |
| Library layout | B · Show rows: one row per show with stats, progress and a strip of real episode thumbnails (chosen in Paper round 2) |
| Editor layout | C · Season flow: original and new side by side, one settings bar, season strip with arrow keys and A = approve and next; "More settings" opens full controls (chosen in Paper round 2) |
| Default scrim | C · Soft vignette, applied automatically; black gradient swapped in automatically on bright frames; soft gradient available by hand (chosen in Paper round 4) |
| Title size | ~14–17% of card height, as shown in the round 4 templates |
| Text placement | Bottom-left, bottom-right, middle-left, middle-right only; no top placements |
| Side per episode | Chosen per episode (left or right); no need to match across a season |
| Long titles | Wrap onto a second line; if it still doesn't fit, flag for review |
| Placeholder titles | Skip episodes titled "Episode N", "TBD"/"TBA" or similar; retry on later syncs once the real title is published |
| Title colour | Actual colour from the show poster, identical on every episode by default. Only a colour too dark to ever read is lifted, once for the whole show. One episode can be given its own colour by hand (see "Per-episode style") |
| Scrim size | Sized to the text block with a long, gentle Gaussian fade (no visible edge), using only as much darkness as the title needs (about 5:1 contrast); never escalated into a band or a large shadow. When a spot is hard to read, layout prefers another spot; if none reads well the card gets a soft letter shadow and a "low contrast" flag |
| Title style | On request only (changed Nov 20, 2026): laying out cards never reads the poster. In the show page's "Title style" window, "Read the poster now" has the AI model read the title lettering off the show's own poster and copy it (changed Nov 21, 2026: season posters are no longer used, so a show's titles look the same in every season; the latest season poster is only a fallback when the show has no poster): Google Font, colour, case, spacing, effect. One request each time you ask. The window shows it with free previews, can read the poster again, or adjust it by hand ("Adjust by hand", collapsed). The AI styles the lettering only; the "S02 · E01" wording stays. Without an AI model: poster colour + genre font |
| Database | SQLite (WAL, 30 s busy timeout) with short write transactions; enough for a single-user home app |
| Title size and font | Same per show by default (15% of height, adjustable in Title style, with a default in Settings → Default title style); the built-in rules pick the spot, or the AI model if the show uses AI placement. A long title keeps the show's size in a wider block (see Text block width) (changed Nov 21, 2026: it used to shrink as soon as it didn't fit two lines in 40%, so sizes differed across a show). It shrinks, flagged "Title made smaller to fit", only when it doesn't fit even 50% (for example one long word in a wide poster font: "HEARTBREAKER" in Montserrat is ~75% of the width at 15%). Condensed fonts such as Anton keep the size |
| Per-episode style (changed Nov 21, 2026) | The show's Title style is what every episode gets, new episodes included. In the card editor ("More settings" → "Style for this episode") one episode can change its title colour, font, size and S/E colour by hand. The change is stored on the card (`card.style_overrides`, migration 0005), kept whenever that card is laid out again, and logged (`card_style_changed`). Next to a changed setting: "Show style" drops it; "Use for whole show" moves it into the show's Title style (`style_promoted`) and lays out every episode again, while episodes with their own change to that setting keep theirs. Was: "the editor never changes them per episode" |
| AI visibility | Each card shows a Rules or Edited badge (older cards placed by AI keep their AI badge until redone); Library and show pages say placement is by the built-in rules; a default model that fails the image test is reported, not silently skipped |
| Auto-apply | Optional per library (off by default); when on, cards go straight to Plex without review |
| New episodes (added Nov 21, 2026) | After every sync, a new episode of a show that already has cards is laid out automatically with the show's Title style (Settings → New episodes, on by default). Shows never laid out are left alone. An episode with a placeholder title waits and is laid out on the sync where its real title arrives. Logged as `auto_layout` |
| Your own still (added Nov 21, 2026) | The editor can upload a still for an episode (JPG/PNG/WebP, ≥640 px wide, same quality check). It's kept as source `upload` and preferred when the card is laid out again. Still never AI-generated |
| Bold season or episode number (added Nov 21, 2026) | Title style → Season and episode line → Bold: nothing, the season number, or the episode number. The part is found in the finished line (split at · ▸ \| / -, or S01E05), and drawn in a heavier weight the font really has. Same on every episode unless changed in the editor |
| Plex stills (added Nov 21, 2026) | "Plex stills" in the editor downloads every thumbnail Plex offers for the episode (`/library/metadata/{id}/posters`, through Plex's photo transcoder) except ones an app uploaded (`upload://`: FrameTxt's own cards, Kometa, other card makers), since those carry text. Up to 8, kept as source `plex`; a new one goes on the card. Not offered for spoiler-safe shows. Deleted stills aren't brought back |
| Plex webhook (added Nov 21, 2026) | Optional (Plex Pass), off by default. Plex calls `POST /api/plex/webhook?code=…` on `library.new`; FrameTxt waits ~20 s (Plex often sends it before the title is fetched, and a season comes as many calls), then runs one sync, which lays out new episodes as above. A sync already running is followed by one more. The secret code is in the address because Plex webhooks have no login; Settings shows the address to paste, the last webhook heard, and "Make a new code". Other events are recorded and ignored. The scheduled sync stays as the fallback |
| Sign-in (added Nov 23, 2026) | One owner account (username + password), made in setup step 1 by whoever opens FrameTxt first; no email reset, `frametxt reset-password` in the container instead. Argon2id hashes; a random token in an HttpOnly, SameSite=Lax cookie (Secure over HTTPS), only its SHA-256 stored; 30 days with "Keep me signed in", else until the browser closes (12 h idle). Every /api route needs signing in except health, sign-in/setup and the Plex webhook (its own code). Changes need the `X-FrameTxt` header (blocks forged requests). Wrong passwords slow down per address and username. "Skip sign-in at home" is off by default; loopback never counts, and proxy headers count only from `FRAMETXT_TRUSTED_PROXIES` |
| Retry failed | Skips Plex sign-in errors (401) and stops retrying them until Plex is reconnected |
| Face detection | OpenCV YuNet model, downloaded at image build (changed Nov 21, 2026: the AI model no longer double-checks it, since it no longer places text) |
| Fonts | 9 OFL fonts bundled in the repo + 11 fetched from google/fonts at build; genre → font map in `backend/fonts/fonts.json`; drop-in fonts in /config/fonts (read at startup). Upload in Settings → Fonts and placement (added Nov 21, 2026 on its own Fonts page, moved into Settings Nov 26, 2026; `/fonts` links still work): .ttf/.otf, one file per weight, saved to /config/fonts/uploads and usable straight away (no restart), under a name you give or the one inside the font; italics and names of bundled fonts are refused. Reading the poster also shows the AI a sample of up to 12 of your fonts, so it can pick one that matches the lettering |
| Show page buttons | "Title style", "Lay out with fresh TMDB stills" (always shown; "Redo with fresh TMDB stills" once cards exist), "Redo all" once cards exist, and "Lay out N episodes". Lay out places text with the built-in rules only (changed Nov 21, 2026; was: the AI model picked each card's spot) |
| Title art (**removed Nov 26, 2026**) | Taken out because the image models weren't reliable. The image model card in Settings → AI models, the title art options in Title style, the editor's Typed / Title art switch and their routes are gone. A card saved with title art keeps showing it (both renderers still draw an `art` layer) until it's laid out again; any new layout or editor draft uses the typed title. Old settings and show data stay in the database unused. Was: optional, per show. A separate **image model** in Settings (OpenAI gpt-image-1 or Google Gemini image, the API key can be reused from a saved AI model; or local: Ollama image models such as x/z-image-turbo, or any server with an OpenAI-style /v1/images/generations). Local models are text-to-image only, so the AI model first describes the logo's lettering in words (once per show, kept with the show's art) and every episode is drawn from that description with a fixed per-show seed. The AI model (vision) is for looking at images: reading the poster, checking spelling; only the image model draws draws the episode title in the graphic style of the logo on the show's own poster (never a season poster, so every season matches), like a designer in Photoshop. Only from the Title style window: "Drawn like the logo" → "Draw a sample" → "Use for all episodes" (one image request per episode). Each episode is an edit of the approved sample (sample first, show poster second, OpenAI `input_fidelity: high` where the model takes it; Google gets the same sample-first edit; Ollama and OpenAI-style local servers get the sample as an input image when they accept one, otherwise the same description and per-show seed), swapping only the words, so the show's art stays consistent; "Redraw every episode from this sample" redoes them all, or "Draw title art for N episodes" for new ones. Lay out never calls the image model: it reuses an episode's art while the title and sample are unchanged, otherwise uses the typed title and flags `title_art_missing`. The AI model reads the art back; a misspelt title is drawn once more, then the card falls back to the typed title with `title_art_failed`. The art includes the season/episode line ("S01 · E01", wording unchanged) drawn in the same style above or below the title (Nov 21, 2026), and the spelling check covers it; the typed label layer is hidden. The art is stored as a transparent PNG asset and drawn as an `art` layer; the typed title stays in the document as a hidden layer (still editable, used if the art file is missing). Without an image model everything works as before |
| Layout decision (changed Nov 21, 2026) | Rules only: they rank the four spots (faces rule a spot out; then readable, calm, unremarkable, dark) and take the top one. Was: the AI model picked among them. Only this first placement follows the rules: a hand edit in the editor always saves, even off the rules (margins, top limit, width, faces); the editor says which rules it breaks, and one that covers a face is flagged `covers_face` for review. Only a card with no title can't be saved |
| AI placement (Nov 25, 2026) | Optional, per show, with a global default; the built-in rules stay the default. Per episode, the AI picks the still and the spot from the candidates the rules allow (one request per card), and the rules take over, flagged, when it can't. A hand edit, a hand-picked still and a show's fixed spot come first. Every button that would send AI requests says how many first. See "AI placement" |
| Default title style (Nov 26, 2026) | Settings → Default title style sets what a show with no style of its own starts with: where the text goes, title size and widest title, the shadow's type and strength, and the S/E line's format, size, weight and bold part. Built-in style < your defaults < the show's saved Title style < an episode's hand edits. Saving the defaults lays nothing out again. Title font and colour stay per show (poster and genres). A sample card in Settings shows them, laid out by the rules (no AI request) |
| Text position (Nov 22, 2026) | Title style can name one spot for every episode (`text_position`), including bottom centre. It still follows the rules: a still with a face in that spot is swapped for one that's clear (new stills pulled from TMDB and Plex if needed); if none is, the rules pick the spot and the card says so. Automatic (the default) is the rules as before, four spots. |

**Phase 4 checklist**

- [x] Locked thumbnails survive "Refresh all metadata" (Dexter, Nov 21, 2026).
- [x] Gate logic tested against the fake Plex (`tests/test_plex_apply.py`).
- [ ] About page credits TMDB with its logo (add `frontend/public/tmdb-logo.svg`; the notice is in) and the notice: "This product uses the TMDB API but is not endorsed or certified by TMDB." (https://developer.themoviedb.org/docs/faq)
