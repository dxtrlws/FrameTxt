"""Bottom centre, and a show-wide text position in the title style."""

from __future__ import annotations

import numpy as np
from PIL import Image

from app import style
from app.fonts import FontRegistry
from app.imaging import check, layout, render, zones

STILL = Image.new("RGB", (1920, 1080), (90, 110, 130))


def _theme(**kw):
    return layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", **kw)


def test_bottom_centre_lays_out_in_the_middle():
    fonts = FontRegistry()
    res = layout.build(STILL, title="A Quiet Harbour", label="S01 · E01", zone="bottom_center", theme=_theme(), fonts=fonts)
    doc = res.doc
    title = next(ly for ly in doc["layers"] if ly["id"] == "title")
    label = next(ly for ly in doc["layers"] if ly["id"] == "label")
    assert title["align"] == label["align"] == "center" and title["x"] == label["x"] == 0.5
    assert abs(res.block.x + res.block.w / 2 - 0.5) < 0.002
    assert doc["layers"][1]["anchor"] == "bottom_center"

    # The server's own check of the card agrees: centred, inside the rules.
    block = check.text_block(doc, fonts)
    assert abs(block.x + block.w / 2 - 0.5) < 0.002
    assert check.problems(block) == []
    assert check.zone_of(block) == "bottom_center"
    assert zones.zone_box("bottom_center").x == 0.5 - zones.BLOCK_W / 2


def test_bottom_centre_shadow_is_symmetric_and_low():
    W, H = 192, 108
    box = {"x": 0.3, "y": 0.75, "w": 0.4, "h": 0.2}
    for style_name in ("soft", "vignette", "gradient", "band"):
        a = render.scrim_alpha(style_name, "bottom_center", 0.6, (W, H), box=box)
        assert np.allclose(a, a[:, ::-1], atol=0.02), style_name  # same on both sides
        assert a[-1, W // 2] > 0.3, style_name  # dark behind the text
        assert a[0].max() < 0.05, style_name  # nothing at the top of the card


def test_drawn_centred_text_sits_in_the_middle():
    fonts = FontRegistry()
    black = Image.new("RGB", (1920, 1080), (0, 0, 0))
    theme = _theme(scrim_style="none")
    doc = layout.build(black, title="MIDDLE", label="S01 · E01", zone="bottom_center", theme=theme, fonts=fonts).doc
    img = np.asarray(render.render(doc, black, fonts).convert("L"))
    cols = np.where(img[700:].max(axis=0) > 128)[0]
    assert abs((cols.min() + cols.max()) / 2 - 960) < 6


def test_text_position_in_the_style():
    fonts = FontRegistry()
    base = style.defaults("Anton", "#FFFFFF", fonts)
    assert base["text_position"] == "auto"
    assert style.normalize({"text_position": "bottom_center"}, base, fonts)["text_position"] == "bottom_center"
    assert style.normalize({"text_position": "top_left"}, base, fonts)["text_position"] == "auto"  # never the top
    assert "bottom_center" not in zones.ZONES  # the automatic layout keeps to the four corner spots


def test_preview_keeps_the_chosen_spot(monkeypatch):
    import pytest

    pytest.importorskip("sqlalchemy")
    from app import pipeline
    from app.imaging.faces import Box

    busy = Image.new("RGB", (1920, 1080), (90, 110, 130))
    clear = Image.new("RGB", (1920, 1080), (40, 50, 60))

    class Detector:  # a face at the middle right of `busy` only
        def detect(self, img):
            return [Box(0.62, 0.35, 0.2, 0.3)] if img.getpixel((0, 0)) == (90, 110, 130) else []

    monkeypatch.setattr(pipeline, "get_detector", lambda: Detector())
    fonts = FontRegistry()
    kw = {"title": "Pilot", "label": "S01 · E01", "theme": _theme(), "fonts": fonts, "scale": 0.15, "position": "middle_right"}

    # Another of the episode's stills has room: the preview uses it.
    res = pipeline.rules_layout(busy, others=lambda: [busy, clear], **kw)
    assert res.doc["zone"] == "middle_right" and res.still is clear and "position_other_still" in res.flags

    # None has room: the text is still shown where it was asked for, and the preview says a new still is needed.
    res = pipeline.rules_layout(busy, others=lambda: [busy], **kw)
    assert res.doc["zone"] == "middle_right" and res.still is None and "position_needs_still" in res.flags
