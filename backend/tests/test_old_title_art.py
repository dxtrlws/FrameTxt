"""Title art was taken out on Nov 26, 2026. Cards saved with an art layer before that keep
showing it until they're laid out again; a new layout (or an editor draft) uses the typed title."""

import copy
import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from test_cards import _laid_out  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _png(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (300, 80), colour).save(buf, "PNG")
    return buf.getvalue()


def _old_art_card(client, fake_plex):
    """A laid-out card whose current version shows title art, on a show that had title art on."""
    from app import assets
    from app.db import session_scope
    from app.models import Card, Theme

    show, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    doc = copy.deepcopy(client.get(f"/api/cards/{card_id}").json()["version"]["layers"])
    with session_scope() as db:
        art_id = assets.save_png(db, "title_art", _png((230, 20, 20, 255))).id
        sample_id = assets.save_png(db, "title_art", _png((20, 20, 230, 255))).id
        show_id = db.get(Card, card_id).episode.show_id
        theme = db.query(Theme).filter(Theme.show_id == show_id).one()
        theme.label_style = {**(theme.label_style or {}), "art": {"on": True, "sample_asset_id": sample_id}}
    title = next(ly for ly in doc["layers"] if ly["type"] == "text" and ly["id"] == "title")
    title["hidden"] = True  # kept behind the art, as the old layout did
    art = {
        "id": "title_art", "type": "art", "asset_id": art_id, "text": title["text"], "label": None,
        "align": "left", "x": 0.06, "y": 0.78, "w": 0.2, "h": 0.06, "shadow": None,
        "sample_asset_id": sample_id,
    }
    doc["layers"].append(art)
    saved = client.post(f"/api/cards/{card_id}/versions", json={"doc": doc})
    assert saved.status_code == 200, saved.text
    return show, card_id, art


def test_old_art_card_still_renders(client, fake_plex):
    from app import storage
    from app.db import session_scope
    from app.models import Card, CardVersion

    _, card_id, art = _old_art_card(client, fake_plex)
    version = client.get(f"/api/cards/{card_id}").json()["version"]
    assert "title_art_missing" not in version["flags"]
    assert any(ly["type"] == "art" and not ly.get("hidden") for ly in version["layers"]["layers"])

    # The saved picture has the art in it.
    with session_scope() as db:
        v = db.get(CardVersion, db.get(Card, card_id).current_version_id)
        img = Image.open(storage.render_path(db, v)).convert("RGB")
    W, H = img.size
    r, g, b = img.getpixel((int((art["x"] + art["w"] / 2) * W), int((art["y"] + art["h"] / 2) * H)))
    assert r > 180 and g < 80 and b < 80

    # The editor can still load and check it.
    res = client.get(f"/api/art/{art['asset_id']}", params={"w": 384, "h": 65})
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    check = client.post(f"/api/cards/{card_id}/check", json={"doc": version["layers"]}).json()
    assert check["art_missing"] is False and check["block"] is not None


def test_old_art_card_lays_out_with_the_typed_title(client, fake_plex):
    from app import worker

    show, card_id, _ = _old_art_card(client, fake_plex)

    # An editor draft uses the typed title and leaves the art out.
    d = client.post(f"/api/cards/{card_id}/draft", json={}).json()
    assert not any(ly["type"] == "art" for ly in d["doc"]["layers"])
    assert not next(ly for ly in d["doc"]["layers"] if ly["id"] == "title").get("hidden")

    # Laying it out again does too, though the show's old style still says title art is on.
    client.post(f"/api/shows/{show['id']}/layout", json={"force": True})
    while worker.process_one():
        pass
    version = client.get(f"/api/cards/{card_id}").json()["version"]
    layers = version["layers"]["layers"]
    assert not any(ly["type"] == "art" for ly in layers)
    assert not next(ly for ly in layers if ly["id"] == "title").get("hidden")
    assert not any(f.startswith("title_art") for f in version["flags"])


def test_title_art_routes_are_gone(client, fake_plex):
    show, _ = _laid_out(client, fake_plex)
    assert "image_model" not in client.get("/api/settings/capabilities").json()
    assert client.put("/api/settings/image-model", json={"provider": "openai"}).status_code in (404, 405)
    assert client.post("/api/settings/image-model/test").status_code in (404, 405)
    url = f"/api/shows/{show['id']}/style"
    assert client.post(url + "/art/sample").status_code in (404, 405)
    assert client.post(url + "/art/draw", json={}).status_code in (404, 405)
    body = client.get(url).json()
    assert "art" not in body
    # An old client sending `art` with the style is ignored, not an error.
    r = client.put(url, json={"style": body["style"], "apply": False, "art": True})
    assert r.status_code == 200 and "art" not in r.json()
