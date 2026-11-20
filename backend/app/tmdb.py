"""The Movie Database (TMDB) client: episode stills.

Accepts either a v3 API key or a v4 "API Read Access Token" (the long one that
starts with "eyJ"). This product uses the TMDB API but is not endorsed or
certified by TMDB.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

API = "https://api.themoviedb.org/3"
IMAGES = "https://image.tmdb.org/t/p/"


class TMDBError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind  # unauthorized / unreachable / not_found / rate_limited / error


@dataclass(frozen=True)
class TMDBStill:
    file_path: str
    width: int
    height: int
    votes: float
    language: str | None


class TMDB:
    def __init__(self, key: str, timeout: float = 15.0, api: str = API, images: str = IMAGES) -> None:
        self.key = key.strip()
        self.timeout = timeout
        self.api = api.rstrip("/")
        self.images = images
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        if self.key.startswith("eyJ"):
            self.session.headers["Authorization"] = f"Bearer {self.key}"
            self._params: dict[str, str] = {}
        else:
            self._params = {"api_key": self.key}

    def _get(self, path: str, **params) -> dict:
        try:
            resp = self.session.get(f"{self.api}{path}", params={**self._params, **params}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise TMDBError(f"Can't reach TMDB: {exc.__class__.__name__}", "unreachable") from exc
        if resp.status_code == 401:
            raise TMDBError("TMDB refused the key (401). Check it in Settings.", "unauthorized")
        if resp.status_code == 404:
            raise TMDBError("Not found on TMDB", "not_found")
        if resp.status_code == 429:
            raise TMDBError("TMDB asked FrameTxt to slow down (429)", "rate_limited")
        if resp.status_code >= 400:
            raise TMDBError(f"TMDB returned {resp.status_code}")
        return resp.json()

    def check(self) -> None:
        """Raises TMDBError if the key doesn't work."""
        self._get("/configuration")

    def find_show(self, *, tvdb_id: int | None = None, imdb_id: str | None = None) -> int | None:
        for source, value in (("tvdb_id", tvdb_id), ("imdb_id", imdb_id)):
            if not value:
                continue
            try:
                data = self._get(f"/find/{value}", external_source=source)
            except TMDBError as exc:
                if exc.kind == "not_found":
                    continue
                raise
            results = data.get("tv_results") or []
            if results:
                return int(results[0]["id"])
        return None

    def episode_stills(self, tv_id: int, season: int, episode: int) -> list[TMDBStill]:
        try:
            data = self._get(f"/tv/{tv_id}/season/{season}/episode/{episode}/images")
        except TMDBError as exc:
            if exc.kind == "not_found":
                return []
            raise
        stills = [
            TMDBStill(
                file_path=s["file_path"],
                width=int(s.get("width") or 0),
                height=int(s.get("height") or 0),
                votes=float(s.get("vote_average") or 0.0),
                language=s.get("iso_639_1"),
            )
            for s in data.get("stills") or []
            if s.get("file_path")
        ]
        # Text-free stills first (no language), then by votes and size.
        return sorted(stills, key=lambda s: (s.language is not None, -s.votes, -s.width))

    def download(self, file_path: str, size: str = "original") -> bytes:
        try:
            resp = self.session.get(f"{self.images}{size}{file_path}", timeout=self.timeout * 2)
        except requests.RequestException as exc:
            raise TMDBError(f"Couldn't download a TMDB still: {exc.__class__.__name__}", "unreachable") from exc
        if resp.status_code >= 400:
            raise TMDBError(f"TMDB image returned {resp.status_code}", "not_found" if resp.status_code == 404 else "error")
        return resp.content
