"""Title style controls: the widest a title may go, the shadow behind the text, and a bold
season or episode number on an S/E line that's already heavy."""

from __future__ import annotations

from PIL import Image

from app import style
from app.fonts import FontRegistry
from app.imaging import check, layout

STILL = Image.new("RGB", (1920, 1080), (90, 110, 130))
LONG = "The Night Before The Storm"


def _label(doc):
    return next(ly for ly in doc["layers"] if ly["id"] == "label")


def test_bold_number_stands_out_on_a_heavy_line():
    fonts = FontRegistry()
    fira = fonts.family("Fira Sans")  # 600 / 800 / 900 here
    assert fira.bold_pair(400) == (400, 800)
    assert fira.bold_pair(900) == (600, 900)  # nothing heavier: the rest gets lighter instead

    theme = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", label_weight=900, label_bold="episode")
    label = _label(layout.build(STILL, title="Pilot", label="S01 · E05", zone="bottom_left", theme=theme, fonts=fonts).doc)
    assert (label["weight"], label["bold_weight"]) == (600, 900)
    assert label["text"][label["bold"][0] : label["bold"][1]] == "E05"

    theme.label_bold = "none"
    label = _label(layout.build(STILL, title="Pilot", label="S01 · E05", zone="bottom_left", theme=theme, fonts=fonts).doc)
    assert label["weight"] == 900 and "bold" not in label


def test_widest_title_follows_the_show_style():
    fonts = FontRegistry()
    narrow = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans")
    wide = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", max_width=0.75)
    a = layout.build(STILL, title=LONG, label="S01 · E01", zone="bottom_left", theme=narrow, fonts=fonts, title_scale=0.16)
    b = layout.build(STILL, title=LONG, label="S01 · E01", zone="bottom_left", theme=wide, fonts=fonts, title_scale=0.16)
    title = lambda r: next(ly for ly in r.doc["layers"] if ly["id"] == "title")  # noqa: E731
    assert "title_shrunk" in a.flags and "title_shrunk" not in b.flags  # more room: keeps the show's size
    assert title(b)["size"] > title(a)["size"]
    assert a.block.w <= 0.51 and 0.5 < b.block.w <= 0.76
    assert b.doc["max_width"] == 0.75
    # The checks on hand edits use the show's limit.
    assert not any("wider" in p for p in check.problems(b.block, [], b.doc["max_width"]))
    assert "wider than half the card" in " ".join(check.problems(b.block, []))


def test_shadow_type_and_strength():
    fonts = FontRegistry()
    theme = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans")
    scrim = layout.build(STILL, title="Pilot", label="S01 · E01", zone="bottom_left", theme=theme, fonts=fonts).doc["layers"][1]
    assert scrim["style"] == "soft"  # Soft side by default

    theme.scrim_style, theme.scrim_opacity = "vignette", 0.85
    scrim = layout.build(STILL, title="Pilot", label="S01 · E01", zone="bottom_left", theme=theme, fonts=fonts).doc["layers"][1]
    assert scrim["style"] == "vignette" and scrim["opacity"] == 0.85  # a strength you pick is used as is

    # The editor's choice for one card still wins over the show's.
    scrim = layout.build(
        STILL, title="Pilot", label="S01 · E01", zone="bottom_left", theme=theme, fonts=fonts, scrim_style="gradient"
    ).doc["layers"][1]
    assert scrim["style"] == "gradient"


def test_style_keys():
    fonts = FontRegistry()
    base = style.defaults("Anton", "#FFFFFF", fonts)
    assert (base["max_width"], base["scrim_style"], base["scrim_strength"]) == (0.5, "soft", None)
    s = style.normalize({"max_width": 2, "scrim_style": "vignette", "scrim_strength": 0.05}, base, fonts)
    assert (s["max_width"], s["scrim_style"], s["scrim_strength"]) == (0.8, "vignette", 0.1)
    assert style.normalize({"scrim_style": "band"}, s, fonts)["scrim_style"] == "vignette"
    assert style.normalize({"scrim_strength": None}, s, fonts)["scrim_strength"] is None
    theme = style.to_theme(s)
    assert (theme.max_width, theme.scrim_style, theme.scrim_opacity) == (0.8, "vignette", 0.1)


def test_text_sizes():
    fonts = FontRegistry()
    base = style.defaults("Anton", "#FFFFFF", fonts)
    assert base["label_scale"] == layout.LABEL_SCALE
    s = style.normalize({"title_scale": 0.21, "label_scale": 0.07}, base, fonts)
    assert (s["title_scale"], s["label_scale"]) == (0.21, 0.07)
    assert style.normalize({"title_scale": 1, "label_scale": 0}, base, fonts)["label_scale"] == layout.LABEL_SCALE_MIN

    small = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans")
    big = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", label_scale=0.07)
    a = layout.build(STILL, title="Pilot", label="S01 · E01", zone="bottom_left", theme=small, fonts=fonts)
    b = layout.build(STILL, title="Pilot", label="S01 · E01", zone="bottom_left", theme=big, fonts=fonts, title_scale=0.2)
    assert _label(b.doc)["size"] == 0.07 and _label(a.doc)["size"] == layout.LABEL_SCALE
    title = next(ly for ly in b.doc["layers"] if ly["id"] == "title")
    assert title["size"] == 0.2  # bigger than the old 17% limit
    assert b.block.h > a.block.h and check.layer_box(_label(b.doc), fonts).h > check.layer_box(_label(a.doc), fonts).h
