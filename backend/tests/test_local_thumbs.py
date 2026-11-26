"""Cards saved next to the video for other media servers ("<video>-thumb.jpg"): written with each
Plex send, removed on Restore, a file FrameTxt didn't write is backed up and put back, and a file
something else changed is never touched. Fake Plex and a temp /media folder only."""

import os

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def media_root(tmp_path, monkeypatch):
    from app.config import get_settings

    root = tmp_path / "media"
    (root / "Harbor Lights" / "Season 01").mkdir(parents=True)
    monkeypatch.setenv("FRAMETXT_MEDIA", str(root))
    get_settings.cache_clear()
    return root


@pytest.fixture
def client(monkeypatch, media_root):
    import app.main as main
    from app import local_thumbs, sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    real_local = local_thumbs.start
    monkeypatch.setattr(local_thumbs, "start", lambda mode: real_local(mode, background=False))
    with TestClient(main.app) as c:
        yield c


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _setup(client, fake_plex, media_root, n=2):
    """Harbor Lights laid out; its first `n` episodes get video files under /media."""
    from app.db import session_scope
    from app.models import Episode

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]][:n]
    videos = []
    with session_scope() as db:
        for e in eps:
            name = f"Harbor Lights - S01E0{e['number']}.mkv"
            db.get(Episode, e["id"]).file_path = f"/data/tv/Harbor Lights/Season 01/{name}"
            video = media_root / "Harbor Lights" / "Season 01" / name
            video.write_bytes(b"video")
            videos.append(video)
    client.put("/api/settings/media", json={"plex_prefix": "/data/tv", "frames": True})
    return show, eps, videos


def _thumb(video):
    return video.with_name(video.stem + "-thumb.jpg")


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def test_off_by_default_then_saved_with_each_send_and_removed_on_restore(client, fake_plex, media_root):
    _, eps, videos = _setup(client, fake_plex, media_root)
    card_id = eps[0]["card_id"]
    st = client.get("/api/settings/local-thumbs").json()
    assert st["on"] is False and st["writable"] is True
    assert st["example"]["thumb"].endswith("-thumb.jpg")

    _send(client, card_id)
    assert not _thumb(videos[0]).exists()  # off: Plex only

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert client.put("/api/settings/local-thumbs", json={"on": True}).json()["on"] is True
    _send(client, card_id)
    thumb = _thumb(videos[0])
    assert thumb.read_bytes() == client.get(f"/api/cards/{card_id}/render").content
    assert not list(thumb.parent.glob(".*frametxt-tmp"))
    st = client.get("/api/settings/local-thumbs").json()
    assert st["on_plex"] == 1 and st["saved"] == 1 and st["missing"] == 0

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert not thumb.exists()
    assert videos[0].read_bytes() == b"video"  # the video is never touched
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "approved"


def test_a_file_that_was_there_is_backed_up_and_put_back(client, fake_plex, media_root):
    _, eps, videos = _setup(client, fake_plex, media_root)
    card_id = eps[0]["card_id"]
    thumb = _thumb(videos[0])
    theirs = b"\xff\xd8 jellyfin's own thumbnail, not even a valid jpeg"
    thumb.write_bytes(theirs)
    client.put("/api/settings/local-thumbs", json={"on": True})

    from app import local_thumbs

    _send(client, card_id)
    assert thumb.read_bytes() != theirs
    # Saved again (a new version sent): FrameTxt's own file is replaced, the backup stays theirs.
    local_thumbs.save(eps[0]["id"], b"version two")
    assert thumb.read_bytes() == b"version two"

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert thumb.read_bytes() == theirs  # put back byte for byte

    _send(client, card_id)  # and once more: still backed up first
    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert thumb.read_bytes() == theirs


def test_a_file_something_else_changed_is_left_alone(client, fake_plex, media_root):
    _, eps, videos = _setup(client, fake_plex, media_root)
    card_id = eps[0]["card_id"]
    client.put("/api/settings/local-thumbs", json={"on": True})
    _send(client, card_id)
    thumb = _thumb(videos[0])
    thumb.write_bytes(b"another app wrote this")

    client.post(f"/api/cards/{card_id}/restore")
    _drain()
    assert thumb.read_bytes() == b"another app wrote this"
    acts = [(e["action"], e["details"]) for e in client.get("/api/events").json()["events"]]
    assert any(a == "local_thumb_removed" and d.get("outcome") == "changed" for a, d in acts)


def test_missing_video_does_not_stop_the_plex_send(client, fake_plex, media_root):
    _, eps, videos = _setup(client, fake_plex, media_root)
    card_id = eps[0]["card_id"]
    client.put("/api/settings/local-thumbs", json={"on": True})
    videos[0].unlink()

    _send(client, card_id)
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"
    st = client.get("/api/settings/local-thumbs").json()
    assert st["missing"] == 1 and st["problems"] == 1 and "wasn't found" in st["last_problem"]


def test_save_now_for_cards_already_on_plex_and_remove_all(client, fake_plex, media_root):
    _, eps, videos = _setup(client, fake_plex, media_root)
    for e in eps:
        _send(client, e["card_id"])
    assert not any(_thumb(v).exists() for v in videos)

    assert client.post("/api/settings/local-thumbs/save").status_code == 409  # off
    client.put("/api/settings/local-thumbs", json={"on": True})
    st = client.post("/api/settings/local-thumbs/save").json()
    assert st["saved"] == 2 and st["job"] is None
    for e, v in zip(eps, videos, strict=True):
        assert _thumb(v).read_bytes() == client.get(f"/api/cards/{e['card_id']}/render").content

    st = client.post("/api/settings/local-thumbs/remove").json()
    assert st["saved"] == 0 and not st["any_saved"]
    assert not any(_thumb(v).exists() for v in videos)
    # Still on Plex: removing the files doesn't touch Plex.
    assert all(client.get(f"/api/cards/{e['card_id']}").json()["card"]["status"] == "applied" for e in eps)


@pytest.mark.skipif(os.geteuid() == 0 if hasattr(os, "geteuid") else True, reason="root ignores folder permissions")
def test_read_only_media_says_so(client, fake_plex, media_root):
    _setup(client, fake_plex, media_root)
    os.chmod(media_root, 0o555)
    try:
        res = client.put("/api/settings/local-thumbs", json={"on": True})
        assert res.status_code == 409 and "read-only" in res.json()["detail"]
        assert client.get("/api/settings/local-thumbs").json()["writable"] is False
    finally:
        os.chmod(media_root, 0o755)


def test_write_errors_are_plain(tmp_path, monkeypatch):
    import errno

    from app import local_thumbs

    def boom(*_a, **_k):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(type(tmp_path), "write_bytes", boom)
    with pytest.raises(local_thumbs.LocalError) as err:
        local_thumbs._write(tmp_path / "x-thumb.jpg", b"jpeg")
    assert err.value.kind == "read_only" and ":ro" in str(err.value)


def test_nothing_mounted_refuses_to_turn_on(client, media_root):
    import shutil

    shutil.rmtree(media_root)
    res = client.put("/api/settings/local-thumbs", json={"on": True})
    assert res.status_code == 409 and "Mount your TV folders" in res.json()["detail"]
