# FrameTxt: status (Nov 21, 2026)

## Where things stand

- **Phase 1 (foundations):** done, tested by Dexter, merged to `main`.
- **Phase 2 (stills + AI layout + title art):** done. Dexter tested every round through Nov 21 (AI badges,
  poster-matched styles, gentle shadows, title art with OpenAI including the S/E line) and approved it;
  `phase-2-stills-layout` merged to `main` on Nov 21. The roadmap's 50-episode face gate wasn't recorded as a
  separate check; Dexter accepted the phase from his own testing.
- **Phase 3 (editor and review):** next. Nothing built yet.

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

## Not verified yet

- Title art with a real image model (only tested against a fake server). Things to look at: how close the
  lettering is to the logo, clean edges after the background is removed (Google), cost and speed per episode,
  and whether the art looks the same across a season.
- The new Settings and Title style screens in a browser (built and type-checked, not seen: no Plex on the dev PC).
- Ollama's image generation against a real server: request fields (`width`, `height`, `options.seed`) and the reply
  field (`image`) come from community reports, not official docs; the API is marked experimental and may change.
  How well a local model matches a logo from a description alone is unknown.

- The full test suite inside Docker. It passes outside Docker with FastAPI installed (Windows, Python 3.14),
  including the title-style end-to-end test in `test_pipeline.py`.
- Google Fonts download from the container (needs internet).
- Season posters via Plex `/library/metadata/{show}/children` (now only a fallback when a show has no poster).
- Whether Ollama image models accept an input image (`images`) for editing; FrameTxt retries text-only if not.
- The face detector may miss defocused or side-on faces. Lowering the YuNet threshold was considered, not done.

## Next steps

1. Phase 3 on a new branch from `main`: Konva editor, Review, versions, preview-vs-render pixel-diff test
   (gate: browser preview and server JPG match). Read the plan's Editor layout decision (C · Season flow) first.
2. Still open from Phase 2 (see "Not verified yet"): Ollama image generation against a real server, and a
   recorded face check on ~50 episodes.

## Dexter's preferences (from feedback)

- Text only bottom/middle, left/right; no top placements; side chosen per episode.
- Same title colour, font and size on every episode of a show; colour/style copied from the poster.
- No heavy or harsh shadows; gradual and easy on the eyes.
- No extra wording (e.g. "Season Two ▸ Episode One"): keep `S02 · E01`.
- Make AI usage visible (AI / Rules badges) and never fall back silently.
- Skip placeholder titles ("Episode 5", "TBD").
