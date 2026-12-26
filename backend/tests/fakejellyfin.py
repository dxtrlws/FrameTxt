"""A tiny fake Jellyfin server for tests (runs on a random local port).

The same two shows as fakeplex.py. Keeps uploaded pictures (base64 bodies, like Jellyfin), gives each
picture a new tag when it changes, and can simulate a metadata refresh that replaces existing images
and another app changing a picture. `TOKEN` is an API key. Signing in gives a token of its own, and signs out the last
one with the same DeviceId (checked on Jellyfin 12.4; Emby 4.10 keeps both).

`FakeJellyfin(emby=True)` is a fake Emby (same API, checked against Emby 4.10): no ProductName in
/System/Info/Public, no Quick Connect, picture tags with an underscore, and `read_only_media` makes picture
changes fail with a 500 as Emby does when it can't replace a picture file next to the video."""

from __future__ import annotations

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from fakeplex import jpeg

TOKEN = "jelly-token"
SERVER_ID = "f00dfeed00000000000000000000beef"
LIBRARY_ID = "0000000000000000000000000000a001"
USERS = {"admin": ("secret", True), "kid": ("secret", False)}  # username -> (password, administrator)


def gid(n: int) -> str:
    return f"{n:032x}"


SHOW_A, SHOW_B = gid(100), gid(200)

SHOWS = [
    {
        "Id": SHOW_A, "Name": "Harbor Lights", "SortName": "Harbor Lights", "ProductionYear": 2021, "Genres": ["Drama"],
        "ProviderIds": {"Tmdb": "5001", "Tvdb": "7001", "Imdb": "tt0000001"}, "ImageTags": {"Primary": "p100"},
    },
    {
        "Id": SHOW_B, "Name": "The Quiet Year", "SortName": "Quiet Year", "ProductionYear": 2014, "Genres": [],
        "ProviderIds": {"Tvdb": "7002"}, "ImageTags": {"Primary": "p200"},
    },
]


def _episodes() -> list[dict]:
    eps = []
    for n in range(1, 4):
        eps.append(
            {
                "Id": gid(100 + n), "SeriesId": SHOW_A, "ParentIndexNumber": 1, "IndexNumber": n,
                "Name": ["Low Tide", "Driftwood", "Episode 3"][n - 1], "PremiereDate": f"2021-01-0{n}T00:00:00.0000000Z",
                "Path": f"/data/tv/Harbor Lights/Season 01/Harbor Lights - S01E0{n}.mkv", "RunTimeTicks": 26_000_000_000,
                "ImageTags": {"Primary": f"agent{n}"}, "Tags": [],
            }
        )
    for season in (0, 1, 2):
        for n in range(1, 3):
            eps.append(
                {
                    "Id": gid(200 + season * 10 + n), "SeriesId": SHOW_B, "ParentIndexNumber": season, "IndexNumber": n,
                    "Name": "TBA" if (season, n) == (2, 2) else f"Fallow {season}-{n}",
                    "ImageTags": {"Primary": f"agent{season}{n}"}, "Tags": [],
                }
            )
    # One with no picture at all (Restore must take FrameTxt's card off again).
    eps.append({"Id": gid(299), "SeriesId": SHOW_B, "ParentIndexNumber": 3, "IndexNumber": 1, "Name": "Bare", "ImageTags": {}})
    return eps


class FakeJellyfin:
    def __init__(self, emby: bool = False) -> None:
        self.emby = emby
        self.read_only_media = False
        self.name = "Fake Emby" if emby else "Fake Jellyfin"
        self.shows = [dict(s) for s in SHOWS]
        self.episodes = _episodes()
        self.requests: list[str] = []
        self.pictures: dict[str, bytes] = {}  # item id -> picture bytes set through the API
        self.agent_tags = {e["Id"]: (e.get("ImageTags") or {}).get("Primary") for e in self.episodes}
        self.quick_connect = {"enabled": True, "approved": False}
        self.signed_in: dict[str, str] = {}  # token -> the DeviceId it was given to
        self._n = 0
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

            def _json(self, payload) -> None:
                self._send(200, json.dumps(payload).encode())

            def _authed(self) -> bool:
                token = re.search(r'Token="([^"]*)"', self.headers.get("Authorization") or "")
                if token is None or token[1] not in (TOKEN, *state.signed_in):
                    self._send(401, b"Unauthorized", "text/plain")
                    return False
                return True

            def _device(self) -> str:
                return re.search(r'DeviceId="([^"]*)"', self.headers.get("Authorization") or "")[1]

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _route(self, method: str):
                url = urlparse(self.path)
                qs = {k: v[0] for k, v in parse_qs(url.query).items()}
                path = url.path
                state.requests.append(f"{method} {self.path}")
                # -- signing in (no token) --
                if method == "GET" and path == "/System/Info/Public":
                    return self._json(state._info())
                if method == "POST" and path == "/Users/AuthenticateByName":
                    body = json.loads(self._body() or b"{}")
                    user = USERS.get(body.get("Username"))
                    if user is None or user[0] != body.get("Pw"):
                        return self._send(401, b"Error processing request.", "text/plain")
                    return self._json(state._sign_in(body["Username"], user[1], self._device()))
                if state.emby and path.startswith("/QuickConnect"):
                    return self._send(404, b"not found", "text/plain")
                if method == "GET" and path == "/QuickConnect/Enabled":
                    return self._json(state.quick_connect["enabled"])
                if method == "POST" and path == "/QuickConnect/Initiate":
                    return self._json({"Secret": "qc-secret", "Code": "123456", "Authenticated": False})
                if method == "GET" and path == "/QuickConnect/Connect":
                    return self._json({"Secret": qs.get("secret"), "Authenticated": state.quick_connect["approved"]})
                if method == "POST" and path == "/Users/AuthenticateWithQuickConnect":
                    if not state.quick_connect["approved"]:
                        return self._send(401, b"Unauthorized", "text/plain")
                    return self._json(state._sign_in("admin", True, self._device()))
                if not self._authed():
                    return None
                # -- signed in --
                if method == "POST" and path == "/Sessions/Logout":
                    state.signed_in.pop(re.search(r'Token="([^"]*)"', self.headers["Authorization"])[1], None)
                    return self._send(204)
                if method == "GET" and path == "/System/Info":
                    return self._json(state._info())
                if method == "GET" and path == "/Library/VirtualFolders":
                    return self._json([
                        {"Name": "Shows", "ItemId": LIBRARY_ID, "CollectionType": "tvshows"},
                        {"Name": "Films", "ItemId": gid(0xA002), "CollectionType": "movies"},
                    ])
                if method == "GET" and path == "/Items":
                    if "Ids" in qs:
                        items = [state.item(i) for i in qs["Ids"].split(",") if state.item(i)]
                    elif qs.get("ParentId") == LIBRARY_ID:
                        items = state.shows if qs.get("IncludeItemTypes") == "Series" else state.episodes
                    else:
                        items = []
                    start, limit = int(qs.get("StartIndex", 0)), int(qs.get("Limit", 100))
                    return self._json({"Items": items[start : start + limit], "TotalRecordCount": len(items), "StartIndex": start})
                m = re.fullmatch(r"/Shows/(\w+)/Seasons", path)
                if method == "GET" and m:
                    seasons = sorted({e["ParentIndexNumber"] for e in state.episodes if e["SeriesId"] == m.group(1)})
                    return self._json({"Items": [{"Id": gid(900 + s), "IndexNumber": s, "ImageTags": {"Primary": f"season{s}"}} for s in seasons]})
                m = re.fullmatch(r"/Items/(\w+)/Images/Primary", path)
                if m:
                    item = state.item(m.group(1))
                    if item is None:
                        return self._send(404)
                    if method == "GET":
                        tag = (item.get("ImageTags") or {}).get("Primary")
                        if not tag:
                            return self._send(404)
                        return self._send(200, state.pictures.get(item["Id"]) or jpeg(sum(map(ord, item["Id"] + tag))), "image/jpeg")
                    if method in ("POST", "DELETE") and state.read_only_media:
                        return self._send(500, b"Error processing request.", "text/plain")
                    if method == "POST":
                        if self.headers.get("Content-Type") != "image/jpeg":
                            return self._send(400)
                        state.set_picture(item["Id"], base64.b64decode(self._body()))
                        return self._send(204)
                    if method == "DELETE":
                        item["ImageTags"] = {}
                        state.pictures.pop(item["Id"], None)
                        return self._send(204)
                return self._send(404, b"not found", "text/plain")

            def do_GET(self):  # noqa: N802
                self._route("GET")

            def do_POST(self):  # noqa: N802
                self._route("POST")

            def do_DELETE(self):  # noqa: N802
                self._route("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _info(self) -> dict:
        if self.emby:
            return {"ServerName": self.name, "Version": "4.10.2.0", "Id": SERVER_ID, "LocalAddresses": []}
        return {"ServerName": self.name, "Version": "10.10.7", "Id": SERVER_ID, "ProductName": "Jellyfin Server"}

    def _sign_in(self, username: str, admin: bool, device: str) -> dict:
        if not self.emby:
            self.signed_in = {token: d for token, d in self.signed_in.items() if d != device}
        self._n += 1
        token = f"signed-in-{self._n}"
        self.signed_in[token] = device
        return {"AccessToken": token, "ServerId": SERVER_ID, "User": {"Id": gid(1), "Name": username, "Policy": {"IsAdministrator": admin}}}

    def item(self, item_id: str) -> dict | None:
        return next((i for i in self.shows + self.episodes if i["Id"] == item_id), None)

    def set_picture(self, item_id: str, image: bytes) -> None:
        self._n += 1
        self.pictures[item_id] = image
        self.item(item_id)["ImageTags"] = {"Primary": f"up{self._n}_63931" if self.emby else f"up{self._n}"}

    def refresh_replacing_images(self) -> None:
        """Like "Refresh metadata" with "Replace existing images": pictures go back to the agent's."""
        for e in self.episodes:
            self.pictures.pop(e["Id"], None)
            tag = self.agent_tags[e["Id"]]
            e["ImageTags"] = {"Primary": tag} if tag else {}

    def change_picture(self, item_id: str, image: bytes) -> None:
        """Another app (or a person in Jellyfin) replaces the picture."""
        self.set_picture(item_id, image)

    def __enter__(self) -> FakeJellyfin:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
