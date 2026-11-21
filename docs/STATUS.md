# FrameTxt: status (Nov 20, 2026)

## Where things stand

- **Phase 1 (foundations):** done, tested by Dexter, merged to `main`.
- **Phase 2 (stills + AI layout):** built on branch `phase-2-stills-layout` (pushed, not merged).
  Dexter has tested earlier rounds; the latest round below has **not been tested by him yet**.

### Latest round (commits `86c8c88` … `452088d`)

1. **"Database is locked" errors and slow image loading.** Fixed with short write transactions,
   a 30 s busy timeout and stills downscaled to 1920 px. SQLite stays.
2. **Shadow behind the text.**
   - It no longer escalates into a band; it's sized to the text with a long, gentle fade and no visible edge.
   - It uses only as much darkness as the title needs.
   - Hard-to-read spots are avoided; otherwise there's a soft letter shadow and a `low_contrast` flag.
3. **Title style from the poster.**
   - On a show's first layout, the AI model reads the title lettering off the show poster and the
     latest season poster from Plex. It copies the Google Font, colour, case, spacing and effect,
     in one request per show.
   - The "Title style" window on the show page shows free previews, has "Read the poster again",
     and keeps hand controls under "Adjust by hand".
   - "Use for all episodes" saves and re-lays out the show; "Reset to automatic" clears the style.
4. **Claude/Gemini wrongly marked "can't read images".**
   - A failed test (timeout, rate limit, billing) no longer marks them that way.
   - Claude and Gemini models are always used for layout; a card that still fails falls back to rules and says why.
5. **Start-up crash** (wrong import name in `style_auto.py`): fixed. `tests/test_imports.py` now imports every module.

## Not verified yet

- The full test suite inside Docker for the latest commits. The API/pipeline tests skip outside
  Docker, including the new title-style end-to-end test in `test_pipeline.py`.
- A real AI model reading a real poster. For Cupertino, the expectation is white, widely spaced capitals.
- Google Fonts download from the container (needs internet).
- Season posters via Plex `/library/metadata/{show}/children`.
- The face detector may miss defocused or side-on faces. Lowering the YuNet threshold was considered, not done.

## Next steps

1. Run the full tests in Docker; fix anything that fails.
2. Dexter rebuilds, then checks:
   - the page loads
   - cards show the **AI** badge
   - a show's Title style matches its poster
   - shadows look gentle
3. Address his feedback, then merge `phase-2-stills-layout` into `main`.
4. Phase 3: Konva editor and Review (see the plan's roadmap).

## Dexter's preferences (from feedback)

- Text only bottom/middle, left/right; no top placements; side chosen per episode.
- Same title colour, font and size on every episode of a show; colour/style copied from the poster.
- No heavy or harsh shadows; gradual and easy on the eyes.
- No extra wording (e.g. "Season Two ▸ Episode One"): keep `S02 · E01`.
- Make AI usage visible (AI / Rules badges) and never fall back silently.
- Skip placeholder titles ("Episode 5", "TBD").
