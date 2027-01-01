"""Checks FrameTxt with artists' cards, from a real AURA with a real set from MediUX. Part of testenv.py (README.md).

FrameTxt only reads from AURA. What saves a set here and sends its cards is this script, and only in the AURA a check starts
for itself: one for each main server, empty every time. FrameTxt reaches it through `Reader`, which can go down like AURA can,
and sees whether FrameTxt asked for anything but a read.

The set has cards for some of the show's episodes and not for others, so one show has both.
"""

from __future__ import annotations

import io
import json
import random
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests
from argon2.low_level import Type, hash_secret
from testenv import (
    PASSWORD,
    PLEX_TOKEN,
    TV_AURA,
    URLS,
    Failed,
    FrameTxt,
    Skip,
    client,
    find,
    in_frametxt,
    keep_log,
    ok,
    running,
    scene,
    shown,
    tofa_key,
    until,
)

MAINS = ("plex", "jellyfin")  # AURA's and FrameTxt's main server, one after the other
MINE = "http://aura:3000"  # the one to try by hand, which the checks never touch
MINE_SETTINGS = Path("/shared/aura/config.yaml")
CHECK_SETTINGS = Path("/aura-check")  # shared with the AURAs servers.sh starts for a check, which wait for their file
KEY = "aura_frametxt-test"  # AURA's API key for FrameTxt, on all of them

MEDIUX = "https://api.mediux.io"
SHOW, TMDB_ID = "Matlock", "226174"
SET_ID = "30708"  # only has S01E09 to E13
NO_CARD = (1, 1)  # the set has none for it
KEPT, SENT_OVER, ASKED = (1, 9), (1, 10), (1, 11)  # it has one for these
WITH_CARD = (KEPT, SENT_OVER, ASKED)
EPISODES = (NO_CARD, (1, 2), *WITH_CARD)


# -- AURA's settings -------------------------------------------------------------------------


def _hashed(secret: str) -> str:
    """As AURA keeps its password and key. Always the same, so its settings only change when a server does."""
    return hash_secret(secret.encode(), b"frametxt-testenv", time_cost=1, memory_cost=65536, parallelism=2, hash_len=32, type=Type.ID).decode()


def _server_key(kind: str, server) -> str:
    """A key of AURA's own, as signing in again would end a running check's sign-in."""
    if kind == "plex":
        return PLEX_TOKEN
    if kind == "tofa":
        return tofa_key()

    def made() -> str | None:
        keys = ok(server.session.get(f"{URLS[kind]}/Auth/Keys", timeout=15)).json()["Items"]
        return next((key["AccessToken"] for key in keys if key.get("AppName") == "aura"), None)

    if (key := made()) is None:
        ok(server.session.post(f"{URLS[kind]}/Auth/Keys", params={"App": "aura"}, timeout=15))
        key = made()
    if key is None:
        raise Failed(f"{server.label} made no API key for AURA")
    return key


def _settings(servers: dict) -> str:
    """AURA's settings file, with the first of these as its main server. JSON is YAML too."""
    return json.dumps({
        "Auth": {"Enabled": True, "PasswordEnabled": True, "Password": _hashed(PASSWORD), "APIKeyHash": _hashed(KEY)},
        "MainMediaServer": next(iter(servers)),
        "MediaServers": [
            {"ID": kind, "Name": server.label, "Enabled": True, "Type": server.label, "URL": URLS[kind],
             "ApiToken": _server_key(kind, server), "Libraries": [{"Title": TV_AURA}]}
            for kind, server in servers.items()
        ],
    }, indent=1)


def _save(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.touch(0o600)
    part.write_text(text)
    part.rename(path)  # AURA waits for the file, and never sees half of one


def _with_library() -> tuple[dict, list[str]]:
    """The running servers with TV AURA, signed in, and why each of the others isn't one of them."""
    found, without = {}, []
    for kind in sorted(URLS, key=lambda kind: kind != "plex"):  # Plex first, to be the main one if it's there
        if not running(kind):
            continue
        try:
            server = client(kind)
        except Skip as exc:
            without.append(f"{kind} ({exc})")
            continue
        if any(lib.title == TV_AURA for lib in server.tv_libraries()):
            found[kind] = server
        else:
            without.append(f"{kind} (it has no {TV_AURA}: `testenv/servers.sh up {kind}` adds it or says how)")
    return found, without


def _left_out(without: list[str]) -> str:
    return f"without {', '.join(without)}" if without else ""


# -- the one to try by hand ------------------------------------------------------------------


def set_up_mine() -> str:
    servers, without = _with_library()
    if not servers:
        raise Failed("it needs a media server: testenv/servers.sh up")
    _save(MINE_SETTINGS, _settings(servers))
    return "; ".join(filter(None, (f"has {', '.join(servers)} to send to, the first as its main one", _left_out(without))))


def wait_for_mine() -> str:
    from app.aura import Aura

    aura = Aura(MINE, KEY)
    until("AURA to start", lambda: aura.health()["status"] == "ok", 120)
    return f"{aura.test()}, {len(aura.saved())} shows with title cards saved"


def status() -> str:
    if not running("aura"):
        raise Skip("not running: testenv/servers.sh up aura")
    return wait_for_mine()


# -- a check's own ---------------------------------------------------------------------------


class OwnAura:
    """The AURA of one check, used as its own pages do."""

    def __init__(self, kind: str) -> None:
        self.url = f"http://aura-{kind}:3000"
        self.session = requests.Session()
        self.session.headers["X-Api-Key"] = KEY
        self.item: dict = {}
        self.set: dict = {}
        self.left = ""  # what was saved there after this last changed it

    def call(self, method: str, path: str, body=None, **params) -> dict:
        answer = ok(self.session.request(method, f"{self.url}/api{path}", json=body, params=params, timeout=60)).json()
        if answer.get("error"):
            raise Failed(f"AURA's {path} said: {answer['error'].get('message')}")
        return answer.get("data") or {}

    def start(self, remote_show: str) -> None:
        until("AURA to start", lambda: self.call("GET", "/health")["status"] == "ok", 120)
        self.item = self.call("GET", "/mediaserver/item", rating_key=remote_show, library_title=TV_AURA, return_type="mediaitem")["media_item"]
        found = self.call("GET", "/mediux/set", set_id=SET_ID, set_type="show", tmdb_id=TMDB_ID, item_library_title=TV_AURA)["set"]
        self.set = {**found, "selected_types": {"titlecard": True}, "auto_download": False}
        if gone := set(WITH_CARD) - set(self._cards()):
            raise Failed(f"AURA found no card for {_names(gone)} in MediUX set {SET_ID}")

    def _cards(self) -> dict[tuple[int, int], str]:
        return {(i["season_number"], i["episode_number"]): i["id"] for i in self.set["images"] if i["type"] == "titlecard"}

    def save_only(self) -> None:
        """Saved there, without putting a card on any server."""
        self.call("POST", "/db", {"media_item": self.item, "poster_set": self.set, "add_to_db_only": True})
        self.left = self.saved()

    def send(self, *episodes: tuple[int, int]) -> None:
        """Put the artist's cards for these on every server, like a download of a part of the set."""
        self.untouched()
        cards = self._cards()
        only = [{"id": cards[ep], "type": "titlecard"} for ep in episodes]
        self.call("POST", "/download/queue/item", {"item": {"media_item": self.item, "poster_sets": [{**self.set, "only_images": only}]}})

        def done() -> bool:
            return not self.call("GET", "/download/queue/item").get("total")

        until("AURA to send the artist's cards", done, 90)
        self.left = self.saved()

    def untouched(self) -> None:
        if self.saved() != self.left:
            raise Failed("what's saved in AURA changed while only FrameTxt used it")

    def saved(self) -> str:
        """Everything saved there."""
        items = self.call("GET", "/db", items_per_page=-1).get("items") or []
        sets = [(i["media_item"]["tmdb_id"], s["id"], s["last_downloaded"], sorted(x["id"] for x in s["images"])) for i in items for s in i["poster_sets"]]
        return json.dumps(sorted(sets))

    def pictures(self) -> dict[tuple[int, int], bytes]:
        from app.aura import Aura

        cards = Aura(self.url, KEY).saved()[0].cards
        return {ep: Aura(self.url, KEY).picture(cards[ep]["image_id"], cards[ep]["modified_at"]) for ep in WITH_CARD}


class Reader:
    """What FrameTxt reaches AURA through: passes its requests on, notes them, and can go down."""

    def __init__(self, target: str, port: int) -> None:
        self.target, self.port, self.url = target, port, f"http://127.0.0.1:{port}"
        self.asked: list[str] = []
        self.server: ThreadingHTTPServer | None = None
        self.up()

    def up(self) -> None:
        reader = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def handle_any(self) -> None:
                reader.asked.append(f"{self.command} {self.path.split('?')[0]}")
                if self.command != "GET":  # never passed on, so a mistake in FrameTxt changes nothing here either
                    self.send_error(405)
                    return
                try:
                    got = requests.get(reader.target + self.path, headers={"X-Api-Key": self.headers.get("X-Api-Key", "")}, timeout=60)
                except requests.RequestException:
                    self.send_error(502)
                    return
                self.send_response(got.status_code)
                self.send_header("Content-Type", got.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(got.content)))
                self.end_headers()
                self.wfile.write(got.content)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any  # noqa: N815

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def down(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def only_read(self) -> None:
        if not self.asked:
            raise Failed("FrameTxt never asked AURA anything")
        if changes := sorted({line for line in self.asked if not line.startswith("GET ")}):
            raise Failed(f"FrameTxt may only read from AURA, but it asked for {', '.join(changes)}")


def _names(episodes) -> str:
    return ", ".join(f"S{season:02d}E{number:02d}" for season, number in sorted(episodes))


def mediux_has_the_set() -> None:
    """Skip: MediUX can't be asked now. Failed: it can, and the set isn't what the check needs any more."""
    try:
        got = requests.get(f"{MEDIUX}/show-set/{SET_ID}", timeout=20, headers={"User-Agent": "FrameTxt-testenv"})
    except requests.RequestException as exc:
        raise Skip(f"MediUX can't be reached ({exc.__class__.__name__}), and the artist's cards come from there") from exc
    advice = "Choose another set in testenv/artists.py"
    if got.status_code in (404, 410):
        raise Failed(f"MediUX set {SET_ID} is gone (it answered {got.status_code}). {advice}")
    if got.status_code != 200:
        raise Skip(f"MediUX answered {got.status_code}, and the artist's cards come from there")
    try:
        answer = got.json()
    except ValueError as exc:  # a page from something in between
        raise Skip("MediUX didn't answer with a set but with a page, and the artist's cards come from there") from exc
    seasons = ((answer.get("data") or {}).get("show") or {}).get("seasons") or []
    there = {(s["seasonNumber"], e["episodeNumber"]) for s in seasons for e in s.get("episodes") or [] if e.get("titlecard") or e.get("titleCard")}
    if gone := set(WITH_CARD) - there:
        raise Failed(f"MediUX set {SET_ID} has no card for {_names(gone)} any more. {advice}")
    if NO_CARD in there:
        raise Failed(f"MediUX set {SET_ID} has a card for {_names([NO_CARD])} now, and the check needs an episode without one. {advice}")


# -- the episodes' pictures ------------------------------------------------------------------


def same(a: bytes | None, b: bytes) -> bool:
    """Part by part, as FrameTxt does: two cards can be made from the same still."""
    from app.plex_apply import SAME_PARTS, part_diff

    diff = part_diff(a, b) if a is not None else None
    return diff is not None and diff < SAME_PARTS


class Pictures:
    """Every server's pictures of the show. Each starts with one that no app put there, or that can't be anyone's card, and gets
    back what it had: an AURA someone tries by hand may have put its cards there."""

    def __init__(self, servers: dict) -> None:
        self.servers = servers
        self.items = {(kind, ep): find(server, SHOW, *ep, TV_AURA) for kind, server in servers.items() for ep in EPISODES}
        self.before: dict = {}

    def start(self) -> None:
        for (kind, ep), remote in self.items.items():
            server = self.servers[kind]
            choices = server.thumb_choices(remote) if server.capabilities.has_choices else []
            self.before[kind, ep] = (shown(server, remote), choices)
            if kind == "plex":  # an upload counts as another app's there, so one of its own
                own = next((c["url"] for c in choices if not c["uploaded"]), None)
                if own is None:
                    raise Failed(f"Plex has no picture of its own for {SHOW} {_names([ep])}")
                self._select(server, remote, own)
            else:
                out = io.BytesIO()
                scene(random.Random(f"{kind} {ep}")).save(out, "JPEG", quality=92)
                server.upload_thumb(remote, out.getvalue())

    @staticmethod
    def _select(server, remote: str, url: str) -> None:
        """One of the pictures Plex lists for the episode. It lists where to look at each, with its own name for it inside."""
        name = parse_qs(urlsplit(url).query).get("url", [url])[0]
        ok(server.plex.session.put(f"{URLS['plex']}/library/metadata/{remote}/poster", params={"url": name}, timeout=30))

    def put_back(self) -> None:
        failed = []
        for (kind, ep), (picture, choices) in self.before.items():
            try:
                self._put_back(kind, self.items[kind, ep], picture, choices)
            except Exception as exc:  # the others still get theirs
                failed.append(f"{kind} {_names([ep])} ({exc})")
        if failed:
            raise Failed(f"these didn't get their picture back: {', '.join(failed)}")

    def _put_back(self, kind: str, remote: str, picture: bytes | None, choices: list[dict]) -> None:
        server = self.servers[kind]
        if kind == "plex":
            section = next(lib.key for lib in server.tv_libraries() if lib.title == TV_AURA)
            if selected := next((c["url"] for c in choices if c["selected"]), None):
                self._select(server, remote, selected)
            server.set_thumb_lock(section, remote, False)
            return
        if server.capabilities.removes_upload:
            had = {c["url"] for c in choices}
            for choice in server.thumb_choices(remote):
                if choice["uploaded"] and choice["url"] not in had:
                    server.remove_upload(remote, choice["url"])
        if picture is None:
            server.clear_thumb(remote)
        elif not same(shown(server, remote), picture):
            server.upload_thumb(remote, picture)

    def expect(self, ep: tuple[int, int], want: bytes, what: str) -> None:
        for kind, server in self.servers.items():
            until(f"{kind} to show {what} on {_names([ep])}", lambda s=server, k=kind: same(shown(s, self.items[k, ep]), want), 45)


# -- FrameTxt with AURA ----------------------------------------------------------------------


class Artists:
    """FrameTxt's side of a check: its AURA settings, and what it says about each episode."""

    def __init__(self, app: FrameTxt, reader: Reader, others: int) -> None:
        self.app, self.reader, self.others = app, reader, others

    def turn(self, on: bool, mode: str = "wins") -> None:
        self.app.call("PUT", "/aura", {"on": on, "url": self.reader.url, "key": KEY, "mode": mode, "wait_days": 0})
        self._checked()

    def _checked(self) -> dict:
        return until("FrameTxt to check AURA", lambda: now if not (now := self.app.get("/aura"))["checking"] else None, 90, 0.5)

    def look(self, down: bool = False) -> None:
        """"Check AURA now"."""
        self.app.post("/aura/check")
        last = self._checked()["last"]
        if down and last["kind"] != "unreachable":
            raise Failed(f"AURA is down, but FrameTxt said {last['error'] or 'it was fine'}")
        if not down and last["error"]:
            raise Failed(f"FrameTxt couldn't check AURA: {last['error']}")

    def episodes(self) -> dict[tuple[int, int], dict]:
        return {(season, number): ep for (_show, season, number), ep in in_frametxt(self.app, TV_AURA).items()}

    def show_id(self) -> int:
        return next(s["id"] for s in self.app.get("/shows")["shows"] if s["library_title"] == TV_AURA)

    def expect_covered(self, *wanted: tuple[int, int], when: str) -> None:
        """Exactly these are covered."""
        covered = {ep for ep, row in self.episodes().items() if row["artist_covers"]}
        if covered != set(wanted):
            raise Failed(f"{when}, FrameTxt says the artist's card covers {_names(covered) or 'nothing'}, not {_names(wanted) or 'nothing'}")

    def expect_status(self, ep: tuple[int, int], wanted: str, when: str) -> dict:
        row = self.episodes()[ep]
        if row["status"] != wanted:
            raise Failed(f"{when}, FrameTxt's card for {_names([ep])} is {row['status']}, not {wanted}")
        return row

    def expect_elsewhere(self, *wanted: tuple[int, int], when: str) -> None:
        """Every other server is known to show the artist's card for these."""
        rows = self.episodes()
        for ep in wanted:
            if (known := len(rows[ep].get("others") or [])) != self.others:
                raise Failed(f"{when}, FrameTxt has {_names([ep])} on {known} other servers, not {self.others}")
        wrong = [f"{other['name']} {_names([ep])}" for ep in wanted for other in rows[ep].get("others") or [] if not other["artist_there"]]
        if wrong:
            raise Failed(f"{when}, FrameTxt doesn't see the artist's card on {', '.join(wrong)}")

    def quiet(self) -> None:
        def idle() -> bool:
            queue = self.app.get("/queue")
            if queue["failed"]:
                raise Failed(f"a job failed: {queue['failed'][0].get('error')}")
            return not queue["running"] and not queue["waiting"]

        until("FrameTxt's queue", idle, 120, 0.5)

    def send(self, ep: tuple[int, int]) -> tuple[int, bytes]:
        card = self.app.lay_out(self.episodes()[ep]["id"])
        picture = self.app.render(card)
        self.app.post(f"/cards/{card}/approve")
        self.app.post(f"/cards/{card}/apply")
        self.app.wait_card(card, "applied")
        return card, picture

    def do_it_all(self) -> None:
        """Lay out, approve and send the whole show."""
        show = self.show_id()
        for action in ("layout", "approve", "apply"):
            self.app.post(f"/shows/{show}/{action}")
            self.quiet()


def check(kind: str, port: int, step, asked: bool) -> str:
    """`asked`: by name, so something that's missing is a failure and not a reason to skip it."""
    try:
        return _check(kind, port, step)
    except Skip as exc:
        if asked:
            raise Failed(str(exc)) from exc
        raise


def _check(kind: str, port: int, step) -> str:
    if not running(kind):
        raise Skip(f"{kind} isn't running: testenv/servers.sh up {kind}")
    step("find the servers")
    servers, without = _with_library()
    if kind not in servers:
        raise Skip(_left_out(without))
    if not running(f"aura-{kind}"):
        raise Skip("its AURA didn't start (Docker's message is above)")
    step("find the set on MediUX")
    mediux_has_the_set()
    # The main one first. The short check, with a server that can't say where a picture is from, only has that one.
    servers = {kind: servers[kind], **({k: s for k, s in servers.items() if k != kind} if kind == "plex" else {})}
    pictures, aura = Pictures(servers), OwnAura(kind)
    with tempfile.TemporaryDirectory() as tmp:
        app, reader, wrong = None, None, ""
        try:
            step("note the pictures")
            pictures.start()
            step("start AURA")
            _save(CHECK_SETTINGS / kind / "config.yaml", _settings(servers))
            server = servers[kind]
            lib = next(lib for lib in server.tv_libraries() if lib.title == TV_AURA)
            aura.start(next(s.remote_id for s in server.shows(lib.key) if str(s.tmdb_id) == TMDB_ID))
            step("start FrameTxt")
            app, reader = FrameTxt(port, tmp), Reader(aura.url, port + 30)
            app.start()
            step("connect the servers")
            app.connect(kind)
            app.libraries_on(TV_AURA)
            app.sync()
            for other in list(servers)[1:]:
                app.connect(other, extra=True)
            _only_this_library(app)  # before anything is sent: someone's own copy of the show may be in another one
            app.sync()
            until("the other servers to be read", lambda: all(s["last_sync_at"] for s in app.others()), 60, 0.5)
            app.post("/settings/media/detect")
            us = Artists(app, reader, len(servers) - 1)
            _saved_but_not_showing(us, aura, step)
            if kind == "plex":
                _every_case(us, aura, pictures, step)
            else:
                _showing_and_not(us, aura, pictures, step)
            step("only read from AURA")
            reader.only_read()
            aura.untouched()
        except Exception as exc:
            wrong = f"{exc if isinstance(exc, Failed) else repr(exc)}. Also, "  # if putting back fails too, both are told
            if app is not None:
                keep_log(app, f"aura-{kind}")
            raise
        finally:
            try:
                if app is not None:  # first, so it sends nothing any more
                    app.close()
                if reader is not None:
                    reader.down()
            finally:
                try:
                    pictures.put_back()
                except Failed as exc:
                    raise Failed(f"{wrong}{exc}") from exc
    return "; ".join(filter(None, (f"with {', '.join(servers)}", _left_out(without) if kind == "plex" else "")))


def _only_this_library(app: FrameTxt) -> None:
    main = next(lib["id"] for lib in app.get("/servers")["main"]["libraries"] if lib["title"] == TV_AURA)
    for server in app.others():
        app.call("PUT", f"/servers/{server['id']}", {"libraries": [
            {"id": lib["id"], "enabled": lib["title"] == TV_AURA, "source_id": main if lib["title"] == TV_AURA else None} for lib in server["libraries"]]})


def _saved_but_not_showing(us: Artists, aura: OwnAura, step) -> None:
    step("saved in AURA, not showing")
    aura.save_only()
    us.turn(True)
    us.look()
    if not (us.app.get(f"/shows/{us.show_id()}")["aura"] or {}).get("sets"):
        raise Failed("FrameTxt didn't find the set saved in AURA")
    us.expect_covered(when="with the set only saved")
    if wrong := [f"{other['name']} {_names([ep])}" for ep, row in us.episodes().items() for other in row.get("others") or [] if other["artist_there"]]:
        raise Failed(f"with the set only saved, FrameTxt sees the artist's card on {', '.join(wrong)}")


def _bulk_leaves_them(us: Artists, pictures: Pictures, theirs: dict, *covered: tuple[int, int]) -> None:
    """What's done in bulk leaves covered episodes alone, and one without an artist's card gets FrameTxt's."""
    before = us.episodes()
    us.do_it_all()
    after = us.episodes()
    for ep in covered:
        if (was := (before[ep]["status"], before[ep]["card_id"])) != (now := (after[ep]["status"], after[ep]["card_id"])):
            raise Failed(f"after doing the whole show, FrameTxt's card for {_names([ep])} went from {was} to {now}")
    card = us.expect_status(NO_CARD, "applied", "after sending the whole show")["card_id"]
    pictures.expect(NO_CARD, us.app.render(card), "FrameTxt's card")
    for ep in covered:
        pictures.expect(ep, theirs[ep], "the artist's card, after sending the whole show,")


def _showing_and_not(us: Artists, aura: OwnAura, pictures: Pictures, step) -> None:
    step("showing")
    aura.send(*WITH_CARD)
    theirs = aura.pictures()
    for ep in WITH_CARD:
        pictures.expect(ep, theirs[ep], "the artist's card")
    us.look()
    us.expect_covered(*WITH_CARD, when="with the artist's cards showing")
    step("in bulk")
    _bulk_leaves_them(us, pictures, theirs, *WITH_CARD)


def _every_case(us: Artists, aura: OwnAura, pictures: Pictures, step) -> None:
    app = us.app
    step("send over no artist's card")  # saved isn't showing, so nothing stops these
    for ep in (SENT_OVER, ASKED):
        _card, ours = us.send(ep)
        pictures.expect(ep, ours, "FrameTxt's card")

    step("the artist's card comes: it wins")
    aura.send(KEPT, SENT_OVER)
    theirs = aura.pictures()
    for ep in (KEPT, SENT_OVER):
        pictures.expect(ep, theirs[ep], "the artist's card")
    us.look()
    us.expect_covered(KEPT, SENT_OVER, when="with two of the artist's cards showing")
    us.expect_status(SENT_OVER, "artist", "after the artist's card replaced it")
    us.expect_status(ASKED, "applied", "with the artist's card only saved")
    us.expect_elsewhere(KEPT, SENT_OVER, when="with the artist's cards on every server")

    step("in bulk")
    _bulk_leaves_them(us, pictures, theirs, KEPT, SENT_OVER)

    step("the artist's card comes: ask")
    us.turn(True, "ask")
    aura.send(ASKED)
    pictures.expect(ASKED, theirs[ASKED], "the artist's card")
    us.look()
    row = us.expect_status(ASKED, "stale", "in Ask me each time")
    if not row["artist_pick"]:
        raise Failed("in Ask me each time, FrameTxt doesn't ask which card to use")
    app.post(f"/cards/{row['card_id']}/pick", {"use": "artist"})
    us.expect_status(ASKED, "artist", "after picking the artist's card")

    for ep in (KEPT, SENT_OVER):  # without an original, and with one from before FrameTxt's first send
        step("pick FrameTxt's")
        card = app.lay_out(us.episodes()[ep]["id"])
        if not us.episodes()[ep]["artist_pick"]:
            raise Failed("FrameTxt doesn't ask which card to use after laying one out over the artist's")
        app.post(f"/cards/{card}/pick", {"use": "frametxt"})
        app.wait_card(card, "applied")
        pictures.expect(ep, app.render(card), "FrameTxt's card")
        step("restore the artist's")
        app.restore(card)
        pictures.expect(ep, theirs[ep], "the artist's card, after Restore,")
    us.look()
    us.expect_covered(*WITH_CARD, when="after Restore")

    step("AURA down")
    us.reader.down()
    us.look(down=True)
    us.expect_covered(*WITH_CARD, when="with AURA down")
    _bulk_leaves_them(us, pictures, theirs, *WITH_CARD)
    us.reader.up()
    us.look()
    us.expect_covered(*WITH_CARD, when="with AURA back")

    step("AURA off")
    us.turn(False)
    us.expect_covered(when="with AURA off")
    us.do_it_all()
    card = us.expect_status(KEPT, "applied", "after sending the whole show with AURA off")["card_id"]
    pictures.expect(KEPT, app.render(card), "FrameTxt's card")
