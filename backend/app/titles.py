"""Episode-title rules.

Episodes whose title is only a placeholder ("Episode 5", "TBD", "TBA", a bare
date, ...) are skipped: the real title usually appears in Plex once it's
published online, and the next sync picks the episode up then. Some shows really
call every episode "Episode N", so that one counts only when it's the odd one out
(`waiting_among`). Laying out one episode by hand works whatever its title.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Episode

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
    """True when the title looks like a placeholder on its own (without looking at the rest of the show).
    "Episode 5" counts here; `waiting_among` decides whether it really is one."""
    if title is None:
        return True
    text = " ".join(title.split()).strip()
    if not text:
        return True
    if text.lower() in _PLACEHOLDER_WORDS:
        return True
    return any(p.match(text) for p in _PATTERNS)


def is_numbered_title(title: str | None) -> bool:
    """An "Episode 5" style title: a placeholder only while it's the odd one out in its show."""
    return bool(title) and bool(_NUMBERED.match(" ".join(title.split())))


_NUMBERED = _PATTERNS[0]


def waiting_among(rows: Iterable[tuple[int, int, int, str | None]]) -> set[int]:
    """Ids of the episodes still waiting for a real title, from (id, show_id, season, title) rows
    covering whole shows.

    "TBD", an empty title, a date and the like always wait. An "Episode N" title waits only while it's
    the odd one out: when most of the show is named "Episode N" (at least two, no fewer than the real
    titles), or most of an older season is (a newer season would have its real titles by now), they are
    the show's real titles.
    """
    by_show: dict[int, list[tuple[int, int, str | None]]] = defaultdict(list)
    for ep_id, show_id, season, title in rows:
        by_show[show_id].append((ep_id, season, title))
    waiting: set[int] = set()
    for eps in by_show.values():
        numbered = [(i, s) for i, s, t in eps if is_numbered_title(t)]
        named = [(i, s) for i, s, t in eps if not is_placeholder_title(t)]
        waiting.update(i for i, _, t in eps if is_placeholder_title(t) and not is_numbered_title(t))
        if not numbered:
            continue
        if len(numbered) >= 2 and len(numbered) >= len(named):
            continue  # the show's episodes are called "Episode N"
        newest = max(s for _, s, _ in eps)
        for season in {s for _, s in numbered}:
            in_season = [i for i, s in numbered if s == season]
            named_in_season = sum(1 for _, s in named if s == season)
            if season != newest and len(in_season) >= 2 and len(in_season) > named_in_season:
                continue
            waiting.update(in_season)
    return waiting


def waiting_ids(db: Session, episodes: Iterable[Episode]) -> set[int]:
    """Ids of these episodes (and the rest of their shows) still waiting for a real title."""
    show_ids = {ep.show_id for ep in episodes}
    if not show_ids:
        return set()
    rows = db.execute(
        select(Episode.id, Episode.show_id, Episode.season, Episode.title).where(Episode.show_id.in_(show_ids))
    )
    return waiting_among(rows)
