"""Turn Plex JSON (MediaContainer -> Metadata / Directory) into plain records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from ..servers.base import EpisodeInfo, ShowInfo

__all__ = ["EpisodeInfo", "SectionInfo", "ShowInfo"]


@dataclass(frozen=True)
class SectionInfo:
    key: str
    title: str
    type: str
    uuid: str | None = None


def container(payload: dict[str, Any]) -> dict[str, Any]:
    return payload.get("MediaContainer") or {}


def _tags(item: dict[str, Any], key: str) -> list[str]:
    return [t["tag"] for t in item.get(key) or [] if isinstance(t, dict) and t.get("tag")]


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def parse_guids(item: dict[str, Any]) -> dict[str, str]:
    """{'tmdb': '1399', 'tvdb': '121361', 'imdb': 'tt0944947'} from Plex's Guid list.

    Also understands the legacy agent form in `guid`, e.g.
    'com.plexapp.agents.thetvdb://121361?lang=en' or 'com.plexapp.agents.themoviedb://1399'.
    """
    out: dict[str, str] = {}
    for g in item.get("Guid") or []:
        gid = g.get("id") if isinstance(g, dict) else None
        if gid and "://" in gid:
            scheme, value = gid.split("://", 1)
            out.setdefault(scheme.lower(), value)
    legacy = item.get("guid") or ""
    if "://" in legacy:
        scheme, rest = legacy.split("://", 1)
        value = rest.split("?", 1)[0].split("/", 1)[0]
        if "thetvdb" in scheme:
            out.setdefault("tvdb", value)
        elif "themoviedb" in scheme:
            out.setdefault("tmdb", value)
        elif "imdb" in scheme:
            out.setdefault("imdb", value)
    return out


def parse_sections(payload: dict[str, Any]) -> list[SectionInfo]:
    return [
        SectionInfo(key=str(d["key"]), title=d.get("title") or "", type=d.get("type") or "", uuid=d.get("uuid"))
        for d in container(payload).get("Directory") or []
        if d.get("key") is not None
    ]


def parse_show(item: dict[str, Any]) -> ShowInfo:
    guids = parse_guids(item)
    return ShowInfo(
        remote_id=str(item["ratingKey"]),
        title=item.get("title") or "",
        sort_title=item.get("titleSort"),
        year=_int(item.get("year")),
        genres=_tags(item, "Genre"),
        poster_path=item.get("thumb"),
        tmdb_id=_int(guids.get("tmdb")),
        tvdb_id=_int(guids.get("tvdb")),
        imdb_id=guids.get("imdb"),
    )


def parse_episode(item: dict[str, Any]) -> EpisodeInfo | None:
    show_key = item.get("grandparentRatingKey")
    if item.get("ratingKey") is None or show_key is None:
        return None
    return EpisodeInfo(
        remote_id=str(item["ratingKey"]),
        show_remote_id=str(show_key),
        season=_int(item.get("parentIndex")) or 0,
        number=_int(item.get("index")),
        title=item.get("title") or "",
        air_date=_date(item.get("originallyAvailableAt")),
        thumb_ref=item.get("thumb"),
        labels=_tags(item, "Label"),
        file_path=_first_file(item),
        duration_ms=_int(item.get("duration")),
        added_at=_stamp(item.get("addedAt")),
    )


def _stamp(value: Any) -> datetime | None:
    """Plex's addedAt (seconds since 1970) as a naive UTC datetime, like the database keeps."""
    seconds = _int(value)
    if not seconds or seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


def _first_file(item: dict[str, Any]) -> str | None:
    for media in item.get("Media") or []:
        for part in media.get("Part") or []:
            if part.get("file"):
                return str(part["file"])
    return None
