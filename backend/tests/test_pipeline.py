"""End-to-end layout: sync from the fake Plex, queue a show, run the worker, read the cards."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _setup(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    assert client.post("/api/sync").json()["job"]["status"] == "succeeded"
    return client.get("/api/shows").json()["shows"]


def _drain():
    from app import worker

    while worker.process_one():
        pass


def test_show_named_episode_n_is_laid_out(client, fake_plex):
    # Some shows really call every episode "Episode N": those are its titles, not placeholders.
    for ep in fake_plex.episodes:
        if ep["grandparentRatingKey"] == "100":
            ep["title"] = f"Episode {ep['index']}"
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    assert harbor["waiting_titles"] == 0

    assert client.get(f"/api/shows/{harbor['id']}/layout/count").json()["episodes"] == 3
    res = client.post(f"/api/shows/{harbor['id']}/layout", json={}).json()
    assert res["queued"] == 3 and res["skipped_waiting_title"] == 0
    _drain()
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    assert all(e["status"] == "needs_review" and not e["waiting_title"] for e in eps)


def test_waiting_episode_can_be_laid_out_by_hand(client, fake_plex):
    # "Episode 3" next to real titles waits for its real one, unless laid out by hand.
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    assert harbor["waiting_titles"] == 1
    ep3 = next(e for e in client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"] if e["number"] == 3)
    assert ep3["waiting_title"] and ep3["card_id"] is None

    res = client.post(f"/api/episodes/{ep3['id']}/layout", json={}).json()
    assert res["queued"] == 1 and res["card_id"]
    _drain()

    ep3 = next(e for e in client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"] if e["number"] == 3)
    assert ep3["status"] == "needs_review" and ep3["version_id"] and not ep3["waiting_title"]
    assert res["card_id"] in [i["card_id"] for i in client.get("/api/review").json()["items"]]
    # Laying out the whole show again keeps it with the rest.
    assert client.post(f"/api/shows/{harbor['id']}/layout", json={"force": True}).json()["skipped_waiting_title"] == 0


def test_layout_a_show_with_rules(client, fake_plex):
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")

    res = client.post(f"/api/shows/{harbor['id']}/layout", json={}).json()
    assert res["queued"] == 2 and res["skipped_waiting_title"] == 1  # "Episode 3" waits for a real title
    assert client.get("/api/queue").json()["summary"]["queued"] == 2

    _drain()
    detail = client.get(f"/api/shows/{harbor['id']}").json()
    eps = detail["seasons"][0]["episodes"]
    done = [e for e in eps if e["status"] == "needs_review"]
    assert len(done) == 2 and all(e["version_id"] for e in done)

    card = client.get(f"/api/cards/{done[0]['card_id']}").json()
    v = card["version"]
    assert v["layout_source"] == "rules"
    # The Docker image ships the face model; a dev machine may not have it.
    from app.imaging.faces import get_detector

    assert ("no_face_detection" in v["flags"]) == (get_detector() is None)
    assert v["layers"]["zone"] in ("bottom_left", "bottom_right", "middle_left", "middle_right")
    assert v["analysis"]["still_source"] == "plex"
    assert card["stills"] and card["stills"][0]["chosen"] in (True, False)

    img = client.get(f"/api/cards/{done[0]['card_id']}/render", params={"w": 480})
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"

    # Every card of a show uses the same colour, font and size. A title that doesn't fit two
    # lines in 40% of the width (one long word can't wrap) gets a wider block, not a smaller size.
    versions = [client.get(f"/api/cards/{e['card_id']}").json()["version"] for e in done]
    titles = [ver["layers"]["layers"][3] for ver in versions]
    assert len({(t["color"], t["font"], t["size"]) for t in titles}) == 1
    assert not any("title_shrunk" in ver["flags"] for ver in versions)
    assert all(t["max_width"] in (0.4, 0.5) for t in titles)
    assert all(e["layout_source"] == "rules" for e in done)

    # Pick a still by hand.
    still_id = card["stills"][0]["id"]
    assert client.post(f"/api/episodes/{done[0]['id']}/layout", json={"still_id": still_id}).json()["queued"] == 1
    _drain()
    assert client.get(f"/api/cards/{done[0]['card_id']}").json()["version"]["still_id"] == still_id

    # Laying out again without force skips finished cards; with force makes a new version.
    assert client.post(f"/api/shows/{harbor['id']}/layout", json={}).json()["skipped_done"] == 2
    client.post(f"/api/episodes/{done[0]['id']}/layout", json={})
    _drain()
    card = client.get(f"/api/cards/{done[0]['card_id']}").json()
    assert card["version"]["version_no"] == 3 and len(card["versions"]) == 3


def test_layout_places_text_by_rules_even_with_an_ai_model(client, fake_plex):
    """With the built-in rules (the default placement), lay out makes no model calls."""
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")

    def reply(r):
        return 200, {"choices": [{"message": {"content": '{"left_half_color": "red", "zone": "bottom_left"}'}}]}

    with FakeHTTP({("POST", "/v1/chat/completions"): reply}) as llm:
        saved = client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url}).json()
        assert saved["test"]["ok"] and saved["model"]["is_default"]
        tested = len(llm.requests)
        client.post(f"/api/shows/{harbor['id']}/layout", json={})
        _drain()
        assert len(llm.requests) == tested  # only the Test button asked the model anything

    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    for e in (e for e in eps if e["card_id"]):
        v = client.get(f"/api/cards/{e['card_id']}").json()["version"]
        assert v["layout_source"] == "rules" and v["reason"].startswith("Rules:")
        assert not any(f.startswith("ai_") for f in v["flags"])
    assert client.get(f"/api/shows/{harbor['id']}/style").json()["style"]["source"] == "auto"


def test_queue_pause_retry(client, fake_plex):
    from app import worker

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    client.post("/api/queue/pause")
    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    assert worker.process_one() is False  # paused
    client.post("/api/queue/resume")
    fake_plex.server.shutdown()  # Plex gone: no stills -> failures
    fake_plex.server.server_close()
    _drain()
    q = client.get("/api/queue").json()
    assert q["summary"]["failed"] == 2 and "No usable still" in q["failed"][0]["error"]
    assert client.post("/api/queue/retry", json={}).json()["retried"] == 2


def test_plex_thumbnail_is_the_last_resort_when_switched_off(client, fake_plex):
    """An episode TMDB doesn't list (no key here) and no video file: with Plex thumbnails
    switched off, Plex's thumbnail is still used rather than failing, and the card says so."""
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    assert client.put("/api/settings/stills", json={"prefer": "tmdb", "use_plex": False}).json()["use_plex"] is False
    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    _drain()
    assert client.get("/api/queue").json()["summary"]["failed"] == 0
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    card = client.get(f"/api/cards/{next(e for e in eps if e['card_id'])['card_id']}").json()
    assert card["version"]["analysis"]["still_source"] == "plex"
    assert "plex_still_fallback" in card["version"]["flags"]
    assert "Plex's thumbnail was used" in card["version"]["reason"]

    # Laid out again: still the same fallback (TMDB is tried first each time).
    client.post(f"/api/episodes/{card['episode']['id']}/layout", json={})
    _drain()
    again = client.get(f"/api/cards/{card['card']['id']}").json()["version"]
    assert again["version_no"] == 2 and "plex_still_fallback" in again["flags"]


def test_spoiler_safe_never_falls_back_to_plex(client, fake_plex):
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": True}]})
    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    _drain()
    q = client.get("/api/queue").json()
    # No TMDB key and no /media in the test, and a spoiler-safe show never uses Plex's thumbnail.
    assert q["summary"]["failed"] == 2
    err = q["failed"][0]["error"]
    assert "No usable still" in err and "spoiler-safe" in err and "no TMDB key" in err


def test_clear_failed_jobs_and_the_review_count(client, fake_plex):
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": True}]})
    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    _drain()
    failed = client.get("/api/queue").json()["failed"]
    assert len(failed) == 2 and client.get("/api/status").json()["review_count"] == 0

    # Fixed by hand (spoiler-safe off) and laid out again: its old failure leaves the queue on its own.
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": False}]})
    fixed, other = failed
    client.post(f"/api/episodes/{fixed['episode']['id']}/layout", json={})
    _drain()
    q = client.get("/api/queue").json()
    assert [j["id"] for j in q["failed"]] == [other["id"]] and q["summary"]["failed"] == 1
    assert client.get("/api/status").json()["review_count"] == 1

    # Clear takes the rest off; the card is no longer marked failed.
    assert client.post("/api/queue/clear", json={}).json()["cleared"] == 1
    assert client.get("/api/queue").json()["summary"]["failed"] == 0
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    assert not any(e["status"] == "failed" for e in eps)
    assert client.post("/api/queue/clear", json={}).json()["cleared"] == 0


def test_grab_video_frames_by_hand(client, fake_plex, tmp_path, monkeypatch):
    import io

    from PIL import Image

    from app import media
    from app.config import get_settings
    from app.db import session_scope
    from app.models import Episode

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    ep = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"][0]
    root = tmp_path / "media"
    monkeypatch.setenv("FRAMETXT_MEDIA", str(root))
    get_settings.cache_clear()
    url = f"/api/episodes/{ep['id']}/stills/frames"

    assert "didn't say where" in client.post(url).json()["reason"]  # no file path from Plex
    with session_scope() as db:
        db.get(Episode, ep["id"]).file_path = "/srv/tv/Harbor Lights/S01E01.mkv"
    assert "Nothing is mounted" in client.post(url).json()["reason"]

    (root / "Harbor Lights").mkdir(parents=True)
    (root / "Other").mkdir()
    res = client.post(url).json()
    assert res["added"] == [] and "can't find the video file" in res["reason"] and "/srv/tv/Harbor Lights/S01E01.mkv" in res["reason"]

    # The file is there (a different library root than any prefix): frames come from it.
    (root / "Harbor Lights" / "S01E01.mkv").write_bytes(b"video")
    shades = iter(range(40, 250, 9))

    def frame(path, seconds, timeout=60):
        img = Image.new("RGB", (1920, 1080), (next(shades), 120, 90))
        for x in range(0, 1920, 64):  # some detail, so it isn't "flat"
            img.paste((250, 250, 250), (x, 500, x + 20, 600))
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return buf.getvalue()

    monkeypatch.setattr(media, "tools_available", lambda: True)
    monkeypatch.setattr(media, "probe_duration", lambda path, timeout=30: 1800.0)
    monkeypatch.setattr(media, "grab_frame", frame)
    first = client.post(url).json()
    assert len(first["added"]) == 5 and first["reason"] is None
    assert {s["source"] for s in first["stills"] if s["id"] in first["added"]} == {"frame"}
    again = client.post(url).json()  # other moments the second time
    assert len(again["added"]) == 5 and len(again["frames"]) == 10


def _fake_frames(monkeypatch, calls=None):
    """ffmpeg stand-in: a detailed 1920x1080 frame per call (a new shade each time)."""
    import io

    from PIL import Image

    from app import media

    shades = iter(range(40, 250, 3))

    def frame(path, seconds, timeout=60):
        if calls is not None:
            calls.append(seconds)
        img = Image.new("RGB", (1920, 1080), (next(shades), 120, 90))
        for x in range(0, 1920, 64):
            img.paste((250, 250, 250), (x, 500, x + 20, 600))
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return buf.getvalue()

    monkeypatch.setattr(media, "tools_available", lambda: True)
    monkeypatch.setattr(media, "probe_duration", lambda path, timeout=30: 1800.0)
    monkeypatch.setattr(media, "grab_frame", frame)
    monkeypatch.setattr(media, "video_shape", lambda path, duration: media.VideoShape())  # looking for bars grabs frames too


def _mount(monkeypatch, root, file_path=None):
    """Point /media at `root`, holding the episode's video file when `file_path` is given."""
    from app.config import get_settings

    (root / "Other").mkdir(parents=True, exist_ok=True)
    if file_path:
        (root / file_path).parent.mkdir(parents=True, exist_ok=True)
        (root / file_path).write_bytes(b"video")
    monkeypatch.setenv("FRAMETXT_MEDIA", str(root))
    get_settings.cache_clear()


def _stills_of(card_id):
    from app.db import session_scope
    from app.models import Card, Still

    with session_scope() as db:
        ep_id = db.get(Card, card_id).episode_id
        return sorted(s.source for s in db.query(Still).filter(Still.episode_id == ep_id, Still.hidden.is_(False)))


def test_pick_a_frame(client, fake_plex, tmp_path, monkeypatch):
    """Pick a frame: the episode's length, previews at any moment (nothing saved), and keeping one as a still."""
    import io

    from PIL import Image

    from app import media
    from app.db import session_scope
    from app.models import Episode, Still

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    ep = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"][0]
    base = f"/api/episodes/{ep['id']}"
    assert client.get("/api/episodes/999999/video").status_code == 404
    res = client.get(f"{base}/video")
    assert res.status_code == 409 and "didn't say where" in res.json()["detail"]

    with session_scope() as db:
        db.get(Episode, ep["id"]).file_path = "/srv/tv/Harbor Lights/S01E01.mkv"
    _mount(monkeypatch, tmp_path / "media", "Harbor Lights/S01E01.mkv")
    calls = []

    def frame(path, seconds, timeout=60, width=1920, quality=2):
        calls.append((round(seconds, 1), width))
        img = Image.new("RGB", (width, width * 9 // 16), (60 + len(calls) * 9, 120, 90))
        for x in range(0, width, 32):
            img.paste((250, 250, 250), (x, width // 4, x + 10, width // 3))
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return buf.getvalue()

    monkeypatch.setattr(media, "tools_available", lambda: True)
    monkeypatch.setattr(media, "probe_duration", lambda path, timeout=30: 1800.0)
    monkeypatch.setattr(media, "grab_frame", frame)
    assert client.get(f"{base}/video").json() == {"duration": 1800.0, "spoiler_safe": False}

    with session_scope() as db:
        before = db.query(Still).filter_by(episode_id=ep["id"]).count()
    pic = client.get(f"{base}/video/frame", params={"t": 666.5, "w": 320})
    assert pic.status_code == 200 and pic.headers["content-type"] == "image/jpeg" and pic.content[:2] == b"\xff\xd8"
    assert calls[-1] == (666.5, 320)
    client.get(f"{base}/video/frame", params={"t": 99999})
    assert calls[-1][0] == 1799.5  # past the end: the last moment
    assert client.get(f"{base}/video/frame", params={"t": 1, "w": 5000}).status_code == 422
    with session_scope() as db:
        assert db.query(Still).filter_by(episode_id=ep["id"]).count() == before  # previews save nothing

    kept = client.post(f"{base}/stills/frame", json={"t": 666.5}).json()
    assert calls[-1] == (666.5, 1920)
    still = next(s for s in kept["stills"] if s["id"] == kept["still_id"])
    assert still["source"] == "frame" and still["width"] == 1920
    events = [e for e in client.get("/api/events").json()["events"] if e["action"] == "frame_picked"]
    assert events and events[0]["details"]["seconds"] == 666.5

    # A frame too flat to use says so.
    monkeypatch.setattr(media, "grab_frame", lambda *a, **k: _flat_jpeg())
    flat = client.post(f"{base}/stills/frame", json={"t": 10})
    assert flat.status_code == 422 and "frame" in flat.json()["detail"]


def _flat_jpeg():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1920, 1080), (128, 128, 128)).save(buf, "JPEG")
    return buf.getvalue()


def test_video_frames_first_setting(client, fake_plex, tmp_path, monkeypatch):
    from app.config import get_settings

    _setup(client, fake_plex)
    monkeypatch.setenv("FRAMETXT_MEDIA", str(tmp_path / "nothing"))
    get_settings.cache_clear()
    assert client.get("/api/settings/stills").json()["media_mounted"] is False
    r = client.put("/api/settings/stills", json={"prefer": "frame", "use_plex": True})
    assert r.status_code == 409 and "Mount your TV folders" in r.json()["detail"]

    _mount(monkeypatch, tmp_path / "media")
    client.put("/api/settings/media", json={"plex_prefix": None, "frames": False})
    st = client.put("/api/settings/stills", json={"prefer": "frame", "use_plex": True}).json()
    assert st["prefer"] == "frame" and st["media_mounted"] is True
    media_out = client.get("/api/settings/media").json()
    assert media_out["frames"] is True and media_out["frames_first"] is True  # picking it turned frame grabs on

    # Turning frame grabs off goes back to TMDB stills first.
    media_out = client.put("/api/settings/media", json={"plex_prefix": None, "frames": False}).json()
    assert media_out["frames"] is False and media_out["frames_first"] is False
    assert client.get("/api/settings/stills").json()["prefer"] == "tmdb"
    assert client.put("/api/settings/stills", json={"prefer": "video", "use_plex": True}).status_code == 422


def test_video_frames_first_layout(client, fake_plex, tmp_path, monkeypatch):
    from app import stills
    from app.db import session_scope
    from app.models import Episode

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    eps = [e for e in client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"] if e["title"] != "Episode 3"]
    first, second = eps[0], eps[1]
    with session_scope() as db:
        db.get(Episode, first["id"]).file_path = "/srv/tv/Harbor Lights/S01E01.mkv"
        db.get(Episode, second["id"]).file_path = "/srv/tv/Harbor Lights/S01E02.mkv"  # not in /media
    _mount(monkeypatch, tmp_path / "media", "Harbor Lights/S01E01.mkv")
    calls: list[float] = []
    _fake_frames(monkeypatch, calls)
    monkeypatch.setattr(stills, "GOOD_ENOUGH", 0.0)  # any frame counts as good here
    client.put("/api/settings/media", json={"plex_prefix": "/srv/tv", "frames": False})
    client.put("/api/settings/stills", json={"prefer": "frame", "use_plex": True})

    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    _drain()
    assert client.get("/api/queue").json()["summary"]["failed"] == 0
    eps = {e["id"]: e for e in client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]}

    # The file is reachable: frames only, and Plex isn't asked (a good frame was found).
    card = client.get(f"/api/cards/{eps[first['id']]['card_id']}").json()
    assert card["version"]["analysis"]["still_source"] == "frame"
    assert not any(f.endswith("_fallback") for f in card["version"]["flags"])
    assert set(_stills_of(card["card"]["id"])) == {"frame"}
    assert len(calls) == 5

    # No file in /media: falls back to Plex's thumbnail.
    other = client.get(f"/api/cards/{eps[second['id']]['card_id']}").json()
    assert other["version"]["analysis"]["still_source"] == "plex"


def test_video_frames_first_adds_frames_to_episodes_with_stills(client, fake_plex, tmp_path, monkeypatch):
    """Stills fetched before the switch (or by a Title style preview) don't stop frames being tried."""
    from app.db import session_scope
    from app.models import Episode

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    ep = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"][0]
    client.post(f"/api/episodes/{ep['id']}/layout", json={})
    _drain()
    card_id = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"][0]["card_id"]
    assert _stills_of(card_id) == ["plex"]

    with session_scope() as db:
        db.get(Episode, ep["id"]).file_path = "/srv/tv/Harbor Lights/S01E01.mkv"
    _mount(monkeypatch, tmp_path / "media", "Harbor Lights/S01E01.mkv")
    calls: list[float] = []
    _fake_frames(monkeypatch, calls)
    client.put("/api/settings/media", json={"plex_prefix": "/srv/tv", "frames": True})
    client.put("/api/settings/stills", json={"prefer": "frame", "use_plex": True})

    # Spoiler-safe: frames come from the first third only, and Plex's thumbnail is left out.
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": True}]})
    client.post(f"/api/episodes/{ep['id']}/layout", json={})
    _drain()
    v = client.get(f"/api/cards/{card_id}").json()["version"]
    assert v["version_no"] == 2 and v["analysis"]["still_source"] == "frame"
    assert "frame" in _stills_of(card_id)
    assert calls and max(calls) <= 1800 / 3

    # Laid out again: the frames it has are reused, not grabbed again.
    n = len(calls)
    client.post(f"/api/episodes/{ep['id']}/layout", json={})
    _drain()
    assert len(calls) == n


def test_title_style_preview_stills_respect_spoiler_safe(client, fake_plex):
    """The Title style window fetches stills the way a layout does: never Plex's thumbnail for a spoiler-safe show."""
    from app.api_style import _still_for
    from app.db import session_scope
    from app.models import Episode, Show

    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": True}]})
    with session_scope() as db:
        show = db.get(Show, harbor["id"])
        ep = db.query(Episode).filter(Episode.show_id == show.id).first()
        assert _still_for(db, ep, show) == (None, None)  # no TMDB key or /media here, and Plex is off limits
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": False}]})
    with session_scope() as db:
        show = db.get(Show, harbor["id"])
        ep = db.query(Episode).filter(Episode.show_id == show.id).first()
        img, _ = _still_for(db, ep, show)
        assert img is not None


def test_status_explains_unusable_ai_model(client, fake_plex):
    _setup(client, fake_plex)
    with FakeHTTP({("POST", "/v1/chat/completions"): lambda r: (200, {"choices": [{"message": {"content": '{"zone": "x"}'}}]})}) as llm:
        saved = client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "text-only", "base_url": llm.url}).json()
    assert saved["model"]["used_for_layout"] is False
    caps = client.get("/api/status").json()["capabilities"]
    assert caps["ai_model"] is None and "couldn't read the test image" in caps["ai_model_problem"]


def test_title_style_design_preview_and_apply(client, fake_plex):
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    url = f"/api/shows/{harbor['id']}/style"
    base = client.get(url).json()["style"]
    assert base["source"] == "auto" and base["label_format"] == "S{season2} · E{episode2}"

    # Hand-made preview: free, nothing saved.
    r = client.post(url + "/preview", json={"style": {"title_case": "upper", "title_color": "#C8102E"}}).json()
    assert r["previews"] and r["style"]["source"] == "user" and r["style"]["title_color"] == "#C8102E"
    assert client.get(r["previews"][0]["url"]).headers["content-type"] == "image/jpeg"
    assert client.get(url).json()["style"]["source"] == "auto"

    def reply(r):
        text = r["body"]["messages"][1]["content"][0]["text"]
        if "left_half_color" in text:
            return 200, {"choices": [{"message": {"content": '{"left_half_color": "red"}'}}]}
        return 200, {"choices": [{"message": {"content": (
            '{"title_font": "Anton", "title_case": "upper", "title_color": "#B5121B", "effect": "glow",'
            ' "label_format": "SEASON {season_word}", "reason": "red brush logo"}'
        )}}]}

    with FakeHTTP({("POST", "/v1/chat/completions"): reply}) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        d = client.post(url + "/preview", json={"design": True}).json()
    s = d["style"]
    assert s["source"] == "ai" and s["title_font"] == "Anton" and s["effect"] == "glow"
    assert s["model"] == "llava"  # Title style says which model read the poster (the server didn't name one)
    assert s["label_format"] == base["label_format"]  # the AI styles it; the wording stays

    saved = client.put(url, json={"style": s, "apply": True}).json()
    assert saved["queued"]["queued"] > 0
    _drain()
    assert client.get(url).json()["style"]["title_color"] == "#B5121B"
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    card = client.get(f"/api/cards/{next(e for e in eps if e['card_id'])['card_id']}").json()
    title = card["version"]["layers"]["layers"][3]
    assert title["color"] == "#B5121B" and title["lines"][0].isupper()

    assert client.delete(url).json()["style"]["source"] == "auto"


def test_change_a_saved_ai_model_keeps_its_key(client, fake_plex):
    """Settings → AI model → Edit: switch to a cheaper model without typing the key again."""
    _setup(client, fake_plex)
    seen = []

    def reply(r):
        seen.append((r["body"]["model"], r["headers"].get("authorization") or r["headers"].get("Authorization")))
        answered = f"{r['body']['model']}-20261101"  # the server resolves the alias to a dated version
        return 200, {"model": answered, "choices": [{"message": {"content": '{"left_half_color": "red", "zone": "bottom_left"}'}}]}

    with FakeHTTP({("POST", "/v1/chat/completions"): reply}) as llm:
        saved = client.post(
            "/api/ai-models", json={"provider": "openai_compatible", "model": "big-model", "base_url": llm.url, "api_key": "sk-secret-123"}
        ).json()["model"]
        r = client.put(f"/api/ai-models/{saved['id']}", json={"provider": "openai_compatible", "model": "small-model", "base_url": llm.url})
        assert r.status_code == 200, r.text
        changed = r.json()
        assert changed["test"]["ok"]
        # The test says which model was asked for and which one answered, to confirm the switch.
        assert changed["test"]["asked"] == "small-model" and changed["test"]["model"] == "small-model-20261101"
        m = changed["model"]
        assert m["model"] == "small-model" and m["name"] == "small-model" and m["is_default"] and m["api_key"]
    assert seen[-1][0] == "small-model" and seen[-1][1] == "Bearer sk-secret-123"
    models = client.get("/api/ai-models").json()["models"]
    assert [x["model"] for x in models] == ["small-model"]
    assert client.put("/api/ai-models/999", json={"provider": "openai_compatible", "model": "x", "base_url": llm.url}).status_code == 404


class _FaceAtBottomCentre:
    """A face detector that finds a face at the bottom centre of every still FrameTxt already
    has (`known_only`, set with `block_known()`), or of every picture."""

    def __init__(self, known_only: bool) -> None:
        self.known_only = known_only
        self.blocked: set[bytes] = set()

    @staticmethod
    def key(img) -> bytes:
        return img.convert("RGB").resize((16, 9)).tobytes()

    def block_known(self) -> None:
        from app import assets
        from app.db import session_scope
        from app.models import Still

        with session_scope() as db:
            for st in db.query(Still).all():
                self.blocked.add(self.key(assets.open_image(db.get(assets.Asset, st.asset_id))))

    def detect(self, img):
        from app.imaging.faces import Box

        if self.known_only and self.key(img) not in self.blocked:
            return []
        return [Box(0.44, 0.78, 0.12, 0.17)]


def _position_card(client, fake_plex, monkeypatch, detector):
    from app import pipeline

    monkeypatch.setattr(pipeline, "get_detector", lambda: detector)
    shows = _setup(client, fake_plex)
    harbor = next(s for s in shows if s["title"] == "Harbor Lights")
    url = f"/api/shows/{harbor['id']}/style"
    style = client.get(url).json()["style"]
    assert style["text_position"] == "auto"

    # The preview shows the text where it's asked for, or says a new still will be needed.
    p = client.post(url + "/preview", json={"style": {"text_position": "bottom_center"}}).json()
    assert p["style"]["text_position"] == "bottom_center" and p["previews"]
    detector.block_known()  # the stills the preview fetched have a face where the text should go
    p = client.post(url + "/preview", json={"style": {"text_position": "bottom_center"}}).json()

    saved = client.put(url, json={"style": {**style, "text_position": "bottom_center", "source": "user"}}).json()
    assert saved["style"]["text_position"] == "bottom_center"
    client.post(f"/api/shows/{harbor['id']}/layout", json={})
    _drain()
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    card = client.get(f"/api/cards/{next(e for e in eps if e['status'] == 'needs_review')['card_id']}").json()
    return card, p


def test_text_position_pulls_a_new_still_when_a_face_is_in_the_way(client, fake_plex, monkeypatch):
    card, preview = _position_card(client, fake_plex, monkeypatch, _FaceAtBottomCentre(known_only=True))
    v = card["version"]
    assert v["layers"]["zone"] == "bottom_center"
    assert "position_new_still" in v["flags"] and "pulled from Plex" in v["reason"]
    assert next(ly for ly in v["layers"]["layers"] if ly["id"] == "title")["align"] == "center"
    # Every still the preview can see has the face: the text still shows where it was asked for.
    assert all("position_needs_still" in pv["flags"] and pv["zone"] == "bottom_center" for pv in preview["previews"])


def test_text_position_falls_back_to_the_rules_when_no_still_has_room(client, fake_plex, monkeypatch):
    card, _ = _position_card(client, fake_plex, monkeypatch, _FaceAtBottomCentre(known_only=False))
    v = card["version"]
    assert v["layers"]["zone"] in ("bottom_left", "bottom_right", "middle_left", "middle_right")
    assert "position_moved" in v["flags"] and "would cover a face at bottom centre" in v["reason"]


# -- a still never has a title on it already ----------------------------------------------------


def _laid_out(client, show_id, body):
    assert client.post(f"/api/shows/{show_id}/layout", json=body).json()["queued"] == 2
    _drain()
    ep = client.get(f"/api/shows/{show_id}").json()["seasons"][0]["episodes"][0]
    return ep, client.get(f"/api/cards/{ep['card_id']}").json() if ep["card_id"] else None


def _picture(still_id):
    from app import assets
    from app.db import session_scope
    from app.models import Asset, Still

    with session_scope() as db:
        return assets.abs_path(db.get(Asset, db.get(Still, still_id).asset_id)).read_bytes()


def _used(card):
    return _picture(next(s["id"] for s in card["stills"] if s["chosen"]))


def test_a_card_on_plex_isnt_used_as_the_still(client, fake_plex):
    """Another app's card shows on Plex: Plex's own picture is used, also after FrameTxt's card went over it."""
    from fakeplex import jpeg

    theirs = jpeg(4321)
    fake_plex.real_posters = True
    fake_plex.change_thumb("101", theirs)
    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    ep, card = _laid_out(client, harbor, {})
    assert ep["status"] == "needs_review" and card["version"]["analysis"]["still_source"] == "plex"
    assert theirs not in [_picture(s["id"]) for s in card["stills"]]
    client.post(f"/api/cards/{ep['card_id']}/approve")
    client.post(f"/api/cards/{ep['card_id']}/apply")
    _drain()
    ep, card = _laid_out(client, harbor, {"force": True, "refresh_stills": True})
    sent = list(fake_plex.uploads.values())
    assert not {theirs, *sent} & {_picture(s["id"]) for s in card["stills"]}


def test_a_card_saved_as_a_still_earlier_isnt_used_again(client, fake_plex):
    from fakeplex import jpeg

    from app import stills
    from app.db import session_scope
    from app.models import Episode

    theirs = jpeg(4321)
    fake_plex.real_posters = True
    fake_plex.change_thumb("101", theirs)
    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    ep = client.get(f"/api/shows/{harbor}").json()["seasons"][0]["episodes"][0]
    with session_scope() as db:
        old = stills._store(db, db.get(Episode, ep["id"]), "plex", theirs)
        old.quality_score = 1.0
    _, card = _laid_out(client, harbor, {})
    assert theirs in [_picture(s["id"]) for s in card["stills"]], "still there to pick by hand"
    assert _used(card) != theirs


def test_a_plain_original_put_back_is_still_a_still(client, fake_plex):
    """Restore uploads Plex's own picture again. That doesn't make it a card."""
    fake_plex.real_posters = True
    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    ep, card = _laid_out(client, harbor, {})
    first = _used(card)
    for step in ("approve", "apply", "restore"):
        assert client.post(f"/api/cards/{ep['card_id']}/{step}").status_code == 200
        _drain()
    assert first in fake_plex.uploads.values()
    for body in ({"force": True}, {"force": True, "refresh_stills": True}):
        _, card = _laid_out(client, harbor, body)
        assert _used(card) == first and "plex_still_fallback" not in card["version"]["flags"]


def test_an_upload_is_the_last_resort(client, fake_plex, monkeypatch):
    """Nothing else at all: the upload is used and the card says so."""
    from fakeplex import jpeg

    from app import stills

    theirs = jpeg(4321)
    fake_plex.real_posters = True
    fake_plex.change_thumb("101", theirs)
    monkeypatch.setattr(stills, "fetch_plex_choices", lambda *a, **k: ([], 1))
    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    _, card = _laid_out(client, harbor, {})
    assert _used(card) == theirs and "plex_still_fallback" in card["version"]["flags"]


def test_another_apps_card_put_back_is_still_a_card(client, fake_plex):
    """After Restore every original is an upload on Plex. This one was one before FrameTxt's card too."""
    from fakeplex import jpeg

    theirs = jpeg(4321)
    fake_plex.real_posters = True
    fake_plex.change_thumb("101", theirs)
    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    ep, _ = _laid_out(client, harbor, {})
    for step in ("approve", "apply", "restore"):
        assert client.post(f"/api/cards/{ep['card_id']}/{step}").status_code == 200
        _drain()
    _, card = _laid_out(client, harbor, {"force": True, "refresh_stills": True})
    assert theirs not in [_picture(s["id"]) for s in card["stills"]]


@pytest.mark.parametrize("card_there", [True, False])
def test_a_card_next_to_the_video_isnt_a_still(client, fake_plex, monkeypatch, card_there):
    """The artist's card (or FrameTxt's) in the media folder, not selected. A plain picture there is fine."""
    from app import stills
    from app.db import session_scope
    from app.models import Episode
    from app.servers import client_for, current_server
    from app.servers.plex import PlexServerClient

    harbor = next(s for s in _setup(client, fake_plex) if s["title"] == "Harbor Lights")["id"]
    ep = client.get(f"/api/shows/{harbor}").json()["seasons"][0]["episodes"][0]
    asked = []
    monkeypatch.setattr(PlexServerClient, "thumb_choices", lambda self, _id: [
        {"url": "/file", "provider": "com.plexapp.agents.localmedia", "selected": False, "uploaded": False},
        {"url": "/agent", "provider": "tmdb", "selected": True, "uploaded": False},
    ])
    real = PlexServerClient.choice_image
    monkeypatch.setattr(PlexServerClient, "choice_image", lambda self, url, *a: asked.append(url) or real(self, url, *a))
    with session_scope() as db:
        row = db.get(Episode, ep["id"])
        if card_there:
            row.local_thumb_path = "/media/x-thumb.jpg"
        stills.fetch_plex_choices(db, row, client_for(db, current_server(db)))
    assert asked == (["/agent"] if card_there else ["/file", "/agent"])
