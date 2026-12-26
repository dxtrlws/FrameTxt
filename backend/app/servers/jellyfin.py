"""Jellyfin as a FrameTxt media server (step 1 of docs/MediaServers-Plan.md).

Talks to Jellyfin's HTTP API with `requests`. FrameTxt needs an administrator: an API key (Dashboard →
API Keys) or the token from signing in as an admin user (password or Quick Connect), because listing
libraries and changing pictures are admin-only in Jellyfin.

A picture is referred to as `/Items/{id}/Images/Primary?tag={tag}`. Jellyfin gives a picture a new tag
whenever it changes, so a changed reference means a changed picture (`plex_apply.check_applied`).

Cards are never locked: Jellyfin can only lock a whole item, which would also stop its title updating
(decided Dec 2, 2026). The change check after each sync catches a card that was replaced instead.

Emby (`emby.py`) speaks the same API; the functions here take `product` so messages name the right one.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qsl

import requests

from .. import __version__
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

PAGE_SIZE = 500
PRODUCT = "FrameTxt"
_REF = re.compile(r"^/Items/[0-9A-Za-z-]{1,64}/Images/(Primary|Thumb|Backdrop)(\?tag=[0-9A-Za-z]{1,64})?$")


class JellyfinError(ServerError):
    """Jellyfin couldn't be reached or answered with an error."""


def auth_header(client_id: str, token: str | None = None) -> str:
    parts = [f'Client="{PRODUCT}"', f'Device="{PRODUCT}"', f'DeviceId="{client_id}"', f'Version="{__version__}"']
    if token:
        parts.append(f'Token="{token}"')
    return "MediaBrowser " + ", ".join(parts)


def picture_ref(item_id: str, tag: str | None, image_type: str = "Primary") -> str | None:
    return f"/Items/{item_id}/Images/{image_type}?tag={tag}" if tag else None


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


def _ids(item: dict[str, Any]) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (item.get("ProviderIds") or {}).items() if v}


def parse_show(item: dict[str, Any]) -> ShowInfo:
    ids = _ids(item)
    return ShowInfo(
        remote_id=str(item["Id"]),
        title=item.get("Name") or "",
        sort_title=item.get("SortName"),
        year=_int(item.get("ProductionYear")),
        genres=[g for g in item.get("Genres") or [] if isinstance(g, str)],
        poster_path=picture_ref(str(item["Id"]), (item.get("ImageTags") or {}).get("Primary")),
        tmdb_id=_int(ids.get("tmdb")),
        tvdb_id=_int(ids.get("tvdb")),
        imdb_id=ids.get("imdb"),
    )


def parse_episode(item: dict[str, Any]) -> EpisodeInfo | None:
    if item.get("Id") is None or not item.get("SeriesId"):
        return None
    ticks = _int(item.get("RunTimeTicks"))
    return EpisodeInfo(
        remote_id=str(item["Id"]),
        show_remote_id=str(item["SeriesId"]),
        season=_int(item.get("ParentIndexNumber")) or 0,
        number=_int(item.get("IndexNumber")),
        title=item.get("Name") or "",
        air_date=_date(item.get("PremiereDate")),
        thumb_ref=picture_ref(str(item["Id"]), (item.get("ImageTags") or {}).get("Primary")),
        labels=[t for t in item.get("Tags") or [] if isinstance(t, str)],
        file_path=item.get("Path"),
        duration_ms=ticks // 10_000 if ticks else None,
        added_at=_when(item.get("DateCreated")),
    )


def _when(value: Any) -> datetime | None:
    """Jellyfin / Emby's DateCreated ("2026-12-14T21:02:11.0000000Z") as a naive UTC datetime."""
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)  # .NET writes 7 decimal places
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when.astimezone(UTC).replace(tzinfo=None) if when.tzinfo else when


WEBHOOK_ADDED = "ItemAdded"
WEBHOOK_TYPES = ("Episode", "Season", "Series")


def parse_webhook(data: dict[str, Any]) -> WebhookEvent:
    """A call from Jellyfin's Webhook plugin (Generic destination, "Send All Properties"): flat JSON with
    NotificationType, ItemType, Name, SeriesName, SeasonNumber, EpisodeNumber, …"""
    event = str(data.get("NotificationType") or "")
    item_type = str(data.get("ItemType") or "")
    name = str(data.get("Name") or "")
    series = str(data.get("SeriesName") or "")
    if item_type == "Episode":
        season, number = _int(data.get("SeasonNumber")), _int(data.get("EpisodeNumber"))
        se = f" S{season:02d} · E{number:02d}" if season is not None and number is not None else ""
        about = f"{series}{se} {name}".strip()
    elif item_type == "Season":
        about = f"{series} {name}".strip()
    else:
        about = name or item_type
    return WebhookEvent("jellyfin", event, about, event == WEBHOOK_ADDED and item_type in WEBHOOK_TYPES, webhook_server(data, "ServerId"))


def _request(
    session: requests.Session, method: str, url: str, *, timeout: float, params: dict[str, Any] | None = None,
    json: Any = None, data: bytes | None = None, headers: dict[str, str] | None = None, product: str = "Jellyfin",
) -> requests.Response:
    try:
        resp = session.request(method, url, params=params, json=json, data=data, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        server = "/".join(shown(url).split("/", 3)[:3])
        raise JellyfinError(f"Can't reach {product} at {server}: {exc.__class__.__name__}", kind="unreachable") from exc
    if resp.status_code == 401:
        raise JellyfinError(f"{product} refused the sign-in (401)", status=401, kind="unauthorized")
    if resp.status_code == 403:
        raise JellyfinError(f"{product} needs an administrator for this (403)", status=403, kind="unauthorized")
    if resp.status_code == 404:
        raise JellyfinError(f"{product} returned 404 for {url}", status=404, kind="not_found")
    if resp.status_code >= 400:
        raise JellyfinError(f"{product} returned {resp.status_code}", status=resp.status_code)
    return resp


# -- signing in (no token yet) --------------------------------------------------------------


@dataclass(frozen=True)
class SignIn:
    token: str
    user_id: str | None
    server_uid: str | None


def _session(client_id: str, token: str | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update({"Accept": "application/json", "Authorization": auth_header(client_id, token)})
    return s


def public_info(base_url: str, client_id: str, timeout: float = 15.0, product: str = "Jellyfin") -> dict[str, Any]:
    """Name, version and id of whatever answers at `base_url`, without signing in. Jellyfin says
    `ProductName: "Jellyfin Server"`; Emby has no ProductName, which tells the two apart."""
    not_it = f"That address answered, but it isn't a {product} server"
    try:
        resp = _request(_session(client_id), "GET", f"{base_url.rstrip('/')}/System/Info/Public", timeout=timeout, product=product)
    except JellyfinError as exc:
        if exc.kind == "unreachable":
            raise
        # Both answer this without signing in; anything else at that address is neither.
        raise JellyfinError(not_it, kind="not_found") from exc
    try:
        info = resp.json()
    except ValueError as exc:
        raise JellyfinError(not_it) from exc
    if not isinstance(info, dict) or not info.get("Id"):
        raise JellyfinError(not_it)
    is_jellyfin = "jellyfin" in str(info.get("ProductName") or "").lower()
    if product == "Jellyfin" and not is_jellyfin:
        raise JellyfinError(f"{not_it}. It looks like Emby: choose Emby instead.", kind="not_found")
    if product == "Emby" and is_jellyfin:
        raise JellyfinError(f"{not_it}. It's Jellyfin: choose Jellyfin instead.", kind="not_found")
    return info


def _sign_in_result(resp: requests.Response, product: str = "Jellyfin") -> SignIn:
    body = resp.json()
    token = body.get("AccessToken")
    if not token:
        raise JellyfinError(f"{product} didn't send back a sign-in token", kind="unauthorized")
    user = body.get("User") or {}
    if not (user.get("Policy") or {}).get("IsAdministrator", True):
        raise JellyfinError(
            f"That {product} user isn't an administrator; FrameTxt needs one to change episode pictures", kind="unauthorized"
        )
    return SignIn(token=token, user_id=user.get("Id"), server_uid=body.get("ServerId"))


def sign_in_with_password(
    base_url: str, client_id: str, username: str, password: str, timeout: float = 15.0, product: str = "Jellyfin"
) -> SignIn:
    """Sign in as a Jellyfin (or Emby) user. The password goes to the server only; FrameTxt keeps the token."""
    resp = _request(
        _session(client_id), "POST", f"{base_url.rstrip('/')}/Users/AuthenticateByName", timeout=timeout,
        json={"Username": username, "Pw": password}, product=product,
    )
    return _sign_in_result(resp, product)


def try_password(base_url: str, client_id: str, username: str, password: str, timeout: float = 15.0, product: str = "Jellyfin") -> None:
    """Whether this user can sign in and list libraries, without keeping the sign-in. As another device: Jellyfin signs
    out the last sign-in from the same one, which is the one FrameTxt is using."""
    session = _session(f"{client_id}-check")
    resp = _request(
        session, "POST", f"{base_url.rstrip('/')}/Users/AuthenticateByName", timeout=timeout,
        json={"Username": username, "Pw": password}, product=product,
    )
    token = resp.json().get("AccessToken")
    try:
        _sign_in_result(resp, product)
        JellyfinClient(base_url, token, f"{client_id}-check", timeout=timeout).tv_libraries()
    finally:
        if token:
            sign_out(base_url, f"{client_id}-check", token, timeout, product)


def sign_out(base_url: str, client_id: str, token: str, timeout: float = 15.0, product: str = "Jellyfin") -> None:
    """End a sign-in that isn't kept."""
    try:
        _request(_session(client_id, token), "POST", f"{base_url.rstrip('/')}/Sessions/Logout", timeout=timeout, product=product)
    except JellyfinError:
        pass  # it stays on the server's list of devices, and the next sign-in replaces it


def quick_connect_approved(base_url: str, client_id: str, secret: str, timeout: float = 15.0) -> bool:
    """Whether the code was approved in Jellyfin, without using it up."""
    url = f"{base_url.rstrip('/')}/QuickConnect/Connect"
    return bool(_request(_session(client_id), "GET", url, timeout=timeout, params={"secret": secret}).json().get("Authenticated"))


def quick_connect_enabled(base_url: str, client_id: str, timeout: float = 15.0) -> bool:
    try:
        return _request(_session(client_id), "GET", f"{base_url.rstrip('/')}/QuickConnect/Enabled", timeout=timeout).json() is True
    except (JellyfinError, ValueError):
        return False


def quick_connect_start(base_url: str, client_id: str, timeout: float = 15.0) -> dict[str, str]:
    """Start Quick Connect: {"secret", "code"}; the user enters the code in Jellyfin."""
    base = base_url.rstrip("/")
    s = _session(client_id)
    enabled = _request(s, "GET", f"{base}/QuickConnect/Enabled", timeout=timeout).json()
    if enabled is not True:
        raise JellyfinError("Quick Connect is off on this Jellyfin server (Dashboard → General)", kind="not_configured")
    body = _request(s, "POST", f"{base}/QuickConnect/Initiate", timeout=timeout).json()
    return {"secret": body["Secret"], "code": body["Code"]}


def quick_connect_finish(base_url: str, client_id: str, secret: str, timeout: float = 15.0) -> SignIn | None:
    """None until the user has approved the code in Jellyfin."""
    base = base_url.rstrip("/")
    s = _session(client_id)
    state = _request(s, "GET", f"{base}/QuickConnect/Connect", timeout=timeout, params={"secret": secret}).json()
    if not state.get("Authenticated"):
        return None
    resp = _request(s, "POST", f"{base}/Users/AuthenticateWithQuickConnect", timeout=timeout, json={"Secret": secret})
    return _sign_in_result(resp)


# -- the connected server -------------------------------------------------------------------


class JellyfinClient:
    kind = "jellyfin"
    label = "Jellyfin"
    capabilities = Capabilities(can_lock=False, has_choices=False, has_webhook=True)
    picture_refs = _REF  # what a picture reference from this server looks like

    def __init__(self, base_url: str, token: str, client_id: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = _session(client_id, token)

    # -- low level ------------------------------------------------------------------------

    def _req(self, method: str, path: str, **kw) -> requests.Response:
        timeout = kw.pop("timeout", None) or self.timeout
        return _request(self.session, method, f"{self.base_url}{path}", timeout=timeout, product=self.label, **kw)

    def _json(self, path: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        resp = self._req("GET", path, params=params, timeout=timeout)
        try:
            return resp.json()
        except ValueError as exc:
            raise JellyfinError(f"{self.label} sent a reply FrameTxt couldn't read for {path}") from exc

    def _items(self, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
        start = 0
        while True:
            page = self._json("/Items", {**params, "StartIndex": start, "Limit": PAGE_SIZE})
            items = page.get("Items") or []
            yield from items
            start += len(items)
            total = page.get("TotalRecordCount")
            if not items or (total is not None and start >= int(total)):
                break

    # -- ServerClient ---------------------------------------------------------------------

    def image_ref_ok(self, ref: str) -> bool:
        return bool(self.picture_refs.match(ref))

    def identity(self, timeout: float | None = None) -> Identity:
        info = self._json("/System/Info", timeout=timeout)  # needs a valid token, unlike /System/Info/Public
        if not info.get("Id"):
            raise JellyfinError(f"That address answered, but it isn't a {self.label} server")
        return Identity(server_uid=str(info["Id"]), version=info.get("Version"))

    def server_name(self) -> str:
        return self._json("/System/Info").get("ServerName") or self.label

    def tv_libraries(self) -> list[LibraryInfo]:
        folders = self._json("/Library/VirtualFolders") or []
        return [
            LibraryInfo(key=str(f["ItemId"]), title=f.get("Name") or "")
            for f in folders
            if f.get("ItemId") and (f.get("CollectionType") or "").lower() == "tvshows"
        ]

    def shows(self, library_key: str) -> Iterator[ShowInfo]:
        params = {
            "ParentId": library_key, "IncludeItemTypes": "Series", "Recursive": "true",
            "Fields": "ProviderIds,Genres,SortName,ProductionYear", "EnableImageTypes": "Primary",
        }
        for item in self._items(params):
            if item.get("Id"):
                yield parse_show(item)

    def episodes(self, library_key: str) -> Iterator[EpisodeInfo]:
        params = {
            "ParentId": library_key, "IncludeItemTypes": "Episode", "Recursive": "true",
            "Fields": "ProviderIds,Path,PremiereDate,Tags,DateCreated", "EnableImageTypes": "Primary",
        }
        for item in self._items(params):
            ep = parse_episode(item)
            if ep is not None:
                yield ep

    def season_posters(self, show_remote_id: str) -> dict[int, str]:
        out = {}
        for item in self._json(f"/Shows/{show_remote_id}/Seasons").get("Items") or []:
            idx, ref = _int(item.get("IndexNumber")), picture_ref(str(item.get("Id")), (item.get("ImageTags") or {}).get("Primary"))
            if idx is not None and ref:
                out[idx] = ref
        return out

    def image(self, ref: str, width: int | None = None, height: int | None = None) -> Picture:
        if not self.image_ref_ok(ref):
            raise JellyfinError(f"Not a {self.label} picture", kind="not_found")
        path, _, query = ref.partition("?")
        params: dict[str, Any] = dict(parse_qsl(query))
        if width:
            params["maxWidth"] = width
        if height:
            params["maxHeight"] = height
        resp = self._req("GET", path, params=params)
        return Picture(resp.content, resp.headers.get("Content-Type", "image/jpeg"))

    def episode_thumb(self, remote_id: str) -> str | None:
        items = self._json("/Items", {"Ids": remote_id, "EnableImageTypes": "Primary"}).get("Items") or []
        return picture_ref(remote_id, (items[0].get("ImageTags") or {}).get("Primary")) if items else None

    def thumb_choices(self, remote_id: str) -> list[dict[str, Any]]:
        """Only the picture shown now: Jellyfin doesn't say who put it there."""
        ref = self.episode_thumb(remote_id)
        return [{"url": ref, "provider": "", "selected": True, "uploaded": False}] if ref else []

    def choice_image(self, url: str, width: int = 1920, height: int = 1080) -> Picture:
        return self.image(url, width, height)

    def upload_thumb(self, remote_id: str, image: bytes) -> None:
        """Jellyfin takes the picture base64-encoded, with the picture's own content type."""
        self._req(
            "POST", f"/Items/{remote_id}/Images/Primary", data=base64.b64encode(image),
            headers={"Content-Type": "image/jpeg"}, timeout=60,
        )

    def clear_thumb(self, remote_id: str) -> None:
        self._req("DELETE", f"/Items/{remote_id}/Images/Primary")

    def set_thumb_lock(self, library_key: str, remote_id: str, locked: bool) -> None:
        """Never locks (see the module notes)."""
