"""Lay out one episode's card: stills -> theme -> faces & spots -> AI choice -> render.

The result is a new card version with status needs_review. Nothing touches Plex.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import (
    assets,
    events,
    placement,
    servers,
    settings_store,
    stills,
)
from .ai.default import default_model_config
from .ai.providers import AIError
from .config import get_settings
from .db import session_scope
from .fonts import get_registry
from .imaging import layout, render, zones
from .imaging.faces import get_detector
from .models import Card, CardVersion, Episode, Still
from .servers.base import ServerError
from .style import format_label
from .theme import card_style, ensure_theme, layout_theme_for
from .tmdb import TMDB, TMDBError

log = logging.getLogger("frametxt.pipeline")


class PipelineError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class Candidate:
    still_id: int
    asset_id: int
    quality: float
    source: str


_NOTES = {
    "video_file_not_in_media": "video file not found under /media",
    "tmdb_no_stills": "TMDB has no still for this episode",
    "tmdb_show_not_found": "show not found on TMDB",
    "no_tmdb_key": "no TMDB key in Settings",
    "plex_thumb_unusable": "{server}'s thumbnail is a placeholder or too small",
    "plex_card": "{server}'s picture already has a title on it",
    "plex_off": "{server} thumbnails are off in Settings",
    "plex_spoiler_safe": "spoiler-safe show, so {server}'s thumbnail isn't used",
    "plex_no_thumb": "{server} has no thumbnail for this episode",
    "plex_not_connected": "no media server is connected",
    "frames_off": "frame grabs are off in Settings",
    "ffmpeg_missing": "ffmpeg isn't installed",
}

# Said on the card when its still came from a source Settings normally skip.
_FALLBACK_NOTES = {
    "plex": "TMDB had no still, so {server}'s thumbnail was used (it may already carry another app's text).",
    "frame": "TMDB had no still, so a frame was grabbed from the video file.",
}


MAX_POSITION_STILLS = 8  # stills looked at for a show-wide text position before pulling new ones


def zone_name(zone: str) -> str:
    return zone.replace("_", " ").replace("center", "centre")


@dataclass
class Analysed:
    cand: Candidate
    img: object
    faces: list
    scores: dict


Pick = tuple[Analysed, str, layout.LayoutResult]  # a still, the spot on it, and the card that makes


def _combined(cand: Candidate, top: zones.ZoneScore) -> float:
    """Still quality and free space together."""
    return 0.5 * cand.quality + 0.5 * (top.score if top.eligible else top.score * 0.3)


def auto_scores(scores: dict) -> dict:
    """The spots the automatic layout chooses from (bottom centre only when the style asks for it)."""
    return {z: sc for z, sc in scores.items() if z in zones.ZONES}


def fit_position(analysed: list[Analysed], position: str, build_at):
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


def _more_stills(card_id: int, src: stills.StillSources, known: set[int]) -> list[tuple[Candidate, assets.Asset]]:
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
        try:
            got += server_stills(db, ep, src)
        except ServerError as exc:
            log.info("Plex stills for card %s failed: %s", card_id, exc)
        new = {s.id: s for s in got if not s.hidden and s.id not in known}
        return candidates(db, list(new.values()))


def server_stills(db: Session, ep: Episode, src: stills.StillSources, silent: list[ServerError] | None = None) -> list[Still]:
    """Every picture the media server offers for the episode that an app didn't upload. None when Settings leave them out.
    Raises ServerError. `silent` collects the pictures it didn't answer about."""
    if src.plex is None or not src.allowed("plex") or not ep.remote_id:
        return []
    return stills.fetch_plex_choices(db, ep, src.plex, src.prefer, silent=silent)[0]


def rules_layout(
    img, *, title: str, label: str, theme, fonts, scale: float, zone: str | None = None,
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
        block = layout.measure(title, label, theme, fonts, scale)
        common = {"title": title, "label": label, "zone": position, "theme": theme, "fonts": fonts, "title_scale": scale}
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
        block = layout.measure(title, label, theme, fonts, scale)
        scores = zones.analyse(img, faces, block=block)
        top = zones.best_zone(scores)
        trial = {
            z: layout.build(
                img, title=title, label=label, zone=z, theme=theme, fonts=fonts, title_scale=scale, faces=faces,
            )
            for z, sc in scores.items()
            if sc.eligible or not top.eligible
        }
        best = sorted(trial, key=lambda z: (not scores[z].eligible, trial[z].contrast < layout.TARGET_CONTRAST, -scores[z].score))[0]
        return trial[best]
    return layout.build(
        img, title=title, label=label, zone=zone, theme=theme, fonts=fonts, title_scale=scale, faces=faces
    )


def still_sources(db, show, plex, tmdb_key: str | None) -> stills.StillSources:
    """Where this show's stills may come from (settings and the spoiler-safe choice)."""
    spoiler = show.spoiler_safe_override if show.spoiler_safe_override is not None else show.library.spoiler_safe
    return stills.StillSources(
        plex=plex,
        tmdb=TMDB(tmdb_key) if tmdb_key else None,
        plex_prefix=servers.media_path(db),
        media_root=get_settings().media_dir,
        spoiler_safe=bool(spoiler),
        frames_enabled=settings_store.get(db, settings_store.FRAMES_KEY, "1") == "1",
        use_plex=settings_store.get(db, settings_store.STILLS_USE_PLEX_KEY, "1") == "1",
        prefer=settings_store.get(db, settings_store.STILLS_PREFER_KEY, "tmdb") or "tmdb",
    )


MAX_OPTIONS_PER_STILL = 3  # so the contact sheet shows several stills, not five spots on one


def ai_options(analysed: list[Analysed], build_at) -> list[tuple[Analysed, str, layout.LayoutResult]]:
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
    options = ai_options(analysed, build_at)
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


@dataclass
class Plan:
    """What a card's layout goes by, read once at the start: its text and style, where stills come from, and who picks."""

    card_id: int
    title: str
    label: str
    show_name: str
    theme: layout.Theme
    scale: float
    position: str
    use_ai: bool
    model: tuple  # the default AI model: (config or None, its name, why it can't be used)
    src: stills.StillSources
    who: str  # what to call the media server
    say: Callable[[str], None]
    flags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.fonts = get_registry()
        self.block = layout.measure(self.title, self.label, self.theme, self.fonts, self.scale)
        self.detector = get_detector()
        if self.detector is None:
            self.flags.append("no_face_detection")
        self.allowed = zones.ZONES if self.position in ("auto", *zones.ZONES) else (*zones.ZONES, self.position)
        if self.use_ai:
            self.allowed = zones.ALL_ZONES  # the AI may pick any spot the rules allow, bottom centre included

    def analyse(self, found: list[tuple[Candidate, assets.Asset]]) -> list[Analysed]:
        out = []
        for c, asset in found:
            im = assets.open_image(asset)
            fs = self.detector.detect(im) if self.detector else []
            out.append(Analysed(c, im, fs, zones.analyse(im, fs, allowed=self.allowed, block=self.block)))
        return out

    def build_at(self, a: Analysed, z: str) -> layout.LayoutResult:
        return layout.build(
            a.img, title=self.title, label=self.label, zone=z, theme=self.theme, fonts=self.fonts, title_scale=self.scale, faces=a.faces,
        )

    def ask_ai(self, analysed: list[Analysed]) -> tuple[Pick | None, str | None, str | None]:
        return _ai_pick(
            analysed, self.build_at, *self.model, self.show_name, self.title, self.card_id, self.flags, self.say,
            render_one=lambda a, res: render.render(res.doc, a.img, self.fonts),
        )


def candidates(db: Session, found: list[Still]) -> list[tuple[Candidate, assets.Asset]]:
    """The stills and their files, best first."""
    ranked = sorted(found, key=lambda s: -(s.quality_score or 0.0))
    return [(Candidate(s.id, s.asset_id, s.quality_score or 0.0, s.source), db.get(assets.Asset, s.asset_id)) for s in ranked if s.asset_id]


def prepare(db: Session, card_id: int, *, ai: bool = False, say: Callable[[str], None] | None = None) -> Plan:
    """Start laying out the card: marks it as being laid out and reads what its layout goes by. Commits."""
    fonts = get_registry()
    say = say or (lambda _msg: None)
    card = db.get(Card, card_id)
    if card is None:
        raise PipelineError("Card no longer exists", "not_found")
    ep = card.episode
    show = ep.show
    card.status = "generating"
    db.commit()  # keep write transactions short: network work follows
    server = servers.current_server(db)
    plex = servers.client_for(db, server) if server else None
    who = servers.label(server.kind) if server else "the media server"
    src = still_sources(db, show, plex, settings_store.get(db, settings_store.TMDB_KEY))
    src.say = say
    theme_row = ensure_theme(db, show, plex)
    db.commit()
    # The show's style, plus anything changed by hand for this one episode (kept on every re-layout).
    overrides = dict(card.style_overrides or {})
    style = card_style(theme_row, fonts, overrides)
    return Plan(
        card_id=card_id, title=ep.title, label=format_label(style["label_format"], ep.season, ep.number), show_name=show.title,
        theme=layout_theme_for(style, overrides), scale=style["title_scale"], position=style.get("text_position", "auto"),
        use_ai=ai or placement.uses_ai(db, style), model=default_model_config(db), src=src, who=who, say=say,
    )


def pick_by_rules(plan: Plan, pool: list[Analysed]) -> Pick:
    """The still with the best mix of quality and free space, and the best spot on it."""
    best = max(pool, key=lambda a: _combined(a.cand, zones.best_zone(auto_scores(a.scores))))
    scores = auto_scores(best.scores)
    top = zones.best_zone(scores)
    if not top.eligible:
        plan.flags.append("faces_everywhere")
    # Readability of each spot with the show's colour and the normal shadow.
    trial = {z: plan.build_at(best, z) for z, sc in scores.items() if sc.eligible or not top.eligible}
    readable = {z: r.contrast >= layout.TARGET_CONTRAST for z, r in trial.items()}
    ranked = sorted(trial, key=lambda z: (not scores[z].eligible, not readable[z], -scores[z].score))
    return best, ranked[0], trial[ranked[0]]


def run_card(
    card_id: int,
    *,
    refresh_stills: bool | set[str] = False,
    still_id: int | None = None,
    ai: bool = False,
    progress=None,
    also: Callable[[Session, CardVersion], None] | None = None,
) -> int:
    """Lay out the card and return the new version id. Raises PipelineError.

    refresh_stills: True (all sources) or a set such as {"tmdb"} to fetch fresh stills.
    still_id: use exactly this still (picked by hand in the preview).
    ai: ask the AI model to pick the still and spot whatever the show's setting ("Ask AI" in the
        editor). Otherwise it's asked only when the show uses AI placement (placement.uses_ai).
    progress: optional callback(str) for the Queue screen.
    also: called with the new version, to save something together with it.
    """
    # 1. Inputs, theme and stills (DB + network).
    with session_scope() as db:
        plan = prepare(db, card_id, ai=ai, say=progress)
        ep = db.get(Card, card_id).episode
        if still_id is not None:
            chosen = db.get(Still, still_id)
            stills.trim_saved(db, ep.id)
            chosen = stills.in_choices(db, chosen) if chosen is not None and chosen.episode_id == ep.id else None
            if chosen is None or not chosen.asset_id:
                raise PipelineError("That still isn't available any more", "not_found")
            gathered = stills.Gathered([chosen])
        else:
            plan.say("Collecting stills")
            gathered = stills.gather(db, ep, ep.show, plan.src, refresh=refresh_stills)
        found = candidates(db, gathered.stills)[:MAX_POSITION_STILLS]
        if not found:
            why = " · ".join(_NOTES.get(n, n).format(server=plan.who) for n in gathered.notes) or "no source returned an image"
            raise PipelineError(f"No usable still found ({why})", "no_still")

    # 2. Pick the still with the best mix of quality and free space.
    plan.say("Finding faces and open space")
    position = plan.position
    analysed = plan.analyse(found[:3] if position == "auto" and not plan.use_ai else found)
    picked: Pick | None = None
    position_note = None
    ai_reason: str | None = None  # set when the AI model's pick (or the only option) is used
    ai_note: str | None = None  # why the rules picked when the AI was meant to
    if plan.use_ai:
        picked, ai_reason, ai_note = plan.ask_ai(analysed)
    if picked is None and position != "auto":
        # The show's style names one spot: find a still where the text follows the rules there
        # (no face in the way, readable). If none does, pull new stills from TMDB and Plex.
        where = zone_name(position)
        fit, face_free = fit_position(analysed, position, plan.build_at)
        pulled: list[Analysed] = []
        if fit is None and still_id is None:
            plan.say(f"Looking for a still with room at {where}")
            pulled = plan.analyse(_more_stills(card_id, plan.src, {a.cand.still_id for a in analysed}))
            fit, more_free = fit_position(pulled, position, plan.build_at)
            face_free = face_free or more_free
            analysed += pulled
        if fit is None and face_free is not None:
            fit = face_free  # clear of faces but hard to read: the letters get a shadow, as on any spot
        if fit is not None:
            picked = (fit[0], position, fit[1])
            if any(fit[0] is a for a in pulled):
                plan.flags.append("position_new_still")
                origin = {"tmdb": "TMDB", "plex": plan.who, "frame": "the video file"}.get(fit[0].cand.source, fit[0].cand.source)
                position_note = f"No still had room for the text at {where}, so a new still was pulled from {origin}."
        else:
            plan.flags.append("position_moved")
            tried = "this still" if still_id is not None else f"any still (new ones from TMDB and {plan.who} included)"
            position_note = f"The text would cover a face at {where} on {tried}, so the rules picked another spot."

    if picked is None:
        first = {c.still_id for c, _ in found[:3]}
        picked = pick_by_rules(plan, [a for a in analysed if a.cand.still_id in first] or analysed)
    return save(
        plan, picked, ai_reason=ai_reason, notes=[n for n in (position_note, ai_note) if n], fallback=gathered.fallback,
        by_hand=ai or still_id is not None, also=also,
    )


def save(
    plan: Plan,
    picked: Pick,
    *,
    ai_reason: str | None = None,
    notes: list[str] | None = None,
    fallback: set[str] | None = None,
    by_hand: bool = False,
    also: Callable[[Session, CardVersion], None] | None = None,
) -> int:
    """Draw the picked still and spot, and save them as the card's new version, in Review. Returns its id."""
    # The rules pick the spot (changed Nov 21, 2026: the AI model no longer does), or the
    # show's style names it. Font, colour and size are the show's style (plus this episode's own changes).
    chosen, zone, result = picked
    cand, scores = chosen.cand, chosen.scores
    source = "vision_model" if ai_reason and ai_reason.startswith("AI") else "rules"
    z = scores[zone]
    readable_here = result.contrast >= layout.TARGET_CONTRAST
    why = "clear of faces" if z.eligible else "the spot with the least face overlap"
    name = zone_name(zone)
    if ai_reason is not None:
        reason = ai_reason
    elif plan.position == zone and z.eligible:
        reason = f"Rules: {name} is the show's text position, and it's clear of faces on this still."
    elif readable_here:
        reason = f"Rules: {name} is {why}, readable, and the calmest background (busyness {z.busy:.2f})."
    else:
        reason = f"Rules: {name} is {why}; no spot gives full contrast on this still, so the letters get a shadow."
    reason = " ".join([reason, *(notes or [])])

    plan.say("Rendering")
    flags = [*plan.flags, *result.flags]
    if cand.source in (fallback or ()):
        flags.append(f"{cand.source}_still_fallback")
        reason = f"{reason} {_FALLBACK_NOTES[cand.source].format(server=plan.who)}"
    result.doc["layers"][0]["still_id"] = cand.still_id
    jpeg = render.to_jpeg(render.render(result.doc, chosen.img, plan.fonts))

    with session_scope() as db:
        card = db.get(Card, plan.card_id)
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
                "faces": [f.as_dict() for f in chosen.faces],
                "block": [round(plan.block[0], 4), round(plan.block[1], 4)],
                "text_box": result.block.as_dict() if result.block else None,
                "contrast": result.contrast,
                "still_source": cand.source,
                "by_hand": by_hand,  # someone asked for this one: it doesn't follow a new default style
            },
            layout_source=source,
            model_used=plan.model[1] if source == "vision_model" or any(f.startswith("ai_") for f in flags) else None,
            reason=reason,
            flags=sorted(set(flags)),
            render_asset_id=render_asset.id,
        )
        db.add(version)
        db.flush()
        card.current_version_id = version.id
        card.status = "needs_review"
        if also:
            also(db, version)
        events.log(db, "card", "card_laid_out", card.id, episode_id=card.episode_id, version=version_no, zone=zone, source=source, flags=version.flags)
        return version.id
