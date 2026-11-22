"""Fetch any Google Fonts family on demand (used by AI-designed title styles).

Fonts land in /config/fonts/google/<family>/ and are picked up by the font
registry like any font you drop into /config/fonts. All Google Fonts are under
open licences (SIL OFL, Apache 2.0 or UFL).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import requests

from .config import get_settings
from .fonts import get_registry, reload_fonts

log = logging.getLogger("frametxt.gfonts")

CSS_URL = "https://fonts.googleapis.com/css2"
# A plain user agent makes Google serve TrueType files (browsers get WOFF2, which Pillow can't read).
HEADERS = {"User-Agent": "FrameTxt/1.0"}
WEIGHTS = (400, 600, 700, 800, 900)
_SAFE = re.compile(r"^[A-Za-z0-9 ]{2,60}$")


class FontFetchError(Exception):
    pass


def google_dir() -> Path:
    return get_settings().config_dir / "fonts" / "google"


def _slug(family: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", family.lower()).strip("-")


def _css(family: str, weight: int | None) -> str | None:
    fam = family.replace(" ", "+")
    query = f"family={fam}:wght@{weight}" if weight else f"family={fam}"
    try:
        resp = requests.get(f"{CSS_URL}?{query}", headers=HEADERS, timeout=15)
    except requests.RequestException as exc:
        raise FontFetchError(f"Can't reach Google Fonts: {exc.__class__.__name__}") from exc
    if resp.status_code == 400:
        return None  # family or weight doesn't exist
    if resp.status_code >= 400:
        raise FontFetchError(f"Google Fonts returned {resp.status_code}")
    return resp.text


def fetch(family: str) -> str:
    """Make sure `family` is installed and return the name the registry knows it by.
    Raises FontFetchError if Google Fonts doesn't have it."""
    family = " ".join(family.split())
    registry = get_registry()
    if registry.has(family):
        return family
    if not _SAFE.match(family):
        raise FontFetchError(f"{family!r} doesn't look like a Google Fonts family name")

    folder = google_dir() / _slug(family)
    folder.mkdir(parents=True, exist_ok=True)
    got = 0
    for weight in (*WEIGHTS, None):
        if weight is None and got:
            break
        css = _css(family, weight)
        if not css:
            continue
        for url in re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", css)[:1]:
            dest = folder / f"{_slug(family)}-{weight or 'regular'}.ttf"
            if not dest.exists():
                try:
                    data = requests.get(url, headers=HEADERS, timeout=30).content
                except requests.RequestException as exc:
                    raise FontFetchError(f"Couldn't download {family}: {exc.__class__.__name__}") from exc
                dest.write_bytes(data)
            got += 1
    if not got:
        raise FontFetchError(f"Google Fonts has no family called {family!r}")

    (folder / "family.txt").write_text(family)  # files are named <slug>-<weight>.ttf
    reload_fonts()
    log.info("Installed Google font %s", family)
    return family
