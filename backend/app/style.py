"""A show's title style: everything about how the text looks, the same on every episode.

Stored in theme.label_style. "auto" styles come from the poster colour and the
genre font map; "ai" styles are designed by your AI model from the poster (it can
pick any Google Fonts family to echo the show's own logo); "user" styles are
edited by hand.
"""

from __future__ import annotations

import re
from typing import Any

from .fonts import FontRegistry
from .imaging.color import OFF_WHITE, hex_to_rgb, mix, readable_on_dark, rgb_to_hex
from .imaging.layout import (  # noqa: F401  (apply_case re-exported)
    LABEL_SCALE,
    LABEL_SCALE_MAX,
    LABEL_SCALE_MIN,
    TITLE_SCALE_MAX,
    TITLE_SCALE_MIN,
    Theme,
    apply_case,
)

LABEL_PRESETS = {
    "short": "S{season2} · E{episode2}",
    "words": "SEASON {season_word} ▸ EPISODE {episode_word}",
    "episode": "EPISODE {episode}",
    "season_episode": "Season {season} · Episode {episode}",
}

_ONES = ["ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN", "TWELVE",
         "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN", "EIGHTEEN", "NINETEEN"]
_TENS = ["", "", "TWENTY", "THIRTY", "FORTY", "FIFTY", "SIXTY", "SEVENTY", "EIGHTY", "NINETY"]
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
CASES = ("upper", "title", "as_is")
EFFECTS = ("auto", "shadow", "glow", "outline", "none")
SCRIMS = ("soft", "vignette", "gradient", "auto", "none")
TEXT_POSITIONS = ("auto", "bottom_left", "bottom_center", "bottom_right", "middle_left", "middle_right")

# The built-in values of the fields Settings -> Title style and fonts can change. A new show (one
# with no saved style of its own) starts from these, with the user's defaults on top.
BUILTIN_DEFAULTS: dict[str, Any] = {
    "text_position": "auto",  # where the text goes: auto (the rules pick per episode) or one spot (TEXT_POSITIONS)
    "title_scale": 0.15,  # title text size, as a share of the card height
    "max_width": 0.5,  # the widest a long title may go (share of the card) before it shrinks
    "scrim_style": "soft",  # the shadow behind the text: soft (side) / vignette / gradient / auto / none
    "scrim_strength": None,  # 0.1-0.9, or None: the lightest that makes the text readable
    "label_format": LABEL_PRESETS["short"],
    "label_scale": LABEL_SCALE,  # S/E line size, as a share of the card height
    "label_weight": 600,
    "label_bold": "none",  # none / season / episode: which number of the S/E line is bold
}
DEFAULT_KEYS = tuple(BUILTIN_DEFAULTS)


def number_word(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + ("-" + _ONES[ones] if ones else "")
    return str(n)


def format_label(fmt: str, season: int, number: int | None) -> str:
    """'SEASON {season_word} ▸ EPISODE {episode_word}' -> 'SEASON TWO ▸ EPISODE ONE'."""
    num = number or 0
    if season == 0:
        return f"SPECIAL · E{num:02d}" if number is not None else "SPECIAL"
    values = {
        "season": str(season),
        "season2": f"{season:02d}",
        "season_word": number_word(season),
        "episode": str(num),
        "episode2": f"{num:02d}",
        "episode_word": number_word(num),
    }
    try:
        return fmt.format(**values)
    except (KeyError, IndexError, ValueError):
        return LABEL_PRESETS["short"].format(**values)


def _color(value: Any, fallback: str) -> str:
    return value.upper() if isinstance(value, str) and _HEX.match(value) else fallback


def _num(value: Any, lo: float, hi: float, fallback: float) -> float:
    try:
        return min(hi, max(lo, float(value)))
    except (TypeError, ValueError):
        return fallback


def defaults(title_font: str, title_color: str, fonts: FontRegistry, user: dict[str, Any] | None = None) -> dict[str, Any]:
    """The style of a show with no saved style: the built-in one, with the user's defaults
    (Settings -> Title style and fonts, already cleaned by clean_defaults) on top."""
    fam = fonts.family(title_font)
    color = title_color or OFF_WHITE
    out = {
        "title_font": fam.name,
        "title_weight": fam.title_weight,
        "title_case": "upper" if fam.uppercase else "as_is",
        "title_color": color,
        "title_tracking": 0.0,
        "title_scale": BUILTIN_DEFAULTS["title_scale"],
        "label_scale": BUILTIN_DEFAULTS["label_scale"],
        "label_format": BUILTIN_DEFAULTS["label_format"],
        "label_font": fonts.label_family(),
        "label_weight": BUILTIN_DEFAULTS["label_weight"],
        "label_case": "upper",
        "label_color": rgb_to_hex(mix(hex_to_rgb(color), (255, 255, 255), 0.35)),
        "label_tracking": 0.14,
        "label_position": "above",
        "label_bold": BUILTIN_DEFAULTS["label_bold"],
        "label_icon": None,  # asset id of a picture in place of the S/E line's separator
        "label_icon_aspect": 1.0,
        "label_icon_size": 1.0,
        "label_icon_tint": True,
        "effect": "auto",
        "effect_color": "#000000",
        "max_width": BUILTIN_DEFAULTS["max_width"],
        "scrim_style": BUILTIN_DEFAULTS["scrim_style"],
        "scrim_strength": BUILTIN_DEFAULTS["scrim_strength"],
        "text_position": BUILTIN_DEFAULTS["text_position"],
        "placement": "default",  # with auto: who picks the still and spot (default = Settings, rules, ai); placement.py
        "source": "auto",
        "reason": None,
        "model": None,  # the AI model that read the poster (source "ai")
    }
    out.update({k: v for k, v in (user or {}).items() if k in DEFAULT_KEYS})
    return out


def clean_defaults(raw: dict[str, Any] | None, fonts: FontRegistry) -> dict[str, Any]:
    """The user's default title style, kept to the fields it may set and to valid values.
    Only values that differ from the built-in ones are kept, so a reset field follows the built-in value."""
    raw = {k: v for k, v in (raw or {}).items() if k in DEFAULT_KEYS}
    if not raw:
        return {}
    base = defaults(fonts.for_genres([]), OFF_WHITE, fonts)
    merged = normalize(raw, base, fonts)
    return {k: merged[k] for k in DEFAULT_KEYS if k in raw and merged[k] != BUILTIN_DEFAULTS[k]}


def normalize(raw: dict[str, Any] | None, base: dict[str, Any], fonts: FontRegistry) -> dict[str, Any]:
    """Merge `raw` over `base`, keeping only valid values (fonts must be installed)."""
    raw = raw or {}
    out = dict(base)
    if fonts.has(raw.get("title_font")):
        out["title_font"] = raw["title_font"]
    if fonts.has(raw.get("label_font")):
        out["label_font"] = raw["label_font"]
    out["title_weight"] = int(_num(raw.get("title_weight"), 100, 900, out["title_weight"]))
    out["label_weight"] = int(_num(raw.get("label_weight"), 100, 900, out["label_weight"]))
    if raw.get("title_case") in CASES:
        out["title_case"] = raw["title_case"]
    if raw.get("label_case") in CASES:
        out["label_case"] = raw["label_case"]
    out["title_color"] = _color(raw.get("title_color"), out["title_color"])
    out["label_color"] = _color(raw.get("label_color"), out["label_color"])
    out["effect_color"] = _color(raw.get("effect_color"), out["effect_color"])
    out["title_tracking"] = _num(raw.get("title_tracking"), -0.05, 0.3, out["title_tracking"])
    out["label_tracking"] = _num(raw.get("label_tracking"), 0.0, 0.4, out["label_tracking"])
    out["title_scale"] = _num(raw.get("title_scale"), TITLE_SCALE_MIN, TITLE_SCALE_MAX, out["title_scale"])
    out["label_scale"] = round(_num(raw.get("label_scale"), LABEL_SCALE_MIN, LABEL_SCALE_MAX, out.get("label_scale", LABEL_SCALE)), 4)
    if isinstance(raw.get("label_format"), str) and 0 < len(raw["label_format"]) <= 60:
        out["label_format"] = raw["label_format"]
    if raw.get("label_position") in ("above", "below"):
        out["label_position"] = raw["label_position"]
    if raw.get("label_bold") in ("none", "season", "episode"):
        out["label_bold"] = raw["label_bold"]
    if "label_icon" in raw:
        icon = raw["label_icon"]
        out["label_icon"] = icon if isinstance(icon, int) and not isinstance(icon, bool) and icon > 0 else None
    out["label_icon_aspect"] = _num(raw.get("label_icon_aspect"), 0.1, 8.0, out.get("label_icon_aspect", 1.0))
    out["label_icon_size"] = _num(raw.get("label_icon_size"), 0.5, 2.0, out.get("label_icon_size", 1.0))
    if isinstance(raw.get("label_icon_tint"), bool):
        out["label_icon_tint"] = raw["label_icon_tint"]
    if raw.get("effect") in EFFECTS:
        out["effect"] = raw["effect"]
    out["max_width"] = round(_num(raw.get("max_width"), 0.3, 0.8, out.get("max_width", 0.5)), 3)
    if raw.get("scrim_style") in SCRIMS:
        out["scrim_style"] = raw["scrim_style"]
    out.setdefault("scrim_style", "soft")
    if "scrim_strength" in raw:
        strength = raw["scrim_strength"]
        out["scrim_strength"] = None if strength is None or isinstance(strength, bool) else round(_num(strength, 0.1, 0.9, 0.6), 3)
    out.setdefault("scrim_strength", None)
    if raw.get("text_position") in TEXT_POSITIONS:
        out["text_position"] = raw["text_position"]
    out.setdefault("text_position", "auto")
    if raw.get("placement") in ("default", "rules", "ai"):
        out["placement"] = raw["placement"]
    out.setdefault("placement", "default")
    if raw.get("source") in ("auto", "ai", "user"):
        out["source"] = raw["source"]
    if isinstance(raw.get("reason"), str):
        out["reason"] = raw["reason"][:400]
    if isinstance(raw.get("model"), str):
        out["model"] = raw["model"][:200]
    return out


def to_theme(style: dict[str, Any]) -> Theme:
    return Theme(
        title_font=style["title_font"],
        title_color=style["title_color"] if style.get("source") in ("ai", "user") else readable_on_dark(style["title_color"]),
        label_font=style["label_font"],
        title_case=style["title_case"],
        title_weight=style["title_weight"],
        title_tracking=style["title_tracking"],
        label_weight=style["label_weight"],
        label_case=style["label_case"],
        label_color=style["label_color"],
        label_tracking=style["label_tracking"],
        label_position=style["label_position"],
        label_bold=style.get("label_bold", "none"),
        label_icon=style.get("label_icon"),
        label_icon_aspect=style.get("label_icon_aspect", 1.0),
        label_icon_size=style.get("label_icon_size", 1.0),
        label_icon_tint=style.get("label_icon_tint", True),
        effect=style["effect"],
        effect_color=style["effect_color"],
        max_width=style.get("max_width", 0.5),
        label_scale=style.get("label_scale", LABEL_SCALE),
        scrim_style=style.get("scrim_style", "soft"),
        scrim_opacity=style.get("scrim_strength"),
    )
