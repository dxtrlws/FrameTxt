"""Artists' title cards from AURA (aura.py): matching, what's covered or waiting, stepping aside, Ask me each time,
picking FrameTxt's card, the last check before sending by itself, and matching the title style."""

import json
from datetime import timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from fakeplex import TOKEN, jpeg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

KEY = "aura-key-1"


class FakeAura(FakeHTTP):
    """AURA v1.2.0's answers, as read from its source."""

    def __init__(self) -> None:
        super().__init__({
            ("GET", "/api/health"): lambda r: (200, {"status": "success", "data": {"app_version": "v1.2.0", "status": self.state}}),
            ("GET", "/api/db"): lambda r: self._authed(r, self._db),
            ("GET", "/api/db/assets"): lambda r: self._authed(r, lambda _r: (200, {"status": "success", "data": {"assets": self.assets}})),
        })
        self.state = "ok"
        self.items: list[dict] = []
        self.assets: list[dict] = []
        self.fail: str | None = None

    def _authed(self, req, then):
        if req["headers"].get("X-Api-Key") != KEY:
            return 401, {"message": "Unauthorized"}
        return then(req)

    def _db(self, req):
        if self.fail:
            return 500, {"status": "error", "error": {"function": "GetAll", "line_number": 1, "message": self.fail}}
        want = req["query"].get("item_tmdb_id")
        items = [i for i in self.items if not want or want in i["media_item"]["tmdb_id"]]
        return 200, {"status": "success", "data": {"items": items, "total_items": len(items)}}

    def show(self, episodes, *, rating_key="100", tmdb="5001", library="TV Shows", creator="NorthPier", set_id="s1",
             titlecard=True, downloaded="2026-01-05T03:12:00.123456789Z", modified="2026-01-04T00:00:00Z", extra=()):
        """Save a set with a card for each (season, episode)."""
        self.items = [i for i in self.items if i["media_item"]["rating_key"] != rating_key]
        self.items.append({
            "media_item": {"tmdb_id": tmdb, "library_title": library, "rating_key": rating_key, "type": "show", "title": "x"},
            "poster_sets": [{
                "id": set_id, "title": "Title cards", "type": "show", "creator": creator, "date_updated": modified,
                "images": [
                    {"id": f"img-{s}-{n}", "type": "titlecard", "modified": modified, "src": "", "item_tmdb_id": tmdb,
                     "season_number": s, "episode_number": n} for s, n in episodes
                ] + list(extra),
                "last_downloaded": downloaded, "selected_types": {"titlecard": titlecard}, "auto_download": True, "to_delete": False,
            }],
        })


@pytest.fixture
def fake_aura():
    """FrameTxt may only read from AURA, whatever a test does with it."""
    with FakeAura() as a:
        yield a
        assert {r["method"] for r in a.requests} <= {"GET"}


@pytest.fixture
def client(monkeypatch, fake_plex):
    import app.main as main
    from app import aura, sync

    fake_plex.real_posters = True
    real_start, real_check = sync.start_sync, aura.start_check
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    monkeypatch.setattr(aura, "start_check", lambda: real_check(background=False))
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _connect(client, fake_plex, auto_apply=False):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    lib = client.get("/api/libraries").json()["libraries"][0]
    client.put("/api/libraries", json={"libraries": [{"id": lib["id"], "enabled": True, "auto_apply": auto_apply}]})
    client.post("/api/sync")


def _on(client, fake_aura, **more):
    r = client.put("/api/aura", json={"on": True, "url": fake_aura.url, "key": KEY, "wait_days": 0, **more})
    assert r.status_code == 200, r.text
    return r.json()


def _show(client, title="Harbor Lights"):
    row = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == title)
    return row, client.get(f"/api/shows/{row['id']}").json()


def _eps(client, title="Harbor Lights"):
    _, detail = _show(client, title)
    return {(e["season"], e["number"]): e for s in detail["seasons"] for e in s["episodes"]}


def _actions(client):
    return [e["action"] for e in client.get("/api/events").json()["events"]]


def _artist_applies(fake_plex, *keys, seed=77):
    for rk in keys:
        fake_plex.change_thumb(rk, jpeg(seed)[:-2] + b"\xff\xd9")
    return fake_plex


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()


def _noise(seed):
    """A picture nothing like FrameTxt's cards (jpeg() looks a lot like the still under them)."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.effect_noise((640, 360), 90 + seed).point(lambda p: 255 - p // 3).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


# -- the connection -----------------------------------------------------------------


def test_connection_is_tried_before_saving(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    r = client.put("/api/aura", json={"on": True, "url": fake_aura.url, "key": "wrong"})
    assert r.status_code == 409 and "didn't accept the API key" in r.json()["detail"]
    assert client.get("/api/aura").json()["on"] is False
    t = client.post("/api/aura/test", json={"url": "127.0.0.1:9", "key": KEY}).json()
    assert not t["ok"] and t["kind"] == "unreachable"
    assert client.post("/api/aura/test", json={"url": fake_aura.url}).status_code == 422  # no key saved yet
    fake_aura.state = "setup"
    assert client.post("/api/aura/test", json={"url": fake_aura.url, "key": KEY}).json()["kind"] == "not_ready"
    fake_aura.state = "ok"
    out = _on(client, fake_aura)
    assert out["on"] and out["has_key"] and out["last"]["version"] == "v1.2.0" and KEY not in json.dumps(out)
    # The key is kept encrypted, and never leaves in the settings file unless asked for.
    from app.db import session_scope
    from app.models import Setting

    with session_scope() as db:
        assert db.get(Setting, "aura.key").encrypted and KEY not in db.get(Setting, "aura.key").value
    assert KEY not in client.get("/api/data/export").text and "aura.last" not in client.get("/api/data/export").text


def test_off_changes_nothing(client, fake_plex, fake_aura):
    fake_aura.show([(1, 1), (1, 2)])
    _artist_applies(fake_plex, "101", "102")
    _connect(client, fake_plex)
    row, detail = _show(client)
    assert row["coverage"] is None and detail["aura"] is None and client.get("/api/status").json()["aura"] is None
    assert client.post(f"/api/shows/{row['id']}/layout", json={}).json()["queued"] == 2
    assert not fake_aura.requests


# -- matching and what's covered -----------------------------------------------------


def test_covered_only_when_the_server_shows_it(client, fake_plex, fake_aura):
    # AURA has cards for E1 and E2, but Plex still shows its own picture for E2.
    fake_aura.show([(1, 1), (1, 2), (9, 9)])
    _artist_applies(fake_plex, "101")
    _connect(client, fake_plex)
    _on(client, fake_aura)
    eps = _eps(client)
    assert eps[1, 1]["artist"] == {"creator": "NorthPier", "set_title": "Title cards"} and eps[1, 1]["artist_covers"]
    assert eps[1, 2]["artist"] is None
    row, detail = _show(client)
    assert row["coverage"] == {"artist": 1, "frametxt": 0, "missing": 1}  # E3 has no real title yet
    assert detail["aura"] == {"off": False, "creator": "NorthPier", "sets": 1, "suggest_style": False, "put_back": 0}
    assert client.get("/api/aura").json()["counts"]["artist"] == 1
    # The server isn't asked again while nothing changed.
    before = sum("/posters" in r for r in fake_plex.requests)
    client.post("/api/sync")
    assert sum("/posters" in r for r in fake_plex.requests) == before
    # AURA puts E2's there: the next sync sees it.
    _artist_applies(fake_plex, "102")
    client.post("/api/sync")
    assert _eps(client)[1, 2]["artist_covers"]


def test_matching(client, fake_plex, fake_aura):
    other = {"id": "o", "type": "titlecard", "modified": "", "item_tmdb_id": "999", "season_number": 1, "episode_number": 2}
    poster = {"id": "p", "type": "poster", "item_tmdb_id": "5001", "season_number": 1, "episode_number": 2}
    # No rating key: matched by TMDB id in the library of the same name.
    fake_aura.show([(1, 1)], rating_key="", extra=[other, poster])
    _artist_applies(fake_plex, "101", "102")
    _connect(client, fake_plex)
    _on(client, fake_aura)
    assert [k for k, e in _eps(client).items() if e["artist"]] == [(1, 1)]
    for change in ({"library": "TV Shows 4K"}, {"titlecard": False}, {"tmdb": "50011"}):
        fake_aura.items = []
        fake_aura.show([(1, 1)], **{"rating_key": "", **change})
        client.post("/api/aura/check")
        assert not any(e["artist"] for e in _eps(client).values()), change
    # A single image saved without its set
    fake_aura.items = []
    fake_aura.assets = [
        {"id": "a", "type": "titlecard", "tmdb_id": "5001", "library_title": "TV Shows", "season_number": 1, "episode_number": 2,
         "creator": "Solo", "last_downloaded": "2026-01-05T00:00:00Z", "removed": False},
        {"id": "b", "type": "titlecard", "tmdb_id": "5001", "library_title": "TV Shows", "season_number": 1, "episode_number": 1,
         "creator": "Solo", "removed": True},
    ]
    client.post("/api/aura/check")
    assert {k: e["artist"]["creator"] for k, e in _eps(client).items() if e["artist"]} == {(1, 2): "Solo"}


def test_media_folder_and_agent_pictures(client, fake_plex, fake_aura):
    fake_aura.show([(1, 1), (1, 2)])
    fake_plex.media_folder.add("101")
    _artist_applies(fake_plex, "101")
    _connect(client, fake_plex)
    _on(client, fake_aura)
    eps = _eps(client)
    assert eps[1, 1]["artist_covers"] and not eps[1, 2]["artist_covers"]


def test_aura_down_keeps_what_was_known(client, fake_plex, fake_aura):
    fake_aura.show([(1, 1)])
    _artist_applies(fake_plex, "101")
    _connect(client, fake_plex)
    _on(client, fake_aura)
    fake_aura.fail = "database is locked"
    client.post("/api/sync")
    out = client.get("/api/aura").json()
    assert "database is locked" in out["last"]["error"] and out["last"]["ok_at"]
    assert client.get("/api/sync").json()["job"]["status"] == "succeeded"
    assert _eps(client)[1, 1]["artist_covers"]
    from app import health

    item = next(i for i in health.check()["items"] if i["key"] == "aura")
    assert item["state"] == "warning" and item["fix"]["page"] == "aura"
    fake_aura.fail = None
    assert next(i for i in health.check()["items"] if i["key"] == "aura")["state"] == "ok"


def test_bulk_actions_leave_covered_episodes_alone(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    fake_aura.show([(1, 1)])
    _artist_applies(fake_plex, "101")
    _on(client, fake_aura)
    eps = _eps(client)
    assert eps[1, 1]["status"] == "artist" and eps[1, 2]["status"] == "needs_review"
    assert client.get("/api/review").json()["count"] == 1 and client.get("/api/status").json()["review_count"] == 1
    r = client.post(f"/api/shows/{row['id']}/layout", json={"force": True}).json()
    assert r["queued"] == 1 and r["skipped_artist"] == 1
    assert client.get(f"/api/shows/{row['id']}/layout/count?force=true").json()["episodes"] == 0  # E2 is queued
    _drain()
    count = client.post("/api/shows/bulk/count", json={"show_ids": [row["id"]]}).json()
    assert count["redo"] == 1 and count["approve"] == 1
    assert client.post(f"/api/shows/{row['id']}/approve", json={}).json()["approved"] == 1
    assert client.post(f"/api/shows/{row['id']}/apply", json={}).json()["queued"] == 1
    _drain()
    assert client.post(f"/api/shows/{row['id']}/restore", json={}).json()["queued"] == 1  # not the artist's


# -- an artist's card arrives --------------------------------------------------------


def _handover(client, fake_plex, fake_aura, **more):
    """E1's card is on Plex; then AURA puts the artist's over it."""
    _connect(client, fake_plex)
    _on(client, fake_aura, **more)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    _send(client, card_id)
    assert _eps(client)[1, 1]["status"] == "applied"
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    fake_plex.change_thumb("101", _noise(1))
    client.post("/api/sync")
    return row, card_id


def test_artist_takes_over_a_sent_card(client, fake_plex, fake_aura, notifications_stay_here):
    row, card_id = _handover(client, fake_plex, fake_aura)
    ep = _eps(client)[1, 1]
    assert ep["status"] == "artist" and ep["artist_covers"]
    d = client.get(f"/api/cards/{card_id}").json()
    assert d["artist"]["creator"] == "NorthPier" and d["artist"]["covers"] and d["card"]["applied_version_id"] is None
    assert [h["action"] for h in d["artist"]["history"]][:2] == ["artist_took_over", "card_applied"]
    acts = _actions(client)
    assert "artist_took_over" in acts and "plex_changed" not in acts and "plex_taken_over" not in acts
    assert not any("replaced" in t for _, t, _ in notifications_stay_here)
    assert card_id not in [i["card_id"] for i in client.get("/api/review").json()["items"]]


def test_something_else_replacing_a_card_still_goes_to_review(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)], downloaded="2020-01-01T00:00:00Z")  # AURA did nothing since the card was sent
    _on(client, fake_aura)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    _send(client, _eps(client)[1, 1]["card_id"])
    fake_plex.change_thumb("101", _noise(1))
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["status"] == "stale" and ep["artist"] is None and "plex_changed" in _actions(client)


def test_cards_already_in_review_or_taken_over_step_aside(client, fake_plex, fake_aura):
    """What AURA did before this was turned on: its cards sent FrameTxt's to Review."""
    _connect(client, fake_plex)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    _send(client, card_id)
    fake_plex.change_thumb("101", _noise(1))
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "stale"
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    _on(client, fake_aura)
    assert _eps(client)[1, 1]["status"] == "artist"


def test_stops_being_covered(client, fake_plex, fake_aura):
    row, card_id = _handover(client, fake_plex, fake_aura)
    before = len(fake_plex.uploads)
    fake_aura.items = []
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["status"] == "needs_review" and ep["artist"] is None and "artist_gone" in _actions(client)
    _drain()
    assert len(fake_plex.uploads) == before  # nothing is sent by itself


def test_ask_me_each_time(client, fake_plex, fake_aura):
    row, card_id = _handover(client, fake_plex, fake_aura, mode="ask")
    assert _eps(client)[1, 1]["status"] == "stale"
    item = next(i for i in client.get("/api/review").json()["items"] if i["card_id"] == card_id)
    assert item["artist"] == "NorthPier"
    # Bulk approve and send leave the pick to you.
    client.post(f"/api/shows/{row['id']}/approve", json={})
    assert _eps(client)[1, 1]["status"] == "stale"
    assert client.post(f"/api/shows/{row['id']}/apply", json={}).json()["queued"] == 1  # E2
    _drain()
    assert client.post(f"/api/cards/{card_id}/pick", json={"use": "artist"}).json()["card"]["status"] == "artist"
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "artist"  # asked once for this card


def test_switching_from_ask_to_wins_settles_review(client, fake_plex, fake_aura):
    _handover(client, fake_plex, fake_aura, mode="ask")
    client.put("/api/aura", json={"on": True, "url": fake_aura.url, "wait_days": 0, "mode": "wins"})
    assert _eps(client)[1, 1]["status"] == "artist"


def test_use_frametxts_card_instead(client, fake_plex, fake_aura):
    row, card_id = _handover(client, fake_plex, fake_aura)
    theirs = fake_plex.uploads[fake_plex.episode("101")["thumb"]]
    r = client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"}).json()
    assert r["queued"] == 1
    _drain()
    for _ in range(2):  # later checks leave it
        client.post("/api/sync")
        ep = _eps(client)[1, 1]
        assert ep["status"] == "applied" and not ep["artist_covers"]
    assert fake_plex.uploads[fake_plex.episode("101")["thumb"]] == client.get(f"/api/cards/{card_id}/render").content
    # AURA puts the artist's back when the set is updated: Review, each time, and never "taken over".
    for n in (2, 3):
        fake_aura.show([(1, 1)], downloaded=f"209{n}-01-01T00:00:00Z", modified=f"209{n}-01-01T00:00:00Z")
        fake_plex.change_thumb("101", _noise(n))
        client.post("/api/sync")
        assert _eps(client)[1, 1]["status"] == "stale"
        client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
        _drain()
    # Restore brings the artist's card back, not the picture from before both.
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    from app.plex_apply import same_picture

    now = fake_plex.uploads[fake_plex.episode("101")["thumb"]]
    assert now != theirs and same_picture(now, _noise(3))
    client.post("/api/sync")
    assert _eps(client)[1, 1]["artist_covers"] and _eps(client)[1, 1]["status"] == "artist"


def _original(ep_id):
    from app import assets
    from app.db import session_scope
    from app.models import Asset, Episode

    with session_scope() as db:
        return assets.abs_path(db.get(Asset, db.get(Episode, ep_id).original_thumb_asset_id)).read_bytes()


def test_an_artists_card_plex_doesnt_have_keeps_the_older_original(client, fake_plex, fake_aura):
    row, card_id = _handover(client, fake_plex, fake_aura)
    ep_id = _eps(client)[1, 1]["id"]
    before = _original(ep_id)
    fake_plex.missing.add(fake_plex.episode("101")["thumb"])
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    assert _eps(client)[1, 1]["status"] == "applied" and _original(ep_id) == before


def test_a_picture_that_changed_after_the_artists_isnt_sent_over(client, fake_plex, fake_aura):
    """What's there now may not be the artist's: nothing is sent, and the older original stays."""
    row, card_id = _handover(client, fake_plex, fake_aura)
    ep_id = _eps(client)[1, 1]["id"]
    before = _original(ep_id)
    fake_plex.missing.add(fake_plex.episode("101")["thumb"])
    fake_plex.change_thumb("101", _noise(9))
    theirs = fake_plex.episode("101")["thumb"]
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    assert fake_plex.episode("101")["thumb"] == theirs and _original(ep_id) == before


def _comes_back(client, fake_plex, fake_aura, **more):
    """FrameTxt's card was picked over the artist's and sent; then AURA puts the artist's back."""
    row, card_id = _handover(client, fake_plex, fake_aura, **more)
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "applied" and not _eps(client)[1, 1]["artist_pick"]
    fake_aura.show([(1, 1)], downloaded="2098-01-01T00:00:00Z", modified="2098-01-01T00:00:00Z")
    fake_plex.change_thumb("101", _noise(5))
    client.post("/api/sync")
    return row, card_id


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_the_artists_card_comes_back_over_a_picked_one(client, fake_plex, fake_aura, mode):
    """It asks again, and nothing done in bulk (or approving) answers for you."""
    row, card_id = _comes_back(client, fake_plex, fake_aura, mode=mode)

    def asks():
        ep = _eps(client)[1, 1]
        return ep["artist_pick"] and client.get(f"/api/cards/{card_id}").json()["artist"]["pick"]

    assert asks()
    item = next(i for i in client.get("/api/review").json()["items"] if i["card_id"] == card_id)
    assert item["artist"] == "NorthPier" and item["artist_pick"]
    before = len(fake_plex.uploads)
    assert client.post(f"/api/cards/{card_id}/approve").status_code == 409
    count = client.post("/api/shows/bulk/count", json={"show_ids": [row["id"]]}).json()
    assert count["approve"] == 1 and count["send"] == 0  # E2
    client.post(f"/api/shows/{row['id']}/approve", json={"card_ids": [card_id]})
    client.post("/api/shows/bulk", json={"show_ids": [row["id"]], "action": "send"})
    client.post(f"/api/shows/{row['id']}/apply", json={})
    _drain()
    assert asks() and len(fake_plex.uploads) == before
    # Working on FrameTxt's card isn't picking it.
    ep = _eps(client)[1, 1]
    client.post(f"/api/cards/{card_id}/current", json={"version_id": ep["version_id"]})
    client.post("/api/sync")
    assert asks()
    client.post(f"/api/episodes/{ep['id']}/layout", json={})
    _drain()
    client.post("/api/sync")
    assert asks() and len(fake_plex.uploads) == before
    # Either answer settles it.
    assert client.post(f"/api/cards/{card_id}/pick", json={"use": "artist"}).json()["card"]["status"] == "artist"
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "artist" and not _eps(client)[1, 1]["artist_pick"]


def test_approved_before_the_update_asks_too(client, fake_plex, fake_aura):
    """"Approve and next" used to be the only button there."""
    from app.db import session_scope
    from app.models import Card

    row, card_id = _comes_back(client, fake_plex, fake_aura)
    with session_scope() as db:
        db.get(Card, card_id).status = "approved"
    assert client.post(f"/api/shows/{row['id']}/apply", json={}).json()["queued"] == 0
    client.post("/api/sync")
    assert _eps(client)[1, 1]["artist_pick"]


def test_a_pick_that_cant_be_sent_asks_again(client, fake_plex, fake_aura, monkeypatch):
    _, card_id = _comes_back(client, fake_plex, fake_aura)
    _fail_apply(monkeypatch)
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    assert _eps(client)[1, 1]["artist_pick"]
    assert client.get(f"/api/cards/{card_id}").json()["last_error"] == "No room"


def _fail_apply(monkeypatch):
    from app import worker
    from app.plex_apply import ApplyError

    def fails(*_a, **_k):
        raise ApplyError("No room", "error")

    monkeypatch.setattr(worker, "apply_card", fails)


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_trying_a_failed_send_again_leaves_the_artists_card(client, fake_plex, fake_aura, monkeypatch, mode):
    _connect(client, fake_plex)
    _on(client, fake_aura, mode=mode)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    with monkeypatch.context() as m:
        _fail_apply(m)
        client.post(f"/api/cards/{card_id}/apply")
        _drain()
    assert _eps(client)[1, 1]["status"] == "approved"
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    fake_plex.change_thumb("101", _noise(1))
    client.post("/api/sync")
    before = len(fake_plex.uploads)
    r = client.post("/api/queue/retry", json={}).json()
    assert r["retried"] == 0 and r["skipped_artist"] == 1
    _drain()
    ep = _eps(client)[1, 1]
    assert len(fake_plex.uploads) == before
    assert ep["status"] == "artist" if mode == "wins" else ep["artist_pick"]


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_the_artists_card_comes_while_a_send_waits(client, fake_plex, fake_aura, mode):
    """Say the queue was paused: the send stops instead of going over it."""
    _connect(client, fake_plex)
    _on(client, fake_aura, mode=mode)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/shows/{row['id']}/apply", json={}).json()["queued"] == 1
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    fake_plex.change_thumb("101", _noise(1))
    client.post("/api/sync")
    before = len(fake_plex.uploads)
    _drain()
    ep = _eps(client)[1, 1]
    assert len(fake_plex.uploads) == before
    assert ep["status"] == "artist" if mode == "wins" else ep["artist_pick"]


def test_a_failed_layout_keeps_the_choice(client, fake_plex, fake_aura, monkeypatch):
    from app import worker
    from app.db import session_scope
    from app.models import Card
    from app.pipeline import PipelineError

    _, card_id = _comes_back(client, fake_plex, fake_aura)

    def fails(*_a, **_k):
        raise PipelineError("No still", "error")

    monkeypatch.setattr(worker, "run_card", fails)
    client.post(f"/api/episodes/{_eps(client)[1, 1]['id']}/layout", json={})
    _drain()
    assert _eps(client)[1, 1]["artist_pick"]
    assert client.get(f"/api/cards/{card_id}").json()["last_error"] == "No still"
    with session_scope() as db:  # one that failed before the update
        db.get(Card, card_id).status = "failed"
    assert client.post(f"/api/cards/{card_id}/approve").status_code == 409
    client.post("/api/sync")
    assert _eps(client)[1, 1]["artist_pick"]


def _only_theirs(client, fake_plex, fake_aura, mode):
    """E1 shows the artist's card, and FrameTxt never made one."""
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    fake_plex.change_thumb("101", _noise(1))
    _on(client, fake_aura, mode=mode)
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["artist_covers"] and ep["card_id"] is None
    return ep["id"]


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_making_a_card_next_to_the_artists(client, fake_plex, fake_aura, mode):
    """It waits for a pick, and the artist's stays on Plex."""
    ep_id = _only_theirs(client, fake_plex, fake_aura, mode)
    shown, uploads = fake_plex.episode("101")["thumb"], len(fake_plex.uploads)
    card_id = client.post(f"/api/episodes/{ep_id}/layout", json={}).json()["card_id"]
    _drain()
    for _ in range(2):
        ep = _eps(client)[1, 1]
        assert ep["artist_pick"] and ep["status"] == "needs_review"
        assert client.get(f"/api/cards/{card_id}").json()["artist"]["pick"]
        assert fake_plex.episode("101")["thumb"] == shown and len(fake_plex.uploads) == uploads
        client.post("/api/sync")


@pytest.mark.parametrize("mode", ["wins", "ask"])
@pytest.mark.parametrize("how", ["fails", "cleared", "cancelled", "ignored"])
def test_a_first_card_that_isnt_made_leaves_the_artists(client, fake_plex, fake_aura, monkeypatch, mode, how):
    from app import worker
    from app.pipeline import PipelineError

    ep_id = _only_theirs(client, fake_plex, fake_aura, mode)
    row, _ = _show(client)

    def fails(*_a, **_k):
        raise PipelineError("No still", "error")

    monkeypatch.setattr(worker, "run_card", fails)
    bulk = client.get(f"/api/shows/{row['id']}/layout/count").json()["episodes"]
    client.post(f"/api/episodes/{ep_id}/layout", json={})
    if how == "cancelled":
        client.post("/api/queue/cancel", json={})
    if how == "ignored":
        client.put(f"/api/shows/{row['id']}/aura", json={"off": True})
    _drain()
    if how == "ignored":  # the show ignores AURA while the layout ends
        client.put(f"/api/shows/{row['id']}/aura", json={"off": False})
    if how in ("cleared", "ignored"):
        client.post("/api/queue/clear", json={})
    for _ in range(2):
        ep = _eps(client)[1, 1]
        assert ep["artist_covers"] and not ep["artist_pick"]
        assert how == "fails" or ep["status"] == "none"
        assert client.get(f"/api/shows/{row['id']}/layout/count").json()["episodes"] == bulk
        client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "none"
    assert "artist_took_over" not in _actions(client), "there was no card to take over from"


def test_a_covered_card_changed_by_hand_isnt_counted_as_replaced(client, fake_plex, fake_aura):
    """Laying out the show again leaves the episode alone, so there's nothing to warn about."""
    from app.db import session_scope
    from app.models import Card, CardVersion

    row, card_id = _handover(client, fake_plex, fake_aura, mode="wins")
    with session_scope() as db:
        db.get(CardVersion, db.get(Card, card_id).current_version_id).layout_source = "user"
    assert _eps(client)[1, 1]["artist_covers"]
    count = client.get(f"/api/shows/{row['id']}/layout/count?force=true").json()
    assert (count["episodes"], count["by_hand"]) == (1, 0)  # E2


def test_a_card_to_pick_isnt_counted_as_sent(client, fake_plex, fake_aura):
    from app import local_thumbs
    from app.db import session_scope

    row, card_id = _comes_back(client, fake_plex, fake_aura)
    assert client.get("/api/plex/summary").json() == {"on_plex": 0, "locked": 0, "changed": 0, "taken_over": 0}
    with session_scope() as db:
        assert local_thumbs.counts(db)["on_plex"] == 0
    count = client.post("/api/shows/bulk/count", json={"show_ids": [row["id"]]}).json()
    assert count["restore"] == 0 and count["restore_kept"] == 1
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    assert client.get("/api/plex/summary").json()["on_plex"] == 1


def test_a_kept_artists_card_cant_be_approved_over(client, fake_plex, fake_aura):
    _, card_id = _handover(client, fake_plex, fake_aura)
    assert client.post(f"/api/cards/{card_id}/approve").status_code == 409
    assert _eps(client)[1, 1]["status"] == "artist"


def test_restoring_a_show_leaves_an_artists_card_to_pick(client, fake_plex, fake_aura):
    row, _ = _handover(client, fake_plex, fake_aura, mode="ask")  # the original is the picture from before both
    now, before = fake_plex.episode("101")["thumb"], len(fake_plex.uploads)
    client.post(f"/api/shows/{row['id']}/restore", json={})
    _drain()
    assert _eps(client)[1, 1]["status"] == "artist"
    assert fake_plex.episode("101")["thumb"] == now and len(fake_plex.uploads) == before


@pytest.mark.parametrize("mode", ["wins", "ask"])
def test_restoring_to_the_artists_card(client, fake_plex, fake_aura, mode):
    """It's an artist's card right away, not FrameTxt's "approved" until the next sync."""
    row, card_id = _handover(client, fake_plex, fake_aura, mode=mode)
    client.post(f"/api/cards/{card_id}/pick", json={"use": "frametxt"})
    _drain()
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    for _ in range(2):
        ep = _eps(client)[1, 1]
        assert ep["status"] == "artist" and ep["artist_covers"] and not ep["artist_pick"]
        assert client.post(f"/api/shows/{row['id']}/apply", json={}).json()["queued"] == 0
        client.post("/api/sync")


def test_restored_original_isnt_the_artists(client, fake_plex, fake_aura):
    """Restore uploads the old picture again; an upload alone doesn't make it the artist's card."""
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)])
    _on(client, fake_aura)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    _send(client, card_id)
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["artist"] is None and ep["status"] == "approved"


@pytest.mark.parametrize("how", ["layout", "version"])
def test_working_on_a_covered_episode_by_hand_keeps_frametxts(client, fake_plex, fake_aura, how):
    row, card_id = _handover(client, fake_plex, fake_aura)
    ep = _eps(client)[1, 1]
    if how == "layout":
        client.post(f"/api/episodes/{ep['id']}/layout", json={})
        _drain()
    else:
        client.post(f"/api/cards/{card_id}/current", json={"version_id": ep["version_id"]})
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["status"] == "needs_review" and not ep["artist_covers"] and ep["artist"]


def test_ignoring_aura_for_a_show(client, fake_plex, fake_aura):
    row, card_id = _handover(client, fake_plex, fake_aura)
    assert client.put(f"/api/shows/{row['id']}/aura", json={"off": True}).json()["moved"] == 1
    assert _eps(client)[1, 1]["status"] == "needs_review"
    assert _show(client)[1]["aura"]["off"] is True
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "needs_review"
    client.put(f"/api/shows/{row['id']}/aura", json={"off": False})
    assert _eps(client)[1, 1]["status"] == "artist"


def test_kometa_redrawing_our_card_isnt_an_artist(client, fake_plex, fake_aura):
    import io

    from PIL import Image, ImageDraw

    _connect(client, fake_plex)
    fake_aura.show([(1, 1)], downloaded="2099-01-01T00:00:00Z")
    _on(client, fake_aura)
    client.put("/api/kometa", json={"on": True, "add": ["FrameTxt"], "remove": ["Overlay"]})
    fake_plex.set_labels("101", ["Overlay"])
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    card_id = _eps(client)[1, 1]["card_id"]
    _send(client, card_id)
    img = Image.open(io.BytesIO(fake_plex.uploads[fake_plex.episode("101")["thumb"]]))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 900, 500], fill="yellow")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    fake_plex.change_thumb("101", buf.getvalue())
    fake_plex.set_labels("101", ["FrameTxt", "Overlay"])
    client.post("/api/sync")
    ep = _eps(client)[1, 1]
    assert ep["status"] == "applied" and ep["artist"] is None and "kometa_redrawn" in _actions(client)


# -- waiting for the artist ----------------------------------------------------------


def _add_episode(fake_plex, number, title):
    fake_plex.episodes.append({
        "ratingKey": f"10{number}", "grandparentRatingKey": "100", "parentIndex": 1, "index": number, "title": title,
        "thumb": f"/library/metadata/10{number}/thumb/1700000100",
    })


def _age(number, days):
    """Make an episode's arrival `days` earlier."""
    from app.db import session_scope
    from app.models import Episode

    with session_scope() as db:
        ep = db.query(Episode).filter_by(remote_id=f"10{number}").one()
        ep.first_seen_at -= timedelta(days=days)
        if ep.artist_wait_from:
            ep.artist_wait_from -= timedelta(days=days)


def test_new_episode_waits_then_is_laid_out(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)])
    _on(client, fake_aura, wait_days=7)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    _add_episode(fake_plex, 4, "Fog Signal")
    client.post("/api/sync")
    _drain()
    ep = _eps(client)[1, 4]
    assert ep["status"] == "none" and ep["artist_days_left"] == 7
    assert client.get("/api/new-episodes").json()["episodes"] == 0
    assert client.post(f"/api/shows/{row['id']}/layout", json={}).json()["skipped_artist"] == 1
    _age(4, 3)
    client.post("/api/sync")
    assert _eps(client)[1, 4]["artist_days_left"] == 4
    _age(4, 5)
    client.post("/api/sync")
    _drain()
    ep = _eps(client)[1, 4]
    assert ep["status"] == "needs_review" and ep["artist_days_left"] is None and "artist_waited" in _actions(client)


def test_lay_out_now_works_while_waiting(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)])
    _on(client, fake_aura, wait_days=7)
    _add_episode(fake_plex, 4, "Fog Signal")
    client.post("/api/sync")
    ep = _eps(client)[1, 4]
    assert ep["artist_days_left"] == 7
    assert client.post(f"/api/episodes/{ep['id']}/layout", json={}).json()["queued"] == 1
    _drain()
    assert _eps(client)[1, 4]["status"] == "needs_review"


def test_no_wait_for_shows_without_a_set(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    _on(client, fake_aura, wait_days=7)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    _add_episode(fake_plex, 4, "Fog Signal")
    client.post("/api/sync")
    _drain()
    assert _eps(client)[1, 4]["status"] == "needs_review"


def test_the_artist_comes_during_the_wait(client, fake_plex, fake_aura):
    _connect(client, fake_plex)
    fake_aura.show([(1, 1)])
    _on(client, fake_aura, wait_days=7)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _add_episode(fake_plex, 4, "Fog Signal")
    client.post("/api/sync")
    fake_aura.show([(1, 1), (1, 4)])
    _artist_applies(fake_plex, "104")
    client.post("/api/sync")
    _age(4, 30)
    client.post("/api/sync")
    _drain()
    ep = _eps(client)[1, 4]
    assert ep["artist_covers"] and ep["card_id"] is None and "artist_waited" not in _actions(client)


# -- sending by itself ---------------------------------------------------------------


@pytest.mark.parametrize("then", ["nothing", "artist", "down"])
def test_last_look_before_sending_by_itself(client, fake_plex, fake_aura, then):
    _connect(client, fake_plex, auto_apply=True)
    fake_aura.show([(1, 1)])
    _on(client, fake_aura)
    row, _ = _show(client)
    client.post(f"/api/shows/{row['id']}/layout", json={})
    _drain()
    _add_episode(fake_plex, 4, "Fog Signal")
    client.post("/api/sync")  # queued for layout
    if then == "artist":
        fake_aura.show([(1, 1), (1, 4)], downloaded="2099-01-01T00:00:00Z")
        _artist_applies(fake_plex, "104")
    elif then == "down":
        fake_aura.fail = "no"
    _drain()
    ep = _eps(client)[1, 4]
    assert ep["status"] == {"nothing": "applied", "artist": "artist", "down": "needs_review"}[then]
    assert ep["has_original"] is (then == "nothing")


# -- match the artist's cards --------------------------------------------------------

MATCHED = {
    "title_font": "Bebas Neue", "title_weight": 400, "title_case": "upper", "title_tracking": 0.04, "title_color": "#FFFFFF",
    "effect": "none", "text_position": "bottom_center", "label": "episode", "label_position": "below", "shading": "gradient",
    "reason": "Tall narrow capitals.",
}


@pytest.mark.parametrize("reply", ["good", "bad"])
def test_match_the_artists_style(client, fake_plex, fake_aura, monkeypatch, reply):
    from app import gfonts
    from app.db import session_scope
    from app.fonts import get_registry
    from app.models import AIModel

    known = get_registry().names()[0]
    monkeypatch.setattr(gfonts, "fetch", lambda name: known)
    fake_aura.show([(1, 1)])
    _artist_applies(fake_plex, "101")
    _connect(client, fake_plex)
    _on(client, fake_aura, suggest_style=True)
    row, detail = _show(client)
    assert detail["aura"]["suggest_style"]
    asked = []

    def answer(req):
        asked.append(req)
        text = json.dumps(MATCHED) if reply == "good" else "They look nice."
        return 200, {"choices": [{"message": {"content": text}}], "model": "m"}

    url = f"/api/shows/{row['id']}/style/match"
    with FakeHTTP({("POST", "/v1/chat/completions"): answer}) as ai:
        info = client.get(url).json()
        assert info["creator"] == "NorthPier" and info["model"] is None and len(info["cards"]) == 1
        assert client.post(url).status_code == 409  # no AI model
        client.post("/api/ai-models", json={
            "name": "M", "provider": "openai_compatible", "base_url": ai.url + "/v1", "model": "m",
        })
        with session_scope() as db:
            db.query(AIModel).one().supports_vision = True  # its Test says it can read images
        asked.clear()  # saving a model tries it once
        assert client.get(url).json()["model"] and not asked  # looking at the window asks nothing
        before = client.get(f"/api/shows/{row['id']}/style").json()["style"]
        r = client.post(url)
        assert len(asked) == 1  # always one request, whatever comes back
    if reply == "bad":
        assert r.status_code == 502
        return
    out = r.json()
    s = out["style"]
    assert (s["title_font"], s["title_case"], s["text_position"]) == (known, "upper", "bottom_center")
    assert s["label_format"] == "EPISODE {episode}" and s["scrim_style"] == "gradient" and s["label_position"] == "below"
    assert client.get(f"/api/shows/{row['id']}/style").json()["style"] == before  # only "Use this style" saves it
    saved = client.put(f"/api/shows/{row['id']}/style", json={"style": s, "apply": True}).json()
    assert saved["style"]["label_format"] == "EPISODE {episode}"
    assert saved["queued"]["skipped_artist"] == 1


# -- small parts ---------------------------------------------------------------------


def test_auras_times():
    from app.aura import _when

    assert _when("2026-12-11T03:12:09.123456789-08:00").isoformat() == "2026-12-11T11:12:09.123456"
    assert _when("0001-01-01T00:00:00Z") is None and _when(None) is None and _when("") is None


def test_servers_that_cant_say_where_a_picture_is_from():
    """Jellyfin and Emby: AURA's own word that it put the card there since the artist changed it."""
    from app.aura import is_artists
    from app.models import ArtistCard, Episode, utcnow

    now = utcnow()
    ep = Episode(server_thumb="x")
    row = ArtistCard(modified_at=now - timedelta(days=2), downloaded_at=now - timedelta(days=1))
    assert is_artists(row, ep, None, "unknown")
    assert not is_artists(ArtistCard(modified_at=now, downloaded_at=now - timedelta(days=1)), ep, None, "unknown")
    assert not is_artists(ArtistCard(modified_at=now), ep, None, "unknown")
    assert not is_artists(row, ep, None, "plex_agent")
