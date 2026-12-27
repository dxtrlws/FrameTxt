"""Settings API: TMDB key, AI models, media folder mapping, capabilities."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import (
    addresses,
    crypto,
    display,
    events,
    local_thumbs,
    media,
    placement,
    servers,
    settings_store,
)
from .ai.layout_ai import test_model
from .ai.providers import (
    PROVIDERS,
    AIError,
    ModelConfig,
    list_models,
    normalize_base_url,
    same_address,
)
from .config import get_settings
from .db import get_db, write_alone, write_alone_afresh
from .fonts import get_registry
from .imaging.faces import get_detector
from .models import AIModel, Episode, Job, Library, Show
from .servers import finish
from .tmdb import TMDB, TMDBError

router = APIRouter(prefix="/api")


def _mask(secret: str | None) -> str | None:
    if not secret:
        return None
    return "••••" + secret[-4:]


def capabilities(db: Session) -> dict[str, Any]:
    settings = get_settings()
    default = db.scalars(select(AIModel).where(AIModel.is_default.is_(True))).first()
    usable = bool(default) and (default.supports_vision or default.provider in VISION_PROVIDERS)
    return {
        "tmdb": bool(settings_store.get(db, settings_store.TMDB_KEY)),
        # The default model is used for layout if it passed the image test (Claude and Gemini always).
        "ai_model": default.name if usable else None,
        "ai_model_problem": (
            f"{default.name} couldn't read the test image, so it can't be used for title styles or AI placement"
            if default and not usable
            else None
        ),
        "face_detection": get_detector() is not None,
        "media_folder": settings.media_dir.is_dir() and any(settings.media_dir.iterdir()),
        "media_prefix": servers.media_path(db),
        "ffmpeg": media.tools_available(),
        "fonts": len(get_registry().names()),
        "placement": placement.global_mode(db),  # the default for every show: "rules" or "ai"
    }


@router.get("/settings/capabilities")
def get_capabilities(db: Session = Depends(get_db)) -> dict[str, Any]:
    return capabilities(db)


# -- TMDB --------------------------------------------------------------------------


class TMDBKey(BaseModel):
    key: str = Field(min_length=10, max_length=600)


@router.get("/settings/tmdb")
def get_tmdb(db: Session = Depends(get_db)) -> dict[str, Any]:
    key = settings_store.get(db, settings_store.TMDB_KEY)
    return {"configured": bool(key), "key": _mask(key)}


@router.put("/settings/tmdb")
def put_tmdb(body: TMDBKey, db: Session = Depends(get_db)) -> dict[str, Any]:
    key = body.key.strip()
    try:
        TMDB(key, timeout=10).check()
    except TMDBError as exc:
        raise HTTPException(400 if exc.kind == "unauthorized" else 502, detail=str(exc)) from exc
    settings_store.put(db, settings_store.TMDB_KEY, key, secret=True)
    events.log(db, "settings", "tmdb_key_saved")
    return {"configured": True, "key": _mask(key)}


@router.delete("/settings/tmdb")
def delete_tmdb(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings_store.delete(db, settings_store.TMDB_KEY)
    events.log(db, "settings", "tmdb_key_removed")
    return {"configured": False, "key": None}


# -- AI models ---------------------------------------------------------------------


class ModelBody(BaseModel):
    name: str = Field(default="", max_length=200)
    provider: str
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=600)
    make_default: bool = True


class ProbeBody(BaseModel):
    provider: str
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    model_id: int | None = None  # its saved key is used when the field is left blank, at its own address


def _model_out(m: AIModel) -> dict[str, Any]:
    return {
        "id": m.id,
        "name": m.name,
        "provider": m.provider,
        "model": m.model,
        "base_url": addresses.shown(m.base_url) if m.base_url else m.base_url,
        "api_key": _mask(crypto.decrypt(m.api_key)) if m.api_key else None,
        "supports_vision": m.supports_vision,
        "is_default": m.is_default,
        "used_for_layout": m.is_default and (m.supports_vision or m.provider in VISION_PROVIDERS),
    }


def _saved_key(row: AIModel | None, cfg: ModelConfig) -> str | None:
    """The key saved with a model, unless `cfg` would take it to another address."""
    if row is None or not row.api_key or not same_address(row.provider, row.base_url, cfg.provider, cfg.base_url):
        return None
    return crypto.decrypt(row.api_key)


def _config(db: Session, body: ProbeBody | ModelBody, model: str | None = None, *, row: AIModel | None = None) -> ModelConfig:
    """What the form means. `row`: the saved model it's about, for what the form leaves out or can't show."""
    if body.provider not in PROVIDERS:
        raise HTTPException(400, f"Provider must be one of {', '.join(PROVIDERS)}")
    model_id = getattr(body, "model_id", None)
    if row is None and model_id:
        row = db.get(AIModel, model_id)
    try:
        base_url = addresses.kept(
            normalize_base_url(body.provider, body.base_url), normalize_base_url(row.provider, row.base_url) if row else None
        )
    except addresses.BadAddress as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, "That server address doesn't look right.") from exc
    cfg = ModelConfig(
        provider=body.provider,
        model=model or body.model or "",
        base_url=base_url,
        api_key=body.api_key or None,
        timeout=90,
    )
    cfg.api_key = cfg.api_key or _saved_key(row, cfg)
    return cfg


@router.get("/ai-models")
def get_models(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"models": [_model_out(m) for m in db.scalars(select(AIModel).order_by(AIModel.id))]}


@router.post("/ai-models/available")
def available_models(body: ProbeBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return {"models": list_models(_config(db, body, "x"))}
    except AIError as exc:
        return {"models": [], "error": str(exc), "kind": exc.kind}


@router.post("/ai-models/test")
def test_unsaved(body: ProbeBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not body.model:
        raise HTTPException(400, "Pick a model first")
    return test_model(_config(db, body))


# Every current Claude and Gemini model reads images, so a test that fails before the model
# answers (timeout, rate limit, billing, a busy server) shouldn't mark it "can't read images".
VISION_PROVIDERS = ("anthropic", "google")


def _reads_images(provider: str, result: dict, previous: bool = False) -> bool:
    if result.get("reply") is not None:  # the model answered: trust what it saw
        return bool(result["reads_images"])
    return True if provider in VISION_PROVIDERS else previous


@router.post("/ai-models")
def save_model(body: ModelBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = _config(db, body)
    result = test_model(cfg)
    if body.make_default:
        for m in db.scalars(select(AIModel)):
            m.is_default = False
    row = AIModel(
        name=body.name.strip() or cfg.model,
        provider=cfg.provider,
        model=cfg.model,
        base_url=cfg.base_url,
        api_key=crypto.encrypt(cfg.api_key) if cfg.api_key else None,
        supports_vision=_reads_images(cfg.provider, result),
        is_default=body.make_default,
    )
    db.add(row)
    db.flush()
    events.log(db, "ai_model", "ai_model_saved", row.id, name=row.name, provider=row.provider, reads_images=row.supports_vision)
    return {"model": _model_out(row), "test": result}


@router.put("/ai-models/{model_id}")
def update_model(model_id: int, body: ModelBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Change a saved model (e.g. to a cheaper one). A blank API key keeps the saved key at the same
    address; at another one it's forgotten."""
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    cfg = _config(db, body, row=row)
    follows_model = row.name == row.model
    before = (row.provider, row.base_url, row.api_key)
    db.commit()  # nothing to hold open while the model is tested
    result = test_model(cfg)
    write_alone_afresh(db)
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    if (row.provider, row.base_url, row.api_key) != before:  # the key may be for another address now
        raise HTTPException(409, "This model was changed while it was tested. Try again.")
    if body.name.strip():
        row.name = body.name.strip()
    elif follows_model:  # the name was just the model, so keep it that way
        row.name = cfg.model
    row.provider, row.model, row.base_url = cfg.provider, cfg.model, cfg.base_url
    row.api_key = crypto.encrypt(cfg.api_key) if cfg.api_key else None
    row.supports_vision = _reads_images(cfg.provider, result)
    db.flush()
    events.log(
        db, "ai_model", "ai_model_changed", row.id, name=row.name, provider=row.provider, model=row.model, reads_images=row.supports_vision
    )
    return {"model": _model_out(row), "test": result}


@router.post("/ai-models/{model_id}/test")
def test_saved(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    cfg = ModelConfig(row.provider, row.model, row.base_url, crypto.decrypt(row.api_key) if row.api_key else None, 90)
    result = test_model(cfg)
    row.supports_vision = _reads_images(row.provider, result, row.supports_vision)
    return {"model": _model_out(row), "test": result}


@router.post("/ai-models/{model_id}/default")
def make_default(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    for m in db.scalars(select(AIModel)):
        m.is_default = m.id == model_id
    return {"models": [_model_out(m) for m in db.scalars(select(AIModel).order_by(AIModel.id))]}


@router.delete("/ai-models/{model_id}")
def delete_model(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    events.log(db, "ai_model", "ai_model_removed", row.id, name=row.name)
    db.delete(row)
    db.flush()
    return {"models": [_model_out(m) for m in db.scalars(select(AIModel).order_by(AIModel.id))]}


# -- media folder ------------------------------------------------------------------


class MediaBody(BaseModel):
    plex_prefix: str | None = Field(default=None, max_length=500)
    frames: bool = True


def _media_out(db: Session) -> dict[str, Any]:
    settings = get_settings()
    prefix = servers.media_path(db)
    sample = db.scalars(select(Episode.file_path).where(Episode.file_path.is_not(None)).limit(1)).first()
    mapped = (media.locate(sample, prefix, settings.media_dir) or media.map_path(sample, prefix, settings.media_dir)) if sample else None
    return {
        "media_root": str(settings.media_dir),
        "mounted": _mounted(),
        "plex_prefix": prefix,
        "frames": settings_store.get(db, settings_store.FRAMES_KEY, "1") == "1",
        "frames_first": settings_store.get(db, settings_store.STILLS_PREFER_KEY) == "frame",
        "ffmpeg": media.tools_available(),
        "sample": {"plex_path": sample, "container_path": str(mapped) if mapped else None, "found": bool(mapped and mapped.is_file())},
        "libraries": _library_check(db, prefix, settings.media_dir),
    }


def _library_check(db: Session, prefix: str | None, root) -> list[dict[str, Any]]:
    """For each library FrameTxt reads: of a few episodes picked at random, how many video files it can reach,
    and one it couldn't (so a library in another folder shows up)."""
    server = servers.current_server(db)
    if server is None or not root.is_dir():
        return []
    out = []
    libs = db.scalars(select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)).order_by(Library.title))
    for lib in libs:
        paths = list(
            db.scalars(
                select(Episode.file_path)
                .join(Show, Show.id == Episode.show_id)
                .where(Show.library_id == lib.id, Episode.file_path.is_not(None))
                .order_by(func.random())
                .limit(8)
            )
        )
        missing = [p for p in paths if media.locate(p, prefix, root) is None]
        out.append({"id": lib.id, "title": lib.title, "checked": len(paths), "found": len(paths) - len(missing), "missing_example": missing[0] if missing else None})
    return out


@router.get("/settings/media")
def get_media(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _media_out(db)


@router.put("/settings/media")
def put_media(body: MediaBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    write_alone(db)
    servers.set_media_path(db, body.plex_prefix)
    settings_store.put(db, settings_store.FRAMES_KEY, "1" if body.frames else "0")
    if not body.frames and settings_store.get(db, settings_store.STILLS_PREFER_KEY) == "frame":
        # Frame grabs off: video frames can't be what's tried first any more.
        settings_store.put(db, settings_store.STILLS_PREFER_KEY, "tmdb")
    events.log(db, "settings", "media_settings_saved", prefix=body.plex_prefix, frames=body.frames)
    finish.look_for_videos(db)
    return _media_out(db)


@router.post("/settings/media/detect")
def detect_media(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings, main = get_settings(), servers.current_server(db)
    asked = main.id if main is not None else None
    paths = list(db.scalars(select(Episode.file_path).where(Episode.file_path.is_not(None)).limit(25)))
    if not paths:
        raise HTTPException(409, "Sync first so FrameTxt knows where your episodes are")
    prefix = media.detect_prefix(paths, settings.media_dir)
    if prefix is None:
        raise HTTPException(
            404,
            f"None of your episode files were found under {settings.media_dir}. Check the /media volume in docker-compose.yml.",
        )
    write_alone_afresh(db)
    main = servers.current_server(db)
    if (main.id if main is not None else None) != asked:
        raise HTTPException(409, "Your main media server just changed. Try again.")
    servers.set_media_path(db, prefix)
    events.log(db, "settings", "media_prefix_detected", prefix=prefix)
    finish.look_for_videos(db)
    return _media_out(db)


# -- still sources -------------------------------------------------------------------


class StillsBody(BaseModel):
    prefer: str = Field(default="tmdb", pattern="^(tmdb|plex|frame)$")
    use_plex: bool = True


def _mounted() -> bool:
    root = get_settings().media_dir
    return root.is_dir() and any(root.iterdir())


def _stills_out(db: Session) -> dict[str, Any]:
    return {
        "prefer": settings_store.get(db, settings_store.STILLS_PREFER_KEY, "tmdb") or "tmdb",
        "use_plex": settings_store.get(db, settings_store.STILLS_USE_PLEX_KEY, "1") == "1",
        "tmdb_configured": bool(settings_store.get(db, settings_store.TMDB_KEY)),
        "media_mounted": _mounted(),
        "media_root": str(get_settings().media_dir),
    }


@router.get("/settings/stills")
def get_stills(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _stills_out(db)


@router.put("/settings/stills")
def put_stills(body: StillsBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.prefer == "frame":
        if not _mounted():
            raise HTTPException(409, f"Mount your TV folders at {get_settings().media_dir} first (see Media folder)")
        settings_store.put(db, settings_store.FRAMES_KEY, "1")  # video frames first needs frame grabs on
    settings_store.put(db, settings_store.STILLS_PREFER_KEY, body.prefer)
    settings_store.put(db, settings_store.STILLS_USE_PLEX_KEY, "1" if body.use_plex else "0")
    events.log(db, "settings", "still_sources_saved", prefer=body.prefer, use_plex=body.use_plex)
    return _stills_out(db)


# -- other media servers (cards saved next to the video) ---------------------------------


class LocalThumbsBody(BaseModel):
    on: bool


def _local_out(db: Session) -> dict[str, Any]:
    settings = get_settings()
    root = settings.media_dir
    prefix = servers.media_path(db)
    sample = db.scalars(select(Episode.file_path).where(Episode.file_path.is_not(None)).limit(1)).first()
    video = media.locate(sample, prefix, root) if sample else None
    job = local_thumbs.running_job(db)
    last = db.scalars(
        select(Job).where(Job.type == local_thumbs.JOB_TYPE, Job.status.in_(("succeeded", "failed"))).order_by(Job.id.desc())
    ).first()
    return {
        "on": local_thumbs.enabled(db),
        "media_root": str(root),
        "mounted": local_thumbs.mounted(root),
        "writable": local_thumbs.writable(root),
        "example": {"video": video.name, "thumb": local_thumbs.thumb_for(video).name} if video else None,
        **local_thumbs.counts(db),
        "job": {"id": job.id, "mode": job.message if job.message in ("save", "remove") else None, "progress": job.progress}
        if job
        else None,
        "last_job": {"error": addresses.hide(last.error or "") or None, "finished_at": last.finished_at.isoformat() if last.finished_at else None} if last else None,
    }


@router.get("/settings/local-thumbs")
def get_local_thumbs(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _local_out(db)


@router.put("/settings/local-thumbs")
def put_local_thumbs(body: LocalThumbsBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    root = get_settings().media_dir
    if body.on and not local_thumbs.mounted(root):
        raise HTTPException(409, f"Mount your TV folders at {root} first (see Stills → Media folder)")
    if body.on and not local_thumbs.writable(root):
        raise HTTPException(409, local_thumbs.READ_ONLY)
    settings_store.put(db, settings_store.LOCAL_THUMBS_KEY, "1" if body.on else "0")
    events.log(db, "settings", "local_thumbs_saved", on=body.on)
    return _local_out(db)


@router.post("/settings/local-thumbs/save")
def save_local_thumbs(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Save every card that's on Plex next to its video (for cards sent before this was on)."""
    if not local_thumbs.enabled(db):
        raise HTTPException(409, "Turn on saving cards next to the video first")
    if not local_thumbs.writable():
        raise HTTPException(409, local_thumbs.READ_ONLY)
    db.commit()  # the job thread opens its own sessions
    local_thumbs.start("save")
    return _local_out(db)


@router.post("/settings/local-thumbs/remove")
def remove_local_thumbs(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Take away every file FrameTxt saved next to a video, putting back what was there before."""
    db.commit()
    local_thumbs.start("remove")
    return _local_out(db)


# -- where the text goes (AI placement) ---------------------------------------------


class PlacementBody(BaseModel):
    mode: str  # "rules" or "ai"


def _placement_out(db: Session) -> dict[str, Any]:
    from .models import Show

    counts = {"default": 0, "rules": 0, "ai": 0}
    using_ai = 0
    for show in db.scalars(select(Show)):
        if show.theme is None:
            counts["default"] += 1
            using_ai += placement.global_mode(db) == "ai"
            continue
        style = placement.show_style(show)
        counts[placement.show_mode(style)] += 1
        using_ai += placement.uses_ai(db, style)
    return {"mode": placement.global_mode(db), **placement.model_status(db), "shows": counts, "shows_using_ai": using_ai}


@router.get("/settings/placement")
def get_placement(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _placement_out(db)


@router.put("/settings/placement")
def put_placement(body: PlacementBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.mode not in placement.MODES:
        raise HTTPException(400, "Choose the built-in rules or the AI model")
    if body.mode == "ai" and not placement.model_status(db)["usable"]:
        raise HTTPException(400, "Add a default AI model that can read images first")
    settings_store.put(db, settings_store.PLACEMENT_KEY, body.mode)
    events.log(db, "settings", "placement_saved", None, mode=body.mode)
    return _placement_out(db)


# -- appearance: dates and times -------------------------------------------------------


class DisplayBody(BaseModel):
    timezone: str | None = None
    date: str | None = None
    clock: str | None = None


@router.get("/settings/display")
def get_display(db: Session = Depends(get_db)) -> dict[str, Any]:
    return display.read(db)


@router.put("/settings/display")
def put_display(body: DisplayBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        display.save(db, timezone=body.timezone, date=body.date, clock=body.clock)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    events.log(db, "settings", "display_saved", **body.model_dump(exclude_none=True))
    return display.read(db)
