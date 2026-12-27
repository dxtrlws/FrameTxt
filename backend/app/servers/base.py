"""What FrameTxt needs from a media server, whatever kind it is (Plex today; Jellyfin, Emby, Tofa next).

Every kind gets one adapter (`servers/plex.py`, ...) that turns its own API into these calls and records.
The rest of the app only talks to `ServerClient`, never to a server's API directly, and asks
`capabilities` before offering something not every server can do.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

# kind -> the name shown in the app
KINDS: dict[str, str] = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "tofa": "Tofa"}


def label(kind: str | None) -> str:
    return KINDS.get(kind or "", (kind or "media server").capitalize())


class ServerError(Exception):
    """The media server couldn't be reached or answered with an error."""

    def __init__(self, message: str, *, status: int | None = None, kind: str = "error") -> None:
        super().__init__(message)
        self.status = status
        # unreachable / unauthorized / not_found / not_configured / unsupported / error
        self.kind = kind


@dataclass(frozen=True)
class Capabilities:
    can_upload: bool = True  # a card can be sent as the episode's picture
    can_lock: bool = True  # just the picture can be locked against metadata refreshes
    has_choices: bool = True  # the server offers other pictures for an episode (editor: server stills)
    has_file_paths: bool = True  # episodes come with their video file's path (frame grabs, files next to the video)
    has_webhook: bool = True  # the server can tell FrameTxt about new episodes
    removes_upload: bool = False  # Restore deletes the card's upload (`remove_upload`) and only uploads an original that was an upload
    can_label: bool = False  # an episode's labels can be read and changed (Plex: Kometa's "Overlay" label)


@dataclass(frozen=True)
class Identity:
    server_uid: str  # the server's own id; the same server keeps it when its address changes
    version: str | None


@dataclass(frozen=True)
class WebhookEvent:
    """What a server's webhook call was about. `added` is true when something new arrived (a sync is worth it)."""

    kind: str  # which kind of server sent it ("plex", "jellyfin")
    event: str  # the server's own name for it, shown in Settings ("library.new", "ItemAdded")
    about: str  # e.g. "Harbor Lights S01 · E04 Riptide"
    added: bool
    server_uid: str | None = None  # which server it was, when the call says


def webhook_server(said: Any, key: str) -> str | None:
    """The id in the part of a webhook call that says which server it's from."""
    return str(said[key]) if isinstance(said, dict) and said.get(key) else None


@dataclass(frozen=True)
class LibraryInfo:
    key: str
    title: str


@dataclass(frozen=True)
class ShowInfo:
    remote_id: str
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
    remote_id: str
    show_remote_id: str
    season: int
    number: int | None
    title: str
    air_date: date | None
    thumb_ref: str | None  # how to fetch the episode's current picture from this server
    labels: list[str] = field(default_factory=list)
    file_path: str | None = None
    duration_ms: int | None = None
    added_at: datetime | None = None  # when the server added it (UTC, naive), for Library: New this week

    @property
    def has_kometa_overlay(self) -> bool:
        return any(lbl.strip().lower() == "overlay" for lbl in self.labels)


@dataclass(frozen=True)
class Picture:
    content: bytes
    content_type: str = "image/jpeg"


def current_picture(client: ServerClient, remote_id: str, ref: str | None) -> tuple[bytes | None, str | None]:
    """The episode's picture as the server has it now, to back up, and where it is. `ref` is where the last sync saw it.

    No picture (None) also when the server lists one it doesn't have: Plex does that for frames it never made. A 404
    alone doesn't mean that, as Plex drops the old path when a picture changes, and there may be one since a sync that
    saw none, so the server is asked for the current one first. Any other problem raises, and nothing may be sent."""

    def there(path: str) -> bytes | None:
        try:
            return client.image(path).content
        except ServerError as exc:
            if exc.status != 404:  # `kind` "not_found" is also a reference that was never asked for
                raise
            return None

    data = there(ref) if ref else None
    if data is not None:
        return data, ref
    now = client.episode_thumb(remote_id)
    return (there(now) if now and now != ref else None), now


class ServerClient(Protocol):
    kind: str
    label: str
    capabilities: Capabilities

    def identity(self, timeout: float | None = None) -> Identity: ...

    def server_name(self) -> str: ...

    def tv_libraries(self) -> list[LibraryInfo]: ...

    def shows(self, library_key: str) -> Iterator[ShowInfo]: ...

    def episodes(self, library_key: str) -> Iterator[EpisodeInfo]: ...

    def season_posters(self, show_remote_id: str) -> dict[int, str]: ...

    def image_ref_ok(self, ref: str) -> bool: ...  # a picture reference this server makes (the browser may ask for it)

    def image(self, ref: str, width: int | None = None, height: int | None = None) -> Picture: ...

    def episode_thumb(self, remote_id: str) -> str | None: ...

    def thumb_choices(self, remote_id: str) -> list[dict[str, Any]]: ...

    def choice_image(self, url: str, width: int = 1920, height: int = 1080) -> Picture: ...

    def upload_thumb(self, remote_id: str, image: bytes) -> None: ...

    def clear_thumb(self, remote_id: str) -> None: ...  # Restore when there was no picture before the card

    def remove_upload(self, remote_id: str, ref: str) -> None: ...  # only if capabilities.removes_upload

    def set_thumb_lock(self, library_key: str, remote_id: str, locked: bool) -> None: ...  # only if capabilities.can_lock

    # only if capabilities.can_label
    def item_labels(self, remote_id: str) -> list[str]: ...

    def change_labels(self, library_key: str, remote_id: str, add: list[str], remove: list[str]) -> tuple[list[str], list[str]]: ...
