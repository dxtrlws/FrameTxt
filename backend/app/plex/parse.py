"""Turn Plex JSON (MediaContainer -> Metadata / Directory) into plain records."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class SectionInfo:
    key: str
    title: str
    type: str
    uuid: str | None = None


@dataclass(frozen=True)
class ShowInfo:
    rating_key: str
    title: str
    sort_title: str | None
    year: int | None
    genres: list[str] = field(default_factory=list)
    poster_path: str | None = None
    tmdb_id: int | None = None
    tvdb_id: int | None = None
    imdb_id: str | None = None


@dataclass(frozen=True)
class EpisodeInfo:
    rating_key: str
    show_rating_key: str
    season: int
    number: int | None
    title: str
    air_date: date | None
    thumb_path: str | None
    labels: list[str] = field(default_factory=list)
    file_path: str | None = None
    duration_ms: int | None = None

    @property
    def has_kometa_overlay(self) -> bool:
        return any(label.strip().lower() == "overlay" for label in self.labels)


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
        rating_key=str(item["ratingKey"]),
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
        rating_key=str(item["ratingKey"]),
        show_rating_key=str(show_key),
        season=_int(item.get("parentIndex")) or 0,
        number=_int(item.get("index")),
        title=item.get("title") or "",
        air_date=_date(item.get("originallyAvailableAt")),
        thumb_path=item.get("thumb"),
        labels=_tags(item, "Label"),
        file_path=_first_file(item),
        duration_ms=_int(item.get("duration")),
    )


def _first_file(item: dict[str, Any]) -> str | None:
    for media in item.get("Media") or []:
        for part in media.get("Part") or []:
            if part.get("file"):
                return str(part["file"])
    return None
