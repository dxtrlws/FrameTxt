"""Checks FrameTxt on someone's own media servers, on one episode. Runs in the `home` container (README.md).

    check [server...]     send a card to HOME_EPISODE through a new, empty FrameTxt, look at it, and restore the original
    put-back [server...]  put the original back after a check that was cut off

The episode's original picture is saved in the shared folder (`/shared/home/<server>`) before anything is sent, and
stays there until the server shows it again. While one is saved there, no new check starts on that server.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import requests
from testenv import (
    CLIENT_ID,
    PLEX_CLIENT_ID,
    Failed,
    FrameTxt,
    Skip,
    keep_log,
    report,
    restore_after_failure,
    shown,
    until,
)

KINDS = ("plex", "jellyfin", "emby", "tofa")
SAVED = Path("/shared/home")
SYNC_SECONDS = 1800  # a whole real library


def setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def key_name(kind: str) -> str:
    return f"HOME_{kind.upper()}_{'TOKEN' if kind == 'plex' else 'API_KEY'}"


def address(kind: str) -> tuple[str, str]:
    url, key = setting(f"HOME_{kind.upper()}_URL").rstrip("/"), setting(key_name(kind))
    if not url or not key:
        raise Skip(f"no HOME_{kind.upper()}_URL and {key_name(kind)} in the shared .env")
    return (url if re.match(r"https?://", url) else f"http://{url}"), key


def client(kind: str):
    from app.plex.client import PlexClient
    from app.servers.emby import EmbyClient
    from app.servers.jellyfin import JellyfinClient
    from app.servers.plex import PlexServerClient
    from app.servers.tofa import TofaClient

    url, key = address(kind)
    if kind == "plex":
        return PlexServerClient(PlexClient(url, key, PLEX_CLIENT_ID))
    return {"jellyfin": JellyfinClient, "emby": EmbyClient, "tofa": TofaClient}[kind](url, key, CLIENT_ID)


def wanted() -> tuple[str, int, int]:
    text = setting("HOME_EPISODE")
    match = re.fullmatch(r"(.+?)\s+S(\d+)\s*E(\d+)", text, re.IGNORECASE)
    if not match:
        raise Failed('put the one episode a check may change in the shared .env, like HOME_EPISODE="Harbor Lights S01E02"'
                     + (f" (it is {text!r})" if text else ""))
    return match[1], int(match[2]), int(match[3])


def find(server, title: str, season: int, number: int):
    """The episode's library and id. Exactly one has to match, so a check never changes another one."""
    found = []
    for lib in server.tv_libraries():
        shows = {s.remote_id for s in server.shows(lib.key) if s.title.casefold() == title.casefold()}
        if shows:
            found += [(lib, ep.remote_id) for ep in server.episodes(lib.key)
                      if ep.show_remote_id in shows and (ep.season, ep.number) == (season, number)]
    if len(found) != 1:
        raise Failed(f"{len(found) or 'no'} episodes on {server.label} are {title} S{season:02d}E{number:02d}; it has to be exactly one")
    return found[0]


def locked(server, remote_id: str) -> bool:
    """Whether the picture is locked on Plex: a card from FrameTxt or another app, or one someone picked."""
    if not server.capabilities.can_lock:
        return False
    from app.plex.client import container

    items = container(server.plex._json(f"/library/metadata/{remote_id}")).get("Metadata") or [{}]
    return any(f.get("name") == "thumb" and f.get("locked") in (True, 1, "1") for f in items[0].get("Field") or [])


def same(a: bytes | None, b: bytes) -> bool:
    """Part by part: a card on the episode's own still is that same picture nearly everywhere."""
    from app.plex_apply import SAME_PARTS, part_diff

    diff = part_diff(a, b) if a is not None else None
    return diff is not None and diff < SAME_PARTS


def uploads(server, remote_id: str) -> list[str]:
    return [c["url"] for c in server.thumb_choices(remote_id) if c["uploaded"]]


class Saved:
    """The original picture and what's needed to put it back, on disk until that's done."""

    def __init__(self, kind: str) -> None:
        self.dir = SAVED / kind
        self.about, self.original, self.card = self.dir / "about.json", self.dir / "original", self.dir / "card.jpg"

    def keep(self, original: bytes, about: dict) -> None:
        if self.about.exists():  # looked at before the sync too, but another check may have started since
            raise Failed(f"another check is using {self.dir.name}, or was cut off. If it was: testenv/servers.sh put-back {self.dir.name}")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.card.unlink(missing_ok=True)
        self.original.write_bytes(original)
        part = self.about.with_suffix(".part")
        part.write_text(json.dumps(about, indent=1))
        part.rename(self.about)  # last and in one go: with it, the rest is there too

    def forget(self) -> None:
        self.about.unlink()
        shutil.rmtree(self.dir)

    def shown_path(self) -> str:
        return f"{os.environ.get('TESTENV_SHARED', '')}/data/home/{self.dir.name}"


def to_put_back(server, remote_id: str) -> bytes:
    """The picture there now, if a check may replace it and could put it back."""
    if locked(server, remote_id):
        raise Failed("its picture is locked on Plex, so it may be a card, and Restore would unlock it. Pick an episode without one")
    original = shown(server, remote_id)
    if original is None:
        raise Failed("it has no picture to put back afterwards. Pick an episode that has one")
    return original


def is_back(server, remote_id: str, original: bytes) -> bool:
    return same(shown(server, remote_id), original) and not locked(server, remote_id)


def check(kind: str, port: int, step) -> str:
    url, key = address(kind)
    title, season, number = wanted()
    saved = Saved(kind)
    if saved.about.exists():
        raise Failed(f"an earlier check was cut off. First: testenv/servers.sh put-back {kind}")
    step("sign in")
    server = client(kind)
    uid = server.identity().server_uid
    step("find the episode")
    lib, remote = find(server, title, season, number)
    if [each.title for each in server.tv_libraries()].count(lib.title) > 1:
        raise Failed(f"{server.label} has more than one TV library called {lib.title}")
    to_put_back(server, remote)  # refuses now, not after a long sync

    with tempfile.TemporaryDirectory() as tmp:
        app = FrameTxt(port, tmp)
        try:
            step("start FrameTxt")
            app.start()
            step("connect")
            if kind == "plex":
                app.post("/plex/manual", {"base_url": url, "token": key})
            else:
                app.post(f"/servers/{kind}/api-key", {"base_url": url, "api_key": key})
            libs = app.get("/libraries")["libraries"]
            app.call("PUT", "/libraries", {"libraries": [{"id": each["id"], "enabled": each["title"] == lib.title} for each in libs]})
            step("sync")
            app.sync(SYNC_SECONDS)
            step("lay out a card")
            card = app.lay_out(episode_in(app, title, season, number))
            render = app.render(card)
            app.post(f"/cards/{card}/approve")
            step("send")
            original = to_put_back(server, remote)  # the sync took a while, and it may have changed since
            if same(original, render):
                raise Failed("the card looks like the picture that's there, so the check couldn't tell them apart")
            saved.keep(original, {"server_uid": uid, "remote_id": remote, "library": lib.key, "uploads": uploads(server, remote)})
            # What was just saved could be another check's card, if that one put its original back in between
            if not _back_now(server, remote, original):
                saved.forget()  # nothing was sent
                raise Failed("its picture changed just before the send. Run the check again")
            saved.card.write_bytes(render)
            try:
                app.post(f"/cards/{card}/apply")
                app.wait_card(card, "applied")
                until("the server to show the card", lambda: same(shown(server, remote), render), 30)
                step("restore")
                app.restore(card)
                until("the original to be back", lambda: is_back(server, remote, original), 30)
            except Exception as exc:
                restore_after_failure(app, card)
                if not _settled(app, card) or not _back_now(server, remote, original):
                    raise Failed(f"{exc}. The card may still be there. Run testenv/servers.sh put-back {kind}") from exc
                saved.forget()
                raise
            saved.forget()
        except Exception:
            keep_log(app, f"home-{kind}")
            raise
        finally:
            app.close()
    return f"{setting('HOME_EPISODE')} has its original back"


def _settled(app: FrameTxt, card: int) -> bool:
    """No send or restore is still going, which could change the picture after we looked."""
    try:
        return app.card(card)["card"]["status"] not in ("applying", "restoring")
    except (Failed, requests.RequestException):
        return False


def _back_now(server, remote_id: str, original: bytes) -> bool:
    from app.servers.base import ServerError

    try:
        return is_back(server, remote_id, original)
    except (ServerError, requests.RequestException):
        return False


def episode_in(app: FrameTxt, title: str, season: int, number: int) -> int:
    for show in app.get("/shows")["shows"]:
        if show["title"].casefold() == title.casefold():
            for each in app.get(f"/shows/{show['id']}")["seasons"]:
                for ep in each["episodes"]:
                    if (ep["season"], ep["number"]) == (season, number):
                        return ep["id"]
    raise Failed("FrameTxt didn't sync the episode")


def put_back(kind: str, step) -> str:
    saved = Saved(kind)
    if not saved.about.exists():
        raise Skip("nothing to put back")
    about, original = json.loads(saved.about.read_text()), saved.original.read_bytes()
    step("sign in")
    try:
        server, remote = client(kind), about["remote_id"]
    except Skip as exc:
        raise Failed(f"the card may still be there, but there's {exc}. Fill them in and run this again") from exc
    if server.identity().server_uid != about["server_uid"]:
        raise Failed(f"the address in the shared .env is another {server.label} than the one that was checked")
    step("look at the picture")
    now = shown(server, remote)
    if not same(now, original):
        if now is not None and not (saved.card.exists() and same(now, saved.card.read_bytes())):
            raise Failed("it shows another picture now, neither the card nor the original, so it was left alone. "
                         f"The original is in {saved.shown_path()}: delete that folder once you don't need it")
        step("put it back")
        if server.capabilities.removes_upload:  # Tofa: without the card's upload it shows its own picture again
            ref = server.episode_thumb(remote)
            if ref and ref not in about["uploads"]:
                server.remove_upload(remote, ref)
        if not same(shown(server, remote), original):
            server.upload_thumb(remote, original)
    if locked(server, remote):  # it wasn't before the check
        server.set_thumb_lock(about["library"], remote, False)
    until("the original to be back", lambda: is_back(server, remote, original), 30)
    saved.forget()
    return "the original is back"


def main() -> int:
    from app import addresses

    command, named = sys.argv[1], sys.argv[2:]
    kinds = list(dict.fromkeys(named)) or list(KINDS)

    def job(kind: str, port: int, step) -> str:
        try:
            return check(kind, port, step) if command == "check" else put_back(kind, step)
        except Skip as exc:
            if named and command == "check":  # one asked for by name has to be checked
                raise Failed(str(exc)) from exc
            raise
        except Exception as exc:  # what went wrong can have the address in it, and that can have a login in it
            url = setting(f"HOME_{kind.upper()}_URL").rstrip("/")
            text = str(exc) if isinstance(exc, Failed) else repr(exc)
            raise Failed(text.replace(url, addresses.shown(url)) if url else text) from exc

    # One after the other: servers can keep their pictures next to the same videos, and then see each other's card
    results = [report(kind, lambda step, kind=kind, port=8820 + i: job(kind, port, step)) for i, kind in enumerate(kinds)]
    if "failed" in results:
        return 1
    return 0 if "ok" in results or command == "put-back" else 1  # a check that tried nothing didn't pass


if __name__ == "__main__":
    sys.exit(main())
