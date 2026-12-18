"""Reaching your video files (mounted read-only at /media) and grabbing frames with ffmpeg.

Plex reports each episode's path as *it* sees it, e.g. "/data/tv/Show/S01E01.mkv"
or "D:\\Media\\TV\\Show\\S01E01.mkv". FrameTxt maps that to the container by
swapping a prefix: "/data/tv" -> "/media". The prefix can be detected
automatically from a few episodes.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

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


def probe_duration(path: Path, timeout: float = 30) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=timeout, check=True,
        )
        return float(json.loads(out.stdout)["format"]["duration"])
    except (subprocess.SubprocessError, KeyError, ValueError, OSError) as exc:
        raise MediaError(f"ffprobe couldn't read {path.name}") from exc


def grab_frame(path: Path, seconds: float, timeout: float = 60, width: int = 1920, quality: int = 2) -> bytes:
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


def frame_times(duration: float, spoiler_safe: bool, offset: float = 0.0) -> list[float]:
    """Where to sample: skip the opening (cold open / titles) and the credits.
    Spoiler-safe keeps to the first third of the episode. `offset` (a share of the
    episode) moves every point along, for a different set of frames."""
    fractions = [0.10, 0.16, 0.22, 0.29] if spoiler_safe else [0.12, 0.22, 0.34, 0.46, 0.58]
    return [duration * (f + offset) for f in fractions]
