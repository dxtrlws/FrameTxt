"""Phase 4: sending cards to Plex (backup first, then upload and lock), restore, the change check
after each sync, auto-apply, and the Phase 4 gate against the fake Plex: locked thumbnails
survive "Refresh all metadata"."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakeplex import TOKEN, jpeg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _setup(client, fake_plex, auto_apply=False):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "auto_apply": auto_apply}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]]
    return show, eps


def _rating_key(ep):
    # Fake Plex: episode n of Harbor Lights is rating key 10n.
    return f"10{ep['number']}"


def _actions(client):
    return [e["action"] for e in client.get("/api/events").json()["events"]]


def test_apply_backs_up_uploads_and_locks(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    rk = _rating_key(ep)
    agent_thumb = fake_plex.episode(rk)["thumb"]

    # Nothing goes to Plex without approval.
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 409
    assert not fake_plex.uploads

    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").json()["card"]["status"] == "applying"
    _drain()

    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "applied" and detail["card"]["applied_version_id"] == detail["version"]["id"]
    assert detail["episode"]["thumb_locked"] and detail["episode"]["has_original"]
    assert rk in fake_plex.locked
    uploaded = fake_plex.uploads[fake_plex.episode(rk)["thumb"]]
    assert uploaded == client.get(f"/api/cards/{card_id}/render").content
    # The backup is the thumbnail Plex had before, saved before the upload.
    original = client.get(f"/api/episodes/{ep['id']}/original")
    assert original.status_code == 200
    from app.plex_apply import same_picture

    assert same_picture(original.content, jpeg(sum(map(ord, agent_thumb))))
    acts = _actions(client)
    assert acts.index("card_applied") < acts.index("original_backed_up")  # newest first: backup came first
    posts = [r for r in fake_plex.requests if r.startswith(("POST", "PUT"))]
    assert posts[0].startswith(f"POST /library/metadata/{rk}/posters") and "thumb.locked=1" in posts[1]


def test_gate_locked_thumbnail_survives_refresh_all_metadata(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    applied, other = eps[0], eps[1]
    client.post(f"/api/cards/{applied['card_id']}/approve")
    client.post(f"/api/cards/{applied['card_id']}/apply")
    _drain()
    ours = fake_plex.episode(_rating_key(applied))["thumb"]

    # Something else had changed the other (unlocked) episode's thumbnail; a refresh puts it back.
    fake_plex.change_thumb(_rating_key(other), jpeg(5))
    fake_plex.refresh_all_metadata()
    assert fake_plex.episode(_rating_key(applied))["thumb"] == ours  # locked: kept
    assert fake_plex.episode(_rating_key(other))["thumb"] == fake_plex.agent_thumbs[_rating_key(other)]

    # The next sync sees FrameTxt's card still there: nothing flagged.
    client.post("/api/sync")
    assert client.get(f"/api/cards/{applied['card_id']}").json()["card"]["status"] == "applied"
    assert "plex_changed" not in _actions(client)


def test_change_in_plex_is_noticed_and_can_be_applied_again(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()

    fake_plex.change_thumb(_rating_key(eps[0]), jpeg(77))  # another app replaced it
    client.post("/api/sync")
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "stale"
    assert "plex_changed" in _actions(client)

    # Stale cards that were on Plex can be sent again straight away.
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"


def test_restore_puts_the_original_back_and_unlocks(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    card_id, rk = eps[0]["card_id"], _rating_key(eps[0])
    assert client.post(f"/api/cards/{card_id}/restore").status_code == 409  # not on Plex
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    original = client.get(f"/api/episodes/{eps[0]['id']}/original").content

    assert client.post(f"/api/cards/{card_id}/restore").json()["card"]["status"] == "restoring"
    _drain()
    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "approved" and detail["card"]["applied_version_id"] is None
    assert not detail["episode"]["thumb_locked"] and rk not in fake_plex.locked
    assert fake_plex.uploads[fake_plex.episode(rk)["thumb"]] == original
    assert "card_restored" in _actions(client)


def test_apply_and_restore_a_whole_show(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    client.post(f"/api/shows/{show['id']}/approve", json={})
    assert client.post(f"/api/shows/{show['id']}/apply", json={}).json()["queued"] == len(eps)
    _drain()
    statuses = {e["status"] for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]}
    assert statuses == {"applied"}
    assert client.post(f"/api/shows/{show['id']}/restore", json={"season": 1}).json()["queued"] == len(eps)
    _drain()
    assert not fake_plex.locked


def test_cards_ready_to_send_across_shows(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    assert client.get("/api/ready").json() == {"shows": [], "count": 0}
    assert client.get("/api/status").json()["ready_to_send"] == 0

    client.post(f"/api/cards/{eps[0]['card_id']}/approve")
    ready = client.get("/api/ready").json()
    assert ready["count"] == 1 and client.get("/api/status").json()["ready_to_send"] == 1
    row = ready["shows"][0]
    assert row["show"]["id"] == show["id"] and row["count"] == 1 and row["seasons"] == [eps[0]["season"]]
    assert row["cards"][0]["card_id"] == eps[0]["card_id"]

    client.post(f"/api/shows/{show['id']}/approve", json={})
    assert client.post("/api/ready/send").json()["queued"] == len(eps)
    _drain()
    assert client.get("/api/ready").json()["count"] == 0
    assert client.get("/api/status").json()["ready_to_send"] == 0


def test_no_backup_means_no_upload(client, fake_plex, monkeypatch):
    from app.plex.client import PlexClient

    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")

    class Broken:
        content = b"not an image"

    monkeypatch.setattr(PlexClient, "image", lambda self, path, width=None, height=None: Broken())
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    assert not fake_plex.uploads and not fake_plex.locked
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"
    assert "card_apply_failed" in _actions(client)


def test_a_picture_plex_lists_but_doesnt_have(client, fake_plex):
    """Plex lists a picture it never made (404): there's no original, so the card goes there and Restore clears it."""
    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    rk = _rating_key(ep)
    fake_plex.missing.add(fake_plex.episode(rk)["thumb"])
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "applied" and not detail["episode"]["has_original"]
    assert fake_plex.uploads[fake_plex.episode(rk)["thumb"]] == client.get(f"/api/cards/{card_id}/render").content

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "approved" and detail["episode"]["thumb"] is None
    assert "thumb" not in fake_plex.episode(rk) and rk not in fake_plex.locked


def test_a_picture_that_moved_since_the_last_sync_is_backed_up(client, fake_plex):
    """The path from the last sync is a 404 because the picture changed since: the one there now is the original."""
    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    rk = _rating_key(ep)
    fake_plex.missing.add(fake_plex.episode(rk)["thumb"])
    fake_plex.change_thumb(rk, jpeg(5))
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    from app.plex_apply import part_diff

    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"
    assert part_diff(client.get(f"/api/episodes/{ep['id']}/original").content, jpeg(5)) < 1


def test_a_card_sent_again_isnt_taken_for_the_original(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    rk = _rating_key(ep)
    fake_plex.missing.add(fake_plex.episode(rk)["thumb"])
    for _ in range(2):  # the second time with a new layout
        client.post(f"/api/cards/{card_id}/approve")
        client.post(f"/api/cards/{card_id}/apply")
        _drain()
        client.post(f"/api/episodes/{ep['id']}/layout", json={"force": True})
        _drain()
    assert len(fake_plex.uploads) == 2
    assert not client.get(f"/api/cards/{card_id}").json()["episode"]["has_original"]
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert "thumb" not in fake_plex.episode(rk)


def _sent_without_original(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    fake_plex.missing.add(fake_plex.episode(_rating_key(ep))["thumb"])
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    return ep, card_id, _rating_key(ep)


def test_a_send_that_failed_after_the_upload_isnt_the_original(client, fake_plex, monkeypatch):
    from app.plex.client import PlexClient, PlexError

    def fails(self, *_a):
        raise PlexError("Plex returned 500", status=500)

    with monkeypatch.context() as m:
        m.setattr(PlexClient, "set_thumb_lock", fails)
        ep, card_id, rk = _sent_without_original(client, fake_plex)
    assert len(fake_plex.uploads) == 1 and client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    detail = client.get(f"/api/cards/{card_id}").json()
    assert detail["card"]["status"] == "applied" and not detail["episode"]["has_original"]


def test_restore_without_an_original_leaves_someone_elses_picture(client, fake_plex):
    ep, card_id, rk = _sent_without_original(client, fake_plex)
    fake_plex.change_thumb(rk, jpeg(5))
    theirs = fake_plex.episode(rk)["thumb"]
    client.post("/api/sync")
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "stale"
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert fake_plex.episode(rk)["thumb"] == theirs and rk not in fake_plex.locked


def test_restore_with_the_originals_file_gone_leaves_the_card(client, fake_plex):
    from app import assets
    from app.db import session_scope
    from app.models import Asset, Episode

    show, eps = _setup(client, fake_plex)
    ep, card_id = eps[0], eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    with session_scope() as db:
        assets.abs_path(db.get(Asset, db.get(Episode, ep["id"]).original_thumb_asset_id)).unlink()
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert fake_plex.episode(_rating_key(ep)).get("thumb") in fake_plex.uploads


def test_a_picture_that_came_after_the_last_sync_is_backed_up(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    fake_plex.episode(_rating_key(eps[0])).pop("thumb")
    client.post("/api/sync")
    fake_plex.change_thumb(_rating_key(eps[0]), jpeg(5))
    client.post(f"/api/cards/{eps[0]['card_id']}/approve")
    client.post(f"/api/cards/{eps[0]['card_id']}/apply")
    _drain()
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["episode"]["has_original"]


def test_a_picture_that_was_never_asked_for_isnt_missing(fake_plex):
    """Plex gives an address FrameTxt won't read: that's no proof there's no picture."""
    from app.plex.client import PlexClient, PlexError
    from app.servers.base import current_picture
    from app.servers.plex import PlexServerClient

    fake_plex.episode("101")["thumb"] = "https://example.com/a.jpg"
    server = PlexServerClient(PlexClient(fake_plex.url, TOKEN, "test"))
    with pytest.raises(PlexError):
        current_picture(server, "101", "https://example.com/a.jpg")


def test_restore_when_plex_wont_clear_a_picture(client, fake_plex):
    """With no original and a Plex that can't clear the picture, Restore still finishes; the card stays there."""
    show, eps = _setup(client, fake_plex)
    card_id, rk = eps[0]["card_id"], _rating_key(eps[0])
    fake_plex.missing.add(fake_plex.episode(rk)["thumb"])
    fake_plex.can_clear = False
    for step in ("approve", "apply"):
        client.post(f"/api/cards/{card_id}/{step}")
    _drain()
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"
    assert fake_plex.episode(rk)["thumb"] in fake_plex.uploads and rk not in fake_plex.locked


def test_other_problems_reading_the_original_still_stop_the_send(client, fake_plex, monkeypatch):
    from app.plex.client import PlexClient, PlexError

    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")

    def broken(self, path, width=None, height=None):
        raise PlexError("Plex returned 500", status=500)

    monkeypatch.setattr(PlexClient, "image", broken)
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    assert not fake_plex.uploads


def test_plex_sign_in_error_is_not_retried(client, fake_plex, monkeypatch):
    from app.plex.client import PlexClient, PlexError

    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")

    def refuse(self, *a, **k):
        raise PlexError("Plex refused the sign-in token (401)", status=401, kind="unauthorized")

    monkeypatch.setattr(PlexClient, "upload_thumb", refuse)
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    q = client.get("/api/queue").json()
    failed = [j for j in q["failed"] if j["type"] == "apply"]
    assert failed and failed[0]["needs_fix"]
    assert client.post("/api/queue/retry", json={}).json()["retried"] == 0
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"


def test_send_new_episodes_without_review(client, fake_plex):
    """"Lay out and send to Plex": a new episode's card skips Review and goes to Plex; layouts started by hand
    (Lay out all here) still wait for review."""
    show, eps = _setup(client, fake_plex, auto_apply=True)
    _drain()
    statuses = {e["status"] for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]}
    assert statuses == {"needs_review"}
    assert "card_auto_approved" not in _actions(client)

    fake_plex.episodes.append(
        {"ratingKey": "104", "grandparentRatingKey": "100", "parentIndex": 1, "index": 4, "title": "Riptide",
         "thumb": "/library/metadata/104/thumb/1"}
    )
    fake_plex.agent_thumbs["104"] = "/library/metadata/104/thumb/1"
    client.post("/api/sync")
    _drain()
    _drain()  # the apply job queued after the layout
    riptide = next(e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["number"] == 4)
    assert riptide["status"] == "applied"
    assert "card_auto_approved" in _actions(client)


def test_when_a_new_episode_arrives(client, fake_plex):
    """Settings → New episodes and schedules: one choice for the sync's layouts and the libraries that send without review."""
    _setup(client, fake_plex, auto_apply=True)
    from app import settings_store
    from app.db import session_scope

    with session_scope() as db:
        settings_store.put(db, settings_store.AUTO_LAYOUT_KEY, "0")  # 2.0.1 on Dexter's server: off, auto-send on
    st = client.get("/api/settings/plex-webhook").json()
    lib = st["libraries"][0]["id"]
    assert st["mode"] == "off" and st["libraries"][0]["send"] is True

    st = client.put("/api/settings/plex-webhook", json={"mode": "send"}).json()
    assert st["mode"] == "send" and st["auto_layout"] and st["libraries"][0]["send"]  # kept what was ticked
    st = client.put("/api/settings/plex-webhook", json={"mode": "review"}).json()
    assert st["mode"] == "review" and st["libraries"][0]["send"] is False
    st = client.put("/api/settings/plex-webhook", json={"mode": "send"}).json()
    assert st["libraries"][0]["send"] is True  # none ticked: all of them
    r = client.put("/api/settings/plex-webhook", json={"mode": "send", "send_libraries": []})
    assert r.status_code == 422
    st = client.put("/api/settings/plex-webhook", json={"mode": "off"}).json()
    assert st["mode"] == "off" and not st["auto_layout"] and st["libraries"][0]["send"]
    assert client.get("/api/libraries").json()["libraries"][0]["auto_apply"] is True
    assert "new_episode_mode" in _actions(client)
    assert lib


def test_history_filters_and_csv(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    client.post(f"/api/cards/{eps[0]['card_id']}/approve")
    client.post(f"/api/cards/{eps[0]['card_id']}/apply")
    _drain()
    plex = client.get("/api/events", params={"kind": "plex"}).json()["events"]
    assert {e["action"] for e in plex} >= {"card_applied", "original_backed_up"}
    applied = next(e for e in plex if e["action"] == "card_applied")
    assert applied["show"]["title"] == "Harbor Lights" and applied["episode"]["number"] == eps[0]["number"]
    assert applied["card_id"] == eps[0]["card_id"]
    mine = client.get("/api/events", params={"show_id": show["id"]}).json()["events"]
    assert mine and all(e["show"] and e["show"]["id"] == show["id"] for e in mine)
    csv = client.get("/api/events.csv", params={"kind": "plex"})
    assert csv.headers["content-type"].startswith("text/csv")
    assert "card_applied" in csv.text and "Harbor Lights" in csv.text


def test_plex_summary_and_check(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    assert client.get("/api/plex/summary").json() == {"on_plex": 0, "locked": 0, "changed": 0, "taken_over": 0}
    client.post(f"/api/cards/{eps[0]['card_id']}/approve")
    client.post(f"/api/cards/{eps[0]['card_id']}/apply")
    _drain()
    assert client.get("/api/plex/summary").json() == {"on_plex": 1, "locked": 1, "changed": 0, "taken_over": 0}
    fake_plex.change_thumb(_rating_key(eps[0]), jpeg(31))
    client.post("/api/plex/check")
    assert client.get("/api/plex/summary").json()["changed"] == 1


def test_change_check_never_sends_back_a_card_it_cant_compare(client, fake_plex, monkeypatch):
    """If FrameTxt can't read its own picture, the card stays on Plex (it used to go back to review)."""
    from app import storage

    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()

    fake_plex.change_thumb(_rating_key(eps[0]), jpeg(77))
    monkeypatch.setattr(storage, "render_path", lambda db, version: None)
    client.post("/api/sync")
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"
    assert "plex_changed" not in _actions(client)
    logged = client.get("/api/logs", params={"level": "warning", "q": f"card {card_id}"}).json()["entries"]
    assert any("no picture to compare" in e["message"] for e in logged)


def test_logs_say_what_happened(client, fake_plex):
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    fake_plex.change_thumb(_rating_key(eps[0]), jpeg(77))
    client.post("/api/sync")

    page = client.get("/api/logs").json()
    text = [e["message"] for e in page["entries"]]
    assert page["entries"][0]["ts"] >= page["entries"][-1]["ts"]  # newest first
    assert any(m.startswith("card_applied: card") for m in text)  # every History event is in the log
    assert any("Plex now shows a different picture" in m and "back to review" in m for m in text)
    assert any(m.startswith("Plex check done: ") for m in text)

    warnings = client.get("/api/logs", params={"level": "warning"}).json()["entries"]
    assert warnings and all(e["level"] in ("warning", "error", "critical") for e in warnings)
    assert client.get("/api/logs", params={"q": "no such words anywhere"}).json()["entries"] == []

    download = client.get("/api/logs/download")
    assert download.status_code == 200 and "attachment" in download.headers["content-disposition"]
    assert "Plex check done" in download.text
    events = client.get("/api/events").json()["events"]
    changed = next(e for e in events if e["action"] == "plex_changed")
    assert changed["details"]["difference"] >= 8.0


def test_card_another_app_keeps_replacing_stops_coming_back(client, fake_plex):
    """Another app replaces the card, it's sent again, the app replaces it again: the card is
    "taken over" and stays out of Review, so the two apps don't take turns forever."""
    show, eps = _setup(client, fake_plex)
    card_id, rk = eps[0]["card_id"], _rating_key(eps[0])
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    _drain()

    fake_plex.change_thumb(rk, jpeg(77))
    client.post("/api/sync")
    detail = client.get(f"/api/cards/{card_id}").json()["card"]
    assert detail["status"] == "stale"
    assert detail["plex_change"] == {"source": "another_app", "provider": "", "times": 1}

    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    fake_plex.change_thumb(rk, jpeg(78))  # the other app does it again
    client.post("/api/sync")
    detail = client.get(f"/api/cards/{card_id}").json()["card"]
    assert detail["status"] == "taken_over" and detail["plex_change"]["times"] == 2
    assert "plex_taken_over" in _actions(client)
    assert card_id not in [i["card_id"] for i in client.get("/api/review").json()["items"]]
    assert client.get("/api/plex/summary").json()["taken_over"] == 1

    # Left alone after that: not checked again, and not sent with the rest of the show.
    fake_plex.change_thumb(rk, jpeg(79))
    client.post("/api/sync")
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "taken_over"
    assert client.post(f"/api/shows/{show['id']}/apply", json={}).json()["queued"] == 0

    # Sending that one card by hand still works.
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"
