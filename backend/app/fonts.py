"""Font registry: the bundled/downloaded title fonts plus any you drop in /config/fonts."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from .config import get_settings

log = logging.getLogger("frametxt.fonts")
_upload_lock = threading.Lock()  # one upload at a time touches the folder

FONTS_DIR = Path(os.environ.get("FRAMETXT_FONTS", str(Path(__file__).resolve().parent.parent / "fonts")))

_STYLE_WEIGHTS = [
    ("thin", 100), ("extralight", 200), ("ultralight", 200), ("light", 300), ("medium", 500),
    ("semibold", 600), ("demibold", 600), ("extrabold", 800), ("ultrabold", 800), ("black", 900),
    ("heavy", 900), ("bold", 700), ("regular", 400), ("book", 400),
]


@dataclass
class FontFamily:
    name: str
    files: dict[str, Path]  # "var" -> variable font, or "700" -> static file
    title_weight: int = 700
    uppercase: bool = False
    line_height: float = 1.05
    user: bool = False
    weights: list[int] = field(default_factory=list)

    def file_for(self, weight: int) -> tuple[Path, bool]:
        """(path, is_variable) for the closest available weight."""
        if "var" in self.files:
            return self.files["var"], True
        best = min(self.files, key=lambda w: abs(int(w) - weight))
        return self.files[best], False

    def heavier(self, weight: int) -> int:
        """A weight clearly bolder than `weight` that this family really has (for the bold season or
        episode number): about 300 heavier, or the heaviest file it has."""
        if "var" in self.files:
            return min(900, max(700, weight + 300))
        weights = sorted(int(w) for w in self.files)
        base = min(weights, key=lambda w: abs(w - weight))
        return next((w for w in weights if w >= base + 200), weights[-1])


    def bold_pair(self, weight: int) -> tuple[int, int]:
        """(rest, bold) weights for an S/E line with a bold number: the number about 300 heavier.
        When the line is already about as heavy as the font goes (800-900), the rest is drawn
        lighter instead, so the number still stands out."""
        if "var" in self.files:
            bold = min(900, max(700, weight + 300))
            return (weight, bold) if bold - weight >= 200 else (max(100, bold - 300), bold)
        weights = sorted(int(w) for w in self.files)
        base = min(weights, key=lambda w: abs(w - weight))
        heavier = next((w for w in weights if w >= base + 200), None)
        if heavier is not None:
            return weight, heavier
        lighter = next((w for w in reversed(weights) if w <= base - 200), None)
        return (lighter, base) if lighter is not None else (weight, weights[-1])


def _style_weight(style: str) -> int:
    s = re.sub(r"[\s_-]", "", style.lower())
    for key, weight in _STYLE_WEIGHTS:
        if key in s:
            return weight
    return 400


class FontRegistry:
    def __init__(self, fonts_dir: Path = FONTS_DIR, user_dir: Path | None = None) -> None:
        manifest = json.loads((fonts_dir / "fonts.json").read_text())
        self.genres: dict[str, list[str]] = manifest["genres"]
        self.label_prefs: list[str] = manifest["label"]
        self.families: dict[str, FontFamily] = {}
        for fam in manifest["families"]:
            files = {k: fonts_dir / fam["dir"] / v for k, v in fam["files"].items()}
            if not all(p.exists() for p in files.values()):
                continue
            self.families[fam["name"]] = FontFamily(
                name=fam["name"],
                files=files,
                title_weight=fam.get("title_weight", 700),
                uppercase=fam.get("uppercase", False),
                line_height=fam.get("line_height", 1.05),
            )
        if user_dir and user_dir.is_dir():
            self._load_user_fonts(user_dir)

    def _load_user_fonts(self, folder: Path) -> None:
        found: dict[str, dict[str, Path]] = {}
        for path in sorted(folder.glob("**/*")):
            if path.suffix.lower() not in (".ttf", ".otf"):
                continue
            named = path.parent / "family.txt"  # fetched from Google Fonts: <slug>-<weight>.ttf
            if named.exists():
                weight = path.stem.rsplit("-", 1)[-1]
                found.setdefault(named.read_text().strip(), {})[weight if weight.isdigit() else "400"] = path
                continue
            try:
                family, style = ImageFont.truetype(str(path), 12).getname()
            except OSError:
                log.warning("Skipping unreadable font %s", path)
                continue
            if not family or "italic" in (style or "").lower():
                continue
            found.setdefault(family, {})[str(_style_weight(style or ""))] = path
        for family, files in found.items():
            weights = sorted(int(w) for w in files)
            title_weight = max((w for w in weights if w <= 800), default=weights[-1])
            self.families[family] = FontFamily(name=family, files=files, title_weight=title_weight, user=True)

    # -- lookups -------------------------------------------------------------

    def names(self) -> list[str]:
        return sorted(self.families)

    def has(self, name: str | None) -> bool:
        return bool(name) and name in self.families

    def family(self, name: str | None) -> FontFamily:
        if name and name in self.families:
            return self.families[name]
        for fallback in self.genres["default"] + list(self.families):
            if fallback in self.families:
                return self.families[fallback]
        raise RuntimeError("No fonts available: the fonts folder is empty")

    def for_genres(self, genres: list[str]) -> str:
        for genre in genres:
            for name in self.genres.get(genre.strip().lower(), []):
                if name in self.families:
                    return name
        return self.family(None).name

    def label_family(self) -> str:
        for name in self.label_prefs:
            if name in self.families:
                return name
        return self.family(None).name

    def font(self, name: str | None, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
        fam = self.family(name)
        path, variable = fam.file_for(weight or fam.title_weight)
        return _load_font(str(path), max(1, int(size)), weight or fam.title_weight if variable else 0)


    def faces(self) -> list[dict]:
        """Every font file, for the browser editor: which family/weight it is, and the
        baseline offset both renderers use (so the preview and the JPG line up)."""
        out = []
        for fam in self.families.values():
            for key, path in fam.files.items():
                variable = key == "var"
                out.append({
                    "family": fam.name,
                    "key": key,
                    "variable": variable,
                    "weight": None if variable else int(key),
                    "ascent": ascent_ratio(str(path), fam.title_weight if variable else 0),
                    "title_weight": fam.title_weight,
                    "uppercase": fam.uppercase,
                    "line_height": fam.line_height,
                })
        return out

    def face_path(self, family: str, key: str) -> Path | None:
        fam = self.families.get(family)
        return fam.files.get(key) if fam else None


# -- metrics shared with the browser renderer --------------------------------------
#
# Pillow rounds each letter's advance to whole pixels through font hinting, which a
# browser can't reproduce. Both renderers therefore place letters one by one using the
# font's design (unhinted) advances, measured once at a large reference size, and put
# the first baseline `ascent_ratio * size` below the layer's y.

REF_SIZE = 4096
_ADVANCES: dict[tuple[str, int], dict[str, float]] = {}


@lru_cache(maxsize=128)
def _reference(path: str, weight: int) -> ImageFont.FreeTypeFont:
    return _load_font(path, REF_SIZE, weight)


@lru_cache(maxsize=128)
def ascent_ratio(path: str, weight: int) -> float:
    return round(_reference(path, weight).font.ascent / REF_SIZE, 6)


def advance(font: ImageFont.FreeTypeFont, ch: str) -> float:
    """Unhinted advance of one character, in pixels at the font's size."""
    key = getattr(font, "ft_key", None)
    if key is None:
        return float(font.getlength(ch))
    table = _ADVANCES.setdefault(key, {})
    units = table.get(ch)
    if units is None:
        units = table[ch] = _reference(*key).getlength(ch) / REF_SIZE
    return units * font.size


def ascent(font: ImageFont.FreeTypeFont) -> float:
    """Distance from a text layer's y to its first baseline, in pixels."""
    key = getattr(font, "ft_key", None)
    if key is None:
        return float(font.getmetrics()[0])
    return ascent_ratio(*key) * font.size


@lru_cache(maxsize=256)
def _load_font(path: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    # Basic layout everywhere: the Windows dev setup and the Linux image may differ in Raqm support.
    font = ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    font.ft_key = (path, weight)  # type: ignore[attr-defined]
    if weight:
        try:
            axes = font.get_variation_axes()
            values = []
            for axis in axes:
                name = axis["name"].decode() if isinstance(axis["name"], bytes) else str(axis["name"])
                if name.lower() == "weight":
                    values.append(min(axis["maximum"], max(axis["minimum"], weight)))
                elif name.lower() in ("optical size", "opsz"):
                    values.append(axis["maximum"])  # display cut for big titles
                else:
                    values.append(axis["default"])
            font.set_variation_by_axes(values)
        except (OSError, AttributeError):
            pass  # not a variable font after all
    return font


@lru_cache
def get_registry() -> FontRegistry:
    return FontRegistry(FONTS_DIR, get_settings().config_dir / "fonts")


MAX_FONT_BYTES = 20 * 1024 * 1024
_MAGIC = {b"\x00\x01\x00\x00": ".ttf", b"true": ".ttf", b"OTTO": ".otf"}


class FontRejected(ValueError):
    """An uploaded file that can't be added (the message is shown as is)."""


@dataclass
class InstalledFont:
    family: str
    weight: int
    replaced: bool  # a file for this family and weight was already there


_NAME = re.compile(r"^[\w][\w '&.,!?:+()-]{0,59}$")


def install_upload(data: bytes, filename: str = "", name: str | None = None) -> InstalledFont:
    """Save an uploaded .ttf/.otf to /config/fonts/uploads/<name>/ and reload the font list, so it
    can be used straight away (no restart). One file per weight, grouped under `name` (yours, e.g.
    "Grey's Anatomy title") or else the family name inside the font; italics aren't used."""
    if len(data) > MAX_FONT_BYTES:
        raise FontRejected("That file is over 20 MB.")
    ext = _MAGIC.get(data[:4])
    if ext is None:
        raise FontRejected("That isn't a .ttf or .otf font file.")
    try:
        family, style = ImageFont.truetype(io.BytesIO(data), 12).getname()
    except OSError as exc:
        raise FontRejected("FrameTxt can't read that font file.") from exc
    family = (family or "").strip()
    name = " ".join((name or "").split())
    if name:
        if not _NAME.match(name):
            raise FontRejected("Use a name of up to 60 letters, numbers and spaces.")
        family = name
    if not family:
        raise FontRejected("That font has no family name inside it. Give it a name.")
    if "italic" in (style or "").lower() or "oblique" in (style or "").lower():
        raise FontRejected(f"{family} {style} is italic. Titles use upright fonts, so italics aren't added.")
    bundled = get_registry().families.get(family)
    if bundled is not None and not bundled.user:
        raise FontRejected(f"{family} already comes with FrameTxt.")
    weight = _style_weight(style or "")
    slug = re.sub(r"[^a-z0-9]+", "-", family.lower()).strip("-") or "font"
    folder = get_settings().config_dir / "fonts" / "uploads" / slug
    dest = folder / f"{slug}-{weight}{ext}"
    with _upload_lock:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "family.txt").write_text(family)  # files are named <slug>-<weight>.<ext>
        replaced = dest.exists()
        for old in folder.glob(f"{slug}-{weight}.*"):  # a .ttf replacing an .otf of the same weight
            old.unlink()
        dest.write_bytes(data)
        reload_fonts()
    log.info("Added uploaded font %s %s (%s) from %s", family, style, weight, filename or "upload")
    return InstalledFont(family=family, weight=weight, replaced=replaced)


def own_families(registry: FontRegistry) -> list[FontFamily]:
    """Fonts you added (uploaded or copied into /config/fonts), not bundled or fetched from Google."""
    out = []
    for fam in registry.families.values():
        parts = str(next(iter(fam.files.values()))).replace("\\", "/").split("/")
        if fam.user and "google" not in parts:
            out.append(fam)
    return sorted(out, key=lambda f: f.name.casefold())


def remove_own(name: str) -> int:
    """Delete one of your fonts (every weight) from /config/fonts and reload the font list.
    Bundled and Google Fonts can't be removed here. Returns how many files were deleted."""
    reg = get_registry()
    fam = reg.families.get(name)
    if fam is None or fam not in own_families(reg):
        raise FontRejected(f"{name} isn't one of your fonts.")
    root = (get_settings().config_dir / "fonts").resolve()
    folders, removed = set(), 0
    for path in set(fam.files.values()):
        path = path.resolve()
        if root not in path.parents or not path.exists():
            continue
        path.unlink()
        removed += 1
        folders.add(path.parent)
    for folder in folders:  # an uploads/<name>/ folder with nothing left in it
        if folder == root or any(p.suffix.lower() in (".ttf", ".otf") for p in folder.iterdir()):
            continue
        (folder / "family.txt").unlink(missing_ok=True)
        if not any(folder.iterdir()):
            folder.rmdir()
    reload_fonts()
    log.info("Deleted your font %s (%d files)", name, removed)
    return removed


def reload_fonts() -> None:
    """Pick up fonts added while running (uploads, Google Fonts) without a restart."""
    get_registry.cache_clear()
    for fn in (_reference, ascent_ratio, _load_font):
        fn.cache_clear()
