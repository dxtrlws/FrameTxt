"""How much disk FrameTxt uses, what can be freed, and a few counts of what it has done.

Sizes come from the files on disk (not the `asset` table), so they stay right after a clean-up.
Freeing a file keeps its `asset` row: a deleted still keeps its fingerprint so TMDB and Plex don't
bring it back, and an older card picture is drawn again from its layers when it's opened.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import assets, backups, events
from .config import get_settings
from .models import Asset, Card, CardVersion, Event, Job, Still, Theme, utcnow

log = logging.getLogger(__name__)

AI_ACTIONS = ("style_designed", "title_art_sample", "title_art_drawn", "title_art_failed", "placement_asked")
DAYS = 30


# -- measuring ------------------------------------------------------------------------


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def folder_size(path: Path) -> tuple[int, int]:
    """(bytes, files) of everything under `path`."""
    total = files = 0
    if path.is_dir():
        for f in path.rglob("*"):
            if f.is_file():
                total += _size(f)
                files += 1
    return total, files


def _sizes(rows: Iterable[Asset]) -> tuple[int, int]:
    """(bytes on disk, files) for asset rows whose file is still there."""
    total = count = 0
    for row in rows:
        size = _size(assets.abs_path(row))
        if size:
            total += size
            count += 1
    return total, count


def _art_in_use(db: Session) -> set[int]:
    """Title art asset ids a card version or a show's style points at."""
    used: set[int] = set()
    for layers in db.scalars(select(CardVersion.layers)):
        for ly in (layers or {}).get("layers", []):
            if ly.get("type") == "art":
                used.update(i for i in (ly.get("asset_id"), ly.get("sample_asset_id")) if isinstance(i, int))
    for ls in db.scalars(select(Theme.label_style)):
        ls = ls or {}
        for i in ((ls.get("art") or {}).get("sample_asset_id"), (ls.get("art_pending") or {}).get("asset_id")):
            if isinstance(i, int):
                used.add(i)
    return used


def _kept_renders(db: Session) -> set[int]:
    """Render ids of each card's current version and the one on Plex."""
    ids = [i for row in db.execute(select(Card.current_version_id, Card.applied_version_id)) for i in row if i]
    if not ids:
        return set()
    return {r for r in db.scalars(select(CardVersion.render_asset_id).where(CardVersion.id.in_(ids))) if r}


def _deleted_stills(db: Session) -> list[Asset]:
    """Files of stills the user deleted, or that a trimmed copy replaced, that no saved version uses. It's the file that
    mustn't be in use: two episodes can share one (servers/swap.py), and a picture saved again after its file was freed
    has a second row for the same path."""
    path = select(Asset.path).join(Still, Still.asset_id == Asset.id)
    in_use = path.join(CardVersion, CardVersion.still_id == Still.id)
    shown = path.where(Still.offered())
    stmt = (
        select(Asset)
        .join(Still, Still.asset_id == Asset.id)
        .where(or_(Still.hidden.is_(True), Still.replaced.is_(True)), Asset.path.not_in(in_use), Asset.path.not_in(shown))
        .distinct()
    )
    return list(db.scalars(stmt))


def _old_renders(db: Session) -> list[Asset]:
    keep = _kept_renders(db)
    return [a for a in db.scalars(select(Asset).where(Asset.kind == "render")) if a.id not in keep]


def _unused_art(db: Session) -> list[Asset]:
    used = _art_in_use(db)
    return [a for a in db.scalars(select(Asset).where(Asset.kind == "title_art")) if a.id not in used]


def _db_files() -> list[Path]:
    p = get_settings().db_path
    return [p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")]


def measure(db: Session) -> dict[str, Any]:
    """Everything the Storage and backups page shows."""
    root = assets.root()
    cfg = get_settings()

    # Stills, by where they came from; the deleted ones whose files are still there.
    by_source: dict[str, int] = {}
    for source, n in db.execute(
        select(Still.source, func.count()).where(Still.offered(), Still.asset_id.is_not(None)).group_by(Still.source)
    ):
        by_source[source] = n
    stills_bytes, stills_files = folder_size(root / "still")
    deleted_bytes, deleted_files = _sizes(_deleted_stills(db))

    render_bytes, render_files = folder_size(root / "render")
    old_bytes, old_files = _sizes(_old_renders(db))

    originals_bytes, originals_files = folder_size(root / "original_thumb")

    art_bytes, art_files = folder_size(root / "title_art")
    unused_art_bytes, unused_art_files = _sizes(_unused_art(db))

    db_bytes = sum(_size(p) for p in _db_files())
    copies = backups.listing()
    wal_bytes = _size(_db_files()[1])
    versions = db.scalar(select(func.count()).select_from(CardVersion)) or 0
    history = db.scalar(select(func.count()).select_from(Event)) or 0
    jobs = db.scalar(select(func.count()).select_from(Job)) or 0

    google_bytes, google_files = folder_size(cfg.config_dir / "fonts" / "google")
    upload_bytes, upload_files = folder_size(cfg.config_dir / "fonts" / "uploads")

    previews_bytes, previews_files = folder_size(root / "previews")
    thumbs_bytes, thumbs_files = folder_size(root / "thumbs")

    known = {"still", "render", "original_thumb", "title_art", "previews", "thumbs"}
    other_bytes = other_files = 0
    if root.is_dir():
        for child in root.iterdir():
            if child.name in known:
                continue
            b, n = folder_size(child) if child.is_dir() else (_size(child), 1)
            other_bytes += b
            other_files += n

    rows = [
        {
            "key": "stills",
            "name": "Stills",
            "bytes": stills_bytes,
            "files": stills_files,
            "detail": {"by_source": by_source},
            "free": {"bytes": deleted_bytes, "files": deleted_files},
        },
        {
            "key": "renders",
            "name": "Card pictures",
            "bytes": render_bytes,
            "files": render_files,
            "detail": {"old_bytes": old_bytes, "old_files": old_files},
            "free": {"bytes": old_bytes, "files": old_files},
        },
        {
            "key": "originals",
            "name": "Plex originals",
            "bytes": originals_bytes,
            "files": originals_files,
            "detail": {},
            "free": None,
        },
        {
            "key": "title_art",
            "name": "Title art",
            "bytes": art_bytes,
            "files": art_files,
            "detail": {},
            "free": {"bytes": unused_art_bytes, "files": unused_art_files},
        },
        {
            "key": "database",
            "name": "Database",
            "bytes": db_bytes,
            "files": None,
            "detail": {"versions": versions, "history": history, "jobs": jobs, "wal_bytes": wal_bytes},
            "free": None,
        },
        {
            "key": "backups",
            "name": "Database backups",
            "bytes": sum(b.size for b in copies),
            "files": len(copies),
            "detail": {"newest": copies[0].out() if copies else None},
            "free": None,
        },
        {
            "key": "fonts",
            "name": "Fonts",
            "bytes": google_bytes + upload_bytes,
            "files": google_files + upload_files,
            "detail": {"google_bytes": google_bytes, "upload_bytes": upload_bytes},
            "free": None,
        },
        {
            "key": "cache",
            "name": "Previews and small copies",
            "bytes": previews_bytes + thumbs_bytes,
            "files": previews_files + thumbs_files,
            "detail": {"previews_bytes": previews_bytes, "thumbs_bytes": thumbs_bytes},
            "free": {"bytes": previews_bytes + thumbs_bytes, "files": previews_files + thumbs_files},
        },
    ]
    if other_bytes:
        rows.append({"key": "other", "name": "Other", "bytes": other_bytes, "files": other_files, "detail": {}, "free": None})

    try:
        disk = shutil.disk_usage(root)
        disk_info = {"total": disk.total, "free": disk.free}
    except OSError:
        disk_info = None

    return {
        "total": sum(r["bytes"] for r in rows),
        "disk": disk_info,
        "rows": rows,
        "stats": stats(db),
        "measured_at": utcnow().isoformat() + "Z",
    }


def stats(db: Session, days: int = DAYS) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)

    def count_events(*actions: str) -> int:
        return db.scalar(select(func.count()).select_from(Event).where(Event.ts >= since, Event.action.in_(actions))) or 0

    runs = db.execute(
        select(Job.started_at, Job.finished_at).where(
            Job.type == "layout", Job.status == "succeeded", Job.finished_at >= since, Job.started_at.is_not(None)
        )
    ).all()
    secs = [(f - s).total_seconds() for s, f in runs if f and s and f >= s]
    failed = db.scalar(
        select(func.count()).select_from(Job).where(Job.type == "layout", Job.status == "failed", Job.created_at >= since)
    ) or 0
    return {
        "days": days,
        "laid_out": count_events("card_laid_out"),
        "sent_to_plex": count_events("card_applied"),
        "avg_layout_seconds": round(sum(secs) / len(secs), 1) if secs else None,
        "ai_requests": count_events(*AI_ACTIONS),
        "ai_placement_requests": count_events("placement_asked"),
        "failed_layouts": failed,
        "all_time": {
            "cards": db.scalar(select(func.count()).select_from(Card).where(Card.current_version_id.is_not(None))) or 0,
            "versions": db.scalar(select(func.count()).select_from(CardVersion)) or 0,
            "title_art": db.scalar(
                select(func.count()).select_from(Event).where(or_(Event.action == "title_art_drawn", Event.action == "title_art_sample"))
            )
            or 0,
        },
    }


# -- freeing --------------------------------------------------------------------------


def _remove(rows: Iterable[Asset]) -> tuple[int, int]:
    """Delete the files (the rows stay). Returns (bytes, files) freed."""
    freed = count = 0
    for row in rows:
        path = assets.abs_path(row)
        size = _size(path)
        if not size:
            continue
        try:
            path.unlink()
        except OSError as exc:
            log.info("Couldn't delete %s: %s", path, exc)
            continue
        freed += size
        count += 1
    return freed, count


def _clear_folder(path: Path) -> tuple[int, int]:
    freed = count = 0
    if path.is_dir():
        for f in path.rglob("*"):
            if f.is_file():
                size = _size(f)
                try:
                    f.unlink()
                except OSError:
                    continue
                freed += size
                count += 1
    return freed, count


def compact_database(db: Session) -> tuple[int, int]:
    """Drop finished jobs older than DAYS days (not ones Try again would count again: fresh_stills.py), then VACUUM.
    Returns (bytes freed, jobs removed)."""
    before = sum(_size(p) for p in _db_files())
    cutoff = utcnow() - timedelta(days=DAYS)
    unfinished = select(Job.run_id).where(Job.run_id.is_not(None), Job.status.in_(("queued", "running", "failed")))
    old = db.execute(
        Job.__table__.delete().where(or_(Job.run_id.is_(None), Job.run_id.not_in(unfinished)), Job.status.in_(("succeeded", "cancelled", "cleared")), Job.finished_at < cutoff)
    ).rowcount or 0
    db.commit()
    engine = db.get_bind()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.exec_driver_sql("VACUUM")
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    after = sum(_size(p) for p in _db_files())
    return max(0, before - after), old


FREE_ACTIONS = ("stills", "renders", "title_art", "cache", "database")


def free(db: Session, what: str) -> dict[str, int]:
    """Free one row's space. Returns {"bytes", "files"}."""
    if what == "stills":
        rows = _deleted_stills(db)
        db.commit()
        freed, files = _remove(rows)
    elif what == "renders":
        rows = _old_renders(db)
        db.commit()
        freed, files = _remove(rows)
    elif what == "title_art":
        rows = _unused_art(db)
        db.commit()
        freed, files = _remove(rows)
    elif what == "cache":
        a = _clear_folder(assets.root() / "previews")
        b = _clear_folder(assets.root() / "thumbs")
        freed, files = a[0] + b[0], a[1] + b[1]
    elif what == "database":
        freed, files = compact_database(db)
    else:
        raise ValueError(what)
    events.log(db, "system", "storage_freed", None, what=what, bytes=freed, files=files)
    db.commit()
    return {"bytes": freed, "files": files}


# -- older card pictures --------------------------------------------------------------


def render_path(db: Session, version: CardVersion | None) -> Path | None:
    """The version's card picture, drawn again from its layers if it was freed. None if it can't be."""
    if version is None or version.render_asset_id is None:
        return None
    row = db.get(Asset, version.render_asset_id)
    if row is None:
        return None
    path = assets.abs_path(row)
    if path.exists():
        return path
    from .fonts import get_registry
    from .imaging import render

    doc = version.layers or {}
    bg = next((ly for ly in doc.get("layers", []) if ly.get("type") == "image"), None)
    still = db.get(Still, (bg or {}).get("still_id") or version.still_id or 0)
    still_row = db.get(Asset, still.asset_id) if still and still.asset_id else None
    if still_row is None or not assets.abs_path(still_row).exists():
        return None

    def load_art(asset_id: int):
        art = db.get(Asset, asset_id) if asset_id else None
        if art is None or art.kind != "title_art" or not assets.abs_path(art).exists():
            raise LookupError("no title art")
        return assets.open_rgba(art)

    try:
        jpeg = render.to_jpeg(render.render(doc, assets.open_image(still_row), get_registry(), load_art=load_art))
    except Exception as exc:  # an old doc the renderer can't draw any more: show it as missing
        log.info("Couldn't draw version %s again: %s", version.id, exc)
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(jpeg)
    tmp.replace(path)
    return path
