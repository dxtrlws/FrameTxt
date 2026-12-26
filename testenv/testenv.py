"""Sets up the test media servers and checks FrameTxt against them. Runs in the `tools` container, started by
servers.sh (README.md). Someone's own servers are in home.py.

    setup    make the sample videos, finish each server's first-run setup, add the TV library, wait for the scan
    tofa     claim the Tofa server: prints a link to approve in your browser, then adds the library and an API key
    check    send a card to each real server through FrameTxt, look at what the server shows, and put it back
    status   which servers are up, and their versions

`check` starts its own FrameTxt with an empty database for every server, so the one in your browser isn't touched.
"""

from __future__ import annotations

import io
import os
import random
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

sys.path.insert(0, "/app")

USER, PASSWORD = "frametxt", "frametxt-test"  # on every test server
MEDIA = Path("/media/TV")
SHOWS = {
    "Harbor Lights (2021)": [(1, 1, "The Long Pier"), (1, 2, "Riptide"), (2, 1, "Low Water")],
    "Copper Canyon (2019)": [(1, 1, "Dust"), (1, 2, "The Stranger at the Well")],
}
EPISODES = sum(len(v) for v in SHOWS.values())
URLS = {
    "jellyfin": "http://jellyfin:8096",
    "emby": "http://emby:8096",
    "plex": os.environ.get("PLEX_URL", "http://172.31.79.10:32400"),  # by IP: Plex refuses the name
    "tofa": "http://tofa:33333",
}
PLEX_TOKEN = "unclaimed-test"  # Plex isn't signed in, so any token does
CLIENT_ID = "frametxt-testenv"
PLEX_CLIENT_ID = os.environ.get("FRAMETXT_PLEX_CLIENT_ID", "").strip() or CLIENT_ID  # the one every test copy uses
TOFA_KEY_FILE = Path("/shared/tofa.key")  # made by the `tofa` command; TOFA_API_KEY in .env wins
TOFA_SIGN_IN = Path("/shared/tofa.sign-in")  # the owner's sign-in from the claim, only until the key is made


class Skip(Exception):
    pass


class Failed(Exception):
    pass


def until(what: str, fn, seconds: float = 90, every: float = 1.0):
    """Call `fn` until it gives something true. Errors on the way count as not yet."""
    end, last = time.monotonic() + seconds, None
    while time.monotonic() < end:
        try:
            got = fn()
            if got:
                return got
        except (requests.RequestException, ValueError, KeyError) as exc:
            last = exc
        except Exception as exc:
            if not hasattr(exc, "kind"):  # not a ServerError: e.g. Emby's 500 for a picture it is just removing
                raise
            last = exc
        time.sleep(every)
    raise Failed(f"waited {seconds:.0f} s for {what}" + (f" ({last})" if last else ""))


def ok(resp: requests.Response) -> requests.Response:
    if resp.status_code >= 400:
        raise Failed(f"{resp.request.method} {resp.url} answered {resp.status_code}: {resp.text[:300]}")
    return resp


# -- sample videos ---------------------------------------------------------------------------


def scene(rng: random.Random) -> Image.Image:
    """A made-up landscape with enough detail for FrameTxt to accept it as a still."""
    w, h = 1280, 720
    top, low = [tuple(rng.randint(a, b) for _ in range(3)) for a, b in ((20, 110), (120, 235))]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * y / h) for a, b in zip(top, low, strict=True)))
    x, y, r = rng.randint(200, 1000), rng.randint(90, 260), rng.randint(35, 80)
    d.ellipse([x - r, y - r, x + r, y + r], fill=(250, 236, 200))
    for layer in range(4):
        base, shade = 330 + layer * 95, 120 - layer * 26
        pts, y = [(0, h)], base
        for px in range(0, w + 20, 20):
            y = max(base - 90, min(base + 70, y + rng.randint(-22, 22)))
            pts.append((px, y))
        d.polygon([*pts, (w, h)], fill=(shade, shade + rng.randint(0, 25), shade + rng.randint(0, 35)))
    noise = Image.effect_noise((w, h), 28).convert("RGB")
    return Image.blend(img, noise, 0.08).filter(ImageFilter.SHARPEN)


def make_video(folder: str, season: int, number: int, title: str) -> None:
    show = folder.split(" (")[0]
    path = MEDIA / folder / f"Season {season:02d}" / f"{show} - S{season:02d}E{number:02d} - {title}.mkv"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(path.name)
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(6):
            scene(rng).save(f"{tmp}/{i}.png")
        part = Path(tmp) / "video.mkv"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-framerate", "1/20", "-i", f"{tmp}/%d.png", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
             "-shortest", "-r", "10", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-g", "20", "-c:a", "aac", str(part)],
            check=True, timeout=120,
        )
        copy = path.with_suffix(".part")
        copy.write_bytes(part.read_bytes())
        copy.rename(path)  # a server never sees half a file


def make_nfo(folder: str) -> None:
    """Titles for the made-up shows, which no online database knows (Jellyfin and Emby read these)."""
    show, year = folder[:-1].split(" (")
    (MEDIA / folder / "tvshow.nfo").write_text(f"<tvshow><title>{show}</title><year>{year}</year></tvshow>\n")
    for season, number, title in SHOWS[folder]:
        path = MEDIA / folder / f"Season {season:02d}" / f"{show} - S{season:02d}E{number:02d} - {title}.nfo"
        path.write_text(f"<episodedetails><title>{title}</title><season>{season}</season><episode>{number}</episode></episodedetails>\n")


def make_media() -> None:
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda a: make_video(*a), [(f, *e) for f, eps in SHOWS.items() for e in eps]))
    for folder in SHOWS:
        make_nfo(folder)


# -- first-run setup -------------------------------------------------------------------------


def client(kind: str):
    """FrameTxt's own client for a server, signed in: reads the libraries and the pictures."""
    from app.plex.client import PlexClient
    from app.servers import emby, jellyfin, tofa
    from app.servers.plex import PlexServerClient

    url = URLS[kind]
    if kind == "plex":
        return PlexServerClient(PlexClient(url, PLEX_TOKEN, PLEX_CLIENT_ID))
    if kind == "tofa":
        return tofa.TofaClient(url, tofa_key())
    module, cls = (jellyfin, jellyfin.JellyfinClient) if kind == "jellyfin" else (emby, emby.EmbyClient)
    return cls(url, module.sign_in_with_password(url, CLIENT_ID, USER, PASSWORD).token, CLIENT_ID)


def tofa_key() -> str:
    status = requests.get(f"{URLS['tofa']}/api/v1/auth/status", timeout=10).json()
    if not status.get("claimed"):
        raise Skip("not claimed yet: run `testenv/servers.sh claim-tofa` (README.md, Tofa)")
    if status.get("identity_recovery_required"):  # tofa.tv doesn't know it any more, and it may have lost its library
        raise Skip("it was removed from its tofa.tv account: `testenv/servers.sh forget-tofa`, then `claim-tofa` (README.md, Tofa)")
    key = os.environ.get("TOFA_API_KEY", "").strip() or (TOFA_KEY_FILE.read_text().strip() if TOFA_KEY_FILE.exists() else "")
    if not key:
        raise Skip(f"no API key: make one in Tofa and put TOFA_API_KEY=... in {os.environ.get('TESTENV_SHARED')}/.env (README.md, Tofa)")
    return key


def claim_tofa() -> int:
    """What Tofa's own setup page does: ask for a code, let the owner approve it at tofa.tv, collect the sign-in."""
    api = f"{URLS['tofa']}/api/v1"
    until("tofa to start", lambda: requests.get(f"{api}/auth/status", timeout=5).ok, 120)
    status = requests.get(f"{api}/auth/status", timeout=10).json()
    if status.get("claimed"):
        if TOFA_SIGN_IN.exists():  # claimed by an earlier run that didn't get as far as the key
            return finish_tofa(api, TOFA_SIGN_IN.read_text().strip())
        print("Tofa is claimed already. To claim it again: testenv/servers.sh forget-tofa first.")
        return 1
    session = requests.Session()  # the claim belongs to this session's cookie
    code = ok(session.post(f"{api}/cloud/claim", json={"server_name": "FrameTxt test"}, timeout=30)).json()["code"]
    print("Open this in your browser within 10 minutes and sign in with your tofa.tv account:\n\n"
          f"  {status['connect_url'].rstrip('/').replace('//api.', '//app.')}/setup?claim={code}&origin=http%3A%2F%2Flocalhost%3A13333\n", flush=True)

    def approved() -> dict | None:
        got = ok(session.get(f"{api}/cloud/claim/session", timeout=15)).json()
        if got["status"] == "error":
            raise Failed(got["message"])
        return got if got["status"] == "ready" else None

    try:
        token = until("you to approve it", approved, 590, 2)["access_token"]
    except Failed as exc:
        print(f"FAILED: {exc}")
        return 1
    save_private(TOFA_SIGN_IN, token)
    print("Claimed.", flush=True)
    return finish_tofa(api, token)


def save_private(path: Path, text: str) -> None:
    path.touch(0o600)
    path.write_text(text + "\n")


def finish_tofa(api: str, token: str) -> int:
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {token}"
    make_media()
    try:
        if not ok(session.get(f"{api}/libraries", timeout=30)).json():
            ok(session.post(f"{api}/libraries", params={"start_scan": "true"}, timeout=60,
                            json={"name": "TV", "media_type": "tv", "paths": [str(MEDIA)]}))
            print("Added the TV library.", flush=True)
        # "Metadata and artwork edits" in Tofa's settings: a read-only key that may change those
        key = ok(session.post(f"{api}/auth/api-keys", timeout=30,
                              json={"name": "FrameTxt test", "read_only": True, "can_edit_metadata": True})).json()["secret"]
    except Failed as exc:
        print(f"FAILED: {exc}\nRun the same command again to retry, or make the key in Tofa (README.md, Tofa).")
        return 1
    save_private(TOFA_KEY_FILE, key)
    TOFA_SIGN_IN.unlink(missing_ok=True)
    print("Made an API key and saved it in the shared folder.")
    return 0


def setup_jellyfin(url: str) -> None:
    def started() -> dict | None:
        """While it starts, a stand-in server answers first and then goes away for a moment."""
        info = requests.get(f"{url}/System/Info/Public", timeout=10).json()
        return info if "StartupWizardCompleted" in info else None

    if until("Jellyfin to finish starting", started)["StartupWizardCompleted"]:
        return
    until("Jellyfin's first-run setup", lambda: requests.get(f"{url}/Startup/User", timeout=10).status_code == 200)
    ok(requests.post(f"{url}/Startup/Configuration", timeout=30,
                     json={"ServerName": "Test Jellyfin", "UICulture": "en-US", "MetadataCountryCode": "US", "PreferredMetadataLanguage": "en"}))
    ok(requests.post(f"{url}/Startup/User", json={"Name": USER, "Password": PASSWORD}, timeout=30))
    ok(requests.post(f"{url}/Startup/RemoteAccess", json={"EnableRemoteAccess": True, "EnableAutomaticPortMapping": False}, timeout=30))
    ok(requests.post(f"{url}/Startup/Complete", timeout=30))


def setup_emby(url: str) -> None:
    if requests.get(f"{url}/Startup/User", timeout=10).status_code == 200:  # only before the first run is finished
        ok(requests.post(f"{url}/Startup/Configuration", json={"UICulture": "en-US"}, timeout=30))
        ok(requests.post(f"{url}/Startup/User", json={"Name": USER, "Password": PASSWORD}, timeout=30))
        ok(requests.post(f"{url}/Startup/Complete", timeout=30))
    from app.servers import emby

    try:
        emby.sign_in_with_password(url, CLIENT_ID, USER, PASSWORD)
    except emby.JellyfinError as exc:  # this Emby made the user without its password (maybe in an earlier run)
        if exc.kind != "unauthorized":
            raise
        signed = emby.sign_in_with_password(url, CLIENT_ID, USER, "")
        ok(requests.post(f"{url}/Users/{signed.user_id}/Password", json={"CurrentPw": "", "NewPw": PASSWORD},
                         headers={"X-Emby-Token": signed.token}, timeout=30))


def add_library(kind: str, server) -> None:
    if server.tv_libraries():
        return
    url = URLS[kind]
    if kind == "jellyfin":
        ok(server.session.post(f"{url}/Library/VirtualFolders", timeout=60, json={"LibraryOptions": {}},
                               params={"name": "TV", "collectionType": "tvshows", "paths": str(MEDIA), "refreshLibrary": "true"}))
    elif kind == "emby":
        ok(server.session.post(f"{url}/Library/VirtualFolders", timeout=60, json={
            "Name": "TV", "CollectionType": "tvshows", "RefreshLibrary": True, "Paths": [str(MEDIA)],
            "LibraryOptions": {"PathInfos": [{"Path": str(MEDIA)}]}}))
    elif kind == "plex":
        ok(server.plex.session.post(f"{url}/library/sections", timeout=60, params={
            "name": "TV", "type": "show", "agent": "tv.plex.agents.none", "scanner": "Plex TV Series", "language": "en-US", "location": str(MEDIA)}))
    else:
        raise Skip(f"add a TV library in Tofa for the folder {MEDIA}, then run setup again")


def scanning(kind: str, server) -> bool:
    """Whether Jellyfin or Emby is reading its libraries now."""
    tasks = server.session.get(f"{URLS[kind]}/ScheduledTasks", timeout=15).json()
    return any(task.get("Key") == "RefreshLibrary" and task.get("State") != "Idle" for task in tasks)


def scanned(server) -> int:
    return sum(1 for lib in server.tv_libraries() for _ in server.episodes(lib.key))


def setup_one(kind: str) -> str:
    url = URLS[kind]
    probe = {"plex": "/identity", "tofa": "/api/v1/auth/status"}.get(kind, "/System/Info/Public")
    until(f"{kind} to start", lambda: requests.get(url + probe, timeout=5).status_code == 200, 120)
    if kind == "jellyfin":
        setup_jellyfin(url)
    elif kind == "emby":
        setup_emby(url)
    server = until(f"{kind} to accept a sign-in", lambda: _signed_in(kind))
    add_library(kind, server)
    seen = 0

    def all_there() -> bool:
        nonlocal seen
        seen = scanned(server)
        if seen < EPISODES and kind in ("jellyfin", "emby") and not scanning(kind, server):
            # A library added during the scan a new server starts with is left out of it, and its own scan is dropped
            ok(server.session.post(f"{url}/Library/Refresh", timeout=30))
        return seen >= EPISODES

    try:
        until("the scan", all_there, 120)
    except Failed as exc:
        raise Failed(f"found {seen} of {EPISODES} episodes: {exc}") from exc
    settle(kind, server)
    made = plex_pictures(server) if kind == "plex" else 0
    return f"{server.identity().version}, {seen} episodes" + (f" ({made} without a picture from Plex got a sample one)" if made else "")


def settle(kind: str, server) -> None:
    """Wait until the server has stopped scanning and its pictures have been the same for 5 seconds: it lists the
    episodes before it has made their pictures, and a check that starts then sees the wrong original."""
    last, since = None, time.monotonic()

    def quiet() -> bool:
        nonlocal last, since
        if kind in ("jellyfin", "emby") and scanning(kind, server):
            since = time.monotonic()
        now = [(ep.remote_id, ep.thumb_ref) for lib in server.tv_libraries() for ep in server.episodes(lib.key)]
        if now != last:
            last, since = now, time.monotonic()
        return time.monotonic() - since >= 5

    until("the pictures to settle", quiet, 90)


def plex_pictures(server) -> int:
    """Plex makes its pictures from the video, but only once it has downloaded a decoder from plex.tv. When that
    didn't work it lists pictures that aren't there, so those episodes get one here."""
    eps = [ep.remote_id for lib in server.tv_libraries() for ep in server.episodes(lib.key)]

    def missing() -> list[str]:
        return [e for e in eps if shown(server, e) is None]

    try:
        until("Plex's pictures", lambda: not missing(), 15)
    except Failed:
        pass
    left = missing()
    for remote_id in left:
        out = io.BytesIO()
        scene(random.Random(f"plex {remote_id}")).save(out, "JPEG", quality=92)
        server.upload_thumb(remote_id, out.getvalue())
    return len(left)


def _signed_in(kind: str):
    from app.servers.base import ServerError

    try:
        server = client(kind)
        server.identity()
        server.tv_libraries()
        return server
    except ServerError as exc:
        raise ValueError(str(exc)) from exc


# -- checks ----------------------------------------------------------------------------------


class FrameTxt:
    """A FrameTxt with an empty database, spoken to over its API like the web page does."""

    def __init__(self, port: int, tmp: str) -> None:
        self.url, self.log = f"http://127.0.0.1:{port}/api", Path(tmp) / "server.log"
        self.session = requests.Session()
        self.session.headers["X-FrameTxt"] = "1"
        env = {**os.environ, "FRAMETXT_CONFIG": f"{tmp}/config", "FRAMETXT_ASSETS": f"{tmp}/assets", "FRAMETXT_MEDIA": "/media",
               "FRAMETXT_SYNC_HOURS": "0", "FRAMETXT_UPDATE_CHECK": "0"}
        with self.log.open("w") as out:
            self.proc = subprocess.Popen(
                ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
                cwd="/app", env=env, stdout=out, stderr=subprocess.STDOUT)

    def start(self) -> None:
        def up() -> bool:
            if self.proc.poll() is not None:
                raise Failed("FrameTxt stopped while starting (see its log)")
            return requests.get(f"{self.url}/health", timeout=3).ok

        until("FrameTxt to start", up, 60, 0.3)
        self.post("/auth/setup", {"username": USER, "password": "a-long-test-password-7"})

    def call(self, method: str, path: str, body=None, **kw):
        return ok(self.session.request(method, self.url + path, json=body, timeout=90, **kw))

    def get(self, path: str):
        return self.call("GET", path).json()

    def post(self, path: str, body=None):
        return self.call("POST", path, body if body is not None else {}).json()

    def connect(self, kind: str, extra: bool = False) -> None:
        body = {"base_url": URLS[kind], "extra": extra}
        if kind == "plex":
            self.post("/plex/manual", {**body, "token": PLEX_TOKEN})
        elif kind == "tofa":
            self.post("/servers/tofa/api-key", {**body, "api_key": tofa_key()})
        else:
            self.post(f"/servers/{kind}/password", {**body, "username": USER, "password": PASSWORD})

    def libraries_on(self) -> None:
        libs = self.get("/libraries")["libraries"]
        if not libs:
            raise Failed("FrameTxt found no TV library")
        self.call("PUT", "/libraries", {"libraries": [{"id": lib["id"], "enabled": True} for lib in libs]})

    def sync(self, seconds: float = 90) -> None:
        job = self.post("/sync")["job"]["id"]

        def done():
            now = self.get("/sync")["job"]
            return now if now["id"] >= job and now["status"] not in ("queued", "running") else None

        now = until("the sync", done, seconds, 0.5)
        if now["status"] != "succeeded":
            raise Failed(f"sync {now['status']}: {now['error']}")

        def checked() -> bool:  # the change check runs after the sync already counts as done
            log = self.log.read_text(errors="replace")
            if "Checking the cards on Plex failed" in log:
                raise Failed("FrameTxt's change check crashed")
            return f"Sync {now['id']}: checked " in log

        until("the change check", checked, 60, 0.3)

    def episodes(self) -> list[dict]:
        out = []
        for show in self.get("/shows")["shows"]:
            for season in self.get(f"/shows/{show['id']}")["seasons"]:
                out += [{**ep, "show": show["title"]} for ep in season["episodes"]]
        return out

    def card(self, card_id: int) -> dict:
        return self.get(f"/cards/{card_id}")

    def wait_card(self, card_id: int, *wanted: str) -> dict:
        def there():
            detail = self.card(card_id)
            if detail["last_error"]:
                raise Failed(f"the card's job failed: {detail['last_error']}")
            return detail if detail["card"]["status"] in wanted else None

        try:
            return until(f"the card to be {' / '.join(wanted)}", there, 90, 0.5)
        except Failed as exc:
            raise Failed(f"{exc} (it is {self.card(card_id)['card']['status']})") from exc

    def restore(self, card_id: int, seconds: float = 60) -> None:
        self.post(f"/cards/{card_id}/restore")

        def finished() -> bool:  # a card isn't `restorable` while it's being restored either
            card = self.card(card_id)["card"]
            return card["status"] not in ("applying", "restoring") and not card["restorable"]

        until("the restore to finish", finished, seconds, 0.5)

    def lay_out(self, episode_id: int) -> int:
        out = self.post(f"/episodes/{episode_id}/layout")
        self.wait_card(out["card_id"], "needs_review")
        return out["card_id"]

    def render(self, card_id: int) -> bytes:
        return self.call("GET", f"/cards/{card_id}/render").content

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait(20)


def difference(a: bytes, b: bytes) -> float:
    """How different two pictures look, 0 (the same) to 255."""
    one, two = (Image.open(io.BytesIO(x)).convert("RGB").resize((480, 270)) for x in (a, b))
    return sum(ImageStat.Stat(ImageChops.difference(one, two)).mean) / 3


SAME = 3.0  # JPEG and resizing on the server stay well under this


def looks_like(a: bytes | None, b: bytes) -> bool:
    return a is not None and difference(a, b) <= SAME


def shown(server, remote_id: str) -> bytes | None:
    from app.servers.base import ServerError

    ref = server.episode_thumb(remote_id)
    try:
        return server.image(ref).content if ref else None
    except ServerError as exc:
        if exc.kind == "not_found":  # Plex lists a picture before it has made one
            return None
        raise


def find(server, show: str, season: int, number: int) -> str:
    for lib in server.tv_libraries():
        titles = {s.remote_id: s.title for s in server.shows(lib.key)}
        for ep in server.episodes(lib.key):
            if titles.get(ep.show_remote_id, "").startswith(show) and (ep.season, ep.number) == (season, number):
                return ep.remote_id
    raise Failed(f"{show} S{season:02d}E{number:02d} isn't on {server.label}")


def expect_shows(server, remote_id: str, want: bytes | None, what: str) -> None:
    """The server shows `want` (None: no picture), given a few seconds to get there."""
    def right() -> bool:
        now = shown(server, remote_id)
        return now is None if want is None else looks_like(now, want)

    try:
        until("the picture", right, 15, 0.5)
        return
    except Failed:
        now = shown(server, remote_id)
    if want is None:
        if now is not None:
            raise Failed(f"{what}: there was no picture before, but {server.label} shows one now")
        return
    if now is None:
        raise Failed(f"{what}: {server.label} shows no picture")
    raise Failed(f"{what}: {server.label} shows a different picture (difference {difference(now, want):.1f})")


def pick(app: FrameTxt, show: str, season: int, number: int) -> dict:
    eps = app.episodes()
    if len(eps) < EPISODES:
        raise Failed(f"FrameTxt synced {len(eps)} of {EPISODES} episodes")
    return next(e for e in eps if e["show"].startswith(show) and (e["season"], e["number"]) == (season, number))


def check_one(kind: str, port: int, step) -> None:
    step("sign in")
    server = client(kind)
    remote = find(server, "Harbor Lights", 1, 2)
    before = shown(server, remote)
    out = io.BytesIO()
    scene(random.Random("someone else's picture")).save(out, "JPEG", quality=92)
    other = out.getvalue()
    with tempfile.TemporaryDirectory() as tmp:
        app = FrameTxt(port, tmp)
        try:
            step("start FrameTxt")
            app.start()
            step("connect")
            app.connect(kind)
            app.libraries_on()
            step("sync")
            app.sync()
            app.post("/settings/media/detect")
            step("lay out a card")
            ep = pick(app, "Harbor Lights", 1, 2)
            card = app.lay_out(ep["id"])
            render = app.render(card)
            app.post(f"/cards/{card}/approve")
            step("send")
            app.post(f"/cards/{card}/apply")
            try:
                app.wait_card(card, "applied")
                expect_shows(server, remote, render, "after sending")
                step("sync again, card still there")
                app.sync()
                app.wait_card(card, "applied")
                expect_shows(server, remote, render, "after another sync")
                step("notice a replaced picture")
                server.upload_thumb(remote, other)
                until("the server to show the other picture", lambda: looks_like(shown(server, remote), other), 20)
                app.sync()
                app.wait_card(card, "stale")
            except Exception:
                restore_after_failure(app, card)
                remove_other(kind, server, remote, other)
                raise
            step("restore")
            app.restore(card)
            if server.capabilities.removes_upload or (kind == "plex" and before is None):
                # Tofa, and Plex with no original: Restore only takes FrameTxt's own card away, the other app's stays
                expect_shows(server, remote, other, "after restoring")
                remove_other(kind, server, remote, other)
            expect_shows(server, remote, before, "after restoring")
        except Exception:
            keep_log(app, kind)
            raise
        finally:
            app.close()


def remove_other(kind: str, server, remote: str, other: bytes) -> None:
    """Take the check's own "other app" picture off the server again, if that's what it shows."""
    if not looks_like(shown(server, remote), other):
        return
    if server.capabilities.removes_upload:
        server.remove_upload(remote, server.episode_thumb(remote))
    elif kind == "plex":
        server.plex.session.delete(f"{URLS['plex']}/library/metadata/{remote}/thumb", timeout=15)


def check_together(kinds: list[str], port: int, step) -> None:
    """One main server and the rest as other servers: one send reaches them all, one restore puts them all back."""
    clients = {k: client(k) for k in kinds}
    remotes = {k: find(c, "Copper Canyon", 1, 1) for k, c in clients.items()}
    before = {k: shown(c, remotes[k]) for k, c in clients.items()}
    with tempfile.TemporaryDirectory() as tmp:
        app = FrameTxt(port, tmp)
        try:
            step("start FrameTxt")
            app.start()
            step(f"connect {kinds[0]}, add {', '.join(kinds[1:])}")
            app.connect(kinds[0])
            for kind in kinds[1:]:
                app.connect(kind, extra=True)
            app.libraries_on()
            step("sync")
            app.sync()
            until("the other servers to be read", lambda: all(s["last_sync_at"] for s in app.get("/servers")["extras"]), 60, 0.5)
            app.post("/settings/media/detect")
            step("lay out a card")
            card = app.lay_out(pick(app, "Copper Canyon", 1, 1)["id"])
            render = app.render(card)
            app.post(f"/cards/{card}/approve")
            step("send to all")
            app.post(f"/cards/{card}/apply")
            try:
                app.wait_card(card, "applied")
                for kind, c in clients.items():
                    until(f"{kind} to show the card", lambda c=c, kind=kind: looks_like(shown(c, remotes[kind]), render), 30)
            except Exception:
                restore_after_failure(app, card)
                raise
            step("restore all")
            app.restore(card)
            for kind, c in clients.items():
                expect_shows(c, remotes[kind], before[kind], "after restoring")
        except Exception:
            keep_log(app, "together")
            raise
        finally:
            app.close()


def restore_after_failure(app: FrameTxt, card: int) -> None:
    """After a failed check: leave the server as it was if possible. The check's own error is what gets reported."""
    try:
        until("the job before it", lambda: app.card(card)["card"]["status"] not in ("applying", "restoring"), 30, 0.5)
        app.restore(card, 30)
    except (Failed, requests.RequestException):
        pass


def keep_log(app: FrameTxt, name: str) -> None:
    logs = Path("/testenv/data/logs")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / f"{name}.log").write_bytes(app.log.read_bytes())


# -- running them ----------------------------------------------------------------------------


def running(kind: str) -> bool:
    """Whether the server's container is up: Docker only knows the names of the ones that are."""
    try:
        socket.gethostbyname(kind)
    except OSError:
        return False
    return True


class Step:
    last = "start"

    def __call__(self, what: str) -> None:
        self.last = what


def report(name: str, fn) -> str:
    """Runs one job and prints how it went: "ok", "skipped" or "failed"."""
    step, start = Step(), time.monotonic()
    try:
        note = fn(step) or ""
        result = "ok"
    except Skip as exc:
        result, note = "skipped", str(exc)
    except Exception as exc:  # any surprise is a failed check, and the others still run
        result, note = "failed", f"at \"{step.last}\": {exc if isinstance(exc, Failed) else repr(exc)}"
    print(f"{result.upper():8} {name:9} {time.monotonic() - start:4.0f} s  {note}\n", end="", flush=True)
    return result


def main() -> int:
    command, named = (sys.argv[1] if len(sys.argv) > 1 else "status"), sys.argv[2:]
    kinds = named or list(URLS)
    if command not in ("setup", "tofa", "check", "status") or any(k not in URLS for k in kinds):
        print(__doc__, f"\nServers: {', '.join(URLS)}")
        return 2
    if command == "tofa":
        return claim_tofa()
    if command == "setup":
        make_media()
        jobs = {k: (lambda step, k=k: setup_one(k)) for k in kinds}
    elif command == "check":
        jobs = {k: (lambda step, k=k, port=8800 + i: check_one(k, port, step)) for i, k in enumerate(kinds)}
    else:
        jobs = {k: (lambda step, k=k: f"{client(k).identity().version}, {scanned(client(k))} episodes") for k in kinds}

    def job(kind: str, step) -> str | None:
        if not running(kind):
            # One asked for by name has to be there; without names it's every server that is.
            raise (Failed if named else Skip)(f"not running: testenv/servers.sh up {kind}")
        return jobs[kind](step)

    with ThreadPoolExecutor(len(jobs)) as pool:
        results = dict(zip(jobs, pool.map(lambda k: report(k, lambda step: job(k, step)), jobs), strict=True))
    if command == "check":
        up = [k for k, r in results.items() if r != "skipped"]
        if len(up) > 1:
            results["together"] = report("together", lambda step: check_together(up, 8810, step))
    if "ok" not in results.values():
        return 1  # nothing was tried, so nothing passed
    return 1 if "failed" in results.values() else 0


if __name__ == "__main__":
    sys.exit(main())
