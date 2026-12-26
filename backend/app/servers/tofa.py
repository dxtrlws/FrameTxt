"""Tofa as a FrameTxt media server (step 3 of docs/MediaServers-Plan.md).

Checked against a real Tofa 0.14.0 (API 264) in Docker on Dec 3, 2026. FrameTxt signs in with an admin's API
key (Admin → Settings → API → API keys, "Metadata and artwork edits" access), sent as `Authorization: Bearer`.
Keys only work on a direct connection to the server (http://<server>:33333), not through Tofa's relay.

- Shows: `GET /api/v1/media?library_id=…&media_type=tv` (paged). One show's seasons, episodes and video files:
  `GET /api/v1/media/{show}`. TVDB ids only come with the file list (`GET /api/v1/media/files?library_id=…`).
- An episode's picture is its `still_path` (`images/stills/….jpg`), downloaded from `/cache/{path}`.
- Its pictures: `GET /api/v1/media/{show}/artwork?type=still&episode_id={ep}`, each with `source`
  (`provider` = Tofa's own, `local` = a `-thumb.jpg` next to the video, `upload`) and `selected`.
- Sending a card uploads it (`POST …/artwork/upload?type=still&episode_id=…`, form field `file`); Tofa selects
  it at once. Restore deletes that upload (`DELETE …/artwork?path=…&episode_id=…`) and Tofa goes back to what
  it would show by itself (the file next to the video, or its own picture), never to an older upload: when the
  original was one (an artist's card from AURA), it's uploaded again.
- Tofa can't lock just the picture (its locks are for metadata fields): cards aren't locked, as on Jellyfin.
- Webhooks: Settings → Notifications → Add destination → Any URL, event `episode.imported`; JSON with
  `event`, `data` and `server`.

Episode ids are `{show id}/{episode id}`: Tofa's picture calls need both.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from typing import Any
from urllib.parse import urlencode

import requests

from ..addresses import shown
from .base import (
    Capabilities,
    EpisodeInfo,
    Identity,
    LibraryInfo,
    Picture,
    ServerError,
    ShowInfo,
    WebhookEvent,
    webhook_server,
)

PER_PAGE = 100
_REF = re.compile(r"^images/(stills|posters|backdrops|logos)/[0-9A-Za-z._-]{1,120}\.(jpg|jpeg|png|webp)$")

KEY_ACCESS = "Make the API key in Tofa (Settings → API → API keys) with \"Metadata and artwork edits\" access."


class TofaError(ServerError):
    """Tofa couldn't be reached or answered with an error."""


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def episode_ref(show_id: str, episode_id: str) -> str:
    return f"{show_id}/{episode_id}"


def split_ref(remote_id: str) -> tuple[str, str]:
    show, sep, episode = remote_id.partition("/")
    if not sep or not show or not episode:
        raise TofaError(f"Not a Tofa episode: {remote_id}", kind="not_found")
    return show, episode


def _request(
    session: requests.Session, method: str, url: str, *, timeout: float, **kw: Any
) -> requests.Response:
    try:
        resp = session.request(method, url, timeout=timeout, **kw)
    except requests.RequestException as exc:
        server = "/".join(shown(url).split("/", 3)[:3])
        raise TofaError(f"Can't reach Tofa at {server}: {exc.__class__.__name__}", kind="unreachable") from exc
    if resp.status_code == 401:
        raise TofaError("Tofa refused the API key (401)", status=401, kind="unauthorized")
    if resp.status_code == 403:
        raise TofaError(f"Tofa's API key isn't allowed to do this (403). {KEY_ACCESS}", status=403, kind="unauthorized")
    if resp.status_code == 404:
        raise TofaError(f"Tofa returned 404 for {url.split('?')[0]}", status=404, kind="not_found")
    if resp.status_code >= 400:
        raise TofaError(f"Tofa returned {resp.status_code}", status=resp.status_code)
    return resp


def public_info(base_url: str, timeout: float = 15.0) -> dict[str, Any]:
    """Whether a Tofa server answers at `base_url`, without the key: {"Id", "ServerName", "Version"}.
    `/api/v1/auth/status` says whether the server has been claimed, and its id once it has."""
    not_it = "That address answered, but it isn't a Tofa server"
    try:
        resp = _request(requests.Session(), "GET", f"{base_url.rstrip('/')}/api/v1/auth/status", timeout=timeout)
        info = resp.json()
    except TofaError as exc:
        if exc.kind == "unreachable":
            raise
        raise TofaError(not_it, kind="not_found") from exc
    except ValueError as exc:
        raise TofaError(not_it, kind="not_found") from exc
    if not isinstance(info, dict) or "claimed" not in info:
        raise TofaError(not_it, kind="not_found")
    if not info.get("claimed") or not info.get("server_id"):
        raise TofaError("This Tofa server isn't set up yet: claim it in Tofa first", kind="not_configured")
    return {"Id": str(info["server_id"]), "ServerName": "Tofa", "Version": None}


WEBHOOK_ADDED = "episode.imported"


def parse_webhook(data: dict[str, Any]) -> WebhookEvent:
    """A call from Tofa's notifications ("Any URL"): {"event", "data": {title, episodes: [{season, episode,
    title}], …}, "server": {id, name}, "version": 2}. A big import sends {"bulk": true, "episodes": 1284, "titles": 63}."""
    event = str(data.get("event") or "")
    body = data.get("data") if isinstance(data.get("data"), dict) else {}
    show = str(body.get("title") or "")
    eps = body.get("episodes")
    if body.get("bulk"):
        about = f"{eps} episodes across {body.get('titles')} shows" if eps else "Library import"
    elif isinstance(eps, list) and eps and isinstance(eps[0], dict):
        first = eps[0]
        season, number = _int(first.get("season")), _int(first.get("episode"))
        se = f" S{season:02d} · E{number:02d}" if season is not None and number is not None else ""
        about = f"{show}{se} {first.get('title') or ''}".strip()
        if len(eps) > 1:
            about += f" and {len(eps) - 1} more"
    elif body.get("sample"):
        about = "Test message"
    else:
        about = show or event
    return WebhookEvent("tofa", event, about, event == WEBHOOK_ADDED and not body.get("sample"), webhook_server(data.get("server"), "id"))


def is_webhook(data: dict[str, Any], headers: dict[str, str] | None = None) -> bool:
    """Tofa's calls carry `x-tofa-event`, and a lowercase `event` with a `server` block."""
    if headers and any(k.lower() == "x-tofa-event" for k in headers):
        return True
    return isinstance(data.get("event"), str) and isinstance(data.get("server"), dict) and "version" in data


def parse_show(item: dict[str, Any], tvdb_id: int | None = None) -> ShowInfo:
    return ShowInfo(
        remote_id=str(item["id"]),
        title=item.get("title") or "",
        sort_title=item.get("sort_title"),
        year=_int(str(item.get("release_date") or "")[:4]) or _int(item.get("scan_year_hint")),
        genres=[g for g in item.get("genres") or [] if isinstance(g, str)],
        poster_path=item.get("poster_path"),
        tmdb_id=_int(item.get("tmdb_id")),
        tvdb_id=tvdb_id,
        imdb_id=item.get("imdb_id"),
    )


def parse_episodes(show: dict[str, Any]) -> Iterator[EpisodeInfo]:
    """The episodes in one show's detail that have a video file (Tofa also lists missing ones)."""
    show_id = str(show["id"])
    for season in show.get("seasons") or []:
        number = _int(season.get("season_number"))
        for ep in season.get("episodes") or []:
            files = [f for f in ep.get("files") or [] if isinstance(f, dict)]
            if not ep.get("id") or not files:
                continue
            first = files[0]
            yield EpisodeInfo(
                remote_id=episode_ref(show_id, str(ep["id"])),
                show_remote_id=show_id,
                season=number or 0,
                number=_int(ep.get("episode_number")),
                title=ep.get("title") or "",
                air_date=_date(ep.get("air_date")),
                thumb_ref=ep.get("still_path"),
                file_path=first.get("file_path"),
                duration_ms=_int(first.get("duration_ms")),
            )


class TofaClient:
    kind = "tofa"
    label = "Tofa"
    capabilities = Capabilities(can_lock=False, has_choices=True, has_webhook=True, removes_upload=True)
    picture_refs = _REF

    def __init__(self, base_url: str, token: str, client_id: str = "", timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "User-Agent": "FrameTxt"})
        self._details: dict[str, dict[str, Any]] = {}  # show details read by shows(), used once by episodes()

    # -- low level ------------------------------------------------------------------------

    def _req(self, method: str, path: str, *, api: bool = True, **kw: Any) -> requests.Response:
        timeout = kw.pop("timeout", None) or self.timeout
        url = f"{self.base_url}{'/api/v1' if api else ''}{path}"
        return _request(self.session, method, url, timeout=timeout, **kw)

    def _json(self, path: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        resp = self._req("GET", path, params=params, timeout=timeout, headers={"Accept": "application/json"})
        try:
            return resp.json()
        except ValueError as exc:
            raise TofaError(f"Tofa sent a reply FrameTxt couldn't read for {path}") from exc

    def _show(self, show_id: str) -> dict[str, Any]:
        return self._json(f"/media/{show_id}")

    def _episode(self, remote_id: str) -> dict[str, Any] | None:
        show_id, episode_id = split_ref(remote_id)
        for season in self._show(show_id).get("seasons") or []:
            for ep in season.get("episodes") or []:
                if str(ep.get("id")) == episode_id:
                    return ep
        return None

    def _stills(self, remote_id: str) -> list[dict[str, Any]]:
        show_id, episode_id = split_ref(remote_id)
        body = self._json(f"/media/{show_id}/artwork", {"type": "still", "episode_id": episode_id})
        return [c for c in body.get("candidates") or [] if isinstance(c, dict) and c.get("path")]

    def _tvdb_ids(self, library_key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        after = None
        while True:
            params: dict[str, Any] = {"library_id": library_key, "limit": 500}
            if after:
                params["after"] = after
            page = self._json("/media/files", params)
            for f in page.get("items") or []:
                tvdb = _int(f.get("tvdb_id"))
                if tvdb and f.get("media_id"):
                    out.setdefault(str(f["media_id"]), tvdb)
            after = page.get("next_after")
            if not after or not page.get("items"):
                return out

    def _shows_raw(self, library_key: str) -> Iterator[dict[str, Any]]:
        page = 1
        while True:
            body = self._json("/media", {"library_id": library_key, "media_type": "tv", "page": page, "per_page": PER_PAGE})
            items = body.get("items") or []
            yield from (i for i in items if isinstance(i, dict) and i.get("id"))
            if not items or page >= int(body.get("total_pages") or 1):
                return
            page += 1

    # -- ServerClient ---------------------------------------------------------------------

    def image_ref_ok(self, ref: str) -> bool:
        return bool(self.picture_refs.match(ref))

    def identity(self, timeout: float | None = None) -> Identity:
        info = self._json("/system/info", timeout=timeout)  # needs a valid key
        if not info.get("server_id"):
            raise TofaError("That address answered, but it isn't a Tofa server")
        return Identity(server_uid=str(info["server_id"]), version=info.get("version"))

    def server_name(self) -> str:
        return "Tofa"  # Tofa's API has no name for the server

    def tv_libraries(self) -> list[LibraryInfo]:
        return [
            LibraryInfo(key=str(lib["id"]), title=lib.get("name") or "")
            for lib in self._json("/libraries") or []
            if lib.get("id") and (lib.get("library_kind") or lib.get("media_type")) in ("tv", "mixed")
        ]

    def shows(self, library_key: str) -> Iterator[ShowInfo]:
        tvdb = self._tvdb_ids(library_key)
        for item in self._shows_raw(library_key):
            show = self._show(str(item["id"]))  # imdb id and sort title are only in the detail
            self._details[str(item["id"])] = show
            yield parse_show(show, tvdb.get(str(item["id"])))

    def episodes(self, library_key: str) -> Iterator[EpisodeInfo]:
        for item in self._shows_raw(library_key):
            show = self._details.pop(str(item["id"]), None) or self._show(str(item["id"]))
            yield from parse_episodes(show)

    def season_posters(self, show_remote_id: str) -> dict[int, str]:
        out = {}
        for season in self._show(show_remote_id).get("seasons") or []:
            idx, ref = _int(season.get("season_number")), season.get("poster_path")
            if idx is not None and ref:
                out[idx] = ref
        return out

    def image(self, ref: str, width: int | None = None, height: int | None = None) -> Picture:
        if not self.image_ref_ok(ref):
            raise TofaError("Not a Tofa picture", kind="not_found")
        resp = self._req("GET", f"/cache/{ref}", api=False, headers={"Accept": "image/*"})
        return Picture(resp.content, resp.headers.get("Content-Type", "image/jpeg"))

    def episode_thumb(self, remote_id: str) -> str | None:
        ep = self._episode(remote_id)
        return ep.get("still_path") if ep else None

    def thumb_choices(self, remote_id: str) -> list[dict[str, Any]]:
        """Tofa's own picture (`provider`), a file next to the video (`local`) and uploads (cards, other apps)."""
        return [
            {
                "url": c["path"],
                "provider": {"provider": "tofa", "local": "local"}.get(c.get("source"), c.get("source") or ""),
                "selected": bool(c.get("selected")),
                "uploaded": c.get("source") == "upload",
            }
            for c in self._stills(remote_id)
        ]

    def choice_image(self, url: str, width: int = 1920, height: int = 1080) -> Picture:
        return self.image(url, width, height)

    def upload_thumb(self, remote_id: str, image: bytes) -> None:
        show_id, episode_id = split_ref(remote_id)
        query = urlencode({"type": "still", "episode_id": episode_id})
        self._req(
            "POST", f"/media/{show_id}/artwork/upload?{query}", files={"file": ("card.jpg", image, "image/jpeg")},
            timeout=60,
        )

    def remove_upload(self, remote_id: str, ref: str) -> None:
        """Delete a picture FrameTxt uploaded; Tofa then shows what it would by itself. Gone already is fine."""
        if not ref or not self.image_ref_ok(ref):
            return
        show_id, episode_id = split_ref(remote_id)
        uploads = {c["path"] for c in self._stills(remote_id) if c.get("source") == "upload"}
        if ref not in uploads:
            return
        self._req("DELETE", f"/media/{show_id}/artwork", params={"path": ref, "episode_id": episode_id})

    def clear_thumb(self, remote_id: str) -> None:
        """Tofa can't be left without a picture; Restore removes the card's upload instead (`remove_upload`)."""

    def set_thumb_lock(self, library_key: str, remote_id: str, locked: bool) -> None:
        """Never locks (see the module notes)."""
