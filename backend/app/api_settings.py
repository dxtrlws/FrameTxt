"""Settings API: TMDB key, AI models, media folder mapping, capabilities."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import crypto, events, media, placement, plex_service, settings_store, title_art
from .ai.image_gen import (
    DEFAULT_IMAGE_MODELS,
    IMAGE_PROVIDERS,
    LOCAL_PROVIDERS,
    check_image_model,
)
from .ai.layout_ai import test_model
from .ai.providers import (
    PROVIDERS,
    AIError,
    ModelConfig,
    list_models,
    normalize_base_url,
)
from .config import get_settings
from .db import get_db
from .fonts import get_registry
from .imaging.faces import get_detector
from .models import AIModel, Episode, Library, Show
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
        "media_prefix": settings_store.get(db, settings_store.MEDIA_PREFIX_KEY),
        "ffmpeg": media.tools_available(),
        "fonts": len(get_registry().names()),
        "image_model": (cfg.name if (cfg := title_art.image_model_config(db)) else None),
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
    model_id: int | None = None  # reuse a saved model's key when the field is left blank


def _model_out(m: AIModel) -> dict[str, Any]:
    return {
        "id": m.id,
        "name": m.name,
        "provider": m.provider,
        "model": m.model,
        "base_url": m.base_url,
        "api_key": _mask(crypto.decrypt(m.api_key)) if m.api_key else None,
        "supports_vision": m.supports_vision,
        "is_default": m.is_default,
        "used_for_layout": m.is_default and (m.supports_vision or m.provider in VISION_PROVIDERS),
    }


def _config(db: Session, body: ProbeBody | ModelBody, model: str | None = None) -> ModelConfig:
    if body.provider not in PROVIDERS:
        raise HTTPException(400, f"Provider must be one of {', '.join(PROVIDERS)}")
    key = body.api_key or None
    model_id = getattr(body, "model_id", None)
    if not key and model_id:
        saved = db.get(AIModel, model_id)
        if saved is not None and saved.api_key:
            key = crypto.decrypt(saved.api_key)
    return ModelConfig(
        provider=body.provider,
        model=model or body.model or "",
        base_url=normalize_base_url(body.provider, body.base_url),
        api_key=key,
        timeout=90,
    )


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
    """Change a saved model (e.g. to a cheaper one). A blank API key keeps the saved key for the same provider."""
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
    cfg = _config(db, body)
    if not cfg.api_key and row.api_key and body.provider == row.provider:
        cfg.api_key = crypto.decrypt(row.api_key)
    follows_model = row.name == row.model
    db.commit()  # nothing to hold open while the model is tested
    result = test_model(cfg)
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(404, "Model not found")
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


# -- image model (draws title art) --------------------------------------------------


class ImageModelBody(BaseModel):
    provider: str
    model: str = Field(default="", max_length=200)
    api_key: str | None = Field(default=None, max_length=600)  # blank: keep the saved one, or reuse an AI model's key
    base_url: str | None = Field(default=None, max_length=500)
    quality: str = "medium"


def _image_out(db: Session) -> dict[str, Any]:
    provider = settings_store.get(db, settings_store.IMAGE_PROVIDER_KEY)
    if provider not in IMAGE_PROVIDERS:
        return {"configured": False, "defaults": DEFAULT_IMAGE_MODELS}
    own = settings_store.get(db, settings_store.IMAGE_API_KEY)
    cfg = title_art.image_model_config(db)
    return {
        "configured": True,
        "provider": provider,
        "model": cfg.model if cfg else None,
        "base_url": settings_store.get(db, settings_store.IMAGE_BASE_URL_KEY),
        "quality": cfg.quality if cfg else "medium",
        "api_key": _mask(own) if own else None,
        "key_from_ai_model": not own and bool(cfg and cfg.api_key),
        "local": provider in LOCAL_PROVIDERS,
        "name": cfg.name if cfg else None,
        "defaults": DEFAULT_IMAGE_MODELS,
    }


@router.get("/settings/image-model")
def get_image_model(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _image_out(db)


@router.put("/settings/image-model")
def put_image_model(body: ImageModelBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.provider not in IMAGE_PROVIDERS:
        raise HTTPException(400, "Choose OpenAI, Google, Ollama or a local server")
    local = body.provider in LOCAL_PROVIDERS
    if body.provider == "openai_local" and not (body.base_url or "").strip():
        raise HTTPException(400, "Enter the local server's address, e.g. http://192.168.1.20:8080")
    if body.provider == "openai_local" and not body.model.strip():
        raise HTTPException(400, "Enter the model name the local server uses")
    if body.quality not in ("low", "medium", "high"):
        raise HTTPException(400, "Quality must be low, medium or high")
    settings_store.put(db, settings_store.IMAGE_PROVIDER_KEY, body.provider)
    settings_store.put(db, settings_store.IMAGE_MODEL_KEY, body.model.strip() or DEFAULT_IMAGE_MODELS[body.provider])
    settings_store.put(db, settings_store.IMAGE_BASE_URL_KEY, (body.base_url or "").strip() or None)
    settings_store.put(db, settings_store.IMAGE_QUALITY_KEY, body.quality)
    if body.api_key:
        settings_store.put(db, settings_store.IMAGE_API_KEY, body.api_key.strip(), secret=True)
    elif local:
        settings_store.delete(db, settings_store.IMAGE_API_KEY)  # a cloud key isn't sent to a local server
    cfg = title_art.image_model_config(db)
    if cfg is None or (not cfg.api_key and not local):
        raise HTTPException(400, "Enter an API key (or save an AI model from the same company first)")
    events.log(db, "settings", "image_model_saved", None, provider=body.provider, model=cfg.model)
    try:
        test = check_image_model(cfg)
    except AIError as exc:
        test = {"ok": False, "message": str(exc)}
    return {**_image_out(db), "test": test}


@router.post("/settings/image-model/test")
def test_image_model(db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = title_art.image_model_config(db)
    if cfg is None:
        raise HTTPException(409, "No image model saved")
    try:
        return check_image_model(cfg)
    except AIError as exc:
        return {"ok": False, "message": str(exc)}


@router.delete("/settings/image-model")
def delete_image_model(db: Session = Depends(get_db)) -> dict[str, Any]:
    for key in (
        settings_store.IMAGE_PROVIDER_KEY,
        settings_store.IMAGE_MODEL_KEY,
        settings_store.IMAGE_BASE_URL_KEY,
        settings_store.IMAGE_QUALITY_KEY,
        settings_store.IMAGE_API_KEY,
    ):
        settings_store.delete(db, key)
    events.log(db, "settings", "image_model_removed", None)
    return _image_out(db)


# -- media folder ------------------------------------------------------------------


class MediaBody(BaseModel):
    plex_prefix: str | None = Field(default=None, max_length=500)
    frames: bool = True


def _media_out(db: Session) -> dict[str, Any]:
    settings = get_settings()
    prefix = settings_store.get(db, settings_store.MEDIA_PREFIX_KEY)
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
    server = plex_service.current_server(db)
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
    settings_store.put(db, settings_store.MEDIA_PREFIX_KEY, (body.plex_prefix or "").strip() or None)
    settings_store.put(db, settings_store.FRAMES_KEY, "1" if body.frames else "0")
    if not body.frames and settings_store.get(db, settings_store.STILLS_PREFER_KEY) == "frame":
        # Frame grabs off: video frames can't be what's tried first any more.
        settings_store.put(db, settings_store.STILLS_PREFER_KEY, "tmdb")
    events.log(db, "settings", "media_settings_saved", prefix=body.plex_prefix, frames=body.frames)
    return _media_out(db)


@router.post("/settings/media/detect")
def detect_media(db: Session = Depends(get_db)) -> dict[str, Any]:
    settings = get_settings()
    paths = list(db.scalars(select(Episode.file_path).where(Episode.file_path.is_not(None)).limit(25)))
    if not paths:
        raise HTTPException(409, "Sync with Plex first so FrameTxt knows where your episodes are")
    prefix = media.detect_prefix(paths, settings.media_dir)
    if prefix is None:
        raise HTTPException(
            404,
            f"None of your episode files were found under {settings.media_dir}. Check the /media volume in docker-compose.yml.",
        )
    settings_store.put(db, settings_store.MEDIA_PREFIX_KEY, prefix)
    events.log(db, "settings", "media_prefix_detected", prefix=prefix)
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
