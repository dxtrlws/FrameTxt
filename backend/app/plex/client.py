"""Plex Media Server API client: reading libraries, and (Phase 4) uploading and locking episode thumbnails."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests

from ..addresses import shown
from ..servers.base import ServerError
from . import base_headers
from .parse import (
    EpisodeInfo,
    SectionInfo,
    ShowInfo,
    container,
    parse_episode,
    parse_sections,
    parse_show,
)

PAGE_SIZE = 500
SHOW_TYPE = 2
EPISODE_TYPE = 4


class PlexError(ServerError):
    """Plex couldn't be reached or answered with an error."""


@dataclass(frozen=True)
class Identity:
    machine_id: str
    version: str | None


class PlexClient:
    def __init__(self, base_url: str, token: str, client_id: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(base_headers(client_id, token))

    # -- low level ---------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None, *, stream: bool = False, timeout: float | None = None):
        return self._request("GET", path, params, stream=stream, timeout=timeout)

    def _request(
        self, method: str, path: str, params: dict[str, Any] | None = None, *, data: bytes | None = None,
        headers: dict[str, str] | None = None, stream: bool = False, timeout: float | None = None,
    ):
        url = f"{self.base_url}{path}"
        try:
            resp = self.session.request(
                method, url, params=params, data=data, headers=headers, timeout=timeout or self.timeout, stream=stream
            )
        except requests.RequestException as exc:
            raise PlexError(f"Can't reach Plex at {shown(self.base_url)}: {exc.__class__.__name__}", kind="unreachable") from exc
        if resp.status_code == 401:
            raise PlexError("Plex refused the sign-in token (401)", status=401, kind="unauthorized")
        if resp.status_code == 404:
            raise PlexError(f"Plex returned 404 for {path}", status=404, kind="not_found")
        if resp.status_code >= 400:
            raise PlexError(f"Plex returned {resp.status_code} for {path}", status=resp.status_code)
        return resp

    def _json(self, path: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        resp = self._get(path, params, timeout=timeout)
        try:
            return resp.json()
        except ValueError as exc:
            raise PlexError(f"Plex sent a reply FrameTxt couldn't read for {path}") from exc

    def _paged(self, path: str, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
        start = 0
        while True:
            page_params = {**params, "X-Plex-Container-Start": start, "X-Plex-Container-Size": PAGE_SIZE}
            mc = container(self._json(path, page_params))
            items = mc.get("Metadata") or []
            yield from items
            start += len(items)
            total = mc.get("totalSize")
            if not items or (total is not None and start >= int(total)) or (total is None and len(items) < PAGE_SIZE):
                break

    # -- endpoints ---------------------------------------------------------

    def identity(self, timeout: float | None = None) -> Identity:
        mc = container(self._json("/identity", timeout=timeout))
        machine_id = mc.get("machineIdentifier")
        if not machine_id:
            raise PlexError("That address answered, but it isn't a Plex Media Server")
        return Identity(machine_id=machine_id, version=mc.get("version"))

    def server_name(self) -> str:
        """Friendly server name; also proves the token works (/identity doesn't need one)."""
        mc = container(self._json("/"))
        return mc.get("friendlyName") or "Plex"

    def sections(self) -> list[SectionInfo]:
        return parse_sections(self._json("/library/sections"))

    def tv_sections(self) -> list[SectionInfo]:
        return [s for s in self.sections() if s.type == "show"]

    def count(self, section_key: str, libtype: int) -> int:
        mc = container(
            self._json(
                f"/library/sections/{section_key}/all",
                {"type": libtype, "X-Plex-Container-Start": 0, "X-Plex-Container-Size": 0},
            )
        )
        return int(mc.get("totalSize") or mc.get("size") or 0)

    def shows(self, section_key: str) -> Iterator[ShowInfo]:
        for item in self._paged(f"/library/sections/{section_key}/all", {"type": SHOW_TYPE, "includeGuids": 1}):
            if item.get("ratingKey") is not None:
                yield parse_show(item)

    def episodes(self, section_key: str) -> Iterator[EpisodeInfo]:
        for item in self._paged(f"/library/sections/{section_key}/all", {"type": EPISODE_TYPE, "includeGuids": 1}):
            ep = parse_episode(item)
            if ep is not None:
                yield ep

    def season_posters(self, show_rating_key: str) -> dict[int, str]:
        """Season number -> poster path, for seasons that have their own poster."""
        data = self._json(f"/library/metadata/{show_rating_key}/children")
        out = {}
        for item in (data.get("MediaContainer") or data).get("Metadata") or []:
            idx, thumb = item.get("index"), item.get("thumb")
            if item.get("type") == "season" and idx is not None and thumb:
                out[int(idx)] = thumb
        return out

    def image(self, path: str, width: int | None = None, height: int | None = None) -> requests.Response:
        """Fetch an image from Plex, resized by Plex's photo transcoder when a size is given."""
        if not path.startswith("/"):
            raise PlexError("Image path must start with /", kind="not_found")
        if width or height:
            params = {
                "url": path,
                "width": width or height,
                "height": height or width,
                "minSize": 1,
                "upscale": 0,
            }
            return self._get("/photo/:/transcode", params, stream=True)
        return self._get(path, stream=True)

    # -- thumbnails (Phase 4) ---------------------------------------------------

    def episode_thumb(self, rating_key: str) -> str | None:
        """The episode's current thumbnail path."""
        items = container(self._json(f"/library/metadata/{rating_key}")).get("Metadata") or []
        return items[0].get("thumb") if items else None

    def thumb_choices(self, rating_key: str) -> list[dict[str, Any]]:
        """Every thumbnail Plex offers for the item (what Plex Web shows under Edit → Poster):
        [{"url", "provider", "selected", "uploaded"}]. `uploaded` ones were sent by an app
        (FrameTxt, Kometa, other card makers) and usually carry text; the rest come from Plex's
        metadata agents or the media folder."""
        data = self._json(f"/library/metadata/{rating_key}/posters")
        out = []
        for item in container(data).get("Metadata") or []:
            url = item.get("key") or item.get("thumb")
            if not url:
                continue
            out.append(
                {
                    "url": url,
                    "provider": item.get("provider") or "",
                    "selected": bool(item.get("selected")),
                    "uploaded": "upload://" in url or "upload%3A%2F%2F" in url or (item.get("ratingKey") or "").startswith("upload://"),
                }
            )
        return out

    def image_url(self, url: str, width: int = 1920, height: int = 1080) -> requests.Response:
        """Any image Plex can reach (its own paths, agent URLs, metadata://), through Plex's photo
        transcoder, so FrameTxt never calls the agents' servers itself."""
        params = {"url": url, "width": width, "height": height, "minSize": 1, "upscale": 0}
        return self._get("/photo/:/transcode", params, stream=True)

    def upload_thumb(self, rating_key: str, image: bytes) -> None:
        """Upload an image as the episode's thumbnail (Plex selects the upload)."""
        self._request(
            "POST", f"/library/metadata/{rating_key}/posters", data=image, headers={"Content-Type": "image/jpeg"}, timeout=60
        )

    def clear_thumb(self, rating_key: str) -> None:
        """Leave the episode with no thumbnail selected (uploads stay in its list). Checked on Plex 1.43."""
        self._request("DELETE", f"/library/metadata/{rating_key}/thumb")

    def set_thumb_lock(self, section_key: str, rating_key: str, locked: bool) -> None:
        """Lock the thumbnail field so metadata refreshes and scans leave it alone (or unlock it)."""
        self._request(
            "PUT",
            f"/library/sections/{section_key}/all",
            {"type": EPISODE_TYPE, "id": rating_key, "thumb.locked": 1 if locked else 0},
        )

    # -- labels (Kometa) ---------------------------------------------------------

    def item_labels(self, rating_key: str) -> list[str]:
        """The episode's Plex labels as they are now (Kometa marks the items it drew on with "Overlay")."""
        items = container(self._json(f"/library/metadata/{rating_key}")).get("Metadata") or []
        if not items:
            return []
        return [str(t["tag"]) for t in items[0].get("Label") or [] if t.get("tag")]

    def change_labels(self, section_key: str, rating_key: str, add: list[str], remove: list[str]) -> tuple[list[str], list[str]]:
        """Add and remove labels on the episode, leaving its other labels alone. Names match without
        regard to case. Returns (added, removed): only what actually changed, as Plex spells it.

        Plex replaces the whole list when labels are set (`label[0].tag.tag=…`), so adding sends the labels
        that stay as well; removing uses `label[].tag.tag-=` with each name quoted (as python-plexapi does).
        The label field's lock is left as it is."""
        current = self.item_labels(rating_key)
        gone = {r.casefold() for r in remove}
        removed = [c for c in current if c.casefold() in gone]
        kept = [c for c in current if c.casefold() not in gone]
        have = {k.casefold() for k in kept}
        added: list[str] = []
        for name in add:
            if name.casefold() not in have:
                have.add(name.casefold())
                added.append(name)
        where = f"/library/sections/{section_key}/all"
        base = {"type": EPISODE_TYPE, "id": rating_key}
        if removed:
            self._request("PUT", where, {**base, "label[].tag.tag-": ",".join(quote(r, safe="") for r in removed)})
        if added:
            self._request("PUT", where, {**base, **{f"label[{i}].tag.tag": name for i, name in enumerate(kept + added)}})
        return added, removed
