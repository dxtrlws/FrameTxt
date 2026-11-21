# FrameTxt: status (Nov 20, 2026)

## Where things stand

- **Phase 1 (foundations):** done, tested by Dexter, merged to `main`.
- **Phase 2 (stills + AI layout):** built on branch `phase-2-stills-layout` (pushed, not merged).
  Dexter tested the round below on Nov 20: AI badges, poster-matched styles and gentle shadows all look right.
  The follow-up changes under "After Dexter's test" have **not been tested by him yet**.

### Latest round (commits `86c8c88` … `452088d`)

1. **"Database is locked" errors and slow image loading.** Fixed with short write transactions,
   a 30 s busy timeout and stills downscaled to 1920 px. SQLite stays.
2. **Shadow behind the text.**
   - It no longer escalates into a band; it's sized to the text with a long, gentle fade and no visible edge.
   - It uses only as much darkness as the title needs.
   - Hard-to-read spots are avoided; otherwise there's a soft letter shadow and a `low_contrast` flag.
3. **Title style from the poster.**
   - The AI model reads the title lettering off the show poster and the latest season poster from
     Plex, and copies the Google Font, colour, case, spacing and effect. (Since the follow-up below,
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

## Not verified yet

- The full test suite inside Docker. It passes outside Docker with FastAPI installed (Windows, Python 3.14),
  including the title-style end-to-end test in `test_pipeline.py`.
- Google Fonts download from the container (needs internet).
- Season posters via Plex `/library/metadata/{show}/children`.
- The face detector may miss defocused or side-on faces. Lowering the YuNet threshold was considered, not done.

## Next steps

1. Dexter rebuilds, then checks:
   - a new show's page has three buttons, and "Lay out N episodes" doesn't read the poster
   - "Read the poster now" in Title style still copies the poster lettering
   - "Lay out with fresh TMDB stills" downloads new stills
2. Address his feedback, then merge `phase-2-stills-layout` into `main`.
3. Phase 3: Konva editor and Review (see the plan's roadmap).

## Dexter's preferences (from feedback)

- Text only bottom/middle, left/right; no top placements; side chosen per episode.
- Same title colour, font and size on every episode of a show; colour/style copied from the poster.
- No heavy or harsh shadows; gradual and easy on the eyes.
- No extra wording (e.g. "Season Two ▸ Episode One"): keep `S02 · E01`.
- Make AI usage visible (AI / Rules badges) and never fall back silently.
- Skip placeholder titles ("Episode 5", "TBD").
