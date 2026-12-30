"""Plex as a FrameTxt media server: a thin adapter over `plex.client.PlexClient`."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from typing import Any

import requests

from ..plex.client import PlexClient, PlexError
from .base import (
    Capabilities,
    EpisodeInfo,
    Identity,
    LibraryInfo,
    Picture,
    ShowInfo,
    WebhookEvent,
    webhook_server,
)

log = logging.getLogger("frametxt.servers.plex")

_REF = re.compile(r"^/library/metadata/\d+/(thumb|art|poster)(/\d+)?$")

WEBHOOK_ADDED = ("library.new",)
WEBHOOK_TYPES = ("episode", "season", "show")


def _webhook_about(meta: dict[str, Any]) -> str:
    kind = meta.get("type") or "item"
    if kind == "episode":
        se = ""
        if meta.get("parentIndex") is not None and meta.get("index") is not None:
            se = f" S{int(meta['parentIndex']):02d} · E{int(meta['index']):02d}"
        return f"{meta.get('grandparentTitle') or ''}{se} {meta.get('title') or ''}".strip()
    if kind == "season":
        return f"{meta.get('parentTitle') or ''} {meta.get('title') or ''}".strip()
    return str(meta.get("title") or kind)


def parse_webhook(data: dict[str, Any]) -> WebhookEvent:
    """A Plex webhook's JSON payload (Plex Pass): `event` and `Metadata`."""
    event = str(data.get("event") or "")
    meta = data.get("Metadata") or {}
    added = event in WEBHOOK_ADDED and meta.get("type") in WEBHOOK_TYPES
    return WebhookEvent("plex", event, _webhook_about(meta), added, webhook_server(data.get("Server"), "uuid"))


def _picture(resp: requests.Response) -> Picture:
    try:
        return Picture(resp.content, resp.headers.get("Content-Type", "image/jpeg"))
    except requests.RequestException as exc:  # it's only read here, and Plex can stop partway
        raise PlexError(f"Plex stopped sending a picture: {exc.__class__.__name__}", kind="unreachable") from exc


class PlexServerClient:
    kind = "plex"
    label = "Plex"
    capabilities = Capabilities(can_label=True)

    def __init__(self, client: PlexClient) -> None:
        self.plex = client

    def identity(self, timeout: float | None = None) -> Identity:
        ident = self.plex.identity(timeout=timeout)
        return Identity(server_uid=ident.machine_id, version=ident.version)

    def server_name(self) -> str:
        return self.plex.server_name()

    def tv_libraries(self) -> list[LibraryInfo]:
        return [LibraryInfo(key=s.key, title=s.title) for s in self.plex.tv_sections()]

    def shows(self, library_key: str) -> Iterator[ShowInfo]:
        return self.plex.shows(library_key)

    def episodes(self, library_key: str) -> Iterator[EpisodeInfo]:
        return self.plex.episodes(library_key)

    def season_posters(self, show_remote_id: str) -> dict[int, str]:
        return self.plex.season_posters(show_remote_id)

    def image_ref_ok(self, ref: str) -> bool:
        return bool(_REF.match(ref))

    def image(self, ref: str, width: int | None = None, height: int | None = None) -> Picture:
        return _picture(self.plex.image(ref, width, height))

    def episode_thumb(self, remote_id: str) -> str | None:
        return self.plex.episode_thumb(remote_id)

    def thumb_choices(self, remote_id: str) -> list[dict[str, Any]]:
        return self.plex.thumb_choices(remote_id)

    def choice_image(self, url: str, width: int = 1920, height: int = 1080) -> Picture:
        return _picture(self.plex.image_url(url, width, height))

    def upload_thumb(self, remote_id: str, image: bytes) -> None:
        self.plex.upload_thumb(remote_id, image)

    def clear_thumb(self, remote_id: str) -> None:
        """Leave the episode without a picture. Plex finds its own again on a metadata refresh. A Plex that can't do
        this keeps the card, and the restore goes on."""
        try:
            self.plex.clear_thumb(remote_id)
        except PlexError as exc:
            if exc.kind in ("unreachable", "unauthorized"):
                raise
            log.warning("Plex item %s: its picture couldn't be cleared, so the card stays there (%s)", remote_id, exc)

    def set_thumb_lock(self, library_key: str, remote_id: str, locked: bool) -> None:
        self.plex.set_thumb_lock(library_key, remote_id, locked)

    def item_labels(self, remote_id: str) -> list[str]:
        return self.plex.item_labels(remote_id)

    def change_labels(self, library_key: str, remote_id: str, add: list[str], remove: list[str]) -> tuple[list[str], list[str]]:
        return self.plex.change_labels(library_key, remote_id, add, remove)
