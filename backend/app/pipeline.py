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
    placement,
    plex_service,
    settings_store,
    stills,
    style_auto,
    title_art,
)
from .ai.default import default_model_config
from .ai.providers import AIError
from .config import get_settings
from .db import session_scope
from .fonts import get_registry
from .imaging import layout, render, zones
from .imaging.faces import get_detector
from .models import Card, CardVersion, Still
from .plex.client import PlexError
from .style import format_label
from .theme import card_style, ensure_theme, layout_theme_for
from .tmdb import TMDB, TMDBError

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


MAX_POSITION_STILLS = 8  # stills looked at for a show-wide text position before pulling new ones


def zone_name(zone: str) -> str:
    return zone.replace("_", " ").replace("center", "centre")


@dataclass
class _Analysed:
    cand: _Candidate
    img: object
    faces: list
    scores: dict


def _combined(cand: _Candidate, top: zones.ZoneScore) -> float:
    """Still quality and free space together."""
    return 0.5 * cand.quality + 0.5 * (top.score if top.eligible else top.score * 0.3)


def _auto_scores(scores: dict) -> dict:
    """The spots the automatic layout chooses from (bottom centre only when the style asks for it)."""
    return {z: sc for z, sc in scores.items() if z in zones.ZONES}


def _fit_position(analysed: list[_Analysed], position: str, build_at):
    """For a show-wide text position: (the best still where the text there is clear of faces and
    readable, or None; the best still where it is at least clear of faces, or None), each as
    (analysed still, layout)."""
    free = None
    for a in sorted(analysed, key=lambda a: -_combined(a.cand, a.scores[position])):
        if not a.scores[position].eligible:
            continue
        res = build_at(a, position)
        if res.contrast >= layout.TARGET_CONTRAST:
            return (a, res), free or (a, res)
        free = free or (a, res)
    return None, free


def _more_stills(card_id: int, src: stills.StillSources, known: set[int]) -> list[tuple[_Candidate, object]]:
    """New stills for a card from TMDB (fetched again) and Plex (every thumbnail it offers that an
    app didn't upload), for when no still has room at the show's text position. Commits per download."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        if card is None:
            return []
        ep = card.episode
        got: list[Still] = []
        try:
            got += stills.gather(db, ep, ep.show, src, refresh={"tmdb"}).stills
        except TMDBError as exc:
            log.info("Fresh TMDB stills for card %s failed: %s", card_id, exc)
        if src.plex is not None and src.allowed("plex") and ep.rating_key:
            try:
                got += stills.fetch_plex_choices(db, ep, src.plex, src.prefer)[0]
            except PlexError as exc:
                log.info("Plex stills for card %s failed: %s", card_id, exc)
        out = []
        for st in sorted(got, key=lambda s: -(s.quality_score or 0.0)):
            if st.asset_id and not st.hidden and st.id not in known:
                known.add(st.id)
                out.append((_Candidate(st.id, st.asset_id, st.quality_score or 0.0, st.source), db.get(assets.Asset, st.asset_id)))
        return out


def rules_layout(
    img, *, title: str, label: str, theme, fonts, scale: float, zone: str | None = None, art=None, art_label=False,
    position: str = "auto", others=None,
):
    """Lay out one still with the built-in rules (used for style previews: no AI calls).
    Pass `zone` to reuse a card's existing spot, or `position` for the show's text position.
    When that spot has a face on this still, `others()` (the episode's other stills, best first)
    are tried like the layout does: the first one with room is used (`result.still`, flagged
    `position_other_still`). If none has room, the text still goes in that spot on this still,
    flagged `position_needs_still` (laying out the card pulls a new still instead)."""
    detector = get_detector()
    faces = detector.detect(img) if detector else []
    if zone is None and position != "auto":
        block = layout.measure(title, label, theme, fonts, scale, art=art, art_label=art_label)
        common = {"title": title, "label": label, "zone": position, "theme": theme, "fonts": fonts, "title_scale": scale, "art": art,
                  "art_label": art_label}
        if zones.analyse(img, faces, allowed=(position,), block=block)[position].eligible:
            return layout.build(img, faces=faces, **common)
        for other in (others() if others else []):
            other_faces = detector.detect(other) if detector else []
            if zones.analyse(other, other_faces, allowed=(position,), block=block)[position].eligible:
                res = layout.build(other, faces=other_faces, **common)
                res.still = other
                res.flags.append("position_other_still")
                return res
        res = layout.build(img, faces=faces, **common)
        res.flags.append("position_needs_still")
        return res
    if zone is None:
        block = layout.measure(title, label, theme, fonts, scale, art=art, art_label=art_label)
        scores = zones.analyse(img, faces, block=block)
        top = zones.best_zone(scores)
        trial = {
            z: layout.build(
                img, title=title, label=label, zone=z, theme=theme, fonts=fonts, title_scale=scale, faces=faces, art=art,
                art_label=art_label,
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


MAX_OPTIONS_PER_STILL = 3  # so the contact sheet shows several stills, not five spots on one


def _ai_options(analysed: list[_Analysed], build_at) -> list[tuple[_Analysed, str, layout.LayoutResult]]:
    """Every still x spot the rules allow (clear of faces, readable at full contrast), best first."""
    found = []
    for a in analysed:
        for z, sc in a.scores.items():
            if not sc.eligible:
                continue
            res = build_at(a, z)
            if res.contrast >= layout.TARGET_CONTRAST and "covers_face" not in res.flags:
                found.append((a, z, res))
    found.sort(key=lambda o: -_combined(o[0].cand, o[0].scores[o[1]]))
    out, per_still = [], {}
    for o in found:
        n = per_still.get(o[0].cand.still_id, 0)
        if n < MAX_OPTIONS_PER_STILL:
            per_still[o[0].cand.still_id] = n + 1
            out.append(o)
    return out[: placement.MAX_CANDIDATES]


def _ai_pick(analysed, build_at, cfg, model_name, why_not, show_title, title, card_id, flags, say, render_one):
    """AI placement: (pick or None, reason or None, a note when the rules pick instead).
    Adds a flag whenever the rules pick instead, so a fallback is never silent."""
    if cfg is None:
        if why_not == "ai_model_cannot_read_images":
            flags.append(why_not)
            return None, None, f"AI placement: {model_name} can't read images, so the rules picked."
        flags.append("ai_no_model")
        return None, None, "AI placement: there's no default AI model in Settings, so the rules picked."
    options = _ai_options(analysed, build_at)
    if not options:
        flags.append("ai_nothing_to_pick")
        return None, None, "AI placement: no spot on any still was clear of faces and readable, so the rules picked."
    if len(options) == 1:
        z = options[0][1]
        return options[0], f"Rules: {zone_name(z)} is the only spot clear of faces and readable, so the AI model wasn't asked.", None
    say(f"Asking {model_name} where the text goes ({len(options)} options)")
    sheet = placement.contact_sheet([placement.Option(o, render_one(o[0], o[2])) for o in options])
    try:
        choice = placement.ask(cfg, sheet, show_title, title, len(options))
    except AIError as exc:
        flags.append("ai_failed")
        with session_scope() as db:
            events.log(db, "card", "placement_asked", card_id, model=model_name, ok=False, error=str(exc)[:200])
        return None, None, f"AI placement failed ({exc}), so the rules picked."
    with session_scope() as db:
        events.log(db, "card", "placement_asked", card_id, model=model_name, ok=True, options=len(options), pick=choice.index + 1)
    z = options[choice.index][1]
    why = choice.reason or "It picked this one."
    who = choice.answered_by or model_name
    return options[choice.index], f"AI ({who}): {zone_name(z)}, option {choice.index + 1} of {len(options)}. {why}", None


def run_card(
    card_id: int,
    *,
    refresh_stills: bool | set[str] = False,
    still_id: int | None = None,
    draw_art: bool | str = False,
    ai: bool = False,
    progress=None,
) -> int:
    """Lay out the card and return the new version id. Raises PipelineError.

    refresh_stills: True (all sources) or a set such as {"tmdb"} to fetch fresh stills.
    still_id: use exactly this still (picked by hand in the preview).
    draw_art: draw new title art if the show uses title art and this episode has none that
        matches its title and the show's sample (only set from the Title style window).
        "redraw" draws it again even if it has matching art.
    ai: ask the AI model to pick the still and spot whatever the show's setting ("Ask AI" in the
        editor). Otherwise it's asked only when the show uses AI placement (placement.uses_ai).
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
        src.say = say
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
        all_candidates = [
            _Candidate(s.id, s.asset_id, s.quality_score or 0.0, s.source)
            for s in sorted(gathered.stills, key=lambda s: -(s.quality_score or 0.0))
            if s.asset_id
        ][:MAX_POSITION_STILLS]
        candidates = all_candidates[:3]
        if not candidates:
            why = " · ".join(_NOTES.get(n, n) for n in gathered.notes) or "no source returned an image"
            raise PipelineError(f"No usable still found ({why})", "no_still")
        asset_rows = {c.asset_id: db.get(assets.Asset, c.asset_id) for c in all_candidates}
        model_cfg, model_name, model_why_not = default_model_config(db)  # also checks the title art's spelling
        use_ai = ai or placement.uses_ai(db, style)
        show_name = show.title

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
    block = layout.measure(title, label, theme, fonts, scale, art=art_img, art_label=art_label)
    detector = get_detector()
    flags: list[str] = [] if detector else ["no_face_detection"]
    position = style.get("text_position", "auto")
    allowed = zones.ZONES if position in ("auto", *zones.ZONES) else (*zones.ZONES, position)
    if use_ai:
        allowed = zones.ALL_ZONES  # the AI may pick any spot the rules allow, bottom centre included

    def analyse(cands: list[_Candidate]) -> list[_Analysed]:
        out = []
        for c in cands:
            im = assets.open_image(asset_rows[c.asset_id])
            fs = detector.detect(im) if detector else []
            out.append(_Analysed(c, im, fs, zones.analyse(im, fs, allowed=allowed, block=block)))
        return out

    def build_at(a: _Analysed, z: str) -> layout.LayoutResult:
        return layout.build(
            a.img, title=title, label=label, zone=z, theme=theme, fonts=fonts, title_scale=scale, faces=a.faces,
            art=art_img, art_asset_id=art_asset_id, art_label=art_label,
        )

    analysed = analyse(candidates if position == "auto" and not use_ai else all_candidates)
    picked: tuple[_Analysed, str, layout.LayoutResult] | None = None
    position_note = None
    ai_reason: str | None = None  # set when the AI model's pick (or the only option) is used
    ai_note: str | None = None  # why the rules picked when the AI was meant to
    if use_ai:
        picked, ai_reason, ai_note = _ai_pick(
            analysed, build_at, model_cfg, model_name, model_why_not, show_name, title, card_id, flags, say,
            render_one=lambda a, res: render.render(res.doc, a.img, fonts, load_art=lambda _id: art_img),
        )
    if picked is None and position != "auto":
        # The show's style names one spot: find a still where the text follows the rules there
        # (no face in the way, readable). If none does, pull new stills from TMDB and Plex.
        where = zone_name(position)
        fit, face_free = _fit_position(analysed, position, build_at)
        pulled: list[_Analysed] = []
        if fit is None and still_id is None:
            say(f"Looking for a still with room at {where}")
            more = _more_stills(card_id, src, {a.cand.still_id for a in analysed})
            asset_rows.update({c.asset_id: row for c, row in more})
            pulled = analyse([c for c, _ in more])
            fit, more_free = _fit_position(pulled, position, build_at)
            face_free = face_free or more_free
            analysed += pulled
        if fit is None and face_free is not None:
            fit = face_free  # clear of faces but hard to read: the letters get a shadow, as on any spot
        if fit is not None:
            picked = (fit[0], position, fit[1])
            if any(fit[0] is a for a in pulled):
                flags.append("position_new_still")
                origin = {"tmdb": "TMDB", "plex": "Plex", "frame": "the video file"}.get(fit[0].cand.source, fit[0].cand.source)
                position_note = f"No still had room for the text at {where}, so a new still was pulled from {origin}."
        else:
            flags.append("position_moved")
            tried = "this still" if still_id is not None else "any still (new ones from TMDB and Plex included)"
            position_note = f"The text would cover a face at {where} on {tried}, so the rules picked another spot."

    if picked is None:
        first = {c.still_id for c in candidates}
        pool = [a for a in analysed if a.cand.still_id in first] or analysed
        best = max(pool, key=lambda a: _combined(a.cand, zones.best_zone(_auto_scores(a.scores))))
        scores = _auto_scores(best.scores)
        top = zones.best_zone(scores)
        if not top.eligible:
            flags.append("faces_everywhere")
        # 3. Readability of each spot with the show's colour and the normal shadow.
        trial = {z: build_at(best, z) for z, sc in scores.items() if sc.eligible or not top.eligible}
        readable = {z: r.contrast >= layout.TARGET_CONTRAST for z, r in trial.items()}
        ranked = sorted(trial, key=lambda z: (not scores[z].eligible, not readable[z], -scores[z].score))
        picked = (best, ranked[0], trial[ranked[0]])

    # 4. The rules pick the spot (changed Nov 21, 2026: the AI model no longer does), or the
    #    show's style names it. Font, colour and size are the show's style (plus this episode's own changes).
    chosen, zone, result = picked
    cand, img, faces, scores = chosen.cand, chosen.img, chosen.faces, chosen.scores
    source = "vision_model" if ai_reason and ai_reason.startswith("AI") else "rules"
    z = scores[zone]
    readable_here = result.contrast >= layout.TARGET_CONTRAST
    why = "clear of faces" if z.eligible else "the spot with the least face overlap"
    name = zone_name(zone)
    if ai_reason is not None:
        reason = ai_reason
    elif position == zone:
        reason = f"Rules: {name} is the show's text position, and it's clear of faces on this still."
    elif readable_here:
        reason = f"Rules: {name} is {why}, readable, and the calmest background (busyness {z.busy:.2f})."
    else:
        reason = f"Rules: {name} is {why}; no spot gives full contrast on this still, so the letters get a shadow."
    if position_note and ai_reason is None:
        reason = f"{reason} {position_note}"
    if ai_note:
        reason = f"{reason} {ai_note}"

    say("Rendering")
    flags.extend(result.flags)
    flags.extend(art_flags)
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
