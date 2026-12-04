"""A picture in place of the separator in the S/E line ("S01 ⋈ EPISODE FOUR")."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from app import style
from app.fonts import FontRegistry
from app.imaging import check, layout, render


def _icon(w: int = 120, h: int = 60) -> Image.Image:
    """A red bow-tie with a transparent margin around it."""
    img = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    ImageDraw.Draw(img).polygon([(20, 20), (20 + w, 20 + h), (20 + w, 20), (20, 20 + h)], fill=(220, 30, 30, 255))
    return img


def _build(theme, label="S01 · EPISODE FOUR"):
    still = Image.new("RGB", (1920, 1080), (20, 30, 40))
    doc = layout.build(still, title="Parallels", label=label, zone="bottom_left", theme=theme, fonts=FontRegistry()).doc
    return still, doc, next(ly for ly in doc["layers"] if ly["id"] == "label")


def test_the_picture_takes_the_separators_place():
    assert layout.label_sep_span("S01 · E05") == (4, 5)
    assert layout.label_sep_span("SEASON 1 | EPISODE 4") == (9, 10)
    assert layout.label_sep_span("S01E05") is None

    theme = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", label_color="#FFFFFF")
    _, _, plain = _build(theme)
    assert "icon" not in plain

    theme.label_icon, theme.label_icon_aspect = 7, 2.0
    still, doc, label = _build(theme)
    icon = label["icon"]
    assert label["text"][icon["start"] : icon["end"]] == "·"
    assert icon["asset_id"] == 7 and icon["tint"] is True and icon["w"] == pytest.approx(icon["h"] * 2, abs=1e-3)
    # The S/E line is measured with the picture (wider than the dot).
    assert check.layer_box(label, FontRegistry()).w > check.layer_box(plain, FontRegistry()).w

    fonts = FontRegistry()
    pic = _icon()
    out = render.render(doc, still, fonts, load_icon=lambda _id: pic)
    size = render.text_px(label["size"], 1080)
    font = fonts.font(label["font"], size, label["weight"])
    x, y = label["x"] * 1920, label["y"] * 1080 + render.ascent(font)
    ic = render.icon_part(label, size, label["lines"][0])
    bx, by, bw, bh = render.icon_box(label, size, ic, render.icon_left(font, label["lines"][0], x, label["tracking"] * size, "left", None, ic), y)
    assert bw > bh > 5
    centre = out.getpixel((bx + bw // 6, by + bh // 2))
    assert centre[0] > 200 and centre[1] > 200  # drawn in the label colour (white), not red

    theme.label_icon_tint = False
    still, doc, _ = _build(theme)
    centre = render.render(doc, still, fonts, load_icon=lambda _id: pic).getpixel((bx + bw // 6, by + bh // 2))
    assert centre[0] > 180 and centre[1] < 80  # its own colours

    # A picture that can't be loaded: the separator is typed instead, nothing breaks.
    def gone(_id):
        raise LookupError

    assert render.render(doc, still, fonts, load_icon=gone).size == (1920, 1080)


def test_style_keeps_or_removes_the_picture():
    fonts = FontRegistry()
    base = style.defaults("Anton", "#FFFFFF", fonts)
    assert base["label_icon"] is None
    s = style.normalize({"label_icon": 3, "label_icon_aspect": 50, "label_icon_tint": False, "label_icon_size": 1.4}, base, fonts)
    assert (s["label_icon"], s["label_icon_aspect"], s["label_icon_tint"], s["label_icon_size"]) == (3, 8.0, False, 1.4)
    assert style.normalize({"title_color": "#FF0000"}, s, fonts)["label_icon"] == 3  # other edits keep it
    assert style.normalize({"label_icon": None}, s, fonts)["label_icon"] is None
    assert style.to_theme(s).label_icon == 3


def test_upload_a_picture_for_the_se_line(frametxt_dirs):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import app.main as main
    from app.db import session_scope
    from app.models import Library, MediaServer, Show

    with TestClient(main.app) as client:
        with session_scope() as db:
            server = MediaServer(name="Fake", base_url="http://x", token="t", server_uid="m")
            db.add(server)
            db.flush()
            lib = Library(server_id=server.id, remote_key="1", title="TV Shows", enabled=True)
            db.add(lib)
            db.flush()
            show = Show(library_id=lib.id, title="Yellowjackets", remote_id="77")
            db.add(show)
            db.flush()
            show_id = show.id

        buf = io.BytesIO()
        _icon(120, 60).save(buf, "PNG")
        r = client.post(f"/api/shows/{show_id}/style/label-icon", content=buf.getvalue(), headers={"content-type": "image/png"})
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["label_icon_aspect"] == pytest.approx(121 / 61, abs=0.05)  # trimmed to the drawing

        img = Image.open(io.BytesIO(client.get(f"/api/label-icons/{got['label_icon']}?w=40&h=20").content))
        assert img.size == (40, 20) and img.mode == "RGBA"
        assert render.load_label_icon(got["label_icon"]).size[1] == 61  # the renderer finds it too

        empty = io.BytesIO()
        Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(empty, "PNG")
        r = client.post(f"/api/shows/{show_id}/style/label-icon", content=empty.getvalue())
        assert r.status_code == 422 and "empty" in r.json()["detail"]
        assert client.post(f"/api/shows/{show_id}/style/label-icon", content=b"nope").status_code == 422
        assert client.get("/api/label-icons/99999").status_code == 404
