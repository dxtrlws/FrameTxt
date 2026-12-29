"""Settings → Storage and backups: sizes on disk, freeing space safely, and the counts."""

import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from test_cards import _laid_out, _move  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _jpeg(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), colour).save(buf, "JPEG")
    return buf.getvalue()


def _row(body, key):
    return next(r for r in body["rows"] if r["key"] == key)


def test_measure_and_free(client, fake_plex):
    from app import assets, stills
    from app.db import session_scope
    from app.models import Asset, Card, Episode, Still

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    first = client.get(f"/api/cards/{card_id}").json()["version"]
    d = client.post(f"/api/cards/{card_id}/draft", json={"zone": first["layers"]["zone"]}).json()
    client.post(f"/api/cards/{card_id}/versions", json={"doc": _move(d["doc"], dx=-0.02)})

    # A still the user deleted, unused title art, and a preview.
    gone = _jpeg((200, 30, 30))
    with session_scope() as db:
        ep = db.get(Episode, db.get(Card, card_id).episode_id)
        a = assets.save_image(db, "still", gone)
        db.add(Still(episode_id=ep.id, source="tmdb", asset_id=a.id, hidden=True))
        png = io.BytesIO()
        Image.new("RGBA", (300, 80), (255, 255, 255, 255)).save(png, "PNG")
        art = assets.save_png(db, "title_art", png.getvalue())
        gone_path, art_path, ep_id = assets.abs_path(a), assets.abs_path(art), ep.id
    (assets.root() / "previews").mkdir(parents=True, exist_ok=True)
    (assets.root() / "previews" / "p.jpg").write_bytes(gone)

    body = client.get("/api/storage").json()
    assert body["total"] == sum(r["bytes"] for r in body["rows"]) and body["total"] > 0
    assert body["disk"]["free"] > 0
    assert _row(body, "stills")["free"]["files"] == 1
    assert _row(body, "renders")["free"]["files"] == 1  # the first version is no longer the current one
    assert _row(body, "title_art")["free"]["files"] == 1
    assert _row(body, "database")["bytes"] > 0 and _row(body, "database")["detail"]["versions"] >= 2
    assert _row(body, "cache")["free"]["bytes"] >= len(gone)
    assert body["stats"]["laid_out"] >= len(eps) and body["stats"]["all_time"]["cards"] == len(eps)

    # Deleted stills: the file goes, and fetching it again doesn't bring it back.
    res = client.post("/api/storage/free", json={"what": "stills"}).json()
    assert res["freed"]["files"] == 1 and not gone_path.exists()
    assert _row(res, "stills")["free"]["files"] == 0
    with session_scope() as db:
        assert stills._store(db, db.get(Episode, ep_id), "tmdb", gone) is None
        assert db.query(Still).filter(Still.hidden.is_(True)).count() == 1

    # Older card pictures: freed, then drawn again when opened; the current one is kept.
    res = client.post("/api/storage/free", json={"what": "renders"}).json()
    assert res["freed"]["files"] == 1
    with session_scope() as db:
        from app.models import CardVersion

        old = db.get(CardVersion, first["id"])
        old_path = assets.abs_path(db.get(Asset, old.render_asset_id))
    assert not old_path.exists()
    assert client.get(f"/api/cards/{card_id}/render").status_code == 200
    again = client.get(f"/api/cards/{card_id}/render", params={"v": first["id"]})
    assert again.status_code == 200 and again.headers["content-type"] == "image/jpeg" and old_path.exists()

    # Going back to a freed version draws it again, so it can still be sent to Plex.
    client.post("/api/storage/free", json={"what": "renders"})
    client.post(f"/api/cards/{card_id}/current", json={"version_id": first["id"]})
    assert old_path.exists()

    res = client.post("/api/storage/free", json={"what": "title_art"}).json()
    assert res["freed"]["files"] == 1 and not art_path.exists()

    res = client.post("/api/storage/free", json={"what": "cache"}).json()
    assert res["freed"]["files"] >= 1 and _row(res, "cache")["bytes"] == 0

    res = client.post("/api/storage/free", json={"what": "database"})
    assert res.status_code == 200 and _row(res.json(), "database")["bytes"] > 0

    assert client.post("/api/storage/free", json={"what": "originals"}).status_code == 422


def test_title_art_in_use_is_kept(client, fake_plex):
    from app import assets, storage
    from app.db import session_scope
    from app.models import Card, CardVersion, Show, Theme

    _, eps = _laid_out(client, fake_plex)
    with session_scope() as db:
        png = io.BytesIO()
        Image.new("RGBA", (300, 80), (255, 255, 255, 255)).save(png, "PNG")
        art = assets.save_png(db, "title_art", png.getvalue())
        card = db.get(Card, eps[0]["card_id"])
        v = db.get(CardVersion, card.current_version_id)
        v.layers = {**v.layers, "layers": [*v.layers["layers"], {"type": "art", "id": "art", "asset_id": art.id, "hidden": True}]}
        show = db.get(Show, card.episode.show_id)
        theme = db.query(Theme).filter(Theme.show_id == show.id).one()
        png2 = io.BytesIO()
        Image.new("RGBA", (300, 80), (0, 0, 0, 255)).save(png2, "PNG")
        sample = assets.save_png(db, "title_art", png2.getvalue())
        theme.label_style = {**(theme.label_style or {}), "art": {"on": True, "sample_asset_id": sample.id}}
    with session_scope() as db:
        assert storage.free(db, "title_art")["files"] == 0
        assert assets.abs_path(db.get(type(art), art.id)).exists()
