"""New episodes of laid-out shows are laid out automatically after a sync, and a Plex
webhook starts that sync."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import api_webhook, sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    monkeypatch.setattr(api_webhook, "SYNC_DELAY_SECONDS", 0)
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _setup(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    assert client.post("/api/sync").json()["job"]["status"] == "succeeded"
    shows = {s["title"]: s for s in client.get("/api/shows").json()["shows"]}
    # Harbor Lights is laid out (E03 waits: its title is still "Episode 3"); The Quiet Year isn't.
    client.post(f"/api/shows/{shows['Harbor Lights']['id']}/layout", json={})
    _drain()
    return shows


def _episodes(client, show_id):
    return {(e["season"], e["number"]): e for s in client.get(f"/api/shows/{show_id}").json()["seasons"] for e in s["episodes"]}


def _add_episode(fake_plex, key, show_key, season, number, title):
    fake_plex.episodes.append(
        {
            "ratingKey": key,
            "grandparentRatingKey": show_key,
            "parentIndex": season,
            "index": number,
            "title": title,
            "thumb": f"/library/metadata/{key}/thumb/1",
        }
    )


def _title_style(client, card_id):
    t = next(ly for ly in client.get(f"/api/cards/{card_id}").json()["version"]["layers"]["layers"] if ly["id"] == "title")
    return t["font"], t["color"], t["size"]


def test_new_episodes_of_a_laid_out_show_are_laid_out_after_a_sync(client, fake_plex):
    shows = _setup(client, fake_plex)
    harbor, quiet = shows["Harbor Lights"]["id"], shows["The Quiet Year"]["id"]
    before = _episodes(client, harbor)
    assert before[(1, 3)]["card_id"] is None  # placeholder title: skipped
    first_style = _title_style(client, before[(1, 1)]["card_id"])

    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")  # a new episode
    fake_plex.episode("103")["title"] = "Undertow"  # the real title arrived
    _add_episode(fake_plex, "231", "200", 3, 1, "Fallow 3-1")  # new, but its show was never laid out
    _add_episode(fake_plex, "105", "100", 1, 5, "TBA")  # new, but no real title yet

    sync = client.post("/api/sync").json()["job"]
    assert sync["status"] == "succeeded" and "2 new episodes queued" in sync["message"]
    _drain()

    after = _episodes(client, harbor)
    for key in ((1, 3), (1, 4)):
        card = client.get(f"/api/cards/{after[key]['card_id']}").json()
        assert card["card"]["status"] == "needs_review" and card["version"]["layout_source"] == "rules"
        assert _title_style(client, after[key]["card_id"]) == first_style  # same look as the rest of the show
    assert after[(1, 5)]["card_id"] is None
    assert all(e["card_id"] is None for e in _episodes(client, quiet).values())

    actions = [e for e in client.get("/api/events").json()["events"] if e["action"] == "auto_layout"]
    assert actions and actions[0]["details"]["episodes"] == 2 and actions[0]["details"]["shows"] == ["Harbor Lights"]

    # Nothing new: nothing queued, and finished cards aren't laid out again.
    again = client.post("/api/sync").json()["job"]
    assert "queued" not in again["message"]


def test_automatic_layout_can_be_turned_off(client, fake_plex):
    shows = _setup(client, fake_plex)
    assert client.put("/api/settings/plex-webhook", json={"auto_layout": False}).json()["auto_layout"] is False
    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    client.post("/api/sync")
    _drain()
    assert _episodes(client, shows["Harbor Lights"]["id"])[(1, 4)]["card_id"] is None


def test_skipped_shows_and_seasons_get_no_new_cards(client, fake_plex):
    harbor = _setup(client, fake_plex)["Harbor Lights"]["id"]
    assert client.put(f"/api/shows/{harbor}/skip", json={"skipped": True, "season": 2}).status_code == 404  # no season 2
    assert client.put(f"/api/shows/{harbor}/skip", json={"skipped": True, "season": 1}).json()["skipped_seasons"] == [1]
    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    assert "queued" not in client.post("/api/sync").json()["job"]["message"]
    assert _episodes(client, harbor)[(1, 4)]["card_id"] is None

    # Season back, whole show skipped: still nothing; show back: the new episode is laid out.
    client.put(f"/api/shows/{harbor}/skip", json={"skipped": False, "season": 1})
    assert client.put(f"/api/shows/{harbor}/skip", json={"skipped": True}).json() == {"skipped": True, "skipped_seasons": [], "cancelled": 0}
    client.post("/api/sync")
    assert _episodes(client, harbor)[(1, 4)]["card_id"] is None
    # Not skipped any more: one that arrived meanwhile isn't new to the next sync, so Lay out picks it up.
    client.put(f"/api/shows/{harbor}/skip", json={"skipped": False})
    assert client.get(f"/api/shows/{harbor}/layout/count").json() == {"episodes": 1, "ai_requests": 0, "model": None, "skipped": 0, "by_hand": 0}
    _add_episode(fake_plex, "105", "100", 1, 5, "Rip Current")
    assert "1 new episodes queued" in client.post("/api/sync").json()["job"]["message"]


def test_new_this_week(client, fake_plex):
    """Library: episodes a sync first finds are new for 7 days; a library's first sync makes none new."""
    from datetime import timedelta

    from app.db import session_scope
    from app.models import Episode, utcnow

    shows = _setup(client, fake_plex)
    listed = client.get("/api/shows").json()
    assert listed["new_episodes"] == {"days": 7, "total": 0, "shows": 0, "episodes": []}
    assert all(s["newest_at"] is None for s in listed["shows"])

    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    _add_episode(fake_plex, "231", "200", 3, 1, "Thaw")
    client.post("/api/sync")
    _drain()
    new = client.get("/api/shows").json()["new_episodes"]
    assert new["total"] == 2 and new["shows"] == 2
    riptide = next(e for e in new["episodes"] if e["title"] == "Riptide")
    assert riptide["show_title"] == "Harbor Lights" and riptide["status"] == "needs_review" and riptide["card_id"]
    harbor = next(s for s in client.get("/api/shows").json()["shows"] if s["id"] == shows["Harbor Lights"]["id"])
    assert harbor["newest_at"] == riptide["first_seen_at"]

    # Seen again by later syncs: still new, with the same date. A week later: not new any more.
    client.post("/api/sync")
    assert client.get("/api/shows").json()["new_episodes"]["episodes"][0]["first_seen_at"] == new["episodes"][0]["first_seen_at"]
    with session_scope() as db:
        db.query(Episode).filter(Episode.first_seen_at.is_not(None)).update({"first_seen_at": utcnow() - timedelta(days=8)})
    assert client.get("/api/shows").json()["new_episodes"]["total"] == 0


def test_new_this_week_uses_plexs_added_date(client, fake_plex):
    """Plex's addedAt dates episodes, on a library's first sync too and for episodes FrameTxt had before;
    a date in the future (a wrong clock) counts as now."""
    import time

    now = int(time.time())
    for e in fake_plex.episodes:
        e["addedAt"] = now - 30 * 86400  # a month ago: not new
    fake_plex.episodes[1]["addedAt"] = now - 2 * 86400  # Driftwood, two days ago
    shows = _setup(client, fake_plex)
    new = client.get("/api/shows").json()["new_episodes"]
    assert [e["title"] for e in new["episodes"]] == ["Driftwood"]

    # An episode FrameTxt had with no date (from before 2.0.1) gets Plex's date on the next sync.
    from app.db import session_scope
    from app.models import Episode

    with session_scope() as db:
        db.query(Episode).update({"first_seen_at": None})
    fake_plex.episodes[0]["addedAt"] = now - 86400  # Low Tide, yesterday
    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    fake_plex.episodes[-1]["addedAt"] = now + 86400 * 365  # tomorrow's tomorrow: a wrong clock
    client.post("/api/sync")
    _drain()
    new = client.get("/api/shows").json()["new_episodes"]
    assert [e["title"] for e in new["episodes"]] == ["Riptide", "Low Tide", "Driftwood"]
    harbor = next(s for s in client.get("/api/shows").json()["shows"] if s["id"] == shows["Harbor Lights"]["id"])
    assert harbor["newest_at"] == new["episodes"][0]["first_seen_at"]


def test_episodes_waiting_to_be_laid_out(client, fake_plex):
    """Review's New episodes bar, Library's "N new" and the sidebar count: episodes of laid-out shows with no
    card, which a sync didn't lay out (here: "Lay out new episodes" was off)."""
    from app import settings_store
    from app.db import session_scope

    shows = _setup(client, fake_plex)
    harbor = shows["Harbor Lights"]["id"]
    assert client.get("/api/new-episodes").json() == {"episodes": 0, "shows": [], "new_shows": [], "ai_requests": 0}

    with session_scope() as db:
        settings_store.put(db, settings_store.AUTO_LAYOUT_KEY, "0")
    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    _add_episode(fake_plex, "231", "200", 3, 1, "Thaw")  # The Quiet Year was never laid out: a new show
    client.post("/api/sync")
    _drain()

    new = client.get("/api/new-episodes").json()
    assert new["episodes"] == 1 and new["shows"] == [{"id": harbor, "title": "Harbor Lights", "episodes": 1}]
    assert new["new_shows"] == [{"id": shows["The Quiet Year"]["id"], "title": "The Quiet Year", "episodes": 1}]
    assert new["ai_requests"] == 0
    assert client.get("/api/status").json()["new_episodes"] == {"episodes": 1, "shows": 1, "new_shows": 1}
    listed = {s["id"]: s for s in client.get("/api/shows").json()["shows"]}
    assert listed[harbor]["to_lay_out"] == 1 and listed[shows["The Quiet Year"]["id"]]["to_lay_out"] == 0

    # A skipped season isn't counted; E03 (still "Episode 3") waits for its title and isn't either.
    client.put(f"/api/shows/{harbor}/skip", json={"skipped": True, "season": 1})
    assert client.get("/api/new-episodes").json()["episodes"] == 0
    client.put(f"/api/shows/{harbor}/skip", json={"skipped": False, "season": 1})

    assert client.post("/api/new-episodes/layout").json()["queued"] == 1
    assert client.get("/api/new-episodes").json()["episodes"] == 0  # queued: on its way
    _drain()
    assert client.get("/api/status").json()["new_episodes"]["episodes"] == 0
    riptide = _episodes(client, harbor)[(1, 4)]
    assert riptide["status"] == "needs_review"


def _multipart(payload: dict) -> tuple[bytes, str]:
    """What Plex sends: multipart/form-data with a JSON `payload` part (and a thumbnail)."""
    b = "plexBoundary123"
    body = (
        f'--{b}\r\nContent-Disposition: form-data; name="payload"\r\nContent-Type: application/json\r\n\r\n'
        f"{json.dumps(payload)}\r\n"
        f'--{b}\r\nContent-Disposition: form-data; name="thumb"; filename="thumb.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
    ).encode() + b"\xff\xd8\xff\xe0fake" + f"\r\n--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


NEW_EPISODE = {
    "event": "library.new",
    "Metadata": {"type": "episode", "grandparentTitle": "Harbor Lights", "parentIndex": 1, "index": 4, "title": "Riptide"},
}


def test_plex_webhook_syncs_and_lays_out_the_new_episode(client, fake_plex):
    shows = _setup(client, fake_plex)
    state = client.get("/api/settings/plex-webhook").json()
    assert state["on"] is False and len(state["code"]) >= 20 and state["last"] is None and state["auto_layout"] is True
    code = state["code"]
    body, ctype = _multipart(NEW_EPISODE)

    assert client.post("/api/plex/webhook?code=wrong", content=body, headers={"content-type": ctype}).status_code == 403

    # Off: heard, but nothing happens.
    r = client.post(f"/api/plex/webhook?code={code}", content=body, headers={"content-type": ctype}).json()
    assert r["action"] == "off"

    on = client.put("/api/settings/plex-webhook", json={"on": True, "base_url": "192.168.1.20:8789/"}).json()
    assert on["on"] and on["base_url"] == "http://192.168.1.20:8789"

    _add_episode(fake_plex, "104", "100", 1, 4, "Riptide")
    r = client.post(f"/api/plex/webhook?code={code}", content=body, headers={"content-type": ctype}).json()
    assert r["action"] == "sync"
    _drain()
    card_id = _episodes(client, shows["Harbor Lights"]["id"])[(1, 4)]["card_id"]
    assert card_id and client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "needs_review"

    last = client.get("/api/settings/plex-webhook").json()["last"]
    assert last["event"] == "library.new" and last["about"] == "Harbor Lights S01 · E04 Riptide" and last["action"] == "sync"

    # Other events (play, pause, …) are heard and ignored.
    r = client.post(f"/api/plex/webhook?code={code}", json={"event": "media.play", "Metadata": {"type": "episode"}}).json()
    assert r["action"] == "ignored"

    # A new code: the old address stops working.
    new = client.post("/api/settings/plex-webhook/new-code").json()["code"]
    assert new != code
    assert client.post(f"/api/plex/webhook?code={code}", content=body, headers={"content-type": ctype}).status_code == 403
    assert client.post(f"/api/plex/webhook?code={new}", content=body, headers={"content-type": ctype}).status_code == 200


def test_webhook_that_isnt_plex_is_refused(client, fake_plex):
    code = client.get("/api/settings/plex-webhook").json()["code"]
    r = client.post(f"/api/plex/webhook?code={code}", content=b"--x\r\n\r\n--x--", headers={"content-type": "multipart/form-data; boundary=x"})
    assert r.status_code == 400


def test_webhook_code_with_non_ascii_text_is_refused(client, fake_plex):
    # secrets.compare_digest raises TypeError on non-ASCII text: that used to be a 500 for any such code.
    for code in ("%C3%A9", "%FF%FE", "%E2%82%AC"):
        r = client.post(f"/api/plex/webhook?code={code}", content=b"{}", headers={"content-type": "application/json"})
        assert r.status_code == 403
