"""Uploading your own fonts in Settings → Title style and fonts: saved in /config/fonts/uploads, usable without a restart."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from app import fonts  # noqa: E402

ANTON = fonts.FONTS_DIR / "anton" / "Anton-Regular.ttf"


@pytest.fixture
def without_anton(tmp_path, monkeypatch):
    """The bundled fonts minus Anton, so Anton's file can stand in for a font of your own."""
    manifest = json.loads((fonts.FONTS_DIR / "fonts.json").read_text())
    for fam in manifest["families"]:
        fam["dir"] = str(fonts.FONTS_DIR / fam["dir"])
    manifest["families"] = [f for f in manifest["families"] if f["name"] != "Anton"]
    folder = tmp_path / "bundled"
    folder.mkdir()
    (folder / "fonts.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(fonts, "FONTS_DIR", folder)
    fonts.reload_fonts()
    yield
    monkeypatch.undo()
    fonts.reload_fonts()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def _send(client, data: bytes, name: str = "Anton-Regular.ttf"):
    return client.post(f"/api/fonts/upload?name={name}", content=data, headers={"content-type": "font/ttf"})


def test_upload_a_font_and_use_it_straight_away(client, without_anton, frametxt_dirs):
    assert not fonts.get_registry().has("Anton")
    r = _send(client, ANTON.read_bytes())
    assert r.status_code == 200, r.text
    assert r.json() == {"family": "Anton", "weight": 400, "replaced": False}
    assert (frametxt_dirs / "config" / "fonts" / "uploads" / "anton" / "anton-400.ttf").exists()

    # No restart: the font list, the browser's font files and the renderer all have it.
    lib = {f["name"]: f for f in client.get("/api/fonts/library").json()["families"]}
    assert lib["Anton"]["source"] == "yours" and lib["Anton"]["weights"] == [400]
    assert any(f["family"] == "Anton" for f in client.get("/api/fonts/faces").json()["faces"])
    assert fonts.get_registry().font("Anton", 100).getname()[0] == "Anton"

    # The same file again replaces it.
    assert _send(client, ANTON.read_bytes()).json()["replaced"] is True


def test_upload_rejects_what_it_cant_use(client):
    r = _send(client, b"not a font at all")
    assert r.status_code == 422 and ".ttf or .otf" in r.json()["detail"]
    r = _send(client, b"\x00\x01\x00\x00" + b"\x00" * 64)
    assert r.status_code == 422 and "can't read" in r.json()["detail"]
    r = _send(client, ANTON.read_bytes())  # Anton is bundled here
    assert r.status_code == 422 and "already comes with FrameTxt" in r.json()["detail"]
    assert _send(client, b"").status_code == 400


def test_name_a_font_as_you_upload_it(client, without_anton, frametxt_dirs):
    r = client.post(
        "/api/fonts/upload?name=Anton-Regular.ttf&family=Grey's Anatomy title", content=ANTON.read_bytes(), headers={"content-type": "font/ttf"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["family"] == "Grey's Anatomy title"
    assert (frametxt_dirs / "config" / "fonts" / "uploads" / "grey-s-anatomy-title" / "family.txt").read_text() == "Grey's Anatomy title"
    reg = fonts.get_registry()
    assert reg.has("Grey's Anatomy title") and not reg.has("Anton")
    assert [f.name for f in fonts.own_families(reg)] == ["Grey's Anatomy title"]

    bad = client.post("/api/fonts/upload?family=../../etc", content=ANTON.read_bytes(), headers={"content-type": "font/ttf"})
    assert bad.status_code == 422
    taken = client.post("/api/fonts/upload?family=Gelasio", content=ANTON.read_bytes(), headers={"content-type": "font/ttf"})
    assert taken.status_code == 422 and "already comes with FrameTxt" in taken.json()["detail"]


def test_reading_the_poster_shows_your_fonts(client, without_anton, monkeypatch):
    import io

    from PIL import Image

    from app import style_auto
    from app.ai import style_ai
    from app.ai.providers import ModelConfig

    client.post("/api/fonts/upload?family=Harbor Title", content=ANTON.read_bytes(), headers={"content-type": "font/ttf"})
    samples = style_auto.own_font_samples("Harbor Lights")
    assert [n for n, _ in samples] == ["Harbor Title"]  # bundled and Google fonts aren't listed

    seen = {}

    def fake_vision(cfg, image, system, prompt, meta=None):
        seen["prompt"], seen["image"] = prompt, Image.open(io.BytesIO(image))
        return '{"title_font": "Harbor Title", "reason": "tall condensed capitals"}'

    monkeypatch.setattr(style_ai, "ask_vision", fake_vision)
    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    cfg = ModelConfig(provider="openai", model="m", api_key="k")
    out = style_ai.design_style(cfg, "Harbor Lights", ["Drama"], [poster], samples)
    assert '"Harbor Title"' in seen["prompt"] and seen["image"].height > 600
    assert style_auto.install_fonts(out) == [] and out["title_font"] == "Harbor Title"  # used, not fetched from Google

    style_ai.design_style(cfg, "Harbor Lights", ["Drama"], [poster], [])
    assert "added to FrameTxt" not in seen["prompt"] and seen["image"].height == 600


def test_delete_one_of_your_fonts(client, without_anton, frametxt_dirs):
    from app.db import session_scope
    from app.models import Library, MediaServer, Show, Theme

    assert client.post(
        "/api/fonts/upload?name=Anton-Regular.ttf&family=Rookie title", content=ANTON.read_bytes(), headers={"content-type": "font/ttf"}
    ).status_code == 200
    with session_scope() as db:
        server = MediaServer(name="Fake", base_url="http://x", token="t", server_uid="m")
        db.add(server)
        db.flush()
        lib = Library(server_id=server.id, remote_key="1", title="TV Shows", enabled=True)
        db.add(lib)
        db.flush()
        show = Show(library_id=lib.id, title="The Rookie", remote_id="9001")
        db.add(show)
        db.flush()
        db.add(Theme(show_id=show.id, label_style={"style": {"title_font": "Rookie title"}}))
    lib = {f["name"]: f for f in client.get("/api/fonts/library").json()["families"]}
    assert lib["Rookie title"]["used_by"] == ["The Rookie"]

    r = client.delete("/api/fonts?family=Rookie title")
    assert r.status_code == 200, r.text
    assert r.json() == {"family": "Rookie title", "files": 1, "shows": ["The Rookie"]}
    assert not (frametxt_dirs / "config" / "fonts" / "uploads" / "rookie-title").exists()
    assert not fonts.get_registry().has("Rookie title")  # gone without a restart
    assert "Rookie title" not in {f["name"] for f in client.get("/api/fonts/library").json()["families"]}

    # Only your own fonts can be deleted.
    assert client.delete("/api/fonts?family=Gelasio").status_code == 404
    assert client.delete("/api/fonts?family=Rookie title").status_code == 404
