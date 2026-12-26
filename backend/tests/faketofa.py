"""A tiny fake Tofa server for tests (runs on a random local port), modelled on a real Tofa 0.14.0 (Dec 3, 2026).

The same two shows as fakeplex.py. Episodes come inside the show's detail with their video files; each has
Tofa's own picture (`provider`), maybe a file next to the video (`local`), and uploads. An upload is selected
at once; deleting it falls back to the local file, then Tofa's own picture. `READ_KEY` is an API key with
read-only access: picture changes answer 403.

`FakeTofa(four_k=True)` also has a "4K TV Shows" library with a copy of Harbor Lights, as a real Tofa keeps a
series' TV and 4K libraries: a second show with the same TMDB id and its own episodes and pictures."""

from __future__ import annotations

import email.parser
import email.policy
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from fakeplex import jpeg

TOKEN = "tofa_testkey000000000000000000000000000000000000"
READ_KEY = "tofa_readonly0000000000000000000000000000000000"
SERVER_ID = "40085220-0000-4000-8000-00000000beef"
LIBRARY_ID = "54d25cb4-0000-4000-8000-00000000a001"
LIBRARY_4K = "54d25cb4-0000-4000-8000-00000000a4c0"


def uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


SHOW_A, SHOW_B, SHOW_A_4K = uid(100), uid(200), uid(300)


def _shows() -> list[dict]:
    return [
        {"id": SHOW_A, "title": "Harbor Lights", "sort_title": "Harbor Lights", "release_date": "2021-01-01", "genres": ["Drama"],
         "tmdb_id": 5001, "imdb_id": "tt0000001", "tvdb_id": "7001", "poster_path": "images/posters/a100.jpg"},
        {"id": SHOW_B, "title": "The Quiet Year", "sort_title": "Quiet Year", "release_date": "2014-05-01", "genres": [],
         "tmdb_id": None, "imdb_id": None, "tvdb_id": "7002", "poster_path": "images/posters/a200.jpg"},
    ]


def _episodes() -> list[dict]:
    eps = []
    for n in range(1, 4):
        eps.append({
            "id": uid(100 + n), "show": SHOW_A, "season": 1, "number": n, "title": ["Low Tide", "Driftwood", "Episode 3"][n - 1],
            "air_date": f"2021-01-0{n}", "file": f"/media/tv/Harbor Lights/Season 01/Harbor Lights - S01E0{n}.mkv",
        })
    for season in (0, 1, 2):
        for n in range(1, 3):
            eps.append({
                "id": uid(200 + season * 10 + n), "show": SHOW_B, "season": season, "number": n,
                "title": "TBA" if (season, n) == (2, 2) else f"Fallow {season}-{n}", "air_date": None,
                "file": f"/media/tv/The Quiet Year/Season {season:02d}/The Quiet Year - S{season:02d}E{n:02d}.mkv",
            })
    # Tofa also lists episodes it has no video for: FrameTxt leaves them out.
    eps.append({"id": uid(299), "show": SHOW_B, "season": 3, "number": 1, "title": "Missing", "air_date": None, "file": None})
    for e in eps:
        e["provider"] = f"images/stills/agent{e['id'][-3:]}.jpg"
        e["local"] = None
        e["uploads"] = []  # paths, oldest first
        e["selected"] = e["provider"]
    return eps


class FakeTofa:
    def __init__(self, four_k: bool = False) -> None:
        self.library_names = {LIBRARY_ID: "TV Shows", LIBRARY_4K: "4K TV Shows"}
        self.shows = [s | {"library": LIBRARY_ID} for s in _shows()]
        self.episodes = _episodes()
        if four_k:
            self.shows.append(dict(self.shows[0], id=SHOW_A_4K, library=LIBRARY_4K))
            for e in [e for e in self.episodes if e["show"] == SHOW_A]:
                copy = dict(e, id=uid(300 + e["number"]), show=SHOW_A_4K, uploads=[],
                            file=e["file"].replace("/media/tv/", "/media/tv-4k/").replace(".mkv", " [2160p].mkv"))
                copy["provider"] = copy["selected"] = f"images/stills/agent{copy['id'][-3:]}.jpg"
                self.episodes.append(copy)
        self.claimed = True
        self.requests: list[str] = []
        self.files: dict[str, bytes] = {}  # picture path -> bytes (uploads and local files)
        state = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def _send(self, code: int, body: bytes = b"", ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, payload, code: int = 200) -> None:
                self._send(code, json.dumps(payload).encode())

            def _key(self) -> str | None:
                auth = self.headers.get("Authorization") or ""
                key = auth.removeprefix("Bearer ").strip()
                return key if key in (TOKEN, READ_KEY) else None

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _route(self, method: str):
                url = urlparse(self.path)
                qs = {k: v[0] for k, v in parse_qs(url.query).items()}
                path = url.path
                state.requests.append(f"{method} {self.path}")
                if method == "GET" and path == "/api/v1/auth/status":
                    body = {"claimed": state.claimed, "connect_url": "https://api.tofa.example", "claim_pending": False}
                    if state.claimed:
                        body["server_id"] = SERVER_ID
                    return self._json(body)
                key = self._key()
                if key is None:
                    return self._json({"error": "unauthorized"}, 401)
                if method == "GET" and path == "/api/v1/system/info":
                    return self._json({"version": "0.14.0", "api_version": 264, "server_id": SERVER_ID, "connection_type": "direct"})
                if method == "GET" and path == "/api/v1/libraries":
                    libs = [
                        {"id": LIBRARY_ID, "name": state.library_names[LIBRARY_ID], "media_type": "tv", "library_kind": "tv"},
                        {"id": uid(9001), "name": "Films", "media_type": "movie", "library_kind": "movie"},
                    ]
                    if any(s["library"] == LIBRARY_4K for s in state.shows):
                        libs.insert(0, {"id": LIBRARY_4K, "name": state.library_names[LIBRARY_4K], "media_type": "tv", "library_kind": "tv"})
                    return self._json(libs)
                if method == "GET" and path == "/api/v1/media":
                    if "library_id" not in qs:
                        return self._send(400, b"missing field `library_id`", "text/plain")
                    shows = [s for s in state.shows if s["library"] == qs["library_id"]]
                    page, per = int(qs.get("page", 1)), int(qs.get("per_page", 24))
                    items = [{k: s[k] for k in ("id", "title", "release_date", "tmdb_id", "poster_path", "genres")} | {"media_type": "tv"} for s in shows]
                    return self._json({"items": items[(page - 1) * per : page * per], "page": page, "per_page": per,
                                       "total": len(items), "total_pages": max(1, -(-len(items) // per))})
                if method == "GET" and path == "/api/v1/media/files":
                    if "library_id" not in qs:
                        return self._send(400, b"missing field `library_id`", "text/plain")
                    rows = [
                        {"media_file_id": uid(5000 + i), "media_id": e["show"], "media_type": "tv", "episode_id": e["id"],
                         "season_number": e["season"], "episode_number": e["number"], "tvdb_id": state.show(e["show"])["tvdb_id"]}
                        for i, e in enumerate(x for x in state.episodes if x["file"])
                        if state.show(e["show"])["library"] == qs["library_id"]
                    ]
                    start = next((i + 1 for i, r in enumerate(rows) if r["media_file_id"] == qs.get("after")), 0)
                    limit = int(qs.get("limit", 100))
                    page = rows[start : start + limit]
                    more = start + limit < len(rows)
                    return self._json({"items": page, "next_after": page[-1]["media_file_id"] if more and page else None})
                m = re.fullmatch(r"/api/v1/media/([0-9a-f-]+)", path)
                if method == "GET" and m:
                    show = state.show(m.group(1))
                    return self._json(state.detail(show)) if show else self._send(404, b"Not found", "text/plain")
                m = re.fullmatch(r"/api/v1/media/([0-9a-f-]+)/artwork(/upload)?", path)
                if m:
                    ep = state.episode(qs.get("episode_id", ""))
                    if ep is None or ep["show"] != m.group(1) or qs.get("type", "still") != "still":
                        return self._send(404, b"Not found", "text/plain")
                    if method == "GET" and not m.group(2):
                        return self._json({"candidates": state.candidates(ep)})
                    if key == READ_KEY:
                        return self._json({"error": "forbidden", "message": "This API key can't change artwork"}, 403)
                    if method == "POST" and m.group(2):
                        data = self._file(self._body())
                        if data is None:
                            return self._send(400, b"missing file", "text/plain")
                        return self._json({"status": "ok", "path": state.upload(ep["id"], data), "width": 1920, "height": 1080})
                    if method == "DELETE" and not m.group(2):
                        removed = state.delete_upload(ep["id"], qs.get("path", ""))
                        return self._json({"removed": removed, "files_deleted": removed, "titles": 1, "refreshing": 0})
                if method == "GET" and path.startswith("/cache/images/"):
                    ref = path.removeprefix("/cache/")
                    if ref in state.files:
                        return self._send(200, state.files[ref], "image/jpeg")
                    return self._send(200, jpeg(sum(map(ord, ref)) % 200), "image/jpeg")
                return self._send(404, b"Not found", "text/plain")

            def _file(self, body: bytes) -> bytes | None:
                ctype = self.headers.get("Content-Type") or ""
                if not ctype.startswith("multipart/form-data"):
                    return None
                head = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode()
                msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
                for part in msg.iter_parts():
                    if part.get_param("name", header="content-disposition") == "file":
                        return part.get_payload(decode=True)
                return None

            def do_GET(self):  # noqa: N802
                self._route("GET")

            def do_POST(self):  # noqa: N802
                self._route("POST")

            def do_DELETE(self):  # noqa: N802
                self._route("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    # -- state ------------------------------------------------------------------------------

    def show(self, show_id: str) -> dict | None:
        return next((s for s in self.shows if s["id"] == show_id), None)

    def episode(self, episode_id: str) -> dict | None:
        return next((e for e in self.episodes if e["id"] == episode_id), None)

    def detail(self, show: dict) -> dict:
        seasons = []
        for number in sorted({e["season"] for e in self.episodes if e["show"] == show["id"]}):
            eps = [e for e in self.episodes if e["show"] == show["id"] and e["season"] == number]
            seasons.append({
                "id": uid(900 + number), "season_number": number, "title": f"Season {number}",
                "poster_path": f"images/posters/season{number}.jpg", "episode_count": len(eps),
                "episodes": [
                    {"id": e["id"], "episode_number": e["number"], "title": e["title"], "air_date": e["air_date"],
                     "still_path": e["selected"],
                     "files": [{"id": uid(7000 + i), "file_path": e["file"], "duration_ms": 1_560_000}] if e["file"] else []}
                    for i, e in enumerate(eps)
                ],
            })
        return {k: v for k, v in show.items() if k not in ("tvdb_id", "library")} | {"media_type": "tv", "seasons": seasons, "locked_fields": []}

    def candidates(self, ep: dict) -> list[dict]:
        out = [{"path": p, "source": "upload"} for p in reversed(ep["uploads"])]
        if ep["local"]:
            out.append({"path": ep["local"], "source": "local"})
        out.append({"path": ep["provider"], "source": "provider"})
        return [c | {"url": None, "selected": c["path"] == ep["selected"]} for c in out]

    def upload(self, episode_id: str, data: bytes) -> str:
        """Like Tofa: an upload is kept and selected at once."""
        ep = self.episode(episode_id)
        path = f"images/stills/manual-{uuid.uuid4()}.jpg"
        self.files[path] = data
        ep["uploads"].append(path)
        ep["selected"] = path
        return path

    def delete_upload(self, episode_id: str, path: str) -> int:
        ep = self.episode(episode_id)
        if path not in ep["uploads"]:
            return 0
        ep["uploads"].remove(path)
        self.files.pop(path, None)
        if ep["selected"] == path:
            ep["selected"] = ep["local"] or ep["provider"]
        return 1

    def picture(self, episode_id: str) -> bytes | None:
        """The bytes of the picture Tofa shows now, when it was uploaded or put next to the video."""
        return self.files.get(self.episode(episode_id)["selected"])

    def put_local_file(self, episode_id: str, data: bytes) -> None:
        """A `-thumb.jpg` next to the video: Tofa picks it up (it wins over Tofa's own, not over an upload)."""
        ep = self.episode(episode_id)
        path = f"images/stills/local-{uuid.uuid4().hex[:16]}.jpg"
        self.files[path] = data
        ep["local"] = path
        if not ep["uploads"]:
            ep["selected"] = path

    def change_picture(self, episode_id: str, data: bytes) -> None:
        """Another app (or a person in Tofa) uploads a picture."""
        self.upload(episode_id, data)

    def __enter__(self) -> FakeTofa:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
