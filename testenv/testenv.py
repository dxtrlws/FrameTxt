"""Sets up the test media servers and checks FrameTxt against them. Runs in the `tools` container, started by
servers.sh (README.md). The checks with AURA are in artists.py, and someone's own servers in home.py.

    setup    make the sample videos, finish each server's first-run setup, add the libraries it hasn't got, wait for the scan
    aura     wait for the AURA to try by hand, once `setup` has written its settings
    tofa     claim the Tofa server: prints a link to approve in your browser, then adds the libraries and an API key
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
FRAMETXT_PASSWORD = "a-long-test-password-7"  # in the FrameTxt a check starts
MEDIA = Path("/media")
TV, TV_4K, TV_AURA = "TV", "TV 4K", "TV AURA"
SHOWS = {
    "Harbor Lights (2021)": [(1, 1, "The Long Pier"), (1, 2, "Riptide"), (2, 1, "Low Water")],
    "Copper Canyon (2019)": [(1, 1, "Dust"), (1, 2, "The Stranger at the Well")],
}
# Each library's shows, in the folder with its name. TV 4K has a show that's in TV too, to try mapping libraries between
# servers with. TV AURA has a real show, as AURA only knows those, and only artists.py uses it. The other checks only use TV.
LIBRARIES = {
    TV: SHOWS,
    TV_4K: {"Copper Canyon (2019)": SHOWS["Copper Canyon (2019)"]},
    TV_AURA: {"Matlock (2024)": [(1, 1, "Pilot"), (1, 2, "Rome in a Day"), (1, 9, "Friends"), (1, 10, "Crash Helmets On"), (1, 11, "A Traitor in Thine Own House")]},
}
TMDB_IDS = {"Matlock (2024)": 226174}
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


def show_name(folder: str) -> str:
    return folder.split(" (")[0]


def video_path(library: str, folder: str, season: int, number: int, title: str) -> Path:
    show, version = show_name(folder), " [2160p]" if library == TV_4K else ""  # only in the name: they're as small as the others
    return MEDIA / library / folder / f"Season {season:02d}" / f"{show} - S{season:02d}E{number:02d} - {title}{version}.mkv"


def make_video(library: str, folder: str, season: int, number: int, title: str) -> None:
    path = video_path(library, folder, season, number, title)
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(path.name)  # so the 4K copy has other pictures than the one in TV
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


def make_nfo(library: str, folder: str) -> None:
    """Titles for the made-up shows, which no online database knows, and the real one's id (Jellyfin and Emby read these)."""
    show, year = folder[:-1].split(" (")
    (MEDIA / library / folder / "tvshow.nfo").write_text(
        f"<tvshow><title>{show}</title><year>{year}</year>"
        + (f'<uniqueid type="tmdb" default="true">{tmdb}</uniqueid><tmdbid>{tmdb}</tmdbid>' if (tmdb := TMDB_IDS.get(folder)) else "") + "</tvshow>\n")
    for season, number, title in LIBRARIES[library][folder]:
        path = video_path(library, folder, season, number, title).with_suffix(".nfo")
        path.write_text(f"<episodedetails><title>{title}</title><season>{season}</season><episode>{number}</episode></episodedetails>\n")


def make_media() -> None:
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda a: make_video(*a), [(lib, f, *e) for lib, shows in LIBRARIES.items() for f, eps in shows.items() for e in eps]))
    for library, shows in LIBRARIES.items():
        for folder in shows:
            make_nfo(library, folder)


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
        for name in missing([lib["name"] for lib in ok(session.get(f"{api}/libraries", timeout=30)).json()]):
            ok(add_to_tofa(session, api, name))
            print(f"Added the {name} library.", flush=True)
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


def which(title: str) -> str:
    """Which of LIBRARIES a library with this title is. Any other name counts as TV: someone may have added that one by hand."""
    return title if title in LIBRARIES else TV


def missing(titles: list[str]) -> list[str]:
    """The libraries a server with these hasn't got."""
    there = {which(title) for title in titles}
    return [name for name in LIBRARIES if name not in there]


def add_to_tofa(session: requests.Session, api: str, name: str) -> requests.Response:
    return session.post(f"{api}/libraries", params={"start_scan": "true"}, timeout=60,
                        json={"name": name, "media_type": "tv", "paths": [str(MEDIA / name)]})


def add_library(kind: str, server, name: str) -> bool:
    """False if it has to be added by hand: the key `finish_tofa` makes may only change artwork."""
    url, folder = URLS[kind], str(MEDIA / name)
    if kind == "jellyfin":
        ok(server.session.post(f"{url}/Library/VirtualFolders", timeout=60, json={"LibraryOptions": {}},
                               params={"name": name, "collectionType": "tvshows", "paths": folder, "refreshLibrary": "true"}))
    elif kind == "emby":
        ok(server.session.post(f"{url}/Library/VirtualFolders", timeout=60, json={
            "Name": name, "CollectionType": "tvshows", "RefreshLibrary": True, "Paths": [folder],
            "LibraryOptions": {"PathInfos": [{"Path": folder}]}}))
    elif kind == "plex":
        ok(server.plex.session.post(f"{url}/library/sections", timeout=60, params={
            "name": name, "type": "show", "scanner": "Plex TV Series", "language": "en-US", "location": folder,
            "agent": "tv.plex.agents.series" if name == TV_AURA else "tv.plex.agents.none"}))  # only the real show can be looked up
    else:
        resp = add_to_tofa(server.session, f"{url}/api/v1", name)
        if resp.status_code == 403:
            return False
        ok(resp)
    return True


def by_hand(names: list[str]) -> str:
    return "This API key can't add libraries. In Tofa, go to Settings → Libraries → Add library and add: " + "; ".join(
        f'name "{name}", type "TV Shows", folder "{MEDIA / name}"' for name in names)


def retryable(resp: requests.Response) -> requests.Response:
    """Like `ok`, for what `until` may try again: an error here is a RequestException, not Failed."""
    resp.raise_for_status()
    return resp


def scanning(kind: str, server) -> bool:
    """Whether the server is reading its libraries now."""
    url = URLS[kind]
    if kind == "plex":
        sections = retryable(server.plex.session.get(f"{url}/library/sections", timeout=15)).json()["MediaContainer"].get("Directory") or []
        return any(section.get("refreshing") for section in sections)
    if kind == "tofa":
        states = [retryable(server.session.get(f"{url}/api/v1/libraries/{lib.key}/scan/status", timeout=15)).json() for lib in server.tv_libraries()]
        return any(state.get("queued") or state["phase"] not in ("idle", "completed", "failed", "cancelled") for state in states)
    tasks = retryable(server.session.get(f"{url}/ScheduledTasks", timeout=15)).json()
    return any(task.get("Key") == "RefreshLibrary" and task.get("State") != "Idle" for task in tasks)


def start_scan(kind: str, server) -> bool:
    """False if it has to be done by hand: the key `finish_tofa` makes may only change artwork."""
    url = URLS[kind]
    if kind == "plex":
        for lib in server.tv_libraries():
            retryable(server.plex.session.get(f"{url}/library/sections/{lib.key}/refresh", timeout=30))
    elif kind == "tofa":
        for lib in server.tv_libraries():
            resp = server.session.post(f"{url}/api/v1/libraries/{lib.key}/scan", timeout=30)
            if resp.status_code == 403:
                return False
            retryable(resp)
    else:
        retryable(server.session.post(f"{url}/Library/Refresh", timeout=30))
    return True


def samples(listed) -> dict:
    """The sample episodes among `listed` (show title, season, episode, anything), by show, season and episode. The media folder
    has other shows too, so only these count."""
    names = {title: show_name(folder) for shows in LIBRARIES.values() for folder in shows for title in (folder, show_name(folder))}  # with the year or without
    out: dict = {}
    for title, season, number, item in listed:
        if title in names:
            out.setdefault((names[title], season, number), item)
    return out


def on_server(server, library: str) -> dict:
    """The sample episodes the server lists in one of LIBRARIES, and its ids for them."""
    listed = []
    for lib in server.tv_libraries():
        if which(lib.title) == library:
            titles = {show.remote_id: show.title for show in server.shows(lib.key)}
            listed += [(titles.get(ep.show_remote_id), ep.season, ep.number, ep.remote_id) for ep in server.episodes(lib.key)]
    return samples(listed)


def missing_samples(library: str, found: dict) -> list[str]:
    """The library's sample episodes that aren't among `found`, to name in a message."""
    wanted = [(show_name(folder), season, number) for folder, eps in LIBRARIES[library].items() for season, number, _title in eps]
    return [f"{show} S{season:02d}E{number:02d} in {library}" for show, season, number in wanted if (show, season, number) not in found]


def wait_for_samples(kind: str, server, libraries: list[str]) -> None:
    """Until the server lists every sample episode of these libraries and isn't scanning. It's told to scan while one is
    missing: it doesn't always notice by itself that a file was added."""
    absent: list[str] | None = None  # None: not read yet, so nothing is known to be missing
    may_scan = True

    def all_there() -> bool:
        nonlocal absent, may_scan
        busy = scanning(kind, server)  # before reading: a scan from before the files were made can still take episodes out of the list
        absent = [name for library in libraries for name in missing_samples(library, on_server(server, library))]
        if absent and may_scan and not busy:
            # Again after each scan: one that was running already may have passed the folder before the file was there, and
            # a library added during the scan a new server starts with is left out of it
            may_scan = start_scan(kind, server)
        return not absent and not busy

    try:
        until("the scan", all_there, 120)
    except Failed as exc:
        if not absent:  # never read, or all there but still scanning
            raise
        advice = "" if may_scan else (". This API key can't start a scan. In Tofa, go to Settings → Libraries and choose Scan now, "
                                      "then run `testenv/servers.sh up tofa` again")
        raise Failed(f"missing {', '.join(absent)}: {exc}{advice}") from exc


def scanned(server) -> dict[str, int]:
    """How many episodes the server has in each library."""
    return {lib.title: sum(1 for _ in server.episodes(lib.key)) for lib in server.tv_libraries()}


def counted(seen: dict[str, int]) -> str:
    return ", ".join(f"{count} episodes in {title}" for title, count in seen.items()) or "no TV library"


def setup_one(kind: str) -> str:
    url = URLS[kind]
    probe = {"plex": "/identity", "tofa": "/api/v1/auth/status"}.get(kind, "/System/Info/Public")
    until(f"{kind} to start", lambda: requests.get(url + probe, timeout=5).status_code == 200, 120)
    if kind == "jellyfin":
        setup_jellyfin(url)
    elif kind == "emby":
        setup_emby(url)
    server = until(f"{kind} to accept a sign-in", lambda: _signed_in(kind))
    not_added = [name for name in missing([lib.title for lib in server.tv_libraries()]) if not add_library(kind, server, name)]
    if TV in not_added:
        raise Skip(f"{by_hand(not_added)}. Then run `testenv/servers.sh up tofa` again")
    waited_for = [name for name in LIBRARIES if name not in not_added]
    wait_for_samples(kind, server, waited_for)
    settle(kind, server)
    made = plex_pictures(server) if kind == "plex" else 0
    return (f"{server.identity().version}, every sample episode in {' and '.join(waited_for)} is there, {counted(scanned(server))}" + (f" ({made} without a picture from Plex got a sample one)" if made else "")
            + (f"\n         {by_hand(not_added)}. The checks work without {'it' if len(not_added) == 1 else 'them'}." if not_added else ""))


def settle(kind: str, server) -> None:
    """Wait until the server has stopped scanning and its pictures have been the same for 5 seconds: it lists the
    episodes before it has made their pictures, and a check that starts then sees the wrong original."""
    last, since = None, time.monotonic()

    def quiet() -> bool:
        nonlocal last, since
        if scanning(kind, server):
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
        self.post("/auth/setup", {"username": USER, "password": FRAMETXT_PASSWORD})

    def call(self, method: str, path: str, body=None, **kw):
        return ok(self.session.request(method, self.url + path, json=body, timeout=90, **kw))

    def get(self, path: str):
        return self.call("GET", path).json()

    def post(self, path: str, body=None):
        return self.call("POST", path, body if body is not None else {}).json()

    def connect(self, kind: str, extra: bool = False) -> None:
        body = {"base_url": URLS[kind], "extra": extra}
        if kind == "plex":
            got = self.post("/plex/manual", {**body, "token": PLEX_TOKEN})
        elif kind == "tofa":
            got = self.post("/servers/tofa/api-key", {**body, "api_key": tofa_key()})
        else:
            got = self.post(f"/servers/{kind}/password", {**body, "username": USER, "password": PASSWORD})
        if extra:
            self.post(f"/servers/adding/{got['adding']}", {})

    def libraries_on(self, *wanted: str) -> None:
        """Only these of LIBRARIES, or only TV, so every card a check makes is for the copy in it."""
        wanted = wanted or (TV,)
        libs = self.get("/libraries")["libraries"]
        if absent := set(wanted) - {which(lib["title"]) for lib in libs}:
            raise Failed(f"FrameTxt found no {' or '.join(sorted(absent))} library")
        self.call("PUT", "/libraries", {"libraries": [{"id": lib["id"], "enabled": which(lib["title"]) in wanted} for lib in libs]})

    def others(self) -> list[dict]:
        return self.get("/servers")["extras"]

    def looks_right(self) -> None:
        """The other servers' library mappings are as they should be."""
        for server in self.others():
            self.call("PUT", f"/servers/{server['id']}", {"checked": True})

    def make_main(self, kind: str) -> dict:
        path = f"/servers/{next(s['id'] for s in self.others() if s['kind'] == kind)}/main"
        plan = self.post(f"{path}/preview")
        agreed = {k: plan[k] for k in ("added_at", "digest")}
        self.post(path, {"password": FRAMETXT_PASSWORD, "agreed": agreed})
        self.sync()
        until("the other servers to be read", lambda: all(s["last_sync_at"] for s in self.others()), 60, 0.5)
        return plan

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
                out += [{**ep, "show": show["title"], "library": show["library_title"]} for ep in season["episodes"]]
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
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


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


def find(server, show: str, season: int, number: int, library: str = TV) -> str:
    remote_id = on_server(server, library).get((show, season, number))
    if remote_id is None:
        raise Failed(f"{show} S{season:02d}E{number:02d} isn't in {library} on {server.label}")
    return remote_id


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


def in_frametxt(app: FrameTxt, library: str) -> dict:
    """The sample episodes FrameTxt has from one of LIBRARIES."""
    return samples((ep["show"], ep["season"], ep["number"], ep) for ep in app.episodes() if which(ep["library"]) == library)


def pick(app: FrameTxt, show: str, season: int, number: int) -> dict:
    found = in_frametxt(app, TV)
    if absent := missing_samples(TV, found):
        raise Failed(f"FrameTxt didn't sync {', '.join(absent)}")
    return found[show, season, number]


def check_one(kind: str, port: int, step) -> None:
    step("sign in")
    server = client(kind)
    remote = find(server, "Harbor Lights", 1, 2)
    before = shown(server, remote)
    # On Tofa, Restore brings an upload back, such as a card sent by hand, and otherwise only takes FrameTxt's card away
    upload = before if server.capabilities.removes_upload and any(c["uploaded"] and c["selected"] for c in server.thumb_choices(remote)) else None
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
                others = server.episode_thumb(remote)
                app.sync()
                app.wait_card(card, "stale")
            except Exception:
                restore_after_failure(app, card)
                remove_other(kind, server, remote, other, upload)
                raise
            step("restore")
            app.restore(card)
            if upload is not None:
                server.remove_upload(remote, others)
            elif server.capabilities.removes_upload or (kind == "plex" and before is None):
                # Tofa, and Plex with no original: Restore only takes FrameTxt's own card away, the other app's stays
                expect_shows(server, remote, other, "after restoring")
                remove_other(kind, server, remote, other, upload)
            expect_shows(server, remote, before, "after restoring")
        except Exception:
            keep_log(app, kind)
            raise
        finally:
            app.close()


def remove_other(kind: str, server, remote: str, other: bytes, upload: bytes | None) -> None:
    """Take the check's own "other app" picture off the server again, if that's what it shows. `upload`: what was uploaded there before."""
    if not looks_like(shown(server, remote), other):
        return
    if server.capabilities.removes_upload:
        server.remove_upload(remote, server.episode_thumb(remote))
        if upload is not None and not looks_like(shown(server, remote), upload):
            server.upload_thumb(remote, upload)
    elif kind == "plex":
        server.plex.session.delete(f"{URLS['plex']}/library/metadata/{remote}/thumb", timeout=15)


def check_together(kinds: list[str], port: int, step) -> None:
    """One main server and the rest as other servers: one send reaches them all, one restore puts them all back.

    With a show that's only in TV, so each server has one picture to put back."""
    clients = {k: client(k) for k in kinds}
    remotes = {k: find(c, "Harbor Lights", 1, 1) for k, c in clients.items()}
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
            card = app.lay_out(pick(app, "Harbor Lights", 1, 1)["id"])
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


def check_swap(kinds: list[str], port: int, step) -> str:
    """Maps TV to TV and TV 4K to TV 4K on the other servers, so a show that's in both gets the card of its own library, then
    makes each server the main one in turn. No picture may change by that, and every card is still sent. Then restores all."""
    clients = {k: client(k) for k in kinds}
    has_4k = [k for k, c in clients.items() if any(lib.title == TV_4K for lib in c.tv_libraries())]
    if len(has_4k) < 2:
        raise Skip(f"it needs two servers with {TV_4K}")
    items = {(k, lib): find(c, "Copper Canyon", 1, 1, lib) for k, c in clients.items() for lib in (TV, TV_4K) if lib == TV or k in has_4k}
    before = {(k, lib): shown(clients[k], remote) for (k, lib), remote in items.items()}
    first, *rest = has_4k
    with tempfile.TemporaryDirectory() as tmp:
        app = FrameTxt(port, tmp)
        cards: list[int] = []
        try:
            step("start FrameTxt")
            app.start()
            step(f"connect {first} and add the rest")
            app.connect(first)
            app.libraries_on(TV, TV_4K)
            app.sync()
            for kind in kinds:
                if kind != first:
                    app.connect(kind, extra=True)
            step("map the libraries")
            main = {which(lib["title"]): lib["id"] for lib in app.get("/servers")["main"]["libraries"]}
            for server in app.others():
                chosen = [{"id": lib["id"], "enabled": which(lib["title"]) != TV_AURA, "source_id": main.get(which(lib["title"]))} for lib in server["libraries"]]
                app.call("PUT", f"/servers/{server['id']}", {"libraries": chosen})
            app.sync()
            until("the other servers to be read", lambda: all(s["last_sync_at"] for s in app.others()), 60, 0.5)
            app.post("/settings/media/detect")

            # Each copy's video has its own scenes. What the servers show can be one card on both, sent by hand.
            app.call("PUT", "/settings/stills", {"prefer": "frame", "use_plex": False})
            step("lay out both cards")
            card_of = {}
            for library in (TV, TV_4K):
                if ep := in_frametxt(app, library).get(("Copper Canyon", 1, 1)):
                    card_of[library] = app.lay_out(ep["id"])
                    cards.append(card_of[library])
            if len(card_of) != 2:
                raise Failed(f"expected a card in each library, got {sorted(card_of)}")
            renders = {lib: app.render(card) for lib, card in card_of.items()}
            if looks_like(renders[TV], renders[TV_4K]):
                raise Failed("the two cards look the same, so this can't tell them apart")

            def all_right(what: str) -> None:
                for (kind, lib), remote in items.items():
                    until(f"{kind} to show its card in {lib} {what}", lambda k=kind, r=remote, w=renders[lib]: looks_like(shown(clients[k], r), w), 30)
                states = [e["status"] for e in app.episodes() if e["card_id"]]
                if states != ["applied", "applied"]:
                    raise Failed(f"{what} the cards are {states}")

            step("send both")
            for card in cards:
                app.post(f"/cards/{card}/approve")
                app.post(f"/cards/{card}/apply")
            for card in cards:
                app.wait_card(card, "applied")
            all_right("after sending")
            for kind in rest:
                step(f"make {kind} the main server")
                plan = app.make_main(kind)
                if (plan["kept"], plan["there"], plan["to_send"], plan["deleted"]) != (2, 2, 0, 0):
                    raise Failed(f"it said {plan}")
                all_right("after the swap")
                left = {i["id"]: i["done"] for i in app.get("/servers")["finish"]["items"]}
                if left != {"media": True, "mappings": False} or not all(s["held"] for s in app.others()):
                    raise Failed(f"what's left to do is {left}")
                app.looks_right()
                if app.get("/servers")["finish"]:
                    raise Failed("something is still left to do")
                app.sync()
                all_right("after checking the mappings")
            step("restore both")
            for card in {e["card_id"] for e in app.episodes() if e["card_id"]}:
                app.restore(card)
            for (kind, lib), remote in items.items():
                expect_shows(clients[kind], remote, before[kind, lib], f"after restoring {lib}")
        except Exception:
            try:
                cards = [e["card_id"] for e in app.episodes() if e["card_id"]]
            except (Failed, requests.RequestException):
                pass
            for card in cards:
                restore_after_failure(app, card)
            keep_log(app, "swap")
            raise
        finally:
            app.close()
    return " → ".join(has_4k) + "".join(f". {k} has no {TV_4K}, so it was only another server" for k in kinds if k not in has_4k)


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
    print(f"{result.upper():8} {name:15} {time.monotonic() - start:4.0f} s  {note}\n", end="", flush=True)
    return result


def main() -> int:
    command, named = (sys.argv[1] if len(sys.argv) > 1 else "status"), sys.argv[2:]
    kinds = [name for name in named if name != "aura"] or ([] if named else list(URLS))
    with_aura = not named or "aura" in named
    if command not in ("setup", "aura", "tofa", "check", "status") or any(k not in URLS for k in kinds):
        print(__doc__, f"\nServers: {', '.join(URLS)}, aura")
        return 2
    if command == "tofa":
        return claim_tofa()
    import artists  # not at the top: it uses what's in here

    if command == "aura":
        return 1 if report("aura", lambda step: artists.wait_for_mine()) == "failed" else 0
    if command == "setup":
        make_media()
        jobs = {k: (lambda step, k=k: setup_one(k)) for k in kinds}
    elif command == "check":
        jobs = {k: (lambda step, k=k, port=8800 + i: check_one(k, port, step)) for i, k in enumerate(kinds)}
    else:
        jobs = {k: (lambda step, k=k: f"{client(k).identity().version}, {counted(scanned(client(k)))}") for k in kinds}

    def job(kind: str, step) -> str | None:
        if not running(kind):
            # One asked for by name has to be there; without names it's every server that is.
            raise (Failed if named else Skip)(f"not running: testenv/servers.sh up {kind}")
        return jobs[kind](step)

    with ThreadPoolExecutor(len(jobs) or 1) as pool:
        results = dict(zip(jobs, pool.map(lambda k: report(k, lambda step: job(k, step)), jobs), strict=True))
    if command == "check":
        up = [k for k, r in results.items() if r != "skipped"]
        if len(up) > 1:
            results["together"] = report("together", lambda step: check_together(up, 8810, step))
            results["swap"] = report("swap", lambda step: check_swap(up, 8811, step))
        if with_aura:
            for i, main_server in enumerate(artists.MAINS):
                name = f"aura on {main_server}"
                results[name] = report(name, lambda step, kind=main_server, port=8812 + i: artists.check(kind, port, step, asked="aura" in named))
    if command == "setup" and with_aura:
        results["aura"] = report("aura", lambda step: artists.set_up_mine())
    if command == "status" and with_aura:
        results["aura"] = report("aura", lambda step: artists.status())
    if "ok" not in results.values():
        return 1  # nothing was tried, so nothing passed
    return 1 if "failed" in results.values() else 0


if __name__ == "__main__":
    sys.modules["testenv"] = sys.modules["__main__"]  # so artists.py gets this one, not a second copy with its own Failed and Skip
    sys.exit(main())
