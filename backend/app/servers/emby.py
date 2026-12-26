"""Emby as a FrameTxt media server (step 2 of docs/MediaServers-Plan.md).

Emby speaks the API Jellyfin was forked from, so `EmbyClient` is the Jellyfin client with Emby's name and
picture tags. Checked against Emby 4.10 (Dec 3, 2026): the same `Authorization: MediaBrowser … Token=…` header,
/System/Info, /Library/VirtualFolders, /Items, and base64 picture uploads. Differences:

- No Quick Connect: an admin's password or an API key (Settings → API Keys).
- Picture tags carry an underscore (`41f4…_6393…`).
- /System/Info/Public has no `ProductName` (Jellyfin's says "Jellyfin Server").
- When the picture is a file next to the video (`…-thumb.jpg`), Emby deletes that file when a new one is
  uploaded. If Emby can't write there (a read-only media folder) the upload fails with a 500; FrameTxt says so.
- Webhooks are built in (Notifications → Webhooks, "New Media Added" = `library.new`): JSON, or a
  multipart form with one JSON part, with `Event`, `Item` and `Server`. Emby's test notification
  (`system.notificationtest`) reached FrameTxt both ways; a real `library.new` wasn't sent on the test server.

Cards are never locked, as on Jellyfin (decided Dec 2, 2026).
"""

from __future__ import annotations

import re
from typing import Any

from .base import Capabilities, WebhookEvent, webhook_server
from .jellyfin import JellyfinClient, JellyfinError, SignIn, _int
from .jellyfin import public_info as _public_info
from .jellyfin import sign_in_with_password as _sign_in

_REF = re.compile(r"^/Items/[0-9A-Za-z-]{1,64}/Images/(Primary|Thumb|Backdrop)(\?tag=[0-9A-Za-z_]{1,100})?$")

READ_ONLY = (
    "Emby couldn't change this episode's picture. Its picture is probably a file next to the video, which Emby "
    "replaces, and Emby can't write in that folder. Give Emby write access to the media folder, or turn off "
    "saving artwork into media folders in the library's settings and refresh its pictures."
)


def public_info(base_url: str, client_id: str, timeout: float = 15.0) -> dict[str, Any]:
    return _public_info(base_url, client_id, timeout, product="Emby")


def sign_in_with_password(base_url: str, client_id: str, username: str, password: str, timeout: float = 15.0) -> SignIn:
    return _sign_in(base_url, client_id, username, password, timeout, product="Emby")


WEBHOOK_ADDED = "library.new"
WEBHOOK_TYPES = ("Episode", "Season", "Series")


def parse_webhook(data: dict[str, Any]) -> WebhookEvent:
    """A call from Emby's built-in webhooks: {"Title", "Event", "Item": {Type, Name, SeriesName, …}, "Server"}.
    A `library.new` without an Item (several things added at once) still starts a sync."""
    event = str(data.get("Event") or "")
    item = data.get("Item") if isinstance(data.get("Item"), dict) else {}
    item_type = str(item.get("Type") or "")
    name = str(item.get("Name") or "")
    series = str(item.get("SeriesName") or "")
    if item_type == "Episode":
        season, number = _int(item.get("ParentIndexNumber")), _int(item.get("IndexNumber"))
        se = f" S{season:02d} · E{number:02d}" if season is not None and number is not None else ""
        about = f"{series}{se} {name}".strip()
    elif item_type == "Season":
        about = f"{series} {name}".strip()
    else:
        about = name or str(data.get("Title") or item_type)
    added = event == WEBHOOK_ADDED and (item_type in WEBHOOK_TYPES or not item)
    return WebhookEvent("emby", event, about, added, webhook_server(data.get("Server"), "Id"))


class EmbyClient(JellyfinClient):
    kind = "emby"
    label = "Emby"
    capabilities = Capabilities(can_lock=False, has_choices=False, has_webhook=True)
    picture_refs = _REF

    def upload_thumb(self, remote_id: str, image: bytes) -> None:
        try:
            super().upload_thumb(remote_id, image)
        except JellyfinError as exc:
            if exc.status == 500:
                raise JellyfinError(READ_ONLY, status=500) from exc
            raise

    def clear_thumb(self, remote_id: str) -> None:
        try:
            super().clear_thumb(remote_id)
        except JellyfinError as exc:
            if exc.status == 500:
                raise JellyfinError(READ_ONLY, status=500) from exc
            raise
