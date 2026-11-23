"""Reference renders for the preview-vs-render pixel test (`npm run test:pixels` in frontend/).

    python tests/pixel_fixtures.py OUT_DIR

Writes, for a set of layer documents covering every spot, scrim style, text effect and title art:
- background.png: a 1920×1080 test still;
- <case>.png: the card as the server renders it (Pillow, before JPEG), and <case>.jpg as sent to Plex;
- <case>_art.png: the case's title art at its drawn size, like GET /api/art/{id}?w=&h=;
- <case>_icon.png: the S/E line picture at its drawn size, like GET /api/label-icons/{id}?w=&h=;
- cases.json: the documents, plus the font files and baseline offsets the browser needs.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.fonts import FONTS_DIR, FontRegistry  # noqa: E402
from app.imaging import layout, render  # noqa: E402


def background() -> Image.Image:
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:1080, 0:1920].astype(np.float32)
    arr = np.stack([x / 1920 * 170 + 50, y / 1080 * 110 + 70, 170 - x / 1920 * 90], -1)
    arr += rng.normal(0, 9, arr.shape)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    d.ellipse((1250, 520, 1650, 980), fill=(235, 225, 200))  # a bright patch
    d.rectangle((120, 140, 520, 420), fill=(20, 30, 40))
    return img


def art_image(fonts: FontRegistry) -> Image.Image:
    art = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.text((20, 10), "TITLE ART", font=fonts.font("Archivo Black", 170), fill=(214, 58, 48, 255))
    d.text((24, 205), "S01 · E01", font=fonts.font("Fira Sans", 70, 800), fill=(240, 220, 160, 230))
    return art


def icon_image() -> Image.Image:
    """A two-colour bow-tie, like a show's own separator mark."""
    pic = Image.new("RGBA", (240, 160), (0, 0, 0, 0))
    d = ImageDraw.Draw(pic)
    d.polygon([(0, 0), (120, 80), (0, 160)], fill=(240, 240, 240, 255))
    d.polygon([(240, 0), (120, 80), (240, 160)], fill=(60, 170, 230, 200))
    return pic


def cases(fonts: FontRegistry, still: Image.Image, art: Image.Image) -> list[dict]:
    T = layout.Theme
    title_font = next((f for f in ("Montserrat", "Inter Tight") if fonts.has(f)), fonts.family(None).name)
    specs = [
        ("bottom_left_vignette", "The Long Way Home", "bottom_left", T(title_font, "#F2C14E", fonts.label_family(), title_tracking=0.02), "auto"),
        ("bottom_right_gradient", "Night Shift", "bottom_right", T("Anton", "#FFFFFF", "Fira Sans", label_position="below"), "gradient"),
        ("middle_left_shadow", "A Quiet Harbour at Dawn", "middle_left", T("Gelasio", "#E8E2D0", "Fira Sans", effect="shadow"), "vignette"),
        ("middle_right_outline", "Signal Lost", "middle_right", T("Bitter", "#7FD1E8", "Fira Sans", effect="outline", title_case="upper"), "soft"),
        ("bottom_left_glow_long", "Everything That Happened On The Night Before The Storm", "bottom_left",
         T("DM Sans", "#FFE9A8", "Crimson Text", effect="glow", label_weight=700), "auto"),
        ("bottom_right_static_weight", "Cold Open", "bottom_right", T("Fira Sans", "#C9F2C7", "Fira Sans", title_weight=700), "none"),
        # Every letter, digits and punctuation, in lower and upper case.
        ("every_letter", "Sphinx of black quartz, judge my vow! (2) & 'Jumps' — 0123456789?", "middle_left",
         T(title_font, "#FFFFFF", fonts.label_family(), title_tracking=0.01), "vignette"),
        ("every_capital", "THE FIVE BOXING WIZARDS JUMP QUICKLY", "bottom_right", T("Archivo Black", "#F4D35E", "Fira Sans"), "gradient"),
        # The S/E line with the episode (left) or season (right-aligned) number bolder.
        ("bold_episode_number", "Crash Course", "bottom_left", T("Anton", "#F2EEE6", "Fira Sans", label_weight=400, label_bold="episode"), "auto"),
        ("bold_season_number", "Crash Course", "bottom_right", T("Oswald" if fonts.has("Oswald") else "Anton", "#F2EEE6", fonts.label_family(),
         label_weight=400, label_bold="season"), "gradient"),
        # Bottom centre: centred lines, with each kind of shadow (and an icon and bold number on the S/E line).
        ("bottom_center_soft", "A Quiet Harbour at Dawn", "bottom_center", T("Anton", "#FFFFFF", "Fira Sans", effect="shadow"), "soft"),
        ("bottom_center_gradient", "Night Shift", "bottom_center", T("Bitter", "#F2C14E", "Fira Sans", label_position="below",
         label_bold="episode"), "gradient"),
        ("bottom_center_vignette", "Signal Lost", "bottom_center", T(title_font, "#7FD1E8", fonts.label_family(), effect="outline"), "vignette"),
    ]
    out = []
    for name, title, zone, theme, scrim in specs:
        r = layout.build(still, title=title, label="S02 · E05", zone=zone, theme=theme, fonts=fonts, scrim_style=scrim)
        out.append({"name": name, "doc": r.doc, "art": False})

    # A picture in place of the S/E separator: in the label colour (with a shadow), and in its own colours.
    for name, zone, theme, label in (
        ("label_icon_tinted", "bottom_left", T("Anton", "#FFFFFF", "Fira Sans", effect="shadow", label_icon=1, label_icon_aspect=1.5), "S01 · EPISODE FOUR"),
        ("label_icon_centred", "bottom_center", T("Anton", "#FFFFFF", "Fira Sans", label_icon=1, label_icon_aspect=1.5), "S01 · EPISODE FOUR"),
        ("label_icon_own_colours", "middle_right", T("Archivo Black", "#F4D35E", "Fira Sans", effect="outline", label_bold="episode",
         label_icon=1, label_icon_aspect=1.5, label_icon_size=1.4, label_icon_tint=False), "SEASON 2 | EPISODE 5"),
    ):
        r = layout.build(still, title="Parallels and Interiors", label=label, zone=zone, theme=theme, fonts=fonts)
        out.append({"name": name, "doc": r.doc, "art": False, "icon": True})

    with_art = layout.build(still, title="Title Art", label="S01 · E01", zone="bottom_right",
                            theme=T("Cardo", "#D63A30", "Fira Sans"), fonts=fonts, art=art, art_asset_id=1, art_label=True)
    with_art.doc["layers"][-1]["shadow"] = {"dx": 0.0, "dy": 0.003, "blur": 0.006, "opacity": 0.6}
    out.append({"name": "title_art", "doc": with_art.doc, "art": True})
    out.append({"name": "title_art_missing", "doc": copy.deepcopy(with_art.doc), "art": False})
    centred_art = layout.build(still, title="Title Art", label="S01 · E01", zone="bottom_center",
                               theme=T("Cardo", "#D63A30", "Fira Sans"), fonts=fonts, art=art, art_asset_id=1)
    out.append({"name": "title_art_centred", "doc": centred_art.doc, "art": True})

    # Cards made before the scrim was sized to the text (no box).
    legacy = copy.deepcopy(out[0]["doc"])
    for style, anchor in (("band", "bottom_left"), ("soft", "middle_right"), ("gradient", "middle_left"), ("vignette", "bottom_right"),
                          ("soft", "bottom_center")):
        doc = copy.deepcopy(legacy)
        doc["layers"][1] = {"id": "scrim", "type": "scrim", "style": style, "anchor": anchor, "opacity": 0.7, "extent": 0.6, "color": "#101820"}
        out.append({"name": f"legacy_{style}_{anchor}", "doc": doc, "art": False})
    return out


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    fonts = FontRegistry(FONTS_DIR)
    still = background()
    still.save(out / "background.png")
    art = art_image(fonts)
    icon = icon_image()
    written = []
    for case in cases(fonts, still, art):
        doc = case["doc"]
        load = (lambda _id: art) if case["art"] else None
        card = render.render(doc, still, fonts, load_art=load, load_icon=lambda _id: icon)
        card.save(out / f"{case['name']}.png")
        (out / f"{case['name']}.jpg").write_bytes(render.to_jpeg(card))  # what Plex gets
        art_file = None
        art_layer = next((ly for ly in doc["layers"] if ly.get("type") == "art"), None)
        if case["art"] and art_layer:
            w, h = max(1, round(art_layer["w"] * 1920)), max(1, round(art_layer["h"] * 1080))
            art_file = f"{case['name']}_art.png"
            art.resize((w, h), Image.Resampling.LANCZOS).save(out / art_file)
        icon_file = None
        label = next((ly for ly in doc["layers"] if ly.get("id") == "label" and ly.get("icon")), None)
        if case.get("icon") and label:
            px = render.text_px(label["size"], 1080)
            w, h = max(1, round(label["icon"]["w"] * px)), max(1, round(label["icon"]["h"] * px))
            icon_file = f"{case['name']}_icon.png"
            icon.resize((w, h), Image.Resampling.LANCZOS).save(out / icon_file)
        written.append({
            "name": case["name"], "doc": doc, "ref": f"{case['name']}.png", "jpg": f"{case['name']}.jpg", "art": art_file, "icon": icon_file,
        })
    faces = fonts.faces()
    for face in faces:
        face["path"] = str(fonts.face_path(face["family"], face["key"]))
    (out / "cases.json").write_text(json.dumps({"cases": written, "faces": faces}, indent=1))
    print(f"{len(written)} cases written to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
