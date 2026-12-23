"""Artists' cards from AURA on the other servers (servers/links.py): AURA doesn't say where it put a card, so the
pictures are compared. Plex is the main server; Tofa and Jellyfin get every card too."""

import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakejellyfin import gid  # noqa: E402
from faketofa import uid  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from test_aura import _actions, _noise, _on, client, fake_aura  # noqa: E402, F401
from test_several_servers import (  # noqa: E402, F401
    _add_extras,
    _drain,
    _plex_laid_out,
    _send,
    _servers,
    _status,
    fake_jellyfin,
    fake_tofa,
)

OLD = "2020-01-05T03:12:00Z"  # AURA's date doesn't change when it applies saved sets to another server


def _again(picture, quality=70, size=(1280, 720)):
    """The same picture, encoded and sized as another server gives it."""
    buf = io.BytesIO()
    Image.open(io.BytesIO(picture)).convert("RGB").resize(size).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _lettered(picture, box):
    """The same still with other lettering on it."""
    img = Image.open(io.BytesIO(picture)).convert("RGB")
    w, h = img.size
    ImageDraw.Draw(img).rectangle([int(w * box[0]), int(h * box[1]), int(w * box[2]), int(h * box[3])], fill="white")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _other():
    """Another app's picture, like neither card."""
    img = Image.new("RGB", (640, 360), "black")
    ImageDraw.Draw(img).rectangle([0, 0, 320, 360], fill="white")
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


class Setup:
    def __init__(self, api, plex, tofa, jellyfin, aura):
        self.client, self.plex, self.tofa, self.jellyfin, self.aura = api, plex, tofa, jellyfin, aura
        self.images, self.broken = {}, False
        aura.routes[("GET", "/api/images/mediux/item")] = lambda r: aura._authed(r, self._image)
        ep = _plex_laid_out(api, plex)[0]
        self.card, self.n, self.ep = ep["card_id"], ep["number"], ep["id"]
        self.show = api.get(f"/api/cards/{self.card}").json()["episode"]["show_id"]
        extras = _add_extras(api, tofa, jellyfin)["extras"]
        self.ids = {s["kind"]: s["id"] for s in extras}
        _send(api, self.card)
        self.render = api.get(f"/api/cards/{self.card}/render").content
        self.theirs = _noise(3)

    def _image(self, req):
        data = self.images.get(req["query"]["asset_id"])
        return (200, data) if data and not self.broken else (500, {"status": "error", "error": {"message": "gone"}})

    def aura_has(self, on=True, **more):
        self.images[f"img-1-{self.n}"] = self.theirs
        self.aura.show([(1, self.n)], downloaded=OLD, modified=OLD)
        if on:
            _on(self.client, self.aura, **more)

    def on_tofa(self, picture=None):
        self.tofa.change_picture(uid(100 + self.n), picture or _again(self.theirs))

    def on_jellyfin(self, picture=None):
        self.jellyfin.change_picture(gid(100 + self.n), picture or _again(self.theirs))

    def sync(self):
        assert self.client.post("/api/sync").status_code == 200

    def states(self):
        return {k: s["state"] for k, s in _servers(self.client, self.card).items()}

    def status(self):
        return _status(self.client, self.card)

    def asked(self):
        return sum(r["path"] == "/api/images/mediux/item" for r in self.aura.requests)

    def counts(self, kind):
        return next(s for s in self.client.get("/api/servers").json()["extras"] if s["kind"] == kind)["counts"]


@pytest.fixture
def s(client, fake_plex, fake_tofa, fake_jellyfin, fake_aura):  # noqa: F811
    return Setup(client, fake_plex, fake_tofa, fake_jellyfin, fake_aura)


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_the_artists_card_on_another_server_only(s, mode):
    s.aura_has(mode=mode)
    s.on_tofa()
    s.on_jellyfin(_other())  # another app's picture
    s.sync()
    assert s.states() == {"tofa": "artist", "jellyfin": "stale"}
    assert s.counts("tofa")["artist"] == 1 and s.counts("tofa")["stale"] == s.counts("tofa")["to_send"] == 0
    assert s.status() == "stale", "Jellyfin's is a change"
    assert "artist_on_server" in _actions(s.client)
    s.client.post(f"/api/servers/{s.ids['jellyfin']}/keep", json={"episode_id": s.ep})
    assert s.status() == "applied", "Tofa alone doesn't keep it in Review"
    # Nothing changed: no picture is read again.
    asked = s.asked()
    s.sync()
    assert s.asked() == asked and s.states() == {"tofa": "artist", "jellyfin": "kept"}


@pytest.mark.parametrize("how", ["sync", "check"])
def test_old_badges_fix_themselves(s, how):
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "stale" and s.status() == "stale"
    s.aura_has(on=how == "check")  # turning it on checks right away
    if how == "sync":
        from test_aura import KEY

        from app import settings_store
        from app.db import session_scope

        with session_scope() as db:
            settings_store.put(db, settings_store.AURA_URL_KEY, s.aura.url)
            settings_store.put(db, settings_store.AURA_KEY, KEY, secret=True)
            settings_store.put(db, settings_store.AURA_ON_KEY, "1")
        s.sync()
    assert s.states()["tofa"] == "artist" and s.status() == "applied"
    # A real change afterwards is the first one, not "replaced again".
    s.on_tofa(_other())
    s.sync()
    assert s.states()["tofa"] == "stale" and s.status() == "stale"


def test_replaced_again_and_kept(s):
    s.on_tofa(_other())
    s.on_jellyfin()
    s.sync()
    s.client.post(f"/api/servers/{s.ids['jellyfin']}/keep", json={"episode_id": s.ep})
    _send(s.client, s.card)
    s.on_tofa()
    s.sync()
    assert s.states() == {"tofa": "taken_over", "jellyfin": "kept"}
    s.aura_has()
    assert s.states() == {"tofa": "artist", "jellyfin": "kept"}


def test_check_now_reads_the_other_servers(s):
    s.aura_has()
    s.on_tofa()
    assert s.states()["tofa"] == "sent"
    s.client.post("/api/aura/check")
    assert s.states()["tofa"] == "artist"


def test_made_from_the_same_still(s):
    """FrameTxt's card and the artist's differ only in the lettering, which the whole picture's average hardly shows."""
    from app.plex_apply import SAME_PICTURE, picture_diff

    s.theirs = _lettered(s.render, (0.75, 0.45, 0.85, 0.55))
    assert picture_diff(s.theirs, s.render) < SAME_PICTURE
    s.aura_has()
    s.on_tofa()
    s.on_jellyfin(_again(s.render))  # FrameTxt's own, encoded again
    s.sync()
    assert s.states() == {"tofa": "artist", "jellyfin": "sent"}
    # The still with neither's lettering isn't the artist's.
    s.on_tofa(_lettered(s.render, (0.05, 0.05, 0.6, 0.6)))
    s.sync()
    assert s.states()["tofa"] == "stale"


def test_the_image_cant_be_read(s):
    s.aura_has()
    s.broken = True
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "sent" and s.status() == "applied", "left as it was"
    assert s.client.get("/api/sync").json()["job"]["status"] == "succeeded"
    s.broken = False
    s.sync()
    assert s.states()["tofa"] == "artist"
    # The artist changes their card; the older one is still on Tofa.
    s.images.clear()
    s.aura.show([(1, s.n)], downloaded=OLD, modified="2026-06-01T00:00:00Z")
    s.sync()
    assert s.states()["tofa"] == "artist"


def test_bulk_sends_skip_it_and_one_by_hand_doesnt(s):
    from app.db import session_scope
    from app.models import Card, EpisodeLink
    from app.worker import enqueue_apply

    s.aura_has()
    s.on_tofa()  # since the last sync: found right before sending
    s.on_jellyfin(_other())
    with session_scope() as db:
        db.query(EpisodeLink).filter_by(episode_id=s.ep).update({"state": "", "sent_version_id": None, "sent_thumb": None})
        assert enqueue_apply(db, [db.get(Card, s.card)])["queued"] == 1
    theirs = s.tofa.picture(uid(100 + s.n))
    _drain()
    assert s.tofa.picture(uid(100 + s.n)) == theirs
    assert s.states() == {"tofa": "artist", "jellyfin": "sent"} and s.status() == "applied"
    assert s.client.post(f"/api/servers/{s.ids['tofa']}/send", json={"show_id": s.show}).json()["queued"] == 0
    with session_scope() as db:
        assert enqueue_apply(db, [db.get(Card, s.card)])["queued"] == 0
    # "Use FrameTxt's card" on the card's page
    assert s.client.post(f"/api/servers/{s.ids['tofa']}/send", json={"episode_id": s.ep}).json()["queued"] == 1
    _drain()
    assert s.tofa.picture(uid(100 + s.n)) == s.render and s.states()["tofa"] == "sent"
    s.sync()
    assert s.states()["tofa"] == "sent"


@pytest.mark.parametrize("synced", [True, False])
def test_restore_leaves_it_alone(s, synced):
    s.aura_has()
    s.on_jellyfin()
    if synced:
        s.sync()
    theirs = s.jellyfin.pictures[gid(100 + s.n)]
    assert s.client.post(f"/api/cards/{s.card}/restore").status_code == 200
    _drain()
    assert s.jellyfin.pictures[gid(100 + s.n)] == theirs and s.states() == {"tofa": "", "jellyfin": "artist"}


def test_restore_when_it_cant_be_told(s):
    s.aura_has()
    s.broken = True
    s.on_jellyfin()
    theirs = s.jellyfin.pictures[gid(100 + s.n)]
    s.client.post(f"/api/cards/{s.card}/restore")
    _drain()
    assert s.jellyfin.pictures[gid(100 + s.n)] == theirs
    assert "couldn't check" in _servers(s.client, s.card)["jellyfin"]["error"]


def test_everywhere_then_picking_frametxts(s):
    """The screenshot that started this: AURA put it on Plex and Tofa. Jellyfin still has FrameTxt's."""
    s.aura_has()
    s.plex.change_thumb(f"10{s.n}", _again(s.theirs))
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.on_tofa()
    s.sync()
    assert s.status() == "artist" and s.states() == {"tofa": "artist", "jellyfin": "sent"}
    assert s.client.post(f"/api/cards/{s.card}/pick", json={"use": "frametxt"}).json()["queued"] == 1
    _drain()
    assert s.status() == "applied" and s.states() == {"tofa": "sent", "jellyfin": "sent"}
    assert s.tofa.picture(uid(100 + s.n)) == s.render


def test_waiting_for_a_pick_stays_in_review(s):
    """Ask me each time: Tofa's badge turning into the artist's doesn't take Plex's question out of Review."""
    s.aura_has(mode="ask")
    s.plex.change_thumb(f"10{s.n}", _again(s.theirs))
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "artist" and s.status() == "stale"
    ep = next(e for x in s.client.get(f"/api/shows/{s.show}").json()["seasons"] for e in x["episodes"] if e["card_id"] == s.card)
    assert ep["main"]["state"] == "artist"  # what Plex shows, not "sent"
    # Sending the whole show to one other server leaves it out too, even where that server needs the card.
    from app.db import session_scope
    from app.models import EpisodeLink

    with session_scope() as db:
        db.query(EpisodeLink).filter_by(server_id=s.ids["jellyfin"], episode_id=s.ep).update({"state": "failed"})
    r = s.client.post(f"/api/servers/{s.ids['jellyfin']}/send", json={"show_id": s.show})
    assert r.json()["queued"] == 0 and s.status() == "stale"


def test_ignoring_aura(s):
    s.aura_has()
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "artist"
    s.client.put(f"/api/shows/{s.show}/aura", json={"off": True})
    assert s.states()["tofa"] == "stale" and s.status() == "stale"
    s.client.put(f"/api/shows/{s.show}/aura", json={"off": False})
    assert s.states()["tofa"] == "artist" and s.status() == "applied"
    s.client.put("/api/aura", json={"on": False, "url": s.aura.url})
    assert s.states()["tofa"] == "stale"


def test_the_artists_card_goes_away_there(s):
    """Something else replaces the artist's card on Tofa: a change, also when FrameTxt's card is gone from disk."""
    from app.db import session_scope
    from app.models import EpisodeLink

    s.aura_has()
    s.on_tofa()
    s.on_jellyfin()
    s.sync()
    with session_scope() as db:  # FrameTxt's was never on Jellyfin
        db.query(EpisodeLink).filter_by(server_id=s.ids["jellyfin"], episode_id=s.ep).update({"sent_version_id": None})
    s.on_tofa(_other())
    s.on_jellyfin(_other())
    s.sync()
    assert s.states() == {"tofa": "stale", "jellyfin": ""} and s.status() == "stale"
    # FrameTxt's own card back on Tofa counts as sent
    s.on_tofa()
    s.sync()
    s.on_tofa(_again(s.render))
    s.sync()
    assert s.states()["tofa"] == "sent" and s.status() == "applied"
