"""Artists' cards from AURA on the other servers (servers/links.py): AURA doesn't say where it put a card, so the
pictures are compared. Plex is the main server; Tofa and Jellyfin get every card too."""

import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from adding import add_server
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


# -- Restore after FrameTxt's card went over the artist's (#83) --------------------------------


def _use_frametxts(s, kind):
    r = s.client.post(f"/api/servers/{s.ids[kind]}/send", json={"episode_id": s.ep})
    assert r.json()["queued"] == 1
    _drain()


def _restore(s):
    assert s.client.post(f"/api/cards/{s.card}/restore").status_code == 200
    _drain()


def _same(a, b):
    from app.plex_apply import SAME_PARTS, part_diff

    return part_diff(a, b) < SAME_PARTS


@pytest.mark.parametrize("synced", [True, False])
def test_restore_brings_the_artists_card_back(s, synced):
    """A card was sent to both before, so each has an older original: the artist's card takes its place."""
    s.aura_has()
    s.on_tofa()
    s.on_jellyfin()
    if synced:
        s.sync()
    else:  # found right before sending
        from app.db import session_scope
        from app.models import EpisodeLink

        with session_scope() as db:
            db.query(EpisodeLink).filter_by(episode_id=s.ep).update({"state": "failed"})
    for kind in ("tofa", "jellyfin"):
        _use_frametxts(s, kind)
    assert s.states() == {"tofa": "sent", "jellyfin": "sent"} and s.tofa.picture(uid(100 + s.n)) == s.render
    # AURA's copy isn't on Tofa any more, so deleting FrameTxt's upload alone wouldn't bring it back.
    _restore(s)
    assert s.states() == {"tofa": "artist", "jellyfin": "artist"}
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs) and _same(s.jellyfin.pictures[gid(100 + s.n)], s.theirs)
    s.sync()
    assert s.states() == {"tofa": "artist", "jellyfin": "artist"}


def test_tofa_goes_back_to_it_by_itself(s):
    s.aura_has()
    s.on_tofa()
    s.sync()
    _use_frametxts(s, "tofa")
    ep = s.tofa.episode(uid(100 + s.n))
    ep["local"] = next(p for p in ep["uploads"] if s.tofa.files[p] != s.render)  # what Tofa falls back to
    uploads = len(ep["uploads"])
    _restore(s)
    assert ep["selected"] == ep["local"] and len(ep["uploads"]) == uploads - 1, "nothing was uploaded again"
    assert s.states()["tofa"] == "artist"


@pytest.mark.parametrize("kind", ["plex", "emby"])
def test_restore_on_a_second_plex_and_emby(client, fake_plex, fake_aura, kind):  # noqa: F811
    from fakejellyfin import FakeJellyfin
    from fakeplex import TOKEN as PLEX_TOKEN
    from fakeplex import FakePlex

    ep = _plex_laid_out(client, fake_plex)[0]
    card, n = ep["card_id"], ep["number"]
    with FakePlex(machine_id="second") if kind == "plex" else FakeJellyfin(emby=True) as there:
        if kind == "plex":
            body = {"base_url": there.url, "token": PLEX_TOKEN}
            added = add_server(client, "/api/plex/manual", body)
            put = lambda data: there.change_thumb(f"10{n}", data)  # noqa: E731
            shown = lambda: there.uploads[there.episode(f"10{n}")["thumb"]]  # noqa: E731
        else:
            body = {"base_url": there.url, "username": "admin", "password": "secret"}
            added = add_server(client, "/api/servers/emby/password", body)
            put = lambda data: there.change_picture(gid(100 + n), data)  # noqa: E731
            shown = lambda: there.pictures[gid(100 + n)]  # noqa: E731
        assert added.status_code == 200, added.text
        client.post("/api/sync")
        _send(client, card)  # keeps the picture from before both cards
        fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: (200, _noise(3)))
        fake_aura.show([(1, n)], downloaded=OLD, modified=OLD)
        put(_again(_noise(3)))
        _on(client, fake_aura)
        client.post("/api/sync")
        server = _servers(client, card)[kind]
        assert server["state"] == "artist"
        client.post(f"/api/servers/{server['server_id']}/send", json={"episode_id": ep["id"]})
        _drain()
        assert shown() == client.get(f"/api/cards/{card}/render").content
        client.post(f"/api/cards/{card}/restore")
        _drain()
        assert _same(shown(), _noise(3)) and _servers(client, card)[kind]["state"] == "artist"
        if kind == "plex":
            assert f"10{n}" not in there.locked
        client.post("/api/sync")
        assert _servers(client, card)[kind]["state"] == "artist"


def test_no_backup_no_send(s, monkeypatch):
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient as Tofa

    s.aura_has()
    s.on_tofa()
    s.sync()
    theirs = s.tofa.episode(uid(100 + s.n))["selected"]
    real = Tofa.image

    def broken(self, ref, *a):
        if ref == theirs:
            raise ServerError("no picture")
        return real(self, ref, *a)

    with monkeypatch.context() as mp:
        mp.setattr(Tofa, "image", broken)
        _use_frametxts(s, "tofa")
    assert s.tofa.episode(uid(100 + s.n))["selected"] == theirs, "nothing was sent"
    assert _servers(s.client, s.card)["tofa"]["state"] == "failed"
    s.sync()
    assert s.states()["tofa"] == "artist", "the badge says what's there again"


def test_no_send_when_it_cant_be_told(s):
    """Tofa's picture changed and AURA can't be read: it may be the artist's, and only an older original is kept."""
    s.aura_has()
    s.broken = True
    s.on_tofa()
    s.sync()
    theirs = s.tofa.episode(uid(100 + s.n))["selected"]
    from app.db import session_scope
    from app.models import EpisodeLink

    with session_scope() as db:
        db.query(EpisodeLink).filter_by(server_id=s.ids["tofa"], episode_id=s.ep).update({"state": "stale"})
    _use_frametxts(s, "tofa")
    assert s.tofa.episode(uid(100 + s.n))["selected"] == theirs
    assert "couldn't check" in _servers(s.client, s.card)["tofa"]["error"]


def test_restore_after_another_apps_picture(s):
    """No artist's card was replaced: the picture from before FrameTxt's first card comes back."""
    before = s.tofa.episode(uid(100 + s.n))["provider"]
    s.aura_has()
    s.on_tofa(_other())
    s.sync()
    _use_frametxts(s, "tofa")
    s.tofa.episode(uid(100 + s.n))["uploads"][:] = s.tofa.episode(uid(100 + s.n))["uploads"][-1:]
    _restore(s)
    assert s.tofa.episode(uid(100 + s.n))["selected"] == before and s.states() == {"tofa": "", "jellyfin": ""}


def _never_sent(s, kind):
    """As if nothing was ever sent there, and nothing kept."""
    from app.db import session_scope
    from app.models import EpisodeLink

    fresh = {"state": "", "sent_version_id": None, "sent_thumb": None, "sent_at": None, "original_asset_id": None}
    with session_scope() as db:
        db.query(EpisodeLink).filter_by(server_id=s.ids[kind], episode_id=s.ep).update(fresh)
    if kind == "tofa":
        ep = s.tofa.episode(uid(100 + s.n))
        ep["uploads"][:] = [p for p in ep["uploads"] if s.tofa.files[p] != s.render]


@pytest.mark.parametrize("still", ["another", "same"])
def test_first_send_while_aura_is_down(s, still):
    """Nothing says it's the artist's card, but it's kept, and Restore puts it back on Tofa too."""
    if still == "same":  # looks like FrameTxt's as a whole; only the lettering differs
        s.theirs = _lettered(s.render, (0.75, 0.45, 0.85, 0.55))
    s.aura_has()
    s.on_tofa()
    _never_sent(s, "tofa")
    s.broken = True
    _use_frametxts(s, "tofa")
    assert s.tofa.picture(uid(100 + s.n)) == s.render
    _restore(s)
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs)
    s.broken = False
    s.sync()
    assert s.states()["tofa"] == "artist"


@pytest.mark.parametrize("reads_back", [True, False])
def test_restore_after_a_send_that_failed_late(s, monkeypatch, reads_back):
    """The upload worked and something after it didn't: the card is on Tofa, so Restore takes it off again."""
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient

    s.aura_has()
    s.on_tofa()
    _never_sent(s, "tofa")
    real, upload, state = TofaClient.episode_thumb, TofaClient.upload_thumb, {"left": 0}

    def uploads(self, *a):
        upload(self, *a)
        state["left"] = 1 if reads_back else 99

    def thumb(self, *a):
        if state["left"]:
            state["left"] -= 1
            raise ServerError("gone for a moment")
        return real(self, *a)

    with monkeypatch.context() as mp:
        mp.setattr(TofaClient, "upload_thumb", uploads)
        mp.setattr(TofaClient, "episode_thumb", thumb)
        _use_frametxts(s, "tofa")
    assert s.states()["tofa"] == "failed" and s.tofa.picture(uid(100 + s.n)) == s.render
    _restore(s)
    assert s.states()["tofa"] == "artist" and _same(s.tofa.picture(uid(100 + s.n)), s.theirs)
    assert s.render not in [s.tofa.files[p] for p in s.tofa.episode(uid(100 + s.n))["uploads"]]


def test_a_failed_restore_can_be_tried_again(s, monkeypatch):
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient

    s.aura_has()
    s.on_tofa()
    s.sync()
    _use_frametxts(s, "tofa")

    def refuse(self, *_a):
        raise ServerError("Tofa is full")

    with monkeypatch.context() as mp:
        mp.setattr(TofaClient, "upload_thumb", refuse)
        _restore(s)
    assert s.status() == "approved" and "full" in _servers(s.client, s.card)["tofa"]["error"]
    _restore(s)
    assert s.status() == "approved" and s.states() == {"tofa": "artist", "jellyfin": ""}
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs)
    assert s.client.post(f"/api/cards/{s.card}/restore").status_code == 409, "nothing left to restore"


def _ignore(s, off):
    assert s.client.put(f"/api/shows/{s.show}/aura", json={"off": off}).status_code == 200


@pytest.mark.parametrize("older", [False, True])
def test_restore_after_a_send_while_the_show_ignores_aura(s, older):
    """Ignore AURA for the show, send, restore, use AURA again: the artist's card is back everywhere, badges too.
    `older`: a card was sent there before the artist's came, so there's an older original."""
    s.aura_has()
    s.on_tofa()
    s.on_jellyfin()
    if not older:
        _never_sent(s, "tofa")
        _never_sent(s, "jellyfin")
    s.sync()
    _ignore(s, True)
    for _ in range(2):
        _send(s.client, s.card)
        assert s.states() == {"tofa": "sent", "jellyfin": "sent"} and s.tofa.picture(uid(100 + s.n)) == s.render
        _restore(s)
        assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs) and _same(s.jellyfin.pictures[gid(100 + s.n)], s.theirs)
        assert s.states() == {"tofa": "", "jellyfin": ""}, "ignored: no artist's badge"
    _ignore(s, False)
    assert s.states() == {"tofa": "artist", "jellyfin": "artist"}


@pytest.mark.parametrize("older", [False, True])
def test_ignoring_aura_while_its_down(s, older):
    """AURA not answering never stops a send for a show that ignores it."""
    s.aura_has()
    s.on_tofa()
    if not older:
        _never_sent(s, "tofa")
    _ignore(s, True)
    s.broken = True
    s.sync()
    _send(s.client, s.card)
    assert s.states()["tofa"] == "sent" and s.tofa.picture(uid(100 + s.n)) == s.render
    _restore(s)
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs), "what was there is kept, also in place of an older original"


def test_an_original_that_may_be_the_artists_is_kept(s):
    """Another app replaced the card there. Its picture doesn't take the place of an original that couldn't be told."""
    from app.db import session_scope
    from app.models import EpisodeLink

    s.aura_has()
    s.on_jellyfin()
    s.sync()
    _use_frametxts(s, "jellyfin")
    with session_scope() as db:
        link = db.query(EpisodeLink).filter_by(server_id=s.ids["jellyfin"], episode_id=s.ep).one()
        original, link.in_original = link.original_asset_id, None
    _ignore(s, True)
    s.on_jellyfin(_other())
    s.sync()
    s.broken = True
    _use_frametxts(s, "jellyfin")
    with session_scope() as db:
        assert db.query(EpisodeLink).filter_by(server_id=s.ids["jellyfin"], episode_id=s.ep).one().original_asset_id == original


def test_restore_brings_an_upload_back_without_aura(s):
    """Tofa showed another app's upload before FrameTxt's first card. Its own picture isn't uploaded over itself."""
    ep = s.tofa.episode(uid(100 + s.n))
    s.on_tofa(_other())
    _never_sent(s, "tofa")
    s.sync()
    _send(s.client, s.card)
    _restore(s)
    assert _same(s.tofa.picture(uid(100 + s.n)), _other())
    ep["uploads"].clear()
    ep["selected"] = ep["provider"]
    _never_sent(s, "tofa")
    s.sync()
    _send(s.client, s.card)
    _restore(s)
    assert ep["selected"] == ep["provider"] and not ep["uploads"]


def _over_the_artists(s):
    """The artist's card shows on all three; FrameTxt's goes over it while the show ignores AURA."""
    s.aura_has()
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.plex.change_thumb(f"10{s.n}", _again(s.theirs))
    s.on_tofa()
    s.on_jellyfin()
    s.sync()
    assert s.status() == "artist" and s.states() == {"tofa": "artist", "jellyfin": "artist"}
    _ignore(s, True)
    s.client.post(f"/api/cards/{s.card}/approve")
    _send(s.client, s.card)
    assert s.states() == {"tofa": "sent", "jellyfin": "sent"}


def _page(s):
    page = s.client.get(f"/api/shows/{s.show}").json()
    return page, next(e for x in page["seasons"] for e in x["episodes"] if e["id"] == s.ep)


def _on_plex(s):
    return s.plex.uploads[s.plex.episode(f"10{s.n}")["thumb"]]


def test_use_aura_again_puts_the_artists_cards_back(s):
    _over_the_artists(s)
    assert _page(s)[0]["aura"]["put_back"] == 1
    r = s.client.put(f"/api/shows/{s.show}/aura", json={"off": False, "put_back": True})
    assert r.json()["queued"] == 1
    _drain()
    assert _same(_on_plex(s), s.theirs) and _same(s.tofa.picture(uid(100 + s.n)), s.theirs)
    assert _same(s.jellyfin.pictures[gid(100 + s.n)], s.theirs)
    assert s.status() == "artist" and s.states() == {"tofa": "artist", "jellyfin": "artist"}
    page, _ = _page(s)
    assert page["restorable"] == page["aura"]["put_back"] == 0


def test_use_aura_again_and_leave_the_cards(s):
    """AURA then puts the artist's card back on Plex by itself: Restore is still there for the other servers."""
    _over_the_artists(s)
    assert s.client.put(f"/api/shows/{s.show}/aura", json={"off": False}).json()["queued"] == 0
    page, ep = _page(s)
    assert ep["artist"] is None and ep["main"]["state"] == "sent", "not called an artist's card while FrameTxt's shows"
    s.plex.change_thumb(f"10{s.n}", _again(s.theirs, 80))
    s.sync()
    page, ep = _page(s)
    assert s.status() == "artist" and s.states() == {"tofa": "sent", "jellyfin": "sent"} and page["restorable"] == 1
    assert s.client.post("/api/shows/bulk/count", json={"show_ids": [s.show]}).json()["restore"] == 1
    assert s.client.post(f"/api/shows/{s.show}/restore", json={}).json()["queued"] == 1
    _drain()
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs) and s.states() == {"tofa": "artist", "jellyfin": "artist"}
    assert _page(s)[0]["restorable"] == 0


def test_nothing_offered_when_the_original_isnt_the_artists(s):
    """The artist's card came after FrameTxt's, so Restore would bring an ordinary still back."""
    s.aura_has()
    _ignore(s, True)
    page, _ = _page(s)
    assert page["restorable"] == 1 and page["aura"]["put_back"] == 0
    assert s.client.put(f"/api/shows/{s.show}/aura", json={"off": False, "put_back": True}).json()["queued"] == 0


def test_laying_out_over_an_artists_card_never_uses_it_as_the_still(s):
    """Two titles on one card: the artist's card on Plex was used as the still."""
    from app import assets, stills
    from app.db import session_scope
    from app.models import Asset, Card, Episode, Still

    _over_the_artists(s)
    theirs = _again(s.theirs)
    with session_scope() as db:  # saved as a still by an older version, and the best looking one
        stills._store(db, db.get(Episode, s.ep), "plex", theirs).quality_score = 1.0
    for body in ({}, {"refresh_stills": True}):
        assert s.client.post(f"/api/episodes/{s.ep}/layout", json=body).json()["queued"] == 1
        _drain()
        with session_scope() as db:
            assert db.get(Card, s.card).status == "needs_review"
            used = db.query(Still).filter_by(episode_id=s.ep, chosen=True).one()
            assert assets.abs_path(db.get(Asset, used.asset_id)).read_bytes() != theirs


@pytest.mark.parametrize("how", ["ignored", "aura_off"])
def test_restore_stays_while_another_server_has_the_card(s, how):
    """The artist's card came back on Plex only; then AURA is ignored or switched off."""
    _over_the_artists(s)
    _ignore(s, False)
    s.plex.change_thumb(f"10{s.n}", _again(s.theirs, 80))
    s.sync()
    assert s.status() == "artist" and s.states() == {"tofa": "sent", "jellyfin": "sent"}
    if how == "ignored":
        _ignore(s, True)
        assert _page(s)[0]["aura"]["put_back"] == 1
    else:
        s.client.put("/api/aura", json={"on": False, "url": s.aura.url})
    assert s.status() == "needs_review" and _page(s)[0]["restorable"] == 1
    assert s.client.get(f"/api/cards/{s.card}").json()["card"]["restorable"]
    on_plex = _on_plex(s)
    _restore(s)
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs) and _same(s.jellyfin.pictures[gid(100 + s.n)], s.theirs)
    assert _on_plex(s) == on_plex and s.status() == "needs_review", "Restore doesn't approve it"
    assert _page(s)[0]["restorable"] == 0


@pytest.mark.parametrize("cancel", [False, True])
def test_laying_out_after_a_failed_restore_keeps_restore(s, monkeypatch, cancel):
    from app import worker
    from app.db import session_scope
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient

    s.aura_has()
    s.on_tofa()
    s.sync()
    _use_frametxts(s, "tofa")

    def refuse(self, *_a):
        raise ServerError("Tofa is full")

    with monkeypatch.context() as mp:
        mp.setattr(TofaClient, "upload_thumb", refuse)
        _restore(s)
    s.client.post(f"/api/episodes/{s.ep}/layout", json={})
    _drain()
    assert s.status() == "needs_review" and _page(s)[0]["restorable"] == 1
    if cancel:
        assert s.client.post(f"/api/cards/{s.card}/restore").status_code == 200
        with session_scope() as db:
            worker.cancel_queued(db)
        assert s.status() == "needs_review"
    _restore(s)
    assert _same(s.tofa.picture(uid(100 + s.n)), s.theirs) and s.status() == "needs_review"


def test_restore_on_a_main_tofa(client, fake_tofa, fake_aura):  # noqa: F811
    """Tofa as the main server doesn't go back to the artist's upload by itself either."""
    from test_tofa import _setup

    show, eps = _setup(client, fake_tofa)
    ep, n = eps[0], eps[0]["number"]
    fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: (200, _noise(3)))
    fake_aura.show([(1, n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    fake_tofa.change_picture(uid(100 + n), _again(_noise(3)))
    client.post("/api/sync")
    _on(client, fake_aura)
    assert _status(client, ep["card_id"]) == "artist"
    show_id = client.get(f"/api/cards/{ep['card_id']}").json()["episode"]["show_id"]
    client.put(f"/api/shows/{show_id}/aura", json={"off": True})
    _send(client, ep["card_id"])
    assert fake_tofa.picture(uid(100 + n)) == client.get(f"/api/cards/{ep['card_id']}/render").content
    assert client.put(f"/api/shows/{show_id}/aura", json={"off": False, "put_back": True}).json()["queued"] == 1
    _drain()
    assert _same(fake_tofa.picture(uid(100 + n)), _noise(3)) and _status(client, ep["card_id"]) == "artist"


def test_another_apps_upload_comes_back_on_a_main_tofa(client, fake_tofa):  # noqa: F811
    from test_tofa import _setup

    _, eps = _setup(client, fake_tofa)
    n = eps[0]["number"]
    fake_tofa.change_picture(uid(100 + n), _other())
    client.post("/api/sync")
    _send(client, eps[0]["card_id"])
    client.post(f"/api/cards/{eps[0]['card_id']}/restore")
    _drain()
    assert _same(fake_tofa.picture(uid(100 + n)), _other())


# -- a main server that can't say where a picture is from (#162) ------------------------------------------


@pytest.fixture
def on_jellyfin(client, fake_jellyfin, fake_aura):  # noqa: F811
    """Jellyfin as the main server, with a set for its first episode. AURA dates a set that's only saved like one it sent."""
    from test_jellyfin import _setup

    _setup(client, fake_jellyfin)
    fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: (200, _noise(3)))
    fake_aura.show([(1, 1)], rating_key=gid(100), downloaded="2099-01-01T00:00:00Z", modified=OLD)
    return fake_jellyfin


def _first(client):  # noqa: F811
    return next(e for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights"
                for season in client.get(f"/api/shows/{s['id']}").json()["seasons"] for e in season["episodes"]
                if (e["season"], e["number"]) == (1, 1))


def test_only_saved_isnt_showing_on_a_main_jellyfin(client, fake_aura, on_jellyfin):  # noqa: F811
    _on(client, fake_aura)
    assert not _first(client)["artist_covers"]
    on_jellyfin.change_picture(gid(101), _again(_noise(3)))
    client.post("/api/sync")
    assert _first(client)["artist_covers"]
    on_jellyfin.change_picture(gid(101), _other())
    client.post("/api/sync")
    assert not _first(client)["artist_covers"]


@pytest.mark.parametrize("theirs", [True, False])
def test_what_replaced_a_card_on_a_main_jellyfin(client, fake_aura, on_jellyfin, theirs):  # noqa: F811
    _on(client, fake_aura)
    client.post(f"/api/episodes/{_first(client)['id']}/layout", json={})
    _drain()
    card = _first(client)["card_id"]
    _send(client, card)
    on_jellyfin.change_picture(gid(101), _again(_noise(3)) if theirs else _other())
    client.post("/api/sync")
    assert _status(client, card) == ("artist" if theirs else "stale")
    assert _first(client)["artist_covers"] == theirs


def test_a_main_jellyfin_is_looked_at_again_when_it_couldnt_be_told(client, fake_aura, on_jellyfin):  # noqa: F811
    """Until the artist's image can be read, AURA's word counts: nothing goes over what may be their card."""
    image = fake_aura.routes.pop(("GET", "/api/images/mediux/item"))
    _on(client, fake_aura)
    assert _first(client)["artist_covers"]
    fake_aura.routes[("GET", "/api/images/mediux/item")] = image
    client.post("/api/sync")
    assert not _first(client)["artist_covers"]


@pytest.mark.parametrize("older", [False, True])
def test_restore_on_a_main_jellyfin_when_it_couldnt_be_told(client, fake_aura, on_jellyfin, older):  # noqa: F811
    """`older`: FrameTxt's card was there before, so there's an original from before both."""
    fake_aura.routes.pop(("GET", "/api/images/mediux/item"))
    card = _first(client)["card_id"]
    if older:
        _send(client, card)
    on_jellyfin.change_picture(gid(101), _again(_noise(3)))
    _on(client, fake_aura)
    client.post("/api/sync")
    assert _first(client)["artist_covers"] and _status(client, card) == "artist"
    client.post(f"/api/episodes/{_first(client)['id']}/layout", json={})
    _drain()
    assert client.post(f"/api/cards/{card}/pick", json={"use": "frametxt"}).status_code == 200
    _drain()
    assert _status(client, card) == "applied"
    assert on_jellyfin.pictures[gid(101)] == client.get(f"/api/cards/{card}/render").content
    client.post(f"/api/cards/{card}/restore")
    _drain()
    assert _same(on_jellyfin.pictures[gid(101)], _noise(3)) and _status(client, card) == "artist"


@pytest.mark.parametrize("readable", [True, False])
def test_an_earlier_version_still_shows_on_a_main_jellyfin(client, fake_aura, on_jellyfin, readable):  # noqa: F811
    """The artist changed a card that's showing. Until AURA puts the new one there, it's still the artist's."""
    on_jellyfin.change_picture(gid(101), _again(_noise(3)))
    _on(client, fake_aura)
    assert _first(client)["artist_covers"]
    answer = (200, _lettered(_noise(3), (0.05, 0.3, 0.95, 0.9))) if readable else (500, {"status": "error", "error": {"message": "gone"}})
    fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: answer)
    fake_aura.show([(1, 1)], rating_key=gid(100), downloaded=OLD, modified="2026-12-30T00:00:00Z")
    for _ in range(2):
        client.post("/api/sync")
        assert _first(client)["artist_covers"]
    on_jellyfin.change_picture(gid(101), _other())
    client.post("/api/sync")
    assert not _first(client)["artist_covers"]


def test_what_an_older_version_got_wrong_is_put_right(client, fake_aura, on_jellyfin):  # noqa: F811
    """After migration 0032: known for this picture, but not for sure."""
    from app.db import session_scope
    from app.models import ArtistCard

    _on(client, fake_aura)
    with session_scope() as db:
        db.query(ArtistCard).update({"on_server": True, "judged_image": None})
    assert _first(client)["artist_covers"]
    client.post("/api/sync")
    assert not _first(client)["artist_covers"]


@pytest.mark.parametrize("upgraded", [False, True])
def test_a_guess_doesnt_outlive_restore_on_a_main_jellyfin(client, fake_aura, on_jellyfin, upgraded):  # noqa: F811
    """Picked over a set that was only saved, while that couldn't be told. `upgraded`: before migration 0032."""
    from app.db import session_scope
    from app.models import ArtistCard

    image = fake_aura.routes.pop(("GET", "/api/images/mediux/item"))
    on_jellyfin.change_picture(gid(101), _other())
    _on(client, fake_aura)
    client.post(f"/api/episodes/{_first(client)['id']}/layout", json={})
    _drain()
    card = _first(client)["card_id"]
    client.post(f"/api/cards/{card}/pick", json={"use": "frametxt"})
    _drain()
    assert _status(client, card) == "applied"
    if upgraded:
        with session_scope() as db:
            db.query(ArtistCard).update({"in_original": None, "judged_image": None})
    fake_aura.routes[("GET", "/api/images/mediux/item")] = image
    client.post(f"/api/cards/{card}/restore")
    _drain()
    client.post("/api/sync")
    assert not _first(client)["artist_covers"] and _status(client, card) != "artist"


# -- episodes with only an artist's card (#84) --------------------------------------------------


@pytest.fixture
def bare(s):
    """Another episode, which FrameTxt never made a card for, with an artist's card on Plex and Tofa."""
    from app.db import session_scope
    from app.models import Card, Episode

    with session_scope() as db:
        ep = db.query(Episode).filter(Episode.show_id == s.show, Episode.id != s.ep, Episode.number.is_not(None)).order_by(Episode.number).first()
        s.bare, s.m = ep.id, ep.number
        db.query(Card).filter_by(episode_id=ep.id).delete()
    s.images[f"img-1-{s.m}"] = s.theirs
    s.aura.show([(1, s.m)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.plex.change_thumb(f"10{s.m}", _again(s.theirs))
    s.tofa.change_picture(uid(100 + s.m), _again(s.theirs))
    return s


def _row(s):
    return next(e for x in s.client.get(f"/api/shows/{s.show}").json()["seasons"] for e in x["episodes"] if e["id"] == s.bare)


def _badges(s):
    row = _row(s)
    return {"main": (row["main"] or {}).get("state"), **{o["kind"]: (o["state"], o["artist_there"]) for o in row["others"]}}


def _reads(fake, part):
    return sum(part in str(r) for r in fake.requests)


def test_badges_with_only_an_artists_card(bare):
    s = bare
    behind = {k: s.counts(k)["to_send"] for k in ("tofa", "jellyfin")}
    s.sync()
    assert _badges(s)["main"] is None, "AURA is off: as before"
    _on(s.client, s.aura)
    assert _badges(s) == {"main": "artist", "tofa": ("artist", True), "jellyfin": ("", False)}
    assert {k: s.counts(k)["to_send"] for k in behind} == behind
    # Nothing changed: no picture is downloaded again, from AURA or from the servers.
    asked, images = s.asked(), _reads(s.tofa, "/cache/images/stills") + _reads(s.jellyfin, "/Images/")
    s.sync()
    assert s.asked() == asked and _reads(s.tofa, "/cache/images/stills") + _reads(s.jellyfin, "/Images/") == images
    # AURA puts it on Jellyfin too, and something else goes on Tofa.
    s.jellyfin.change_picture(gid(100 + s.m), _again(s.theirs))
    s.tofa.change_picture(uid(100 + s.m), _other())
    s.sync()
    assert _badges(s) == {"main": "artist", "tofa": ("", False), "jellyfin": ("artist", True)}
    # Off and on again
    s.client.put(f"/api/shows/{s.show}/aura", json={"off": True})
    assert _badges(s)["main"] is None and _badges(s)["jellyfin"][0] == ""
    s.client.put(f"/api/shows/{s.show}/aura", json={"off": False})
    assert _badges(s)["main"] == "artist" and _badges(s)["jellyfin"][0] == "artist"


def test_the_main_server_doesnt_show_it(bare):
    s = bare
    s.plex.change_thumb(f"10{s.m}", _other())
    s.aura.show([(1, s.m)], downloaded=None, modified=OLD)
    from app import aura

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(aura, "is_artists", lambda *_a: False)
        _on(s.client, s.aura)
    assert _badges(s)["main"] == "no_artist" and _badges(s)["tofa"] == ("artist", True)


@pytest.mark.parametrize("how", ["sync", "check"])
def test_a_large_first_check(bare, monkeypatch, how):
    """It says how far it is, and one picture that can't be read doesn't stop the others."""
    from app import aura
    from app.servers import links
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient as Tofa

    s = bare
    from app.db import session_scope
    from app.models import Episode

    with session_scope() as db:
        numbers = [n for (n,) in db.query(Episode.number).filter(Episode.show_id == s.show, Episode.number.is_not(None))]
    for n in numbers:
        s.images[f"img-1-{n}"] = s.theirs
        s.tofa.change_picture(uid(100 + n), _again(s.theirs))
    s.aura.show([(1, n) for n in numbers], downloaded=OLD, modified=OLD)
    monkeypatch.setattr(links, "PROGRESS_FROM", 1)
    said, real_say = [], aura.show_progress
    monkeypatch.setattr(aura, "show_progress", lambda t: (said.append(t), real_say(t)))
    broken = s.tofa.episode(uid(100 + s.m))["selected"]
    real = Tofa.image

    def image(self, ref, *a):
        if ref == broken:
            raise ServerError("no picture")
        return real(self, ref, *a)

    with monkeypatch.context() as mp:
        mp.setattr(Tofa, "image", image)
        _on(s.client, s.aura)
        if how == "check":
            s.client.post("/api/aura/check")
        else:
            s.sync()
    assert any(t and "on Tofa (" in t and " of " in t for t in said) and said[-1] is None and aura.progress() is None
    assert _badges(s)["tofa"] == ("", None) and s.states()["tofa"] == "artist"
    s.sync()
    assert _badges(s)["tofa"] == ("artist", True), "the next check looks at it again"


@pytest.mark.parametrize("away", [False, True])
def test_many_pictures_that_cant_be_read(bare, monkeypatch, away):
    """Bad pictures never stop the check or fail the sync. A server that went away isn't asked for all of them."""
    from app.servers.base import ServerError
    from app.servers.tofa import TofaClient

    s = bare
    asked = []

    def image(self, ref, *_a):
        asked.append(ref)
        raise ServerError("no", kind="unreachable" if away else "not_found")

    def identity(self, timeout=None):
        raise ServerError("no", kind="unreachable")

    s.aura.show([(1, n) for n in (1, 2, 3)], downloaded=OLD, modified=OLD)
    for n in (1, 2, 3):
        s.images[f"img-1-{n}"] = s.theirs
    _never_sent(s, "tofa")
    with monkeypatch.context() as mp:
        mp.setattr(TofaClient, "image", image)
        if away:
            mp.setattr(TofaClient, "identity", identity)
        _on(s.client, s.aura)
        asked.clear()
        s.sync()
    assert len(asked) == (1 if away else 3)
    note = next(x for x in s.client.get("/api/servers").json()["extras"] if x["kind"] == "tofa")["sync"]
    assert "error" not in note
    s.sync()
    assert _badges(s)["tofa"] == ("artist", True)


def test_two_copies_there(client, fake_plex, fake_aura):  # noqa: F811
    """Tofa's TV copy shows the artist's card and its 4K copy doesn't."""
    from faketofa import TOKEN, FakeTofa

    ep = _plex_laid_out(client, fake_plex)[0]
    n = ep["number"]
    with FakeTofa(four_k=True) as tofa:
        add_server(client, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOKEN})
        client.post("/api/sync")
        fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: (200, _noise(3)))
        fake_aura.show([(1, n)], downloaded=OLD, modified=OLD)
        tofa.change_picture(uid(100 + n), _again(_noise(3)))
        _on(client, fake_aura)
        client.post("/api/sync")
        there = _servers(client, ep["card_id"])["tofa"]
    assert (there["copies"], there["artist_copies"], there["state"]) == (2, 1, "")


def test_only_the_main_server(client, fake_plex, fake_aura):  # noqa: F811
    eps = _plex_laid_out(client, fake_plex)
    _on(client, fake_aura)
    show = client.get(f"/api/cards/{eps[0]['card_id']}").json()["episode"]["show_id"]
    out = client.get(f"/api/shows/{show}").json()
    assert out["servers"] == [] and all("main" not in e for x in out["seasons"] for e in x["episodes"])


def test_an_item_that_goes_away_there(bare):
    """Nothing was ever sent through it, so its badge goes with it."""
    s = bare
    _on(s.client, s.aura)
    assert _badges(s)["tofa"][0] == "artist"
    s.tofa.episodes[:] = [e for e in s.tofa.episodes if e["id"] != uid(100 + s.m)]
    s.sync()
    assert next(o for o in _row(s)["others"] if o["kind"] == "tofa")["found"] is False


# -- after another server became the main one --------------------------------------------------------------


def _make_main(s, kind="tofa"):
    from unittest.mock import patch

    plan = s.client.post(f"/api/servers/{s.ids[kind]}/main/preview").json()
    agreed = {k: plan[k] for k in ("added_at", "digest")}
    with patch("app.api_server_edit.confirm_password"):  # nobody signs in here; test_make_main.py does
        r = s.client.post(f"/api/servers/{s.ids[kind]}/main", json={"password": "x", "agreed": agreed})
    assert r.status_code == 200, r.text


def _main_state(s):
    got = s.client.get(f"/api/shows/{s.show}").json()
    return next(e for x in got["seasons"] for e in x["episodes"] if e["id"] == s.ep)["main"]["state"]


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_the_new_main_server_shows_the_artists_card(s, mode):
    s.aura_has(mode=mode)
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "artist" and s.status() == "applied"
    theirs = s.tofa.picture(uid(100 + s.n))
    _make_main(s)
    assert _main_state(s) == "artist"
    assert s.status() == ("artist" if mode == "wins" else "needs_review")
    s.client.post("/api/ready/send")
    s.client.post(f"/api/shows/{s.show}/apply", json={})
    _drain()
    assert s.tofa.picture(uid(100 + s.n)) == theirs


def test_the_artists_card_stays_on_the_old_main_server(s):
    s.aura_has(mode="ask")
    s.plex.change_thumb(f"10{s.n}", s.theirs)
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.sync()
    assert s.status() == "stale" and _main_state(s) == "artist"
    _make_main(s)
    assert _servers(s.client, s.card)["plex"]["state"] == "artist"
    s.client.put(f"/api/servers/{_servers(s.client, s.card)['plex']['server_id']}", json={"checked": True})
    s.client.post(f"/api/shows/{s.show}/apply", json={})
    s.client.post(f"/api/servers/{_servers(s.client, s.card)['plex']['server_id']}/send")
    _drain()
    assert s.plex.uploads[s.plex.episode(f"10{s.n}")["thumb"]] == s.theirs


def test_libraries_with_other_names_still_get_their_artists_cards(s):
    """AURA keeps calling the library what the old main server does."""
    from faketofa import LIBRARY_ID

    s.tofa.library_names[LIBRARY_ID] = "Series"
    s.aura_has(mode="ask")
    s.sync()
    s.on_tofa()
    s.sync()
    assert s.states()["tofa"] == "artist"
    _make_main(s)
    s.sync()
    assert _main_state(s) == "artist", "found again by a sync with the new main server"
    assert s.client.get(f"/api/shows/{s.show}").json()["aura"]["sets"] == 1


def test_a_card_that_waits_for_a_pick_still_waits(s):
    """The artist's card covered it on the old main server, and nothing of FrameTxt's is on the new one."""
    s.aura_has(mode="ask")
    s.client.post(f"/api/cards/{s.card}/restore")
    _drain()
    s.plex.change_thumb(f"10{s.n}", s.theirs)
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.sync()
    assert s.status() == "needs_review" and _main_state(s) == "artist"
    before = s.tofa.picture(uid(100 + s.n))
    _make_main(s)
    assert s.status() == "needs_review"
    s.client.post("/api/ready/send")
    _drain()
    assert s.tofa.picture(uid(100 + s.n)) == before


def test_a_card_nobody_picked_isnt_ready_to_send_after_it(s):
    """It was sent before the artist's card came to the old main server, and is gone from the new one."""
    s.aura_has(mode="ask")
    s.plex.change_thumb(f"10{s.n}", s.theirs)
    s.aura.show([(1, s.n)], downloaded="2099-01-01T00:00:00Z", modified=OLD)
    s.sync()
    assert s.status() == "stale"
    from app.db import session_scope
    from app.models import EpisodeLink

    with session_scope() as db:
        for link in db.query(EpisodeLink).filter_by(server_id=s.ids["tofa"]):
            link.state, link.sent_version_id, link.sent_thumb = "", None, None
    _make_main(s)
    assert s.status() == "needs_review"


@pytest.mark.parametrize("looked", [False, True])
def test_an_approved_card_only_goes_where_no_artists_card_was_seen(s, looked):
    """AURA has a card for it. The new main server shows FrameTxt's last one, or has the artist's since the last sync."""
    s.aura_has(mode="ask")
    s.sync()
    s.client.post(f"/api/episodes/{s.ep}/layout", json={"force": True})
    _drain()
    s.client.post(f"/api/cards/{s.card}/approve")
    if not looked:
        s.on_tofa()
    assert s.status() == "approved"
    before = len(s.tofa.files)
    plan = s.client.post(f"/api/servers/{s.ids['tofa']}/main/preview").json()
    assert plan["to_send"] == int(looked)
    _make_main(s)
    assert s.status() == ("approved" if looked else "needs_review")
    s.client.post("/api/ready/send")
    _drain()
    assert s.status() == ("applied" if looked else "needs_review")
    assert looked or len(s.tofa.files) == before


def test_sending_when_the_artists_card_couldnt_be_checked(s):
    """After Make main it can be unknown whether the new main server shows the artist's card."""
    from app.db import session_scope
    from app.models import ArtistCard, Card

    s.aura_has(mode="ask")
    s.sync()
    _make_main(s)
    with session_scope() as db:
        db.query(ArtistCard).filter_by(episode_id=s.ep).one().on_server = None
        card = db.get(Card, s.card)  # never sent there, so there's a picture to back up first
        card.applied_version_id = card.episode.original_thumb_asset_id = None
    s.client.post(f"/api/episodes/{s.ep}/layout", json={"force": True})
    _drain()
    s.client.post(f"/api/cards/{s.card}/approve")
    s.client.post(f"/api/cards/{s.card}/apply")
    _drain()
    assert s.status() == "applied" and s.client.get("/api/queue").json()["summary"]["failed"] == 0


@pytest.mark.parametrize("theirs", [True, False])
def test_a_guess_doesnt_outlive_the_swap(client, fake_aura, on_jellyfin, fake_tofa, theirs):  # noqa: F811
    """The old main server was a Jellyfin whose picture couldn't be compared. As another server it's looked at again."""
    from types import SimpleNamespace

    from faketofa import TOKEN

    image = fake_aura.routes.pop(("GET", "/api/images/mediux/item"))
    on_jellyfin.change_picture(gid(101), _again(_noise(3)) if theirs else _other())
    assert add_server(client, "/api/servers/tofa/api-key", {"base_url": fake_tofa.url, "api_key": TOKEN}).status_code == 200
    client.post("/api/sync")
    _on(client, fake_aura)
    client.post("/api/sync")
    assert _first(client)["artist_covers"]
    card = _first(client)["card_id"]
    _make_main(SimpleNamespace(client=client, ids={"tofa": _servers(client, card)["tofa"]["server_id"]}))
    client.post("/api/sync")
    assert _servers(client, card)["jellyfin"]["state"] == "artist", "still can't be told"
    fake_aura.routes[("GET", "/api/images/mediux/item")] = image
    client.post("/api/sync")
    assert (_servers(client, card)["jellyfin"]["state"] == "artist") == theirs


@pytest.mark.parametrize("theirs", [True, False])
@pytest.mark.parametrize("kind", ["plex", "tofa"])
def test_an_original_that_couldnt_be_told_on_the_new_main_server(client, fake_plex, fake_tofa, fake_jellyfin, fake_aura, kind, theirs):  # noqa: F811
    """Kept while AURA couldn't be read. Restore uploads it on Plex, which doesn't make it the artist's."""
    from types import SimpleNamespace

    from fakeplex import TOKEN as PLEX_TOKEN
    from faketofa import TOKEN
    from test_jellyfin import _setup

    _setup(client, fake_jellyfin)
    if kind == "plex":
        added = add_server(client, "/api/plex/manual", {"base_url": fake_plex.url, "token": PLEX_TOKEN})
    else:
        added = add_server(client, "/api/servers/tofa/api-key", {"base_url": fake_tofa.url, "api_key": TOKEN})
    assert added.status_code == 200, added.text
    if theirs:
        fake_plex.change_thumb("101", _again(_noise(3))) if kind == "plex" else fake_tofa.change_picture(uid(101), _again(_noise(3)))
    client.post("/api/sync")
    fake_aura.show([(1, 1)], rating_key=gid(100), downloaded=None, modified=OLD)
    _on(client, fake_aura)  # the artist's image can't be read yet
    card = _first(client)["card_id"]
    _send(client, card)
    server = _servers(client, card)[kind]
    assert server["state"] == "sent"
    _make_main(SimpleNamespace(client=client, ids={kind: server["server_id"]}), kind)
    client.post(f"/api/cards/{card}/restore")
    _drain()
    client.post("/api/sync")
    assert _first(client)["artist_covers"] == (kind == "plex" or theirs), "can't be told, unless Tofa says it's its own picture"
    fake_aura.routes[("GET", "/api/images/mediux/item")] = lambda r: fake_aura._authed(r, lambda _r: (200, _noise(3)))
    for _ in range(2):
        client.post("/api/sync")
        assert _first(client)["artist_covers"] == theirs and (_status(client, card) == "artist") == theirs
