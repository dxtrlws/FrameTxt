"""Lay out one episode's card: stills -> theme -> faces & spots -> AI choice -> render.

The result is a new card version with status needs_review. Nothing touches Plex.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import func, select

from . import (
    assets,
    events,
    plex_service,
    settings_store,
    stills,
    style_auto,
    title_art,
)
from .ai.default import default_model_config
from .ai.layout_ai import choose_zone
from .ai.providers import AIError
from .config import get_settings
from .db import session_scope
from .fonts import get_registry
from .imaging import layout, render, zones
from .imaging.faces import get_detector
from .models import Card, CardVersion, Still
from .style import format_label
from .theme import card_style, ensure_theme, layout_theme_for
from .tmdb import TMDB

log = logging.getLogger("frametxt.pipeline")


class PipelineError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class _Candidate:
    still_id: int
    asset_id: int
    quality: float
    source: str


_NOTES = {
    "video_file_not_in_media": "video file not found under /media",
    "tmdb_no_stills": "TMDB has no still for this episode",
    "tmdb_show_not_found": "show not found on TMDB",
    "no_tmdb_key": "no TMDB key in Settings",
    "plex_thumb_unusable": "Plex thumbnail is a placeholder or too small",
    "plex_off": "Plex thumbnails are off in Settings",
    "plex_spoiler_safe": "spoiler-safe show, so Plex's thumbnail isn't used",
    "plex_no_thumb": "Plex has no thumbnail for this episode",
    "plex_not_connected": "Plex isn't connected",
    "frames_off": "frame grabs are off in Settings",
    "ffmpeg_missing": "ffmpeg isn't installed",
}

# Said on the card when its still came from a source Settings normally skip.
_FALLBACK_NOTES = {
    "plex": "TMDB had no still, so Plex's thumbnail was used (it may already carry another app's text).",
    "frame": "TMDB had no still, so a frame was grabbed from the video file.",
}


def spots_for(img, faces, *, title: str, label: str, theme, fonts, scale: float, art=None, art_label=False):
    """Measure the text block and score each spot on this still: (block, scores, top, cap_scale).

    A title wider than the usual 40% (kept at the show's size) that would cover a face in every
    spot is made smaller, only as far as it takes to clear one; `cap_scale` is then that size
    (pass it to `layout.build`), otherwise None."""
    block = layout.measure(title, label, theme, fonts, scale, art=art, art_label=art_label)
    scores = zones.analyse(img, faces, block=block)
    top = zones.best_zone(scores)
    if top.eligible or not faces or art is not None or block[0] <= layout.MAX_WIDTH + 1e-6:
        return block, scores, top, None
    cap = scale
    while cap > layout.MIN_TITLE_SCALE + 1e-6:
        cap = round(max(layout.MIN_TITLE_SCALE, cap - 0.005), 4)
        b = layout.measure(title, label, theme, fonts, scale, art=art, art_label=art_label, cap_scale=cap)
        s = zones.analyse(img, faces, block=b)
        t = zones.best_zone(s)
        if t.eligible:
            return b, s, t, cap
        if b[0] <= layout.MAX_WIDTH + 1e-6:
            break  # back to the normal width and still no clear spot: keep the show's size
    return block, scores, top, None


def rules_layout(img, *, title: str, label: str, theme, fonts, scale: float, zone: str | None = None, art=None, art_label=False):
    """Lay out one still with the built-in rules (used for style previews: no AI calls).
    Pass `zone` to reuse a card's existing spot."""
    detector = get_detector()
    faces = detector.detect(img) if detector else []
    if zone is None:
        _, scores, top, cap = spots_for(
            img, faces, title=title, label=label, theme=theme, fonts=fonts, scale=scale, art=art, art_label=art_label
        )
        trial = {
            z: layout.build(
                img, title=title, label=label, zone=z, theme=theme, fonts=fonts, title_scale=scale, faces=faces, art=art,
                art_label=art_label, cap_scale=cap,
            )
            for z, sc in scores.items()
            if sc.eligible or not top.eligible
        }
        best = sorted(trial, key=lambda z: (not scores[z].eligible, trial[z].contrast < layout.TARGET_CONTRAST, -scores[z].score))[0]
        return trial[best]
    return layout.build(
        img, title=title, label=label, zone=zone, theme=theme, fonts=fonts, title_scale=scale, faces=faces, art=art, art_label=art_label
    )


def still_sources(db, show, plex, tmdb_key: str | None) -> stills.StillSources:
    """Where this show's stills may come from (settings and the spoiler-safe choice)."""
    spoiler = show.spoiler_safe_override if show.spoiler_safe_override is not None else show.library.spoiler_safe
    return stills.StillSources(
        plex=plex,
        tmdb=TMDB(tmdb_key) if tmdb_key else None,
        plex_prefix=settings_store.get(db, settings_store.MEDIA_PREFIX_KEY),
        media_root=get_settings().media_dir,
        spoiler_safe=bool(spoiler),
        frames_enabled=settings_store.get(db, settings_store.FRAMES_KEY, "1") == "1",
        use_plex=settings_store.get(db, settings_store.STILLS_USE_PLEX_KEY, "1") == "1",
        prefer=settings_store.get(db, settings_store.STILLS_PREFER_KEY, "tmdb") or "tmdb",
    )


def existing_art(db, card: Card, title: str, sample_id: int, label: str | None = None):
    """(asset, has S/E line) from this card's current version, if the art spells this title (and this
    S/E line, when it has one) and was drawn from the show's current sample (so a new sample, a
    renamed episode or a new label format redraws it)."""
    if not card.current_version_id:
        return None
    v = db.get(CardVersion, card.current_version_id)
    for layer in (v.layers or {}).get("layers", []) if v else []:
        if layer.get("type") == "art" and layer.get("text") == title and layer.get("sample_asset_id") == sample_id:
            if layer.get("label") and label is not None and layer["label"] != label:
                continue
            row = db.get(assets.Asset, layer.get("asset_id"))
            if row is not None and assets.abs_path(row).exists():
                return row, bool(layer.get("label"))
    return None


def run_card(
    card_id: int,
    *,
    refresh_stills: bool | set[str] = False,
    still_id: int | None = None,
    draw_art: bool | str = False,
    progress=None,
) -> int:
    """Lay out the card and return the new version id. Raises PipelineError.

    refresh_stills: True (all sources) or a set such as {"tmdb"} to fetch fresh stills.
    still_id: use exactly this still (picked by hand in the preview).
    draw_art: draw new title art if the show uses title art and this episode has none that
        matches its title and the show's sample (only set from the Title style window).
        "redraw" draws it again even if it has matching art.
    progress: optional callback(str) for the Queue screen.
    """
    fonts = get_registry()
    say = progress or (lambda _msg: None)

    # 1. Inputs, theme and stills (DB + network).
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            raise PipelineError("Card no longer exists", "not_found")
        ep = card.episode
        show = ep.show
        card.status = "generating"
        db.commit()  # keep write transactions short: network work follows
        title, season, number = ep.title, ep.season, ep.number
        server = plex_service.current_server(db)
        plex = plex_service.client_for(db, server) if server else None
        tmdb_key = settings_store.get(db, settings_store.TMDB_KEY)
        src = still_sources(db, show, plex, tmdb_key)
        theme_row = ensure_theme(db, show, plex)
        db.commit()
        # The show's style, plus anything changed by hand for this one episode (kept on every re-layout).
        overrides = dict(card.style_overrides or {})
        style = card_style(theme_row, fonts, overrides)
        theme = layout_theme_for(style, overrides)
        scale = style["title_scale"]
        label = format_label(style["label_format"], season, number)
        if still_id is not None:
            picked = db.get(Still, still_id)
            if picked is None or picked.episode_id != ep.id or not picked.asset_id or picked.hidden:
                raise PipelineError("That still isn't available any more", "not_found")
            gathered = stills.Gathered([picked])
        else:
            say("Collecting stills")
            gathered = stills.gather(db, ep, show, src, refresh=refresh_stills)
        candidates = [
            _Candidate(s.id, s.asset_id, s.quality_score or 0.0, s.source)
            for s in sorted(gathered.stills, key=lambda s: -(s.quality_score or 0.0))
            if s.asset_id
        ][:3]
        if not candidates:
            why = " · ".join(_NOTES.get(n, n) for n in gathered.notes) or "no source returned an image"
            raise PipelineError(f"No usable still found ({why})", "no_still")
        asset_rows = {c.asset_id: db.get(assets.Asset, c.asset_id) for c in candidates}
        model_cfg, model_name, model_problem = default_model_config(db)

        # Title art (see title_art.py): reuse this episode's art, or draw it when asked.
        art_state = (theme_row.label_style or {}).get("art") or {}
        sample_id = art_state.get("sample_asset_id") if art_state.get("on") else None
        art_img, art_asset_id, art_flags, art_note, art_label = None, None, [], None, False
        to_draw = None
        if sample_id:
            existing = None if draw_art == "redraw" else existing_art(db, card, title, sample_id, label)
            if existing is not None:
                art_img, art_asset_id, art_label = assets.open_rgba(existing[0]), existing[0].id, existing[1]
            elif draw_art:
                img_cfg = title_art.image_model_config(db)
                sample_row = db.get(assets.Asset, sample_id)
                if img_cfg is None:
                    art_flags.append("title_art_failed")
                    art_note = "Title art: no image model in Settings, so the typed title is used."
                elif sample_row is not None:
                    say("Reading the poster for the title art")
                    posters = style_auto.posters(show, plex) if img_cfg.takes_references else []
                    to_draw = (img_cfg, assets.open_rgba(sample_row), posters, show.title, theme.title_color)
            else:
                art_flags.append("title_art_missing")

    if to_draw is not None:
        img_cfg, sample_img, poster_imgs, show_title, title_color = to_draw
        say(f"Drawing the title art with {img_cfg.name}")
        try:
            drawn = title_art.draw(
                img_cfg, text=title, show_title=show_title, posters=poster_imgs, sample=sample_img, check=model_cfg,
                title_color=title_color, description=art_state.get("description"), seed=art_state.get("seed"),
                sample_text=art_state.get("sample_text"), label=label, label_position=theme.label_position,
                sample_label=art_state.get("sample_label"),
            )
            with session_scope() as db:
                row = assets.save_png(db, "title_art", title_art.to_png(drawn.art))
                art_img, art_asset_id, art_label = drawn.art, row.id, drawn.label is not None
                art_flags.extend(drawn.flags)
                events.log(db, "card", "title_art_drawn", card_id, model=img_cfg.name, tries=drawn.tries, flags=drawn.flags)
        except (title_art.TitleArtError, AIError) as exc:
            art_flags.append("title_art_failed")
            art_note = f"Title art failed ({exc}); the typed title is used."
            with session_scope() as db:
                events.log(db, "card", "title_art_failed", card_id, model=img_cfg.name, error=str(exc)[:200])

    # 2. Pick the still with the best mix of quality and free space.
    say("Finding faces and open space")
    detector = get_detector()
    flags: list[str] = [] if detector else ["no_face_detection"]
    best = None
    for cand in candidates:
        img = assets.open_image(asset_rows[cand.asset_id])
        faces = detector.detect(img) if detector else []
        block, scores, top, cap = spots_for(
            img, faces, title=title, label=label, theme=theme, fonts=fonts, scale=scale, art=art_img, art_label=art_label
        )
        # A still that keeps the show's size beats one where the title had to shrink to clear a face.
        combined = 0.5 * cand.quality + 0.5 * (top.score if top.eligible else top.score * 0.3) - (0.1 if cap else 0.0)
        if best is None or combined > best[0]:
            best = (combined, cand, img, faces, block, scores, top, cap)
    assert best is not None
    _, cand, img, faces, block, scores, top, cap = best
    if not top.eligible:
        flags.append("faces_everywhere")

    # 3. Readability of each spot with the show's colour and the normal shadow.
    trial = {
        z: layout.build(
            img, title=title, label=label, zone=z, theme=theme, fonts=fonts, title_scale=scale, faces=faces,
            art=art_img, art_asset_id=art_asset_id, art_label=art_label, cap_scale=cap,
        )
        for z, sc in scores.items()
        if sc.eligible or not top.eligible
    }
    readable = {z: r.contrast >= layout.TARGET_CONTRAST for z, r in trial.items()}
    ranked = sorted(trial, key=lambda z: (not scores[z].eligible, not readable[z], -scores[z].score))
    rules_zone = ranked[0]

    # 4. Ask the model (if there is one); rules decide otherwise. The model only
    #    picks the spot: font, colour and size are the show's style (plus this episode's own changes).
    zone, source, reason = rules_zone, "rules", None
    if model_problem:
        flags.append(model_problem)
    if model_cfg is not None:
        say(f"Asking {model_name}")
        try:
            choice = choose_zone(model_cfg, img, title, label, scores, faces, block, readable)
            if choice.zone not in trial:
                alt = next((z for z in ranked if z not in choice.avoid), rules_zone)
                zone, reason = alt, f"The model picked {choice.zone}, which overlaps a detected face; used {alt} instead."
                flags.append("ai_choice_overridden")
            elif not readable[choice.zone] and any(readable[z] for z in trial if z not in choice.avoid):
                alt = next(z for z in ranked if readable[z] and z not in choice.avoid)
                zone, source = alt, "vision_model"
                reason = f"{choice.reason} (Moved to {alt.replace('_', ' ')}: the title wasn't readable where the model put it.)"
                flags.append("moved_for_readability")
            else:
                zone, source, reason = choice.zone, "vision_model", choice.reason
        except AIError as exc:
            flags.append(f"ai_failed:{exc.kind}")
            reason = f"AI model failed ({exc}); used the face-detection layout instead."
    if reason is None:
        z = scores[zone]
        why = "clear of faces" if z.eligible else "the spot with the least face overlap"
        reason = f"Rules: {zone.replace('_', ' ')} is {why}, readable, and the calmest background (busyness {z.busy:.2f})."
        if not readable[zone]:
            reason = f"Rules: {zone.replace('_', ' ')} is {why}; no spot gives full contrast on this still, so the letters get a shadow."

    say("Rendering")
    result = trial[zone]
    flags.extend(result.flags)
    flags.extend(art_flags)
    if cap:
        reason = f"{reason} The title is a little smaller than the show's size here, so it doesn't cover a face."
    if art_note:
        reason = f"{reason} {art_note}"
    if cand.source in gathered.fallback:
        flags.append(f"{cand.source}_still_fallback")
        reason = f"{reason} {_FALLBACK_NOTES[cand.source]}"
    result.doc["layers"][0]["still_id"] = cand.still_id
    for layer in result.doc["layers"]:
        if layer.get("type") == "art":
            layer["sample_asset_id"] = sample_id
    jpeg = render.to_jpeg(render.render(result.doc, img, fonts, load_art=lambda _id: art_img))

    # 4. Save the version.
    with session_scope() as db:
        card = db.get(Card, card_id)
        assert card is not None
        render_asset = assets.save_image(db, "render", jpeg)
        for s in db.scalars(select(Still).where(Still.episode_id == card.episode_id)):
            s.chosen = s.id == cand.still_id
        version_no = (db.scalar(select(func.max(CardVersion.version_no)).where(CardVersion.card_id == card.id)) or 0) + 1
        version = CardVersion(
            card_id=card.id,
            version_no=version_no,
            still_id=cand.still_id,
            layers=result.doc,
            safe_zones={
                "zones": {k: v.as_dict() for k, v in scores.items()},
                "faces": [f.as_dict() for f in faces],
                "block": [round(block[0], 4), round(block[1], 4)],
                "text_box": result.block.as_dict() if result.block else None,
                "contrast": result.contrast,
                "still_source": cand.source,
            },
            layout_source=source,
            model_used=model_name if source == "vision_model" or any(f.startswith("ai_") for f in flags) else None,
            reason=reason,
            flags=sorted(set(flags)),
            render_asset_id=render_asset.id,
        )
        db.add(version)
        db.flush()
        card.current_version_id = version.id
        card.status = "needs_review"
        events.log(db, "card", "card_laid_out", card.id, episode_id=card.episode_id, version=version_no, zone=zone, source=source, flags=version.flags)
        return version.id
