"""A tiny fake Plex Media Server for tests (runs on a random local port)."""

from __future__ import annotations

import hashlib
import io
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

TOKEN = "good-token"


def jpeg(seed: int, size=(1280, 720)) -> bytes:
    """A textured test still (gradient + shapes) that passes the quality checks."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(200 - 150 * t), int(120 + seed * 7 % 80), int(60 + 120 * t)))
    for i in range(12):
        x = (seed * 97 + i * 131) % w
        d.ellipse([x, h // 3, x + 60, h // 3 + 60], fill=(20, 30, 40))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()
MACHINE_ID = "fake-machine-123"
SECTIONS = ("/library/sections/1/all", "/library/sections/3/all")

SHOWS = [
    {
        "ratingKey": "100",
        "title": "Harbor Lights",
        "titleSort": "Harbor Lights",
        "year": 2021,
        "thumb": "/library/metadata/100/thumb/1700000000",
        "Genre": [{"tag": "Drama"}],
        "Guid": [{"id": "tmdb://5001"}, {"id": "tvdb://7001"}, {"id": "imdb://tt0000001"}],
    },
    {
        "ratingKey": "200",
        "title": "The Quiet Year",
        "titleSort": "Quiet Year",
        "year": 2014,
        "thumb": "/library/metadata/200/thumb/1700000001",
        "guid": "com.plexapp.agents.thetvdb://7002?lang=en",
    },
]


def _episodes() -> list[dict]:
    eps = []
    for n in range(1, 4):
        eps.append(
            {
                "ratingKey": f"10{n}",
                "grandparentRatingKey": "100",
                "parentIndex": 1,
                "index": n,
                "title": ["Low Tide", "Driftwood", "Episode 3"][n - 1],
                "originallyAvailableAt": f"2021-01-0{n}",
                "thumb": f"/library/metadata/10{n}/thumb/1700000100",
            }
        )
    for season in (0, 1, 2):
        for n in range(1, 3):
            eps.append(
                {
                    "ratingKey": f"2{season}{n}",
                    "grandparentRatingKey": "200",
                    "parentIndex": season,
                    "index": n,
                    "title": "TBA" if (season, n) == (2, 2) else f"Fallow {season}-{n}",
                    "thumb": f"/library/metadata/2{season}{n}/thumb/1",
                    "Label": [{"tag": "Overlay"}] if (season, n) == (1, 1) else [],
                }
            )
    return eps


class FakePlex:
    """Also keeps uploaded thumbnails and field locks, and can simulate "Refresh all metadata"
    (resets every unlocked thumbnail to the agent's) and another app changing a thumbnail.

    `four_k`: also a "TV Shows 4K" library, with a copy of Harbor Lights as another show (300, episodes 301 to 303)."""

    def __init__(self, machine_id: str = MACHINE_ID, four_k: bool = False) -> None:
        self.machine_id = machine_id  # another FakePlex can be added as a second server
        self.shows = list(SHOWS)
        self.episodes = _episodes()
        self.library_names = {"1": "TV Shows", "3": "TV Shows 4K"}
        self.section = {"300": "3"} if four_k else {}  # show rating key -> its library, when it isn't TV Shows
        if four_k:
            self.shows.append({**SHOWS[0], "ratingKey": "300", "thumb": "/library/metadata/300/thumb/1700000000"})
            for e in [e for e in self.episodes if e["grandparentRatingKey"] == "100"]:
                key = f"3{e['ratingKey'][1:]}"
                self.episodes.append({**e, "ratingKey": key, "grandparentRatingKey": "300", "thumb": f"/library/metadata/{key}/thumb/1700000100"})
        self.requests: list[str] = []
        self.uploads: dict[str, bytes] = {}  # thumb path -> uploaded bytes
        self.locked: set[str] = set()  # episode rating keys with thumb.locked
        # False: the poster list always says an upload is selected (enough for most tests). True: it says what's
        # really there: the upload when one is showing, a picture in the media folder, or else the agent's.
        self.real_posters = False
        self.media_folder: set[str] = set()  # episode rating keys whose picture is a file next to the video
        self.missing: set[str] = set()  # picture paths Plex lists but answers 404 for (it never made them, or they moved)
        self.cut_short: set[str] = set()  # picture paths whose answer stops partway
        self.can_clear = True  # False: a Plex that won't clear an episode's picture (404)
        self.fail_labels = False  # label changes answer 500 (a Plex that won't change labels)
        self.agent_thumbs = {e["ratingKey"]: e["thumb"] for e in self.episodes}
        self._n = 0
        state = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, payload: dict) -> None:
                self._send(200, json.dumps(payload).encode())

            def _authed(self, qs) -> bool:
                token = self.headers.get("X-Plex-Token") or qs.get("X-Plex-Token")
                if token != TOKEN:
                    self._send(401, b"Unauthorized", "text/plain")
                    return False
                return True

            def do_POST(self):  # noqa: N802
                url = urlparse(self.path)
                qs = {k: v[0] for k, v in parse_qs(url.query).items()}
                state.requests.append(f"POST {self.path}")
                if not self._authed(qs):
                    return None
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                parts = url.path.strip("/").split("/")
                if len(parts) == 4 and parts[:2] == ["library", "metadata"] and parts[3] == "posters":
                    ep = state.episode(parts[2])
                    if ep is None:
                        return self._send(404, b"not found", "text/plain")
                    state._n += 1
                    path = f"/library/metadata/{parts[2]}/thumb/{1800000000 + state._n}"
                    state.uploads[path] = body
                    ep["thumb"] = path
                    return self._send(200, b"", "text/plain")
                return self._send(404, b"not found", "text/plain")

            def do_PUT(self):  # noqa: N802
                url = urlparse(self.path)
                qs = {k: v[0] for k, v in parse_qs(url.query).items()}
                state.requests.append(f"PUT {self.path}")
                if not self._authed(qs):
                    return None
                if url.path in SECTIONS and qs.get("type") == "4" and any(k.startswith("label[") for k in qs):
                    if state.episode(qs.get("id", "")) is None:
                        return self._send(404, b"not found", "text/plain")
                    if state.fail_labels:
                        return self._send(500, b"labels broken", "text/plain")
                    if "label[].tag.tag-" in qs:  # like python-plexapi: names quoted one by one, joined with commas
                        gone = {unquote(n).casefold() for n in qs["label[].tag.tag-"].split(",")}
                        state.set_labels(qs["id"], [t for t in state.labels(qs["id"]) if t.casefold() not in gone])
                    else:  # the whole list: label[0].tag.tag, label[1].tag.tag, ...
                        keys = [k for k in qs if re.fullmatch(r"label\[\d+\]\.tag\.tag", k)]
                        state.set_labels(qs["id"], [qs[k] for k in sorted(keys, key=lambda k: int(k[6:k.index("]")]))])
                    return self._send(200, b"", "text/plain")
                if url.path in SECTIONS and qs.get("type") == "4" and "thumb.locked" in qs:
                    if qs["thumb.locked"] == "1":
                        state.locked.add(qs["id"])
                    else:
                        state.locked.discard(qs["id"])
                    return self._send(200, b"", "text/plain")
                if url.path == "/library/sections/1/refresh":
                    state.refresh_all_metadata()
                    return self._send(200, b"", "text/plain")
                return self._send(404, b"not found", "text/plain")

            def do_DELETE(self):  # noqa: N802
                url = urlparse(self.path)
                state.requests.append(f"DELETE {self.path}")
                if not self._authed({k: v[0] for k, v in parse_qs(url.query).items()}):
                    return None
                parts = url.path.strip("/").split("/")
                ep = state.episode(parts[2]) if len(parts) == 4 and parts[:2] == ["library", "metadata"] and parts[3] == "thumb" else None
                if ep is None or not state.can_clear:
                    return self._send(404, b"not found", "text/plain")
                ep.pop("thumb", None)  # the uploads stay in its list, with none selected
                return self._send(200, b"", "text/plain")

            def do_GET(self):  # noqa: N802
                url = urlparse(self.path)
                qs = {k: v[0] for k, v in parse_qs(url.query).items()}
                state.requests.append(self.path)
                if url.path == "/identity":
                    return self._json({"MediaContainer": {"machineIdentifier": state.machine_id, "version": "1.41.0"}})
                if not self._authed(qs):
                    return None
                if url.path == "/":
                    return self._json({"MediaContainer": {"friendlyName": "Fake Plex", "machineIdentifier": state.machine_id}})
                if url.path == "/library/sections":
                    return self._json(
                        {
                            "MediaContainer": {
                                "Directory": [
                                    {"key": "1", "type": "show", "title": state.library_names["1"], "uuid": "u1"},
                                    {"key": "2", "type": "movie", "title": "Movies", "uuid": "u2"},
                                    *([{"key": "3", "type": "show", "title": state.library_names["3"], "uuid": "u3"}] if state.section else []),
                                ]
                            }
                        }
                    )
                if url.path in SECTIONS:
                    items, show = (state.shows, "ratingKey") if qs.get("type") == "2" else (state.episodes, "grandparentRatingKey")
                    items = [i for i in items if state.section.get(i[show], "1") == url.path.split("/")[3]]
                    start = int(qs.get("X-Plex-Container-Start", 0))
                    size = int(qs.get("X-Plex-Container-Size", 50))
                    page = items[start : start + size]
                    return self._json({"MediaContainer": {"size": len(page), "totalSize": len(items), "Metadata": page}})
                parts = url.path.strip("/").split("/")
                if len(parts) == 4 and parts[:2] == ["library", "metadata"] and parts[3] == "posters":
                    # What Plex Web shows under Edit → Poster: two from the agents, one uploaded by an app.
                    rk = parts[2]
                    # Plex names an upload after the picture's SHA-1.
                    names = [hashlib.sha1(b).hexdigest() for p, b in state.uploads.items() if p.startswith(f"/library/metadata/{rk}/")]
                    upload = not state.real_posters or state.episode(rk)["thumb"] in state.uploads
                    if upload and rk in state.media_folder:
                        return self._json({"MediaContainer": {"size": 1, "Metadata": [
                            {"key": f"/library/metadata/{rk}/file?url=media%3A%2F%2Fx.jpg", "ratingKey": "media://x.jpg",
                             "provider": "com.plexapp.agents.localmedia", "selected": True},
                        ]}})
                    return self._json(
                        {
                            "MediaContainer": {
                                "size": 3,
                                "Metadata": [
                                    {"key": f"https://metadata-static.plex.tv/{rk}/a.jpg", "provider": "tv.plex.agents.series", "selected": not upload},
                                    {"key": f"metadata://posters/tmdb_{rk}_b", "provider": "tv.plex.agents.series", "selected": False},
                                    {"key": f"/library/metadata/{rk}/file?url=upload%3A%2F%2Fposters%2F{'-'.join(names) or 'x'}", "ratingKey": "upload://posters/x", "selected": upload},
                                ],
                            }
                        }
                    )
                if len(parts) == 3 and parts[:2] == ["library", "metadata"]:
                    ep = state.episode(parts[2])
                    if ep is None:
                        return self._send(404, b"not found", "text/plain")
                    fields = {"Field": [{"locked": True, "name": "thumb"}]} if parts[2] in state.locked else {}
                    return self._json({"MediaContainer": {"size": 1, "Metadata": [ep | fields]}})
                src = qs.get("url") if url.path == "/photo/:/transcode" else url.path
                if src in state.missing:
                    return self._send(404, b"not found", "text/plain")
                if src in state.cut_short:
                    self.send_response(200)
                    self.send_header("Content-Length", "50000")
                    self.end_headers()
                    self.wfile.write(jpeg(1)[:1000])
                    self.close_connection = True
                    return None
                if src in state.uploads:
                    return self._send(200, state.uploads[src], "image/jpeg")
                if url.path == "/photo/:/transcode" or url.path.startswith("/library/metadata/"):
                    seed = sum(map(ord, url.path + str(qs.get("url", ""))))
                    return self._send(200, jpeg(seed), "image/jpeg")
                return self._send(404, b"not found", "text/plain")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def episode(self, rating_key: str) -> dict | None:
        return next((e for e in self.episodes if e["ratingKey"] == rating_key), None)

    def drop_4k(self) -> None:
        """Someone deletes the 4K library."""
        self.section = {}
        self.shows = [s for s in self.shows if s["ratingKey"] != "300"]
        self.episodes = [e for e in self.episodes if e["grandparentRatingKey"] != "300"]

    def labels(self, rating_key: str) -> list[str]:
        return [t["tag"] for t in self.episode(rating_key).get("Label") or []]

    def set_labels(self, rating_key: str, names: list[str]) -> None:
        self.episode(rating_key)["Label"] = [{"tag": n} for n in names]

    def refresh_all_metadata(self) -> None:
        """Like Plex's "Refresh all metadata": unlocked thumbnails go back to the agent's."""
        for e in self.episodes:
            if e["ratingKey"] not in self.locked:
                e["thumb"] = self.agent_thumbs[e["ratingKey"]]

    def change_thumb(self, rating_key: str, image: bytes) -> None:
        """Another app (or a person in Plex) replaces the thumbnail."""
        self._n += 1
        path = f"/library/metadata/{rating_key}/thumb/{1900000000 + self._n}"
        self.uploads[path] = image
        self.episode(rating_key)["thumb"] = path

    def __enter__(self) -> FakePlex:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
