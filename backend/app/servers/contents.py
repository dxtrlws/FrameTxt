"""Everything on a media server: its TV libraries, shows and episodes, read in one go (network: outside any write), and
what a show or episode there is recognised by. links.py finds FrameTxt's shows in it, swap.py makes it the main server."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from .base import EpisodeInfo, LibraryInfo, ServerClient, ShowInfo


@dataclass
class Catalog:
    """Every TV library on a server, with its shows and episodes."""

    libraries: list[LibraryInfo]
    shows: dict[str, list[ShowInfo]]  # library key -> shows
    episodes: dict[str, list[EpisodeInfo]]  # library key -> episodes


def read_catalog(client: ServerClient) -> Catalog:
    libs = client.tv_libraries()
    return Catalog(libs, {lib.key: list(client.shows(lib.key)) for lib in libs}, {lib.key: list(client.episodes(lib.key)) for lib in libs})


def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.casefold())


def file_name(path: str | None) -> str | None:
    if not path:
        return None
    name = PureWindowsPath(path).name if "\\" in path else PurePosixPath(path).name
    return name.casefold() or None


def show_keys(tmdb, tvdb, imdb, title, year) -> list[tuple]:
    keys: list[tuple] = []
    if tmdb:
        keys.append(("tmdb", tmdb))
    if tvdb:
        keys.append(("tvdb", tvdb))
    if imdb:
        keys.append(("imdb", imdb.lower()))
    if title:
        if year:
            keys.append(("title", _norm(title), year))
        keys.append(("title", _norm(title)))
    return keys
