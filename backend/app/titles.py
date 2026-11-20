"""Episode-title rules.

Episodes whose title is only a placeholder ("Episode 5", "TBD", "TBA", a bare
date, ...) are skipped: the real title usually appears in Plex once it's
published online, and the next sync picks the episode up then.
"""

from __future__ import annotations

import re

_PLACEHOLDER_WORDS = {
    "tbd",
    "tba",
    "tbc",
    "tbd.",
    "tba.",
    "to be announced",
    "to be determined",
    "to be confirmed",
    "untitled",
    "untitled episode",
    "unknown",
    "n/a",
    "na",
    "none",
    "episode",
    "-",
    "—",
    "?",
}

_PATTERNS = [
    # Episode 5, Episode #5, Ep. 5, Ep 05, E05, Episode 5.5
    re.compile(r"^(episode|ep\.?|e)\s*#?\s*\d+(\.\d+)?$", re.I),
    # S01E05, S1 E5, 1x05
    re.compile(r"^s\d{1,3}\s*e\d{1,4}$", re.I),
    re.compile(r"^\d{1,3}x\d{1,4}$", re.I),
    # (Bare numbers like "1969" or "42" are left alone: real episodes use them.)
    # Bare dates: 2026-11-20, 2026.11.20, 11/20/2026, 20/11/2026
    re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}$"),
    re.compile(r"^\d{1,2}[-./]\d{1,2}[-./]\d{2,4}$"),
    # November 20, 2026 / Nov 20 2026 / 20 November 2026
    re.compile(r"^[a-z]{3,9}\.?\s+\d{1,2}(st|nd|rd|th)?,?\s+\d{4}$", re.I),
    re.compile(r"^\d{1,2}(st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+\d{4}$", re.I),
    # "Episode 5 (TBA)", "TBA - Episode 5" and similar mixes
    re.compile(r"^(episode\s*\d+\s*[\(\[-]?\s*(tba|tbd)\s*[\)\]]?)$", re.I),
    re.compile(r"^((tba|tbd)\s*[-:]\s*episode\s*\d+)$", re.I),
]


def is_placeholder_title(title: str | None) -> bool:
    """True when the title carries no real information and the episode should wait."""
    if title is None:
        return True
    text = " ".join(title.split()).strip()
    if not text:
        return True
    if text.lower() in _PLACEHOLDER_WORDS:
        return True
    return any(p.match(text) for p in _PATTERNS)
