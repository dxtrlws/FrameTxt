"""Save each card next to the episode's video file, for other media servers (Jellyfin, Emby, Kodi).

"Show - S01E01.mkv" gets "Show - S01E01-thumb.jpg", the name those servers read as the episode
thumbnail. It's on in Settings -> Files next to the video (`media.save_thumbs`), and goes with Plex:

- Sending a card to Plex also saves it next to the video. Restore removes it.
- A file FrameTxt didn't write is never lost: it's copied byte for byte into /assets first
  (`episode.local_original_asset_id`), and Restore puts it back.
- FrameTxt only removes or replaces a file it wrote (`episode.local_thumb_path` + its SHA-256).
  If something else changed that file since, it's left alone.
- A problem here never undoes the Plex send or restore: it's kept on the episode
  (`local_thumb_error`) and shown in Settings, where "Save now" tries again.

The /media volume has to be writable (no `:ro`) for this.
"""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import threading
from pathlib import Path

from sqlalchemy import or_, select

from . import assets, events, media, settings_store
from .config import get_settings
from .db import session_scope
from .models import Asset, Card, CardVersion, Episode, Job, utcnow

log = logging.getLogger("frametxt.local_thumbs")

SUFFIX = "-thumb.jpg"
BACKUP_KIND = "original_thumb"  # counted with the Plex originals on the Storage page
BACKUP_SUBDIR = "local"
JOB_TYPE = "local_thumbs"


class LocalError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def enabled(db) -> bool:
    return settings_store.get(db, settings_store.LOCAL_THUMBS_KEY, "0") == "1"


def thumb_for(video: Path) -> Path:
    return video.with_name(video.stem + SUFFIX)


def mounted(root: Path | None = None) -> bool:
    root = root or get_settings().media_dir
    try:
        return root.is_dir() and any(root.iterdir())
    except OSError:
        return False


def writable(root: Path | None = None) -> bool:
    """Can FrameTxt write in the TV folders? (False when /media is mounted read-only.)"""
    root = root or get_settings().media_dir
    return mounted(root) and os.access(root, os.W_OK)


READ_ONLY = (
    "FrameTxt can't write in your TV folders: /media is mounted read-only. "
    "Remove :ro from the /media volume (docker-compose.yml or the Unraid template) and restart."
)


def _os_message(exc: OSError, name: str) -> LocalError:
    if exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
        if exc.errno == errno.EROFS:
            return LocalError(READ_ONLY, "read_only")
        return LocalError(f"FrameTxt isn't allowed to write {name}. Check the folder's permissions.", "read_only")
    return LocalError(f"Couldn't save {name}: {exc.strerror or exc}", "error")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError as exc:
        raise _os_message(exc, path.name) from exc


def _write(path: Path, data: bytes) -> None:
    """Write via a temporary file in the same folder, so a media server never reads half a picture."""
    tmp = path.with_name(f".{path.name}.frametxt-tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise _os_message(exc, path.name) from exc


def _note(episode_id: int, error: str | None) -> None:
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is not None:
            ep.local_thumb_error = error[:500] if error else None


# -- one episode --------------------------------------------------------------------------


def save(episode_id: int, jpeg: bytes) -> Path:
    """Save the card next to the episode's video. Returns the file written. Raises LocalError."""
    root = get_settings().media_dir
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None:
            raise LocalError("Episode no longer exists", "not_found")
        prefix = settings_store.get(db, settings_store.MEDIA_PREFIX_KEY)
        plex_path, recorded = ep.file_path, ep.local_thumb_path
    if not mounted(root):
        raise LocalError(f"Nothing is mounted at {root}, so there's no video folder to save the card in.", "media_missing")
    video = media.locate(plex_path, prefix, root)
    if video is None:
        raise LocalError(f"The video file wasn't found under {root} (see Settings -> Stills -> Media folder).", "video_missing")
    target = thumb_for(video)
    if recorded and recorded != str(target):
        remove(episode_id)  # the video was renamed or moved: tidy up the old one first

    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        ours_sha = ep.local_thumb_sha256 if ep.local_thumb_path == str(target) else None
    existing = _read(target)
    if existing is not None and _sha(existing) != ours_sha:
        # Not a file FrameTxt wrote (or something replaced FrameTxt's): keep a copy before replacing it.
        with session_scope() as db:
            row = assets.save_bytes(db, BACKUP_KIND, existing, ext=target.suffix.lower() or ".jpg", subdir=BACKUP_SUBDIR)
            ep = db.get(Episode, episode_id)
            ep.local_original_asset_id = row.id
            ep.local_thumb_path = str(target)
            ep.local_thumb_sha256 = None  # nothing of FrameTxt's there yet
            events.log(db, "episode", "local_original_backed_up", ep.id, path=str(target), asset_id=row.id)
    elif existing is None:
        with session_scope() as db:
            ep = db.get(Episode, episode_id)
            if ep.local_thumb_path != str(target):
                ep.local_original_asset_id = None  # nothing was there to put back

    _write(target, jpeg)
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        ep.local_thumb_path = str(target)
        ep.local_thumb_sha256 = _sha(jpeg)
        ep.local_thumb_error = None
        events.log(db, "episode", "local_thumb_saved", ep.id, path=str(target), replaced=existing is not None)
    return target


def remove(episode_id: int) -> str:
    """Take away the file FrameTxt saved (putting back whatever was there before). Returns what happened:
    "none" (nothing saved), "removed", "put_back" or "changed" (something else changed the file: left alone)."""
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None or not ep.local_thumb_path:
            return "none"
        path, ours = Path(ep.local_thumb_path), ep.local_thumb_sha256
        row = db.get(Asset, ep.local_original_asset_id) if ep.local_original_asset_id else None
        backup = assets.abs_path(row) if row is not None else None
    current = _read(path)
    original = backup.read_bytes() if backup is not None and backup.is_file() else None
    if current is not None and (ours is None or _sha(current) != ours):
        outcome = "changed"  # not FrameTxt's file (any more): never touched
    elif original is not None and path.parent.is_dir():
        _write(path, original)
        outcome = "put_back"
    else:
        if current is not None:
            try:
                path.unlink()
            except OSError as exc:
                raise _os_message(exc, path.name) from exc
        outcome = "removed"
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        ep.local_thumb_path = None
        ep.local_thumb_sha256 = None
        ep.local_original_asset_id = None
        ep.local_thumb_error = None
        events.log(db, "episode", "local_thumb_removed", ep.id, path=str(path), outcome=outcome)
    return outcome


def _failed(episode_id: int, exc: Exception, removing: bool = False) -> None:
    if isinstance(exc, LocalError):
        message, kind = str(exc), exc.kind
        log.info("Next to the video, episode %s: %s", episode_id, exc)
    else:
        message, kind = f"Unexpected error: {exc.__class__.__name__}: {exc}", "error"
        log.exception("Next to the video, episode %s", episode_id)
    try:
        _note(episode_id, message)
        with session_scope() as db:
            events.log(db, "episode", "local_thumb_failed", episode_id, error=message, kind=kind, removing=removing)
    except Exception:  # noqa: BLE001
        log.exception("Couldn't record the problem for episode %s", episode_id)


def after_apply(episode_id: int, jpeg: bytes, say=None) -> None:
    """Called once a card is on Plex: save it next to the video too, if that's on. Never raises."""
    with session_scope() as db:
        on = enabled(db)
    if not on:
        return
    if say:
        say("Saving next to the video")
    try:
        save(episode_id, jpeg)
    except Exception as exc:  # noqa: BLE001 - the card is on Plex either way
        _failed(episode_id, exc)


def after_restore(episode_id: int, say=None) -> None:
    """Called once Plex has its original back: take away the file saved next to the video. Never raises.
    Runs whether or not the setting is still on: Restore takes the card off everywhere."""
    with session_scope() as db:
        ep = db.get(Episode, episode_id)
        if ep is None or not ep.local_thumb_path:
            return
    if say:
        say("Removing the file next to the video")
    try:
        remove(episode_id)
    except Exception as exc:  # noqa: BLE001 - Plex has its original back either way
        _failed(episode_id, exc, removing=True)


# -- every card (Settings buttons) ----------------------------------------------------------


def _render_bytes(db, version_id: int | None) -> bytes | None:
    from . import storage

    version = db.get(CardVersion, version_id) if version_id else None
    path = storage.render_path(db, version) if version else None
    return path.read_bytes() if path is not None and path.exists() else None


def counts(db) -> dict:
    from . import aura

    picking = aura.to_pick(db)  # the artist's card is what shows for these
    on_plex = [r for r in db.execute(
        select(Card.id, Episode.local_thumb_path, Episode.local_thumb_sha256)
        .join(Card, Card.episode_id == Episode.id)
        .where(Card.applied_version_id.is_not(None))
    ) if r[0] not in picking]
    saved = sum(1 for _, p, s in on_plex if p and s)
    files = db.scalar(select(Episode.id).where(Episode.local_thumb_path.is_not(None)).limit(1)) is not None
    problems = list(db.execute(
        select(Episode.id, Episode.local_thumb_error).where(Episode.local_thumb_error.is_not(None)).order_by(Episode.id.desc())
    ))
    return {
        "on_plex": len(on_plex),
        "saved": saved,
        "missing": len(on_plex) - saved,
        "any_saved": files,
        "problems": len(problems),
        "last_problem": problems[0][1] if problems else None,
    }


_lock = threading.Lock()


def running_job(db) -> Job | None:
    return db.scalars(select(Job).where(Job.type == JOB_TYPE, Job.status.in_(("queued", "running"))).order_by(Job.id.desc())).first()


def recover_interrupted() -> None:
    """After a restart: a save/remove-all that was running stopped part way. Mark it, so it can be run again."""
    with session_scope() as db:
        for job in db.scalars(select(Job).where(Job.type == JOB_TYPE, Job.status.in_(("queued", "running")))):
            job.status = "failed"
            job.error = "Stopped by a restart. Run it again."
            job.finished_at = utcnow()


def start(mode: str, *, background: bool = True) -> int:
    """Save every card on Plex next to its video ("save"), or take away every file FrameTxt saved
    ("remove"), in a background thread. Returns the job id (the running one if one is going)."""
    assert mode in ("save", "remove")
    with _lock:
        with session_scope() as db:
            job = running_job(db)
            if job is not None:
                return job.id
            job = Job(type=JOB_TYPE, status="queued", message=mode)
            db.add(job)
            db.flush()
            job_id = job.id
    if background:
        threading.Thread(target=run, args=(job_id, mode), name=f"local-thumbs-{job_id}", daemon=True).start()
    else:
        run(job_id, mode)
    return job_id


def run(job_id: int, mode: str) -> dict:
    with session_scope() as db:
        if mode == "save":
            todo = [
                (ep_id, version_id)
                for ep_id, version_id in db.execute(
                    select(Episode.id, Card.applied_version_id)
                    .join(Card, Card.episode_id == Episode.id)
                    .where(Card.applied_version_id.is_not(None))
                    .order_by(Episode.id)
                )
            ]
        else:
            todo = [(ep_id, None) for ep_id in db.scalars(
                select(Episode.id).where(or_(Episode.local_thumb_path.is_not(None), Episode.local_thumb_error.is_not(None)))
            )]
        job = db.get(Job, job_id)
        job.status, job.started_at, job.attempts, job.progress = "running", utcnow(), 1, 0.0
    done = failed = 0
    last_error = None
    for i, (ep_id, version_id) in enumerate(todo):
        try:
            if mode == "save":
                with session_scope() as db:
                    jpeg = _render_bytes(db, version_id)
                if jpeg is None:
                    raise LocalError("This card's picture is missing", "not_found")
                save(ep_id, jpeg)
            elif remove(ep_id) == "none":
                _note(ep_id, None)
            done += 1
        except LocalError as exc:
            failed += 1
            last_error = str(exc)
            _note(ep_id, last_error)
            if exc.kind == "read_only":  # every other file would fail the same way
                break
        except Exception as exc:  # noqa: BLE001
            log.exception("Saving next to the video failed for episode %s", ep_id)
            failed += 1
            last_error = f"Unexpected error: {exc}"
            _note(ep_id, last_error)
        if i % 10 == 0:
            with session_scope() as db:
                job = db.get(Job, job_id)
                job.progress = (i + 1) / max(1, len(todo))
                job.message = f"{mode} {i + 1} of {len(todo)}"
    result = {"mode": mode, "done": done, "failed": failed, "total": len(todo)}
    with session_scope() as db:
        job = db.get(Job, job_id)
        job.status = "failed" if failed and not done else "succeeded"
        job.progress = 1.0
        job.finished_at = utcnow()
        job.message = mode
        job.error = last_error
        events.log(db, "settings", f"local_thumbs_{mode}", None, **result, error=last_error)
    return result
