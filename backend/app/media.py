"""Reaching your video files (mounted read-only at /media) and grabbing frames with ffmpeg.

Plex reports each episode's path as *it* sees it, e.g. "/data/tv/Show/S01E01.mkv"
or "D:\\Media\\TV\\Show\\S01E01.mkv". FrameTxt maps that to the container by
swapping a prefix: "/data/tv" -> "/media". The prefix can be detected
automatically from a few episodes.

A wide or 4:3 video has black bars in the file. `video_shape` finds them from several moments, remembers them, and
every frame taken from the file loses the same ones.
"""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import subprocess
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .imaging import bars

log = logging.getLogger("frametxt.media")

_SEP = re.compile(r"[\\/]+")


class MediaError(Exception):
    pass


def split_path(path: str) -> list[str]:
    """The parts of a Plex path. A path with a ".." part (or a "." part) is refused: it returns
    no parts, so nothing maps to a file outside the media folder."""
    parts = [p for p in _SEP.split(path) if p]
    if any(p == ".." for p in parts):
        return []
    return [p for p in parts if p != "."]


def map_path(plex_path: str | None, plex_prefix: str | None, media_root: Path) -> Path | None:
    """The container path for a Plex path, or None if it isn't under the prefix."""
    if not plex_path:
        return None
    parts = split_path(plex_path)
    prefix = split_path(plex_prefix or "")
    if prefix:
        if [p.lower() for p in parts[: len(prefix)]] != [p.lower() for p in prefix]:
            return None
        parts = parts[len(prefix) :]
    return media_root.joinpath(*parts) if parts else None


def locate(plex_path: str | None, plex_prefix: str | None, media_root: Path) -> Path | None:
    """The video file in the container, or None if it can't be found.

    Swaps the prefix first. When that file isn't there (a library in another folder, such as
    /data/anime next to /data/tv, both mounted under /media), it tries the end of Plex's path
    under /media: "Show/Season 1/S01E01.mkv", then "tv/Show/Season 1/S01E01.mkv" and so on.
    The file name alone is never enough (two shows may both have "S01E01.mkv")."""
    if not plex_path:
        return None
    mapped = map_path(plex_path, plex_prefix, media_root)
    if mapped is not None and mapped.is_file():
        return mapped
    parts = split_path(plex_path)
    for i in range(len(parts) - 2, -1, -1):  # shortest tail with a folder first
        candidate = media_root.joinpath(*parts[i:])
        if candidate.is_file():
            return candidate
    return None


def detect_prefix(plex_paths: list[str], media_root: Path) -> str | None:
    """Find the Plex-side prefix that, swapped for `media_root`, points at real files."""
    votes: Counter[str] = Counter()
    for plex_path in plex_paths:
        parts = split_path(plex_path)
        for i in range(len(parts)):
            if media_root.joinpath(*parts[i:]).is_file():
                sep = "\\" if "\\" in plex_path else "/"
                lead = "" if re.match(r"^[A-Za-z]:", parts[0]) or sep == "\\" else "/"
                votes[lead + sep.join(parts[:i])] += 1
                break
    if not votes:
        return None
    prefix, count = votes.most_common(1)[0]
    return prefix if count >= max(1, len(plex_paths) // 2) else None


def tools_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _probe(path: Path, *entries: str, timeout: float = 30) -> dict:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", *entries, "-of", "json", str(path)], capture_output=True, text=True, timeout=timeout, check=True,
        )
        return json.loads(out.stdout)
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        raise MediaError(f"ffprobe couldn't read {path.name}") from exc


def probe_duration(path: Path, timeout: float = 30) -> float:
    try:
        return float(_probe(path, "-show_entries", "format=duration", timeout=timeout)["format"]["duration"])
    except (KeyError, ValueError) as exc:
        raise MediaError(f"ffprobe couldn't read {path.name}") from exc


STILL_WIDTH = 1920


def grab_frame(path: Path, seconds: float, timeout: float = 60, width: int = STILL_WIDTH, quality: int = 2) -> bytes:
    """One frame as JPEG, scaled to `width` (1920 for a still; smaller for a preview while picking a frame),
    keeping the aspect; tone-mapped colour left to ffmpeg."""
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{max(0.0, seconds):.2f}", "-i", str(path),
        "-frames:v", "1", "-vf", f"scale='min({int(width)},iw)':-2", "-q:v", str(int(quality)), "-f", "image2", "-c:v", "mjpeg",
        "pipe:1",
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, check=True)
    except (subprocess.SubprocessError, OSError) as exc:
        raise MediaError(f"ffmpeg couldn't grab a frame from {path.name}") from exc
    if not out.stdout:
        raise MediaError(f"ffmpeg returned no frame for {path.name} at {seconds:.0f}s")
    return out.stdout


@dataclass(frozen=True)
class VideoShape:
    bars: bars.Bars = bars.NONE
    width: int = 0  # 0: not known


@dataclass(frozen=True)
class Frame:
    whole: bytes  # as it is in the video
    cut: bytes | None = None  # what goes on the card instead: without black bars, or from a bigger frame
    checked: bool = True  # False: it may have bars, but the rest of the video couldn't be read. Compared with other saved frames later


_FileKey = tuple[str, int, int]  # path, size, time changed
_shapes: dict[_FileKey, VideoShape] = {}
_unreadable: dict[_FileKey, float] = {}  # when it was last tried
_looking: dict[_FileKey, threading.Lock] = {}  # Pick a frame asks for a dozen previews at once: one looks, the rest wait
MAX_SHAPES = 500
TRY_AGAIN = 60  # seconds
LOOK_WAIT = 20  # seconds a request waits for another one's look


def video_shape(path: Path, duration: float) -> VideoShape | None:
    """The video's black bars, found by comparing frames from all over it (never shown, so spoilers don't matter), and
    its width. Remembered until the file changes. None when too few frames can be read, say from a disk that's waking
    up: that's tried again after a minute."""
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _shapes:
        lock = _looking.setdefault(key, threading.Lock())
        if not lock.acquire(timeout=LOOK_WAIT):
            return None
        try:
            if key not in _shapes and time.monotonic() - _unreadable.get(key, -TRY_AGAIN) >= TRY_AGAIN:
                shape = _look(path, duration)
                for known in (_shapes, _unreadable):
                    if len(known) >= MAX_SHAPES:
                        known.pop(next(iter(known)), None)
                if shape is None:
                    _unreadable[key] = time.monotonic()
                else:
                    _shapes[key] = shape
        finally:
            _looking.pop(key, None)
            lock.release()
    return _shapes.get(key)


def _look(path: Path, duration: float) -> VideoShape | None:
    times = frame_times(duration, spoiler_safe=False)
    frames: list[Image.Image] = []
    for i, t in enumerate(times):
        if len(frames) + len(times) - i < bars.MIN_FRAMES:
            return None  # the ones left can't make up for it
        try:
            frames.append(Image.open(io.BytesIO(grab_frame(path, t, timeout=15))).convert("RGB"))
        except (MediaError, OSError) as exc:
            log.info("Looking for black bars in %s: %s", path.name, exc)
    if len(frames) < bars.MIN_FRAMES:
        return None
    try:
        width = int(_probe(path, "-select_streams", "v:0", "-show_entries", "stream=width")["streams"][0]["width"])
    except (MediaError, LookupError, ValueError):
        width = 0
    return VideoShape(bars.of_frames(frames), width)


def grab_still(path: Path, seconds: float, shape: VideoShape | None) -> Frame:
    """One frame for a card. `whole` is always grabbed the same way, because its fingerprint is how a deleted frame is
    recognised. A frame that has to be zoomed in to fill the card is cut from a bigger one, when the video has more to
    give. With `shape` not known, bars are only cut when this frame shows them clearly."""
    whole = grab_frame(path, seconds)
    img = Image.open(io.BytesIO(whole))
    found = shape.bars if shape else bars.of_picture(img)
    more = shape is not None and shape.width > STILL_WIDTH and (bool(found) or img.height < STILL_WIDTH * 9 // 16)
    if more:
        try:
            img = Image.open(io.BytesIO(grab_frame(path, seconds, width=2 * STILL_WIDTH)))
        except MediaError as exc:
            log.info("%s; using the smaller one", exc)
            more = False
    if not found and not more:
        return Frame(whole, checked=shape is not None)
    return Frame(whole, bars.to_jpeg(bars.trim(img, found)))


def grab_preview(path: Path, seconds: float, shape: VideoShape | None, width: int) -> bytes:
    """A small, quick frame `width` wide, without its black bars, while picking one."""
    across = 1 - shape.bars.left - shape.bars.right if shape else 1
    data = grab_frame(path, seconds, timeout=30, width=round(width / across), quality=5)
    img = Image.open(io.BytesIO(data))
    found = shape.bars if shape else bars.of_picture(img)
    return bars.to_jpeg(bars.trim(img, found), quality=80) if found else data


def frame_times(duration: float, spoiler_safe: bool, offset: float = 0.0) -> list[float]:
    """Where to sample: skip the opening (cold open / titles) and the credits.
    Spoiler-safe keeps to the first third of the episode. `offset` (a share of the
    episode) moves every point along, for a different set of frames."""
    fractions = [0.10, 0.16, 0.22, 0.29] if spoiler_safe else [0.12, 0.22, 0.34, 0.46, 0.58]
    return [duration * (f + offset) for f in fractions]
