# How a card looks

The rules for laying out and drawing a card. `pipeline.py` lays one out; the module docstrings say who does what. Decisions and their reasons are in `docs/FrameTxt-Plan.md`.

## The picture

- Nothing on a card is AI-generated: the still is real and the title is typed in a font. The AI model only looks at images (the poster or an artist's cards for the lettering, stills for AI placement).
- A server picture that's already a card (an artist's, FrameTxt's own, another app's upload) is never the still, nor is one saved earlier (`stills._without_cards`; `episode.original_uploaded` says whether the original was one). An unknown upload is used only when nothing else exists, flagged `plex_still_fallback`.
- Black bars are cut off every still but an upload, when it's saved (`imaging/bars.py`): a video's by comparing frames from
  all over it (`media.video_shape`), a single picture's only when both edges are clear. In doubt nothing is cut. The cutoffs
  come from trying them on real frames: try them there again before changing one.
- A still's `original_sha256` and `original_sha1` are the picture's before that. Use those, never the asset's, to tell whether a
  picture is new, was deleted by the user, or is a card.
- A still from before trimming is `replaced` by a trimmed copy (`stills.trim_saved`) but stays, unchanged, for the cards made
  from it. Query the choices with `Still.offered()`.
- Fresh TMDB stills on a whole show is a layout of its own (`fresh_stills.py`): it puts TMDB's stills on the cards, keeps
  text off faces more strictly than Lay out, and leaves a card completely alone when nothing changes. A TMDB still is "new"
  by `original_sha256` among `Still.from_tmdb()`, unless TMDB listed it before (`Episode.tmdb_listed`). Its jobs have
  `Job.details`: whatever ends a layout early (cancel, retry, a failure, a restart) has to put those cards back as they
  were.
- Look for faces and calm areas on the part of a still the card shows (`render.framed`), or they're somewhere else on the card.
- Layer docs use fractions of a 1920×1080 canvas; layers are `bg` / `scrim` / `label` / `title`.
- Read a card's picture through `storage.render_path`: an older one may have been freed, and is drawn again there.
- Title art (an image model drawing the title) was taken out. Both renderers still draw an `art` layer saved on an older card; new layouts and editor drafts use the typed title. Old `image.*` settings and `label_style["art"]` stay in the database unused.

## Where the text goes

- Five spots: `bottom_left`, `bottom_right`, `middle_left`, `middle_right`, `bottom_center`. Never the top. The automatic layout picks from the first four; `bottom_center` only when the show's style (`text_position`), the editor or AI placement picks it.
- AI placement chooses only among what the rules allow. The rules take over, flagged, when it can't.
- A text block is 40% wide. A title that won't fit two lines in that keeps the show's size in up to 50% (the show's `max_width`, 30–80%). Only a title too wide even for that shrinks, flagged `title_shrunk`.
- The scrim (the shadow behind the text) is the lightest that reaches about 5:1 contrast, and never grows into a band or a big shadow. When that isn't enough, the layout picks another spot, or flags `low_contrast` and adds a soft letter shadow. Its type is the show's `scrim_style` (default `soft`); a strength picked in Title style (`scrim_strength`) is used as is.
- A hand edit is checked against the rules (`imaging/check.py`) and always saved; the editor only shows what it breaks.

## The title style

- Built-in style < Settings → Title style and fonts < the show's saved Title style < an episode's hand edits (`theme.effective_style`, `theme.card_style`).
- Title colour, font and size are the same on every episode of a show, unless one was changed by hand in the editor (`card.style_overrides`, kept on every re-layout).
- When the defaults change, the page asks whether the cards already made follow (`follow_style.py`). A card changed by hand (an edit, its own style, Ask AI, going back to an older version) stays as it is, and so does a show with its own Title style. A card that was sent goes out again without review (`card.send_again`); the rest wait in Review, also one another app replaced. Importing a settings file never lays cards out again. Font and colour aren't defaults.
- The AI reads the lettering off the show's own poster, or the latest season's if the show has none, and only when asked in the Title style window. It styles the lettering only: the label wording stays `S02 · E01` unless the user changes it.

## Two renderers

`frontend/src/card/` is a copy of `imaging/render.py` for the browser. Change both together, then run `scripts/check.sh pixels`; `npm run test:pixels -- --images` in `frontend/` keeps the pictures in `frontend/pixel-diffs/`.
