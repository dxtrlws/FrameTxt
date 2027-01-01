"""Settings → AURA: artists' title cards from AURA (https://github.com/mediux-team/aura) come first, and
FrameTxt fills in the episodes they haven't made.

FrameTxt only reads from AURA. Each sync (and "Check AURA now") reads which title cards are saved there,
matches them to episodes (`artist_card`) and asks the media server whether each one is really showing: a card
saved in AURA isn't proof of that. Then, for each episode:

- **Covered**: the artist's card is on the server and nobody picked or worked on FrameTxt's (`episode.own_card`) or
  switched AURA off for the show (`show.aura_off`). Every bulk action leaves it alone. A FrameTxt card it
  already had is kept with the status `artist` ("The artist's card wins"), or goes to Review ("Ask me each time").
- **To pick**: a card in Review while the server shows the artist's (`Cover.to_pick`), in Ask me each time or when
  the artist's came back over a picked FrameTxt card. Only a pick on the episode itself sends FrameTxt's.
- **Waiting**: the show has a title-card set in AURA, the episode has no card of either kind, and it arrived less
  than "Give the artist time first" ago. Left out of bulk layouts too; laying it out by hand works.
- Anything else is as it was without AURA. With AURA off, nothing here changes anything.

If AURA can't be reached, what the last check found stays, and nothing else fails.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import addresses, events, servers, settings_store
from .db import session_scope
from .models import ArtistCard, Card, Episode, Event, Job, Library, Show, utcnow
from .servers.base import ServerError

log = logging.getLogger("frametxt.aura")

MODES = ("wins", "ask")
WAITS = (0, 3, 7, 14)
DEFAULT_WAIT = 7
BUSY = ("queued", "generating", "applying", "restoring")
IN_REVIEW = ("needs_review", "stale")
# FrameTxt's and AURA's clocks can differ a little; AURA stamps a set when it finishes putting it on the server.
CLOCK_SLACK = timedelta(minutes=10)


# -- talking to AURA -------------------------------------------------------------------------


class AuraError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind  # unauthorized / unreachable / not_ready / error


def clean_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


class Aura:
    """AURA's read-only API calls. Every answer is {"status", "data", "error"}."""

    def __init__(self, url: str, key: str, timeout: float = 20.0) -> None:
        self.url = clean_url(url)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        if key.strip():
            self.session.headers["X-Api-Key"] = key.strip()

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        try:
            # Redirects aren't followed: the key would go along to wherever they point.
            resp = self.session.get(f"{self.url}{path}", params=params, timeout=self.timeout, allow_redirects=False)
        except requests.RequestException as exc:
            raise AuraError(f"Can't reach AURA at {addresses.shown(self.url)}. Check the address, and that AURA is running.", "unreachable") from exc
        if resp.status_code in (401, 403):
            raise AuraError("AURA didn't accept the API key. Copy it again from AURA's settings.", "unauthorized")
        if 300 <= resp.status_code < 400:
            raise AuraError(f"{addresses.shown(self.url)} sends FrameTxt to another address. Enter that address instead.", "unreachable")
        try:
            body = resp.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or "data" not in body and "error" not in body:
            raise AuraError(f"What's at {addresses.shown(self.url)} doesn't answer like AURA. Check the address.", "unreachable")
        err = body.get("error")
        if err or resp.status_code >= 400 or body.get("status") == "error":
            why = err.get("message") if isinstance(err, dict) else err
            raise AuraError(f"AURA had a problem: {why or f'it answered {resp.status_code}'}")
        return body.get("data") or {}

    def health(self) -> dict[str, Any]:
        data = self._get("/api/health")
        return {"version": str(data.get("app_version") or ""), "status": str(data.get("status") or "")}

    def test(self) -> str:
        """AURA's version. Raises AuraError when it can't be used (the health page alone doesn't check the key)."""
        health = self.health()
        if health["status"] and health["status"] != "ok":
            raise AuraError("AURA is running but isn't ready yet. Finish its setup, or try again in a minute.", "not_ready")
        self._get("/api/db", items_per_page=1)
        return health["version"]

    def picture(self, image_id: str, modified_at: datetime | None) -> bytes:
        """The artist's image, in a small copy (AURA only makes the widths its own pages use)."""
        params = {"asset_id": image_id, "type": "titlecard", "quality": "optimized", "w": 640}
        if modified_at is not None:
            params["modified_date"] = modified_at.isoformat() + "Z"
        try:
            resp = self.session.get(f"{self.url}/api/images/mediux/item", params=params, timeout=self.timeout, allow_redirects=False)
        except requests.RequestException as exc:
            raise AuraError(f"Can't reach AURA at {addresses.shown(self.url)}. Check the address, and that AURA is running.", "unreachable") from exc
        if resp.status_code in (401, 403):
            raise AuraError("AURA didn't accept the API key. Copy it again from AURA's settings.", "unauthorized")
        if resp.status_code != 200 or not resp.headers.get("Content-Type", "").startswith("image/") or not resp.content:
            raise AuraError(f"AURA couldn't send the artist's image {image_id} (it answered {resp.status_code})")
        return resp.content

    def saved(self, tmdb_id: int | None = None) -> list[Saved]:
        """Every title card saved in AURA (or one show's), by the show it's for."""
        params: dict[str, Any] = {"items_per_page": -1}
        if tmdb_id is not None:
            params["item_tmdb_id"] = tmdb_id
        out: dict[tuple[str, str, str], Saved] = {}
        items = self._get("/api/db", **params).get("items") or []
        for item in items:
            media = item.get("media_item") or {}
            if media.get("type") != "show":
                continue
            tmdb = str(media.get("tmdb_id") or "")
            show = Saved(tmdb, str(media.get("library_title") or ""), str(media.get("rating_key") or ""))
            for ps in item.get("poster_sets") or []:
                if not (ps.get("selected_types") or {}).get("titlecard") or ps.get("to_delete"):
                    continue
                meta = {
                    "id": str(ps.get("id") or ""), "title": str(ps.get("title") or ""), "creator": str(ps.get("creator") or ""),
                    "auto_download": bool(ps.get("auto_download")),
                }
                show.sets.append(meta)
                downloaded = _when(ps.get("last_downloaded"))
                for img in ps.get("images") or []:
                    show.add(img, meta, downloaded)
            if show.sets:
                out[(show.tmdb_id, show.library, show.rating_key)] = show
        # Single images saved without their set
        for img in self._get("/api/db/assets").get("assets") or []:
            tmdb = str(img.get("tmdb_id") or "")
            if img.get("removed") or img.get("type") != "titlecard" or not tmdb or (tmdb_id is not None and tmdb != str(tmdb_id)):
                continue
            library = str(img.get("library_title") or "")
            key = next((k for k in out if k[0] == tmdb and k[1] == library), (tmdb, library, ""))
            show = out.setdefault(key, Saved(*key))
            meta = {"id": "", "title": "", "creator": str(img.get("creator") or ""), "auto_download": bool(img.get("auto_download"))}
            show.add(img, meta, _when(img.get("last_downloaded")))
        return list(out.values())


def _when(value: Any) -> datetime | None:
    """AURA's times ("2026-12-11T03:12:09.123456789-08:00") as UTC. Its "never" is the year 1."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if at.year < 2000:
            return None
        return at.astimezone(UTC).replace(tzinfo=None) if at.tzinfo else at
    except (ValueError, OverflowError):
        return None


@dataclass
class Saved:
    """One show's title cards in AURA."""

    tmdb_id: str
    library: str
    rating_key: str
    sets: list[dict[str, Any]] = field(default_factory=list)
    cards: dict[tuple[int, int], dict[str, Any]] = field(default_factory=dict)  # by (season, episode)

    def add(self, img: dict[str, Any], meta: dict[str, Any], downloaded: datetime | None) -> None:
        if img.get("type") != "titlecard":
            return
        other = str(img.get("item_tmdb_id") or "")
        if other and other != self.tmdb_id:
            return  # a set can hold several shows' images
        season, number = img.get("season_number"), img.get("episode_number")
        if not isinstance(season, int) or not isinstance(number, int):
            return
        row = {
            "set_id": meta["id"][:100], "set_title": meta["title"][:300], "creator": meta["creator"][:200],
            "image_id": str(img.get("id") or "")[:200], "modified_at": _when(img.get("modified")),
            "downloaded_at": downloaded, "auto_download": meta["auto_download"],
        }
        have = self.cards.get((season, number))
        # Two sets with a card for the same episode: the one AURA put on the server last is the one showing.
        if have is None or (downloaded or datetime.min) >= (have["downloaded_at"] or datetime.min):
            self.cards[(season, number)] = row


# -- settings --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    on: bool
    url: str
    has_key: bool
    mode: str
    wait_days: int
    suggest_style: bool


def config(db: Session) -> Config:
    get = settings_store.get
    mode = get(db, settings_store.AURA_MODE_KEY, "wins")
    try:
        wait = int(get(db, settings_store.AURA_WAIT_KEY) or DEFAULT_WAIT)
    except ValueError:
        wait = DEFAULT_WAIT
    url = clean_url(get(db, settings_store.AURA_URL_KEY) or "")
    return Config(
        on=get(db, settings_store.AURA_ON_KEY) == "1" and bool(url),
        url=url,
        has_key=bool(get(db, settings_store.AURA_KEY)),
        mode=mode if mode in MODES else "wins",
        wait_days=wait if wait in WAITS else DEFAULT_WAIT,
        suggest_style=get(db, settings_store.AURA_STYLE_KEY) == "1",
    )


def client(db: Session) -> Aura:
    saved = settings_store.get_together(db, settings_store.AURA_URL_KEY, settings_store.AURA_KEY)
    return Aura(saved[settings_store.AURA_URL_KEY] or "", saved[settings_store.AURA_KEY] or "")


def last(db: Session) -> dict[str, Any]:
    """The last check: {"at", "ok_at", "version", "error", "kind"}. `error` is None when it worked."""
    try:
        out = json.loads(addresses.hide(settings_store.get(db, settings_store.AURA_LAST_KEY) or "{}"))
        return out if isinstance(out, dict) else {}
    except ValueError:
        return {}


def note(db: Session, *, version: str | None = None, error: AuraError | None = None) -> None:
    now = utcnow().isoformat(timespec="seconds") + "Z"
    was = last(db)
    out = {
        "at": now,
        "ok_at": was.get("ok_at") if error else now,
        "version": version or was.get("version"),
        "error": str(error) if error else None,
        "kind": error.kind if error else None,
    }
    settings_store.put(db, settings_store.AURA_LAST_KEY, json.dumps(out))


# -- covered and waiting ---------------------------------------------------------------------

_LAZY = object()


class Cover:
    """Which episodes an artist's card covers and which are waiting for one. Reads the cards once (all of
    them, or these shows'), so asking about each episode is free."""

    def __init__(self, db: Session, show_ids: list[int] | None = None) -> None:
        self.cfg = config(db)
        self.rows: dict[int, ArtistCard] = {}
        self.now = utcnow()
        if not self.cfg.on:
            return
        stmt = select(ArtistCard)
        if show_ids is not None and len(show_ids) <= 500:
            stmt = stmt.join(Episode, Episode.id == ArtistCard.episode_id).where(Episode.show_id.in_(show_ids))
        self.rows = {r.episode_id: r for r in db.scalars(stmt)}

    @classmethod
    def of(cls, db: Session, episodes: list[Episode]) -> Cover:
        return cls(db, list({e.show_id for e in episodes}))

    def artist(self, ep: Episode, show: Show | None = None) -> ArtistCard | None:
        """The artist's card the server shows for this episode, whoever's card is wanted there."""
        if not self.cfg.on or (show or ep.show).aura_off:
            return None
        row = self.rows.get(ep.id)
        return row if row is not None and row.on_server else None

    def covered(self, ep: Episode, show: Show | None = None) -> bool:
        return not ep.own_card and self.artist(ep, show) is not None

    def showing(self, ep: Episode, card: Card | None, show: Show | None = None) -> bool:
        """The server shows the artist's card now, also when FrameTxt's was picked before. False right after
        FrameTxt's was sent over it, before the next check has looked."""
        return self.artist(ep, show) is not None and not _ours(ep, card)

    def hands_off(self, ep: Episode, card: Card | None, show: Show | None = None) -> bool:
        """The artist's card is there, whoever's was picked before: nothing done in bulk replaces it."""
        return self.covered(ep, show) or self.showing(ep, card, show)

    def to_pick(self, ep: Episode, card: Card | None, show: Show | None = None) -> bool:
        """FrameTxt's card waits in Review while the server shows the artist's: someone has to pick one."""
        return card is not None and card.status in IN_REVIEW and card.current_version_id is not None and self.showing(ep, card, show)

    def waiting_until(self, ep: Episode, card: Any = _LAZY, show: Show | None = None) -> datetime | None:
        """Until when FrameTxt gives the artist time for this episode, or None when it isn't waiting."""
        if not self.cfg.on or not self.cfg.wait_days or ep.first_seen_at is None or ep.own_card:
            return None
        until = ep.first_seen_at + timedelta(days=self.cfg.wait_days)
        if until <= self.now:
            return None
        show = show or ep.show
        if show.aura_off or not show.aura_sets or self.artist(ep, show) is not None:
            return None
        card = ep.card if card is _LAZY else card
        if card is not None and (card.current_version_id is not None or card.status in BUSY):
            return None  # laid out by hand meanwhile
        return until

    def days_left(self, until: datetime) -> int:
        return max(1, math.ceil((until - self.now).total_seconds() / 86400))

    def why_not(self, ep: Episode) -> str | None:
        """Why a bulk action leaves this episode alone ("artist" / "waiting"), or None."""
        if self.covered(ep):
            return "artist"
        return "waiting" if self.waiting_until(ep) is not None else None

    def out(self, ep: Episode, card: Card | None, show: Show | None = None) -> dict[str, Any]:
        """For the app: the episode's artist card and wait."""
        row = self.artist(ep, show)
        until = self.waiting_until(ep, card, show)
        return {
            "artist": {"creator": row.creator, "set_title": row.set_title} if row is not None else None,
            "artist_covers": row is not None and not ep.own_card,
            "artist_pick": self.to_pick(ep, card, show),
            "artist_days_left": self.days_left(until) if until is not None else None,
        }


# -- the artist's image, for the other servers ------------------------------------------------


@dataclass(frozen=True)
class Theirs:
    """The artist's card AURA has for an episode, wherever it's showing."""

    creator: str
    image_id: str
    modified_at: datetime | None
    key: str


def known(db: Session, episode_id: int | None = None, *, ignored: bool = False) -> dict[int, Theirs]:
    """The artists' cards AURA has, by episode (or only this one's). None with AURA off, or for a show that ignores it
    (`ignored`: those too)."""
    if not config(db).on:
        return {}
    stmt = (
        select(ArtistCard).join(Episode, Episode.id == ArtistCard.episode_id).join(Show, Show.id == Episode.show_id)
        .where(ArtistCard.image_id != "")
    )
    if not ignored:
        stmt = stmt.where(Show.aura_off.is_(False))
    if episode_id is not None:
        stmt = stmt.where(ArtistCard.episode_id == episode_id)
    return {r.episode_id: Theirs(r.creator, r.image_id, r.modified_at, r.image_key) for r in db.scalars(stmt)}


class Pictures:
    """The artists' images, from AURA, for one check. Once AURA can't be reached it isn't asked again."""

    KEEP = 32  # an episode's copies on one server come close together

    def __init__(self, db: Session) -> None:
        self.aura = client(db)
        self.down = False
        self.have: dict[str, bytes | None] = {}

    def get(self, theirs: Theirs) -> bytes | None:
        """None: it couldn't be read now."""
        if theirs.key in self.have:
            return self.have[theirs.key]
        if self.down:
            return None
        data = None
        try:
            data = self.aura.picture(theirs.image_id, theirs.modified_at)
        except AuraError as exc:
            self.down = exc.kind in ("unreachable", "unauthorized")
            log.warning("The artist's image %s couldn't be read (%s)", theirs.image_id, exc)
        if len(self.have) >= self.KEEP:
            self.have.pop(next(iter(self.have)))
        self.have[theirs.key] = data
        return data


# FrameTxt has a card for the episode (sent or not).
FILLED = ("needs_review", "approved", "applied", "stale", "taken_over", "applying", "restoring")


def tally(cover: Cover, show: Show, pairs: list[tuple[Episode, Card | None]], no_title: Callable[[Episode, Card | None], bool]) -> dict[str, int]:
    """A show's episodes by whose card they have: {"artist", "frametxt", "missing"}. Skipped seasons and episodes
    without a real title aren't missing."""
    out = {"artist": 0, "frametxt": 0, "missing": 0}
    for ep, card in pairs:
        if cover.covered(ep, show) or cover.to_pick(ep, card, show):
            out["artist"] += 1
        elif card is not None and card.current_version_id is not None:
            out["frametxt"] += 1
        elif not show.skips(ep.season) and not no_title(ep, card):
            out["missing"] += 1
    return out


def creator_of(cover: Cover, show: Show, episodes: list[Episode]) -> str:
    """Who made a show's cards: the artist with the most on the server, or else the set's."""
    names = Counter(r.creator for r in (cover.artist(e, show) for e in episodes) if r is not None and r.creator)
    if names:
        return names.most_common(1)[0][0]
    return next((s.get("creator") or "" for s in show.aura_sets or [] if s.get("creator")), "")


# -- checking AURA ---------------------------------------------------------------------------

_refresh_lock = threading.Lock()


def _library_names(db: Session) -> dict[int, list[str]]:
    """What each of the main server's libraries can be called in AURA: its own name, then what the libraries on other
    servers that get its cards are called. AURA can still be reading one of those (a server that was the main one)."""
    out: dict[int, list[str]] = {}
    for lib in db.scalars(select(Library).order_by(Library.source_id.is_not(None), Library.title)):
        out.setdefault(lib.source_id or lib.id, []).append(lib.title.casefold())
    return out


def _match(db: Session, saved: list[Saved]) -> tuple[dict[int, list[dict]], dict[int, dict]]:
    """AURA's shows and episodes as FrameTxt's: each show's sets, and each episode's card. A show is matched by
    the server's own id, or else by TMDB id in a library of that name (`_library_names`); an episode by its numbers."""
    by_key: dict[str, Saved] = {s.rating_key: s for s in saved if s.rating_key}
    names = _library_names(db)
    by_tmdb: dict[tuple[str, str], Saved] = {(s.tmdb_id, s.library.casefold()): s for s in saved if s.tmdb_id}
    sets: dict[int, list[dict]] = {}
    wanted: dict[int, dict[tuple[int, int], dict]] = {}
    for show in db.scalars(select(Show)):
        found = by_key.get(show.remote_id)
        if found is not None and show.tmdb_id and found.tmdb_id and found.tmdb_id != str(show.tmdb_id):
            found = None  # the server reused the id for another show
        if found is None and show.tmdb_id:
            found = next((s for name in names[show.library_id] if (s := by_tmdb.get((str(show.tmdb_id), name)))), None)
        if found is not None:
            sets[show.id] = found.sets
            wanted[show.id] = found.cards
    cards: dict[int, dict] = {}
    ids = list(wanted)
    for start in range(0, len(ids), 500):
        for ep_id, show_id, season, number in db.execute(
            select(Episode.id, Episode.show_id, Episode.season, Episode.number).where(Episode.show_id.in_(ids[start : start + 500]))
        ):
            row = wanted[show_id].get((season, number))
            if row is not None:
                cards[ep_id] = row
    return sets, cards


def _store(db: Session, sets: dict[int, list[dict]], cards: dict[int, dict], only_show: int | None = None) -> None:
    """Save what AURA has. What's gone from AURA goes here too."""
    shows = select(Show) if only_show is None else select(Show).where(Show.id == only_show)
    for show in db.scalars(shows):
        now = sets.get(show.id) or None
        if (show.aura_sets or None) != now:
            show.aura_sets = now
    rows = select(ArtistCard)
    if only_show is not None:
        rows = rows.join(Episode, Episode.id == ArtistCard.episode_id).where(Episode.show_id == only_show)
    have = {r.episode_id: r for r in db.scalars(rows)}
    gone = [r.id for ep_id, r in have.items() if ep_id not in cards]
    for start in range(0, len(gone), 500):
        db.execute(delete(ArtistCard).where(ArtistCard.id.in_(gone[start : start + 500])))
    for ep_id, data in cards.items():
        row = have.get(ep_id)
        if row is None:
            db.add(ArtistCard(episode_id=ep_id, **data))
            continue
        for k, v in data.items():
            if getattr(row, k) != v:
                setattr(row, k, v)
    db.flush()


def _ours(ep: Episode, card: Card | None) -> bool:
    """The server shows the picture FrameTxt sent."""
    return card is not None and card.applied_version_id is not None and card.applied_thumb_url == ep.server_thumb


def _on_its_way(db: Session, card: Card) -> bool:
    """FrameTxt's card was sent, or is being sent right now, so the picture there can be its own. One only waiting in
    the queue for its first send isn't there yet."""
    return card.applied_version_id is not None or db.scalars(
        select(Job.id).where(Job.card_id == card.id, Job.type.in_(("apply", "restore")), Job.status == "running").limit(1)
    ).first() is not None


def _shows_a_version(server, thumb: str, card_id: int) -> bool:
    """Whether that picture on the server is FrameTxt's own, under a new path."""
    from .servers import links

    try:
        return links.is_a_version(card_id, server.image(thumb).content, closely=True)
    except ServerError as exc:
        log.info("Card %s: couldn't download the server's picture %s (%s)", card_id, thumb, exc)
        return False


THEIRS, NOT_THEIRS = "the_artists", "not_the_artists"  # a `source` that came from comparing the pictures


def seen(server, remote_id: str, episode_id: int, thumb: str, source: str, pictures: Pictures) -> str:
    """`source`, or what the pictures say when the server doesn't know where the one it shows is from. AURA's dates can't
    tell: a set that's only saved gets one too. Still "unknown" when a picture couldn't be read."""
    from .servers import links

    if source != "unknown":
        return source
    with session_scope() as db:
        theirs = known(db, episode_id, ignored=True).get(episode_id)
        sent = db.scalar(select(Card.applied_version_id).where(Card.episode_id == episode_id))
    image = pictures.get(theirs) if theirs is not None else None
    if image is None:
        return source
    try:
        current = server.image(thumb).content
    except ServerError as exc:
        log.info("Episode %s: couldn't download the server's picture %s (%s)", episode_id, thumb, exc)
        return source
    there = links.shows_artists_card(server, remote_id, episode_id, current, image, sent)
    return source if there is None else THEIRS if there else NOT_THEIRS


def _note_judged(row: ArtistCard, thumb: str | None, source: str) -> None:
    """What was worked out is for this picture. When it couldn't be told it still counts, but the next check looks again."""
    row.judged_thumb, row.judged_image = thumb, None if source == "unknown" else row.image_key


def is_artists(row: ArtistCard, ep: Episode, card: Card | None, source: str) -> bool:
    """Whether the picture the server shows, which isn't FrameTxt's, is the artist's card. `source` is where
    the server says it came from (plex_apply.what_replaced). AURA uploads a card, or saves it in the media folder;
    for a server that can't say (Jellyfin, Emby) `seen` compared the pictures. When it couldn't either, AURA's own word that it
    put the card there counts for now, so nothing goes over what may be an artist's card."""
    if source in (THEIRS, NOT_THEIRS):
        return source == THEIRS
    sent = card.applied_at if card is not None else None
    if sent is not None and row.downloaded_at is not None and row.downloaded_at < sent - CLOCK_SLACK:
        return False  # AURA did nothing since FrameTxt's card was sent: something else replaced it
    if source == "another_app":
        return True
    if source == "media_folder":
        return ep.local_thumb_path is None  # else it can be the card FrameTxt saved next to the video
    if source == "plex_agent":
        return False
    return row.downloaded_at is not None and (row.modified_at is None or row.downloaded_at >= row.modified_at)


def _judge(server, live: bool, say: Callable[[str], None], show_id: int | None = None) -> None:
    """Work out which artists' cards the server really shows. Only asks the server about an episode whose
    picture or artist's card changed since the last time. `live`: read the current picture first (the last
    sync's may be hours old)."""
    from . import fresh_stills
    from .plex_apply import what_replaced

    todo: list[tuple[int, int, str]] = []
    with session_scope() as db:
        pictures = Pictures(db)
        stmt = select(ArtistCard, Episode, Card).join(Episode, Episode.id == ArtistCard.episode_id).outerjoin(Card, Card.episode_id == Episode.id)
        if show_id is not None:
            stmt = stmt.where(Episode.show_id == show_id)
        for row, ep, _card in db.execute(stmt):
            same = row.on_server is not None and row.judged_thumb == ep.server_thumb and row.judged_image == row.image_key
            if not same or (live and not row.on_server):
                todo.append((row.id, ep.id, ep.remote_id))
    for i, (row_id, ep_id, remote_id) in enumerate(todo):
        if i % 25 == 0:
            say(f"Checking artists' cards ({i} of {len(todo)})" if len(todo) > 25 else "Checking artists' cards")
        thumb: Any = _LAZY
        if live:
            try:
                thumb = server.episode_thumb(remote_id)
            except ServerError as exc:
                log.info("Episode %s: couldn't read its picture (%s)", ep_id, exc)
                continue
        with session_scope() as db:
            row, ep = db.get(ArtistCard, row_id), db.get(Episode, ep_id)
            if row is None or ep is None:
                continue
            if thumb is not _LAZY and ep.server_thumb != thumb:
                ep.server_thumb = thumb
            card = ep.card
            if not ep.server_thumb or _ours(ep, card):
                row.on_server, row.judged_thumb, row.judged_image = False, ep.server_thumb, row.image_key
                continue
            if card is not None and (card.status == "applied" or (card.status in ("applying", "restoring") and _on_its_way(db, card))):
                continue  # the change check compares the pictures first: Kometa's badges on FrameTxt's card aren't the artist's
            if row.on_server is not None and row.judged_thumb == ep.server_thumb and row.judged_image == row.image_key:
                continue
            now = ep.server_thumb
            guessed = bool(row.on_server) and row.judged_thumb == now and row.judged_image is None
            waits = card.id if card is not None and card.status != "applied" and fresh_stills.status(db, card) == "applied" else None
        if waits is not None and _shows_a_version(server, now, waits):
            continue  # sent, and it only waits for Fresh TMDB stills: the change check looks at it once it's back
        source = what_replaced(server, remote_id)["source"]
        if guessed and source != "plex_agent":
            source = "unknown"  # after a Restore, the upload is FrameTxt's own, whoever's picture it is: only comparing tells
        source = seen(server, remote_id, ep_id, now, source, pictures)
        if guessed and source == "unknown":
            continue
        with session_scope() as db:
            row, ep = db.get(ArtistCard, row_id), db.get(Episode, ep_id)
            if row is None or ep is None or ep.server_thumb != now:
                continue
            if row.on_server and row.judged_thumb == now and row.judged_image is not None and source in (NOT_THEIRS, "unknown"):
                source = THEIRS  # known to be theirs, and the artist has changed it since: the server still shows the earlier one
            row.on_server = is_artists(row, ep, ep.card, source)
            _note_judged(row, now, source)
            log.debug("Episode %s: artist's card by %s on the server: %s (%s)", ep_id, row.creator, row.on_server, source)


def refresh(server=None, *, live: bool = False, say: Callable[[str], None] | None = None) -> bool | None:
    """Read AURA, match its cards and settle what they change. None when AURA is off, False when it couldn't be
    read (what the last check found stays). Never raises for AURA's own problems."""
    say = say or (lambda _m: None)
    with _refresh_lock:
        with session_scope() as db:
            if not config(db).on:
                return None
            aura = client(db)
            if server is None:
                main = servers.current_server(db)
                server = servers.client_for(db, main) if main is not None else None
        if server is None:
            return None
        say("Checking AURA")
        try:
            version = aura.test()
            saved = aura.saved()
        except AuraError as exc:
            log.warning("AURA check failed (%s): %s", exc.kind, exc)
            with session_scope() as db:
                note(db, error=exc)
            return False
        with session_scope() as db:
            sets, cards = _match(db, saved)
            _store(db, sets, cards)
        _judge(server, live, say)
        with session_scope() as db:
            moved = settle(db)
            note(db, version=version)
        log.info(
            "AURA checked: %d shows with title cards there, %d matched, %d episodes with an artist's card; %d cards moved",
            len(saved), len(sets), len(cards), moved,
        )
        return True


_checking = threading.Event()
_progress: str | None = None


def show_progress(text: str | None) -> None:
    """How far a long look at the other servers' pictures is (Library, Settings → AURA). None: it's done."""
    global _progress
    _progress = text


def progress() -> str | None:
    return _progress


def checking() -> bool:
    return _checking.is_set()


def start_check(*, background: bool = True) -> None:
    """"Check AURA now": read AURA and every server's pictures, then the change checks, in a thread."""
    if _checking.is_set():
        return
    _checking.set()
    if background:
        threading.Thread(target=_check, name="aura-check", daemon=True).start()
    else:
        _check()


def _check() -> None:
    from . import plex_apply
    from .servers import links

    try:
        if refresh(live=True):
            plex_apply.check_applied()
            links.check_artists()
    except Exception as exc:  # noqa: BLE001 - shown in Settings → AURA
        log.exception("Checking AURA failed")
        with session_scope() as db:
            why = str(exc) if isinstance(exc, ServerError) else "The check stopped because of a problem in FrameTxt. Settings → Health and logs has the details."
            note(db, error=AuraError(why))
    finally:
        _checking.clear()


def arrived(card_id: int) -> bool:
    """Right before FrameTxt sends a card without review: ask AURA about that show once more. True when
    the card must not be sent: the artist's came meanwhile, or AURA can't say."""
    with session_scope() as db:
        card = db.get(Card, card_id)
        ep = card.episode
        show = ep.show
        if not config(db).on or show.aura_off or ep.own_card or not show.aura_sets:
            return False
        aura, show_id, ep_id, tmdb_id = client(db), show.id, ep.id, show.tmdb_id
        main = servers.current_server(db)
        server = servers.client_for(db, main) if main is not None else None
    try:
        saved = aura.saved(tmdb_id)
    except AuraError as exc:
        log.warning("Card %s: AURA couldn't be asked before sending (%s); left in Review", card_id, exc)
        with session_scope() as db:
            note(db, error=exc)
        return True
    with _refresh_lock:
        with session_scope() as db:
            sets, cards = _match(db, saved)
            eps = set(db.scalars(select(Episode.id).where(Episode.show_id == show_id)))
            _store(db, sets, {k: v for k, v in cards.items() if k in eps}, only_show=show_id)
        if ep_id not in cards:
            return False
        _judge(server, True, lambda _m: None, show_id)
        with session_scope() as db:
            settle(db, [show_id])
    log.info("Card %s: AURA has an artist's card for this episode now; not sent", card_id)
    return True


# -- FrameTxt's card and the artist's --------------------------------------------------------


def _filled_since(db: Session, card: Card) -> datetime | None:
    """When FrameTxt's card first went on the server, this time around."""
    if card.applied_at is None:
        return None
    since = card.applied_at
    for ev in db.scalars(
        select(Event).where(Event.entity_type == "card", Event.entity_id == card.id).order_by(Event.id.desc())
    ):
        if ev.action in ("card_restored", "artist_took_over"):
            break
        if ev.action == "card_applied":
            since = min(since, ev.ts)
    return since


def to_pick(db: Session) -> set[int]:
    """The cards waiting for a pick, in every show. Their pictures aren't on the server now, whatever was sent."""
    cover = Cover(db)
    if not cover.rows:
        return set()
    stmt = (
        select(Card, Episode, Show).join(Episode, Episode.id == Card.episode_id).join(Show, Show.id == Episode.show_id)
        .join(ArtistCard, ArtistCard.episode_id == Episode.id).where(Card.status.in_(IN_REVIEW))
    )
    return {card.id for card, ep, show in db.execute(stmt).all() if cover.to_pick(ep, card, show)}


def back_to_review(cover: Cover, card: Card) -> bool:
    """A job ended (or never ran) without FrameTxt's card going over the artist's: it waits for a pick. False when the
    server doesn't show an artist's card."""
    if card.current_version_id is None or not cover.showing(card.episode, card):
        return False
    card.status = "stale" if card.applied_version_id == card.current_version_id else "needs_review"
    return True


def never_made(card: Card) -> None:
    """A layout failed or was given up, and FrameTxt has no card: asking for one by hand doesn't count any more, so an
    artist's card covers the episode again."""
    if card.current_version_id is None:
        card.episode.own_card = False


def step_aside(db: Session, card: Card, row: ArtistCard | None, *, action: str = "artist_took_over") -> None:
    """The artist's card shows from now on; FrameTxt's is kept, out of Review and bulk actions."""
    since = _filled_since(db, card)
    was = card.status
    card.status = "artist" if card.current_version_id is not None else "none"
    card.applied_version_id = card.applied_at = card.applied_thumb_url = None
    card.send_again = False
    at = row.downloaded_at if row is not None else None
    events.log(
        db, "card", action, card.id, episode_id=card.episode_id, creator=row.creator if row is not None else "", was=was,
        at=at.isoformat() + "Z" if at else None,
        filled_days=max(1, ((at or utcnow()) - since).days) if since is not None else None,
    )


def settle(db: Session, show_ids: list[int] | None = None) -> int:
    """Bring every card's status in line with whose card is wanted. Cards on the server that changed are left to
    the change check (plex_apply.check_applied). Returns how many moved."""
    from .servers import links

    links.settle_artists(db, show_ids)
    cover = Cover(db, show_ids)
    moved = 0
    stmt = select(Card, Episode, Show).join(Episode, Episode.id == Card.episode_id).join(Show, Show.id == Episode.show_id)
    stmt = stmt.where(Card.status.in_(("needs_review", "approved", "stale", "taken_over", "failed", "artist")))
    if show_ids is not None:
        stmt = stmt.where(Show.id.in_(show_ids))
    for card, ep, show in db.execute(stmt).all():
        covered = cover.covered(ep, show)
        if card.status == "artist":
            if not covered:
                card.status = "needs_review"
                events.log(db, "card", "artist_gone", card.id, episode_id=ep.id)
                moved += 1
        elif covered and card.status == "failed" and card.current_version_id is None:
            card.status = "none"  # there's no card to step aside
        elif covered and cover.cfg.mode == "wins":
            step_aside(db, card, cover.rows[ep.id])
            moved += 1
        elif card.status in ("approved", "taken_over", "failed") and card.current_version_id and cover.hands_off(ep, card, show):
            # Ask me each time, or it came back over a picked card: to Review for a pick
            card.status = "stale" if card.status == "taken_over" else "needs_review"
            events.log(db, "card", "artist_ask", card.id, episode_id=ep.id, creator=cover.rows[ep.id].creator)
            moved += 1
    db.flush()
    return moved


def replaced(db: Session, card: Card, thumb: str, source: str) -> str | None:
    """The change check found another picture, `thumb`, where FrameTxt's card was. When it's the artist's: "aside" (their card
    wins; FrameTxt's steps aside) or "ask" (to Review for a pick). None when it isn't."""
    ep = card.episode
    cfg = config(db)
    if not cfg.on or ep.show.aura_off:
        return None
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    if row is None:
        return None
    row.on_server = is_artists(row, ep, card, source)
    _note_judged(row, thumb, source)
    if not row.on_server:
        return None
    if cfg.mode == "wins" and not ep.own_card:
        step_aside(db, card, row)
        return "aside"
    card.status = "stale"
    events.log(db, "card", "artist_ask", card.id, episode_id=ep.id, creator=row.creator, replaced=True)
    return "ask"


def by_hand(db: Session, ep: Episode, *, picked: bool = True) -> bool:
    """Someone sent FrameTxt's card for this episode by hand while the server shows the artist's, so later checks
    leave it alone. `picked=False`: they only laid it out or edited it. It stays in Review then, with the choice open."""
    if not Cover(db, [ep.show_id]).showing(ep, ep.card):
        return False
    ep.own_card = True
    if picked:
        events.log(db, "episode", "own_card_picked", ep.id, show_id=ep.show_id)
    db.flush()
    return True


def keep_artists(db: Session, card: Card) -> bool:
    """"Keep the artist's card". False when the server doesn't show one."""
    ep = card.episode
    row = Cover(db, [ep.show_id]).artist(ep)
    if row is None or card.status in BUSY:
        return False
    keep(db, card, row)
    return True


def keep(db: Session, card: Card, row: ArtistCard) -> None:
    """The artist's card stays, and FrameTxt's steps aside for it."""
    card.episode.own_card = False
    if card.status != "artist":
        step_aside(db, card, row, action="artist_kept")


def original_is_artists(db: Session, ep: Episode) -> bool:
    """The picture backed up from the main server before FrameTxt's card is the artist's, or may be."""
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    return row is not None and row.in_original is not False and ep.original_thumb_asset_id is not None


def over_artists(db: Session, ep: Episode) -> bool:
    """FrameTxt's card is about to go over the artist's, by hand. Restore should bring the artist's back, not
    the picture from before both, so it's backed up now, in place of an older original."""
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    return row is not None and bool(row.on_server) and row.judged_thumb == ep.server_thumb


def after_backup(db: Session, ep: Episode, artists: bool) -> None:
    """The original was just saved: whether it's the artist's card."""
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    if row is not None:
        row.in_original = None if artists and row.judged_image is None else artists


def after_send(db: Session, ep: Episode) -> None:
    """FrameTxt's card went over whatever the main server showed: the artist's doesn't show there any more."""
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    if row is not None:
        row.on_server, row.judged_thumb, row.judged_image = False, ep.server_thumb, row.image_key


def after_restore(db: Session, ep: Episode, had_backup: bool) -> None:
    """The original is back, uploaded by FrameTxt: it's only the artist's card if that was the one backed up.
    When that couldn't be told, it counts as theirs until the next check has looked."""
    ep.own_card = False
    row = db.scalars(select(ArtistCard).where(ArtistCard.episode_id == ep.id)).first()
    if row is not None:
        row.on_server, row.judged_thumb = had_backup and row.in_original is not False, ep.server_thumb
        row.judged_image = None if row.on_server and row.in_original is None else row.image_key


# -- holding new episodes --------------------------------------------------------------------


def hold(db: Session, episodes: list[Episode]) -> tuple[list[Episode], int]:
    """New episodes a sync would lay out now: the ones to lay out, and how many wait for the artist instead."""
    cover = Cover.of(db, episodes)
    go, held = [], 0
    for ep in episodes:
        why = cover.why_not(ep)
        if why == "waiting":
            ep.artist_wait_from = ep.artist_wait_from or ep.first_seen_at
            held += 1
        elif why is None:
            go.append(ep)
    db.flush()
    return go, held


def waited(db: Session) -> list[int]:
    """Episodes held for an artist whose wait is over: no card came, so FrameTxt lays them out now."""
    held = list(db.scalars(select(Episode).where(Episode.artist_wait_from.is_not(None))))
    if not held:
        return []
    cover = Cover.of(db, held)
    out = []
    for ep in held:
        why = cover.why_not(ep)
        if why == "waiting":
            continue
        since, ep.artist_wait_from = ep.artist_wait_from, None
        if why is None and (ep.card is None or ep.card.current_version_id is None):
            out.append(ep.id)
            events.log(
                db, "episode", "artist_waited", ep.id, show_id=ep.show_id,
                since=since.isoformat() + "Z", days=max(1, round((utcnow() - since).total_seconds() / 86400)),
            )
    db.flush()
    return out


# -- counts ----------------------------------------------------------------------------------


def library_counts(db: Session) -> dict[str, int]:
    """Settings → AURA, "In your library now"."""
    from .new_episodes import turned_on
    from .titles import waiting_among

    cover = Cover(db)
    rows = db.execute(
        select(Episode, Card, Show).join(Show, Show.id == Episode.show_id).outerjoin(Card, Card.episode_id == Episode.id)
        .where(Show.library_id.in_(turned_on(db)))
    ).all()
    untitled = waiting_among((e.id, e.show_id, e.season, e.title) for e, _, _ in rows)
    out: Counter[str] = Counter(artist=0, frametxt=0, missing=0)
    for ep, card, show in rows:
        out.update(tally(cover, show, [(ep, card)], lambda e, _c: e.id in untitled))
    return dict(out)


def artist_pictures(db: Session, show: Show, limit: int = 3) -> list[tuple[Episode, str]]:
    """Episodes of this show the server shows an artist's card for (season 1 on before specials, newest first), all by
    the artist with the most, with the picture's reference on the server. For matching the title style."""
    cover = Cover(db, [show.id])
    creator = creator_of(cover, show, list(show.episodes))
    mine = [e for e in show.episodes if (r := cover.artist(e, show)) is not None and r.creator == creator and e.server_thumb]
    mine.sort(key=lambda e: (e.season > 0, e.season, e.number or 0), reverse=True)
    return [(e, e.server_thumb) for e in reversed(mine[:limit])]


def history(db: Session, card: Card) -> list[dict[str, Any]]:
    """What happened with this episode's two cards, newest first (the card's page)."""
    found = list(
        db.scalars(
            select(Event)
            .where(
                ((Event.entity_type == "card") & (Event.entity_id == card.id)
                 & Event.action.in_(("artist_took_over", "artist_kept", "artist_ask", "artist_gone", "card_applied", "card_restored")))
                | ((Event.entity_type == "episode") & (Event.entity_id == card.episode_id) & Event.action.in_(("artist_waited", "own_card_picked")))
            )
            .order_by(Event.id.desc()).limit(20)
        )
    )
    keep = ("creator", "at", "since", "days", "filled_days", "replaced")
    return [
        {"id": e.id, "action": e.action, "ts": e.ts.isoformat() + "Z", **{k: v for k, v in (e.details or {}).items() if k in keep}}
        for e in found
    ]
