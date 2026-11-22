"""Theme colours, still quality, placement spots, layout rules and rendering."""

import pytest
from PIL import Image, ImageDraw

from app.fonts import FONTS_DIR, FontRegistry
from app.imaging import check, color, layout, quality, render, zones
from app.imaging.faces import Box


@pytest.fixture(scope="module")
def fonts():
    return FontRegistry(FONTS_DIR)


def sunset_with_figure(face_x=0.5) -> tuple[Image.Image, Box]:
    W, H = 1920, 1080
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(242 * (1 - t) + 22 * t), int(181 * (1 - t) + 49 * t), int(122 * (1 - t) + 58 * t)))
    cx = int(face_x * W)
    d.ellipse([cx - 90, 250, cx + 90, 460], fill=(19, 41, 47))
    d.rounded_rectangle([cx - 200, 440, cx + 200, 1200], radius=200, fill=(19, 41, 47))
    # some texture so the frame isn't "flat"
    for i in range(0, W, 40):
        d.line([(i, 900), (i + 20, 1080)], fill=(30, 60, 70), width=2)
    return img, Box((cx - 90) / W, 250 / H, 180 / W, 210 / H)


def test_title_colour_from_poster():
    poster = Image.new("RGB", (200, 300), (20, 20, 24))
    ImageDraw.Draw(poster).rectangle([0, 0, 200, 90], fill=(230, 110, 30))  # orange band
    pal = color.extract_palette(poster)
    assert color.pick_title_color(pal).upper() != color.OFF_WHITE
    r, g, b = color.hex_to_rgb(color.pick_title_color(pal))
    assert r > 180 and b < 90


def test_grey_poster_gets_off_white():
    poster = Image.new("RGB", (200, 300), (90, 90, 90))
    ImageDraw.Draw(poster).rectangle([0, 0, 200, 150], fill=(200, 200, 200))
    assert color.pick_title_color(color.extract_palette(poster)) == color.OFF_WHITE


def test_lift_for_contrast_reaches_target():
    hexcolor, ratio = color.lift_for_contrast("#5A2A80", background_lum=0.05, target=4.5)
    assert ratio >= 4.5 and hexcolor != "#5A2A80"


def test_quality_rejects_black_and_flat():
    assert quality.assess(Image.new("RGB", (1920, 1080), (2, 2, 2))).reject in ("black", "flat")
    assert quality.assess(Image.new("RGB", (1920, 1080), (128, 128, 128))).reject == "flat"
    assert quality.assess(Image.new("RGB", (320, 180), (128, 30, 30))).reject == "too_small"
    img, _ = sunset_with_figure()
    q = quality.assess(img)
    assert q.reject is None and 0 < q.score <= 1


def test_zone_with_face_is_ruled_out():
    img, face = sunset_with_figure(face_x=0.2)  # face on the left
    scores = zones.analyse(img, [face])
    assert not scores["middle_left"].eligible
    assert scores["middle_right"].eligible and scores["bottom_right"].eligible
    assert zones.best_zone(scores).zone in ("bottom_right", "middle_right", "bottom_left")


def test_all_zones_blocked_picks_least_overlap():
    img, _ = sunset_with_figure()
    faces = [Box(0.05, 0.3, 0.4, 0.6), Box(0.55, 0.3, 0.4, 0.6)]
    scores = zones.analyse(img, faces)
    assert not any(z.eligible for z in scores.values())
    assert zones.best_zone(scores).zone in zones.ZONES


@pytest.mark.parametrize("zone", zones.ZONES)
def test_layout_respects_rules(fonts, zone):
    img, face = sunset_with_figure()
    theme = layout.Theme(title_font="Anton", title_color="#F0A15E", label_font=fonts.label_family(), scrim_style="auto")
    res = layout.build(img, title="Low Tide", label="S01 · E04", zone=zone, theme=theme, fonts=fonts, faces=[face])
    title = res.doc["layers"][3]
    assert res.block is not None
    # margins and width
    assert res.block.x >= 0.049 and res.block.x1 <= 0.951
    assert res.block.w <= 0.41
    # never in the top part, bottom spots near the bottom
    assert res.block.y >= 0.30
    if zone.startswith("bottom"):
        assert res.block.y1 > 0.85
    assert title["align"] == ("left" if zone.endswith("left") else "right")
    assert title["lines"] == ["LOW TIDE"]  # Anton is set in capitals
    assert res.contrast >= 4.5
    assert "covers_face" not in res.flags


def test_long_title_wraps_to_two_lines(fonts):
    img, face = sunset_with_figure()
    theme = layout.Theme(title_font="Gelasio", title_color="#F2EEE6", label_font=fonts.label_family())
    res = layout.build(img, title="The Long Way Home Again", label="S02 · E05", zone="bottom_left", theme=theme, fonts=fonts)
    assert len(res.doc["layers"][3]["lines"]) == 2
    assert "title_too_long" not in res.flags


@pytest.mark.parametrize("zone", ["bottom_left", "bottom_right", "middle_left", "middle_right"])
def test_one_long_word_keeps_the_show_size_in_a_wider_block(fonts, zone):
    """'HEARTBREAKER' in Anton (a condensed font), upper case, is ~46% of the width at 15%: it
    gets up to 50% of the width at the same size as the other episodes, instead of shrinking."""
    img, _ = sunset_with_figure()
    theme = layout.Theme(title_font="Anton", title_color="#E02020", label_font=fonts.label_family(), title_case="upper")
    short = layout.build(img, title="Point of Origin", label="S01 · E05", zone=zone, theme=theme, fonts=fonts)
    two = layout.build(img, title="Heartbreaker Again", label="S01 · E07", zone=zone, theme=theme, fonts=fonts)
    word = layout.build(img, title="Heartbreaker", label="S01 · E06", zone=zone, theme=theme, fonts=fonts)
    for res in (short, two, word):
        assert res.doc["layers"][3]["size"] == layout.TITLE_SCALE
        assert "title_shrunk" not in res.flags
        assert res.block is not None and res.block.w <= layout.WIDE_MAX_WIDTH + 0.01
        assert res.block.x >= 0.05 - 1e-3 and res.block.x1 <= 0.95 + 1e-3  # still inside the margins
        assert check.problems(check.text_block(res.doc, fonts)) == []  # and the save check accepts it untouched
    assert short.doc["layers"][3]["max_width"] == layout.MAX_WIDTH
    assert word.doc["layers"][3]["max_width"] == layout.WIDE_MAX_WIDTH
    assert len(word.doc["layers"][3]["lines"]) == 1


@pytest.mark.parametrize("font", ["Montserrat", "Archivo Black"])
def test_a_long_word_in_a_wide_font_shrinks_with_a_flag(fonts, font):
    """'HEARTBREAKER' in a wide poster font is ~75% of the width at 15%: too wide even for 50%,
    so that card's title is made smaller and flagged for review."""
    img, _ = sunset_with_figure()
    theme = layout.Theme(title_font=font, title_color="#E02020", label_font=fonts.label_family(), title_case="upper")
    res = layout.build(img, title="Heartbreaker", label="S01 · E06", zone="bottom_left", theme=theme, fonts=fonts)
    assert res.doc["layers"][3]["size"] < layout.TITLE_SCALE and "title_shrunk" in res.flags
    assert res.block is not None and res.block.w <= layout.WIDE_MAX_WIDTH + 0.01


def test_covers_face_uses_the_padded_face_box():
    face = Box(0.5, 0.5, 0.1, 0.1)
    assert check.covers_face(Box(0.3, 0.55, 0.19, 0.1), [face])  # just left of the face, inside its padding
    assert not check.covers_face(Box(0.05, 0.55, 0.2, 0.1), [face])
    assert not check.covers_face(Box(0.3, 0.55, 0.19, 0.1), [])
    assert "The text covers a face." in check.problems(Box(0.3, 0.55, 0.19, 0.1), [face])


def test_bright_frame_gets_corner_gradient_not_a_big_shadow(fonts):
    from app.imaging.render import scrim_alpha

    img = Image.new("RGB", (1920, 1080), (235, 230, 210))
    ImageDraw.Draw(img).rectangle([900, 200, 1000, 300], fill=(30, 30, 30))
    theme = layout.Theme(title_font="Montserrat", title_color="#E07020", label_font=fonts.label_family(), scrim_style="auto")
    res = layout.build(img, title="Fallow", label="S09 · E11", zone="bottom_left", theme=theme, fonts=fonts)
    scrim = res.doc["layers"][1]
    assert scrim["style"] == "gradient" and scrim["opacity"] <= 0.75
    assert res.contrast >= 4.5 or "low_contrast" in res.flags
    alpha = scrim_alpha(scrim["style"], scrim["anchor"], scrim["opacity"], (480, 270), box=scrim["box"])
    assert (alpha > 0.3).mean() < 0.30  # the shadow stays in the text's corner


@pytest.mark.parametrize("zone", zones.ZONES)
def test_vignette_is_sized_to_the_text(fonts, zone):
    from app.imaging.render import scrim_alpha

    img, face = sunset_with_figure()
    theme = layout.Theme(title_font="Anton", title_color="#F0A15E", label_font=fonts.label_family(), scrim_style="auto")
    res = layout.build(img, title="Low Tide", label="S01 · E04", zone=zone, theme=theme, fonts=fonts)
    scrim = res.doc["layers"][1]
    alpha = scrim_alpha(scrim["style"], scrim["anchor"], scrim["opacity"], (480, 270), box=scrim["box"])
    # Wide and gentle: noticeable darkening (>30%) stays near the text, and most of the frame is untouched.
    assert (alpha > 0.3).mean() < 0.22
    assert (alpha < 0.05).mean() > 0.4
    assert alpha.max() <= scrim["opacity"] + 1e-6


def test_title_colour_never_changes_per_episode(fonts):
    """The show's colour is used as-is on every card."""
    theme = layout.Theme(title_font="Montserrat", title_color="#E07020", label_font=fonts.label_family())
    colours = set()
    for bg in [(20, 20, 30), (120, 120, 120), (235, 235, 235)]:
        img = Image.new("RGB", (1920, 1080), bg)
        res = layout.build(img, title="Night", label="S01 · E01", zone="bottom_right", theme=theme, fonts=fonts)
        colours.add(res.doc["layers"][3]["color"])
    assert colours == {"#E07020"}


def test_very_dark_poster_colour_is_lifted_once_for_the_show():
    assert color.readable_on_dark("#E07020") == "#E07020"
    lifted = color.readable_on_dark("#101040")
    assert lifted != "#101040"
    assert color.contrast(color.luminance(color.hex_to_rgb(lifted)), 0.01) >= 4.5


def test_render_size_and_jpeg(fonts):
    img, face = sunset_with_figure()
    theme = layout.Theme(title_font="Montserrat", title_color="#F0A15E", label_font=fonts.label_family())
    res = layout.build(img, title="Thin Ice", label="S02 · E09", zone="middle_right", theme=theme, fonts=fonts, faces=[face])
    out = render.render(res.doc, img, fonts)
    assert out.size == (1920, 1080)
    assert render.to_jpeg(out)[:2] == b"\xff\xd8"


def test_episode_label():
    assert layout.episode_label(2, 5) == "S02 · E05"
    assert layout.episode_label(0, 1) == "SPECIAL · E01"


def test_export_layers_match_the_render_with_title_art():
    import numpy as np
    from PIL import Image, ImageDraw

    from app.fonts import FONTS_DIR, FontRegistry
    from app.imaging import export, layout, render

    fonts = FontRegistry(FONTS_DIR)
    still = Image.new("RGB", (1920, 1080), (90, 120, 150))
    ImageDraw.Draw(still).ellipse((200, 200, 900, 800), fill=(230, 220, 200))
    art = Image.new("RGBA", (800, 260), (0, 0, 0, 0))
    ImageDraw.Draw(art).text((10, 10), "ART", font=fonts.font(None, 200), fill=(220, 40, 40, 255))
    th = layout.Theme(title_font=fonts.family(None).name, title_color="#FFEEAA", label_font=fonts.label_family(), effect="shadow")
    doc = layout.build(still, title="Art Title", label="S01 · E02", zone="bottom_right", theme=th, fonts=fonts, art=art, art_asset_id=7).doc
    doc["layers"][-1]["shadow"] = {"dx": 0.0, "dy": 0.003, "blur": 0.006, "opacity": 0.6}

    layers = export.layer_images(doc, still, fonts, load_art=lambda _id: art)
    by_id = {ly.id: ly for ly in layers}
    assert by_id["title"].hidden and not by_id["title_art"].hidden  # typed title kept behind the art
    mine = np.asarray(export.flatten(layers), dtype=np.int16)
    card = np.asarray(render.render(doc, still, fonts, load_art=lambda _id: art), dtype=np.int16)
    assert np.abs(mine - card).mean() < 0.6

    # Without the art file, the typed title shows instead.
    fallback = {ly.id: ly for ly in export.layer_images(doc, still, fonts, load_art=None)}
    assert not fallback["title"].hidden and "title_art" not in fallback
