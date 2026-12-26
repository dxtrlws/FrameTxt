"""HTTP API used by the web UI (everything under /api)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import (
    __version__,
    addresses,
    aura,
    auth,
    display,
    events,
    new_episodes,
    placement,
    servers,
    settings_store,
    sync,
    worker,
)
from . import health as health_checks  # `health` is also the /api/health route below
from .config import get_settings
from .db import get_db
from .models import Card, CardVersion, Episode, Event, Job, Library, Show, utcnow
from .plex.account import PlexAccount, find_working_connection
from .plex.client import PlexClient, PlexError
from .servers import links
from .servers.base import ServerError
from .servers.plex import PlexServerClient
from .titles import waiting_among


def capabilities(db: Session) -> dict[str, Any]:
    from .api_settings import capabilities as caps  # avoid an import cycle

    return caps(db)

router = APIRouter(prefix="/api")

# Only episode/show artwork may be proxied, never arbitrary Plex endpoints.


def iso(value: datetime | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds") + "Z"
    return value.isoformat()


def job_out(job: Job | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": addresses.hide(job.error or "") or None,
        "created_at": iso(job.created_at),
        "started_at": iso(job.started_at),
        "finished_at": iso(job.finished_at),
    }


def _account(db: Session) -> PlexAccount:
    return PlexAccount(settings_store.plex_client_identifier(db), timeout=get_settings().plex_timeout)


def _require_server(db: Session):
    server = servers.current_server(db)
    if server is None:
        raise ServerError("No media server is connected yet", kind="not_configured")
    return server


# -- status ------------------------------------------------------------------


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/health/report")
def health_report() -> dict[str, Any]:
    """Settings → Health: the newest check (one is made now if there's none yet)."""
    return health_checks.last() or health_checks.check()


@router.post("/health/check")
def health_check() -> dict[str, Any]:
    """Check everything again now (asks the media servers and TMDB; never the AI model)."""
    return health_checks.check()


def _new_browsers(request: Request, db: Session) -> int:
    """Browsers that signed in from outside the home network and wait for "Yes, it was me" (the dot on
    Settings → Sign-in and security)."""
    who = getattr(request.state, "visitor", None)
    return len(auth.unconfirmed(db, who.user_id, who.session_id)) if who is not None else 0


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    server = servers.current_server(db)
    libs = list(db.scalars(select(Library).where(Library.server_id == server.id))) if server else []
    enabled = [lib for lib in libs if lib.enabled]
    return {
        "version": __version__,
        "server": None
        if server is None
        else {
            "kind": server.kind,
            "label": servers.label(server.kind),
            "can_lock": servers.capabilities_of(server.kind).can_lock,
            "name": server.name,
            "base_url": addresses.shown(server.base_url),
            "version": server.version,
            "last_sync_at": iso(server.last_sync_at),
        },
        "extras": [
            {"id": s.id, "kind": s.kind, "label": servers.label(s.kind), "name": s.name} for s in servers.extra_servers(db)
        ],
        "libraries_total": len(libs),
        "libraries_enabled": len(enabled),
        "setup_complete": server is not None and bool(enabled),
        "sync": job_out(sync.latest_job(db)),
        "queue": worker.summary(db),
        "review_count": review_count(db),
        "new_episodes": _new_count(db),
        "health": health_checks.dot(),
        "new_browsers": _new_browsers(request, db),
        "ready_to_send": db.scalar(
            select(func.count(Card.id)).where(Card.status == "approved", Card.current_version_id.is_not(None))
        )
        or 0,
        "capabilities": capabilities(db),
        "display": display.read(db),
        "aura": _aura_status(db),
    }


def _aura_status(db: Session) -> dict[str, Any] | None:
    """The dot on Settings → AURA and Library's "AURA checked": None while it's off."""
    if not aura.config(db).on:
        return None
    was = aura.last(db)
    return {"checked_at": was.get("ok_at"), "ok": bool(was) and not was.get("error"), "checking": aura.checking(), "progress": aura.progress()}


def _new_count(db: Session) -> dict[str, int]:
    """The sidebar's Library count: episodes of laid-out shows with no card yet, and new shows."""
    out = new_episodes.summary(db)
    return {"episodes": out["episodes"], "shows": len(out["shows"]), "new_shows": len(out["new_shows"])}


def review_count(db: Session) -> int:
    """Cards waiting for review: the same ones the Review page lists."""
    return (
        db.scalar(
            select(func.count(Card.id)).where(Card.status.in_(("needs_review", "stale")), Card.current_version_id.is_not(None))
        )
        or 0
    )


# -- Plex sign-in ------------------------------------------------------------


@router.post("/plex/pin")
def create_pin(db: Session = Depends(get_db)) -> dict[str, Any]:
    pin = _account(db).create_pin()
    return {"id": pin.id, "code": pin.code, "auth_url": pin.auth_url}


@router.get("/plex/pin/{pin_id}")
def check_pin(pin_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    token = _account(db).check_pin(pin_id)
    if token:
        settings_store.put(db, settings_store.ACCOUNT_TOKEN_KEY, token, secret=True)
        events.log(db, "plex_account", "signed_in")
    return {"authorized": bool(token)}


@router.get("/plex/servers")
def list_servers(db: Session = Depends(get_db)) -> dict[str, Any]:
    token = settings_store.get(db, settings_store.ACCOUNT_TOKEN_KEY)
    if not token:
        raise HTTPException(409, "Sign in with Plex first")
    servers = _account(db).servers(token)
    return {
        "servers": [
            {
                "name": s.name,
                "machine_id": s.machine_id,
                "owned": s.owned,
                "version": s.version,
                "connections": [{"uri": c.uri, "local": c.local, "relay": c.relay} for c in s.connections],
            }
            for s in servers
        ]
    }


def _finish_connect(
    db: Session, client: PlexClient, *, name: str, base_url: str, token: str, machine_id: str, version: str | None,
    replace: bool = False, extra: bool = False,
):
    adapter = PlexServerClient(client)
    if extra:  # another server that gets every card (step 4): nothing is replaced
        libraries = adapter.tv_libraries()
        from .api_servers import add_extra

        return add_extra(db, kind="plex", name=name, base_url=base_url, token=token, server_uid=machine_id, version=version, libraries=libraries)
    catalog = servers.catalog_for_switch(db, "plex", machine_id, adapter)
    gone = servers.replacing(db, "plex", machine_id, catalog)
    if gone is not None and gone["kind"] != "plex" and not replace:  # another Plex server replaces without asking, as before
        raise HTTPException(409, {"message": servers.replace_message(gone, "Plex"), "replacing": gone})
    server = servers.save_server(
        db, kind="plex", name=name, base_url=base_url, token=token, server_uid=machine_id, version=version, catalog=catalog
    )
    libs = servers.refresh_libraries(db, server, adapter)
    return {
        "server": {"name": server.name, "base_url": addresses.shown(server.base_url), "version": server.version},
        "libraries": [_lib_out(db, lib) for lib in libs],
        "switched": server.switched,
    }


@router.post("/plex/servers/{machine_id}/connect")
def connect_server(machine_id: str, replace: bool = False, extra: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    account_token = settings_store.get(db, settings_store.ACCOUNT_TOKEN_KEY)
    if not account_token:
        raise HTTPException(409, "Sign in with Plex first")
    account = _account(db)
    match = next((s for s in account.servers(account_token) if s.machine_id == machine_id), None)
    if match is None:
        raise HTTPException(404, "That server isn't on your Plex account any more")
    token = match.access_token or account_token
    client_id = settings_store.plex_client_identifier(db)
    found = find_working_connection(match, token, client_id)
    if found is None:
        raise PlexError(
            f"FrameTxt can't reach {match.name} at any of its addresses. "
            "Check that the container can see your Plex server, or enter the address by hand.",
            kind="unreachable",
        )
    uri, version = found
    client = PlexClient(uri, token, client_id, timeout=get_settings().plex_timeout)
    return _finish_connect(
        db, client, name=match.name, base_url=uri, token=token, machine_id=machine_id, version=version, replace=replace, extra=extra
    )


class ManualServer(BaseModel):
    base_url: str = Field(min_length=4, max_length=500)
    token: str = Field(min_length=4, max_length=200)
    replace: bool = False
    extra: bool = False


@router.post("/plex/manual")
def connect_manual(body: ManualServer, db: Session = Depends(get_db)) -> dict[str, Any]:
    base_url = body.base_url.strip().rstrip("/")
    if not re.match(r"^https?://", base_url):
        base_url = "http://" + base_url
    try:
        addresses.kept(base_url, None)  # connecting starts afresh, so the login has to be typed
    except addresses.BadAddress as exc:
        raise HTTPException(422, str(exc)) from exc
    client = PlexClient(base_url, body.token.strip(), settings_store.plex_client_identifier(db), timeout=get_settings().plex_timeout)
    ident = client.identity()
    name = client.server_name()  # fails with 401 if the token is wrong
    return _finish_connect(
        db,
        client,
        name=name,
        base_url=base_url,
        token=body.token.strip(),
        machine_id=ident.machine_id,
        version=ident.version,
        replace=body.replace,
        extra=body.extra,
    )


# -- libraries ---------------------------------------------------------------


def _lib_out(db: Session, lib: Library) -> dict[str, Any]:
    count = db.scalar(select(func.count(Show.id)).where(Show.library_id == lib.id)) or 0
    return {
        "id": lib.id,
        "title": lib.title,
        "enabled": lib.enabled,
        "auto_apply": lib.auto_apply,
        "spoiler_safe": lib.spoiler_safe,
        "show_count": count,
    }


@router.get("/libraries")
def list_libraries(refresh: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    server = _require_server(db)
    plex_error = None
    if refresh:
        try:
            servers.refresh_libraries(db, server, servers.client_for(db, server))
        except ServerError as exc:
            plex_error = {"kind": exc.kind, "message": str(exc)}
    libs = db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title))
    return {"libraries": [_lib_out(db, lib) for lib in libs], "plex_error": plex_error}


class LibraryUpdate(BaseModel):
    id: int
    enabled: bool | None = None
    auto_apply: bool | None = None
    spoiler_safe: bool | None = None


class LibraryUpdates(BaseModel):
    libraries: list[LibraryUpdate]


@router.put("/libraries")
def update_libraries(body: LibraryUpdates, db: Session = Depends(get_db)) -> dict[str, Any]:
    server = _require_server(db)
    for upd in body.libraries:
        lib = db.get(Library, upd.id)
        if lib is None or lib.server_id != server.id:
            raise HTTPException(404, f"Library {upd.id} not found")
        changes = {}
        for field in ("enabled", "auto_apply", "spoiler_safe"):
            value = getattr(upd, field)
            if value is not None and value != getattr(lib, field):
                setattr(lib, field, value)
                changes[field] = value
        if changes:
            events.log(db, "library", "library_settings_changed", lib.id, title=lib.title, **changes)
    db.flush()
    libs = db.scalars(select(Library).where(Library.server_id == server.id).order_by(Library.title))
    return {"libraries": [_lib_out(db, lib) for lib in libs]}


# -- sync --------------------------------------------------------------------


@router.post("/sync")
def start_sync(db: Session = Depends(get_db)) -> dict[str, Any]:
    _require_server(db)
    db.commit()  # release the request's session before the sync thread writes
    job_id = sync.start_sync("manual")
    return {"job": job_out(db.get(Job, job_id))}


@router.get("/sync")
def sync_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"job": job_out(sync.latest_job(db))}


# -- shows -------------------------------------------------------------------


def _ep_out(ep: Episode, card: Card | None, waiting: set[int], cover: aura.Cover, show: Show) -> dict[str, Any]:
    return {
        "id": ep.id,
        "season": ep.season,
        "number": ep.number,
        "title": ep.title,
        "air_date": iso(ep.air_date),
        "thumb": ep.server_thumb,
        "waiting_title": _held(ep, card, waiting),
        "kometa_overlay": ep.kometa_overlay,
        "status": card.status if card else "none",
        "card_id": card.id if card else None,
        "version_id": card.current_version_id if card else None,
        # "rules" (built-in), "user" (edited), "vision_model" (an AI model chose the spot; older cards only), or None
        "layout_source": getattr(card, "_layout_source", None) if card else None,
        "flags": getattr(card, "_flags", None) or [] if card else [],
        "has_original": ep.original_thumb_asset_id is not None,
        **cover.out(ep, card, show),
    }


def _held(ep: Episode, card: Card | None, waiting: set[int]) -> bool:
    """Waiting for its real title and not laid out yet (one laid out by hand anyway counts as the rest)."""
    return ep.id in waiting and (card is None or card.current_version_id is None)


def _with_sources(rows) -> list[tuple[Episode, Card | None]]:
    out = []
    for ep, card, source, flags in rows:
        if card is not None:
            card._layout_source = source  # transient, for _ep_out
            card._flags = flags
        out.append((ep, card))
    return out


NEW_DAYS = 7  # Library: New this week
NEW_LIMIT = 30  # episodes listed there (the total says how many in all)


@router.get("/shows")
def list_shows(
    library_id: int | None = None,
    q: str | None = Query(default=None, max_length=200),
    strip: int = Query(default=8, ge=0, le=24),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    server = servers.current_server(db)
    if server is None:
        return {
            "shows": [],
            "libraries": [],
            "totals": {"shows": 0, "episodes": 0, "waiting_titles": 0},
            "new_episodes": {"days": NEW_DAYS, "total": 0, "shows": 0, "episodes": []},
        }
    libs = list(
        db.scalars(select(Library).where(Library.server_id == server.id, Library.enabled.is_(True)).order_by(Library.title))
    )
    lib_ids = [lib.id for lib in libs]
    if library_id is not None:
        lib_ids = [i for i in lib_ids if i == library_id]
    stmt = select(Show).where(Show.library_id.in_(lib_ids))
    if q:
        stmt = stmt.where(Show.title.ilike(f"%{q.strip()}%"))
    shows = list(db.scalars(stmt))
    shows.sort(key=lambda s: (s.sort_title or s.title).casefold())

    episodes_by_show: dict[int, list[tuple[Episode, Card | None]]] = defaultdict(list)
    if shows:
        rows = db.execute(
            select(Episode, Card, CardVersion.layout_source, CardVersion.flags)
            .outerjoin(Card, Card.episode_id == Episode.id)
            .outerjoin(CardVersion, CardVersion.id == Card.current_version_id)
            .where(Episode.show_id.in_([s.id for s in shows]))
            .order_by(Episode.show_id, Episode.season, Episode.number)
        )
        for ep, card in _with_sources(rows):
            episodes_by_show[ep.show_id].append((ep, card))
    waiting_set = waiting_among((e.id, e.show_id, e.season, e.title) for eps in episodes_by_show.values() for e, _ in eps)

    cover = aura.Cover(db)
    lib_titles = {lib.id: lib.title for lib in libs}
    to_lay_out = new_episodes.counts_by_show(db, [lib.id for lib in libs])
    # New this week: episodes a sync first found in the last 7 days, newest first.
    since = utcnow() - timedelta(days=NEW_DAYS)
    by_id = {s.id: s for s in shows}
    fresh = sorted(
        ((e, c) for eps in episodes_by_show.values() for e, c in eps if e.first_seen_at and e.first_seen_at >= since),
        key=lambda ec: (ec[0].first_seen_at, -ec[0].show_id, -ec[0].season, -(ec[0].number or 0)),
        reverse=True,
    )
    fresh_out = {
        "days": NEW_DAYS,
        "total": len(fresh),
        "shows": len({e.show_id for e, _ in fresh}),
        "episodes": [
            {
                **_ep_out(e, c, waiting_set, cover, by_id[e.show_id]),
                "show_id": e.show_id, "show_title": by_id[e.show_id].title, "first_seen_at": iso(e.first_seen_at),
            }
            for e, c in fresh[:NEW_LIMIT]
        ],
    }
    out = []
    total_eps = total_waiting = 0
    for s in shows:
        eps = episodes_by_show.get(s.id, [])
        regular = [(e, st) for e, st in eps if e.season > 0]
        seasons = sorted({e.season for e, _ in regular})
        waiting = sum(1 for e, c in eps if _held(e, c, waiting_set))
        status_counts: dict[str, int] = defaultdict(int)
        for _, card in eps:
            status_counts[card.status if card else "none"] += 1
        strip_season = seasons[-1] if seasons else (eps[0][0].season if eps else None)
        strip_eps = [(e, st) for e, st in eps if e.season == strip_season][:strip] if strip_season is not None else []
        total_eps += len(eps)
        total_waiting += waiting
        out.append(
            {
                "id": s.id,
                "title": s.title,
                "year": s.year,
                "poster": s.poster_path,
                "library_id": s.library_id,
                "library_title": lib_titles.get(s.library_id),
                "episode_count": len(eps),
                "season_count": len(seasons),
                "specials": sum(1 for e, _ in eps if e.season == 0),
                "skipped": s.skipped,
                "skipped_seasons": sorted(s.skipped_seasons or []),
                "to_lay_out": to_lay_out.get(s.id, 0),
                "newest_at": iso(max((e.first_seen_at for e, _ in eps if e.first_seen_at), default=None)),
                "waiting_titles": waiting,
                "kometa_overlays": sum(1 for e, _ in eps if e.kometa_overlay),
                "status_counts": dict(status_counts),
                "strip_season": strip_season,
                "strip": [_ep_out(e, st, waiting_set, cover, s) for e, st in strip_eps],
                "coverage": aura.tally(cover, s, eps, lambda e, c: _held(e, c, waiting_set)) if cover.cfg.on else None,
            }
        )
    return {
        "shows": out,
        "libraries": [{"id": lib.id, "title": lib.title} for lib in libs],
        "totals": {"shows": len(out), "episodes": total_eps, "waiting_titles": total_waiting},
        "new_episodes": fresh_out,
        "aura": cover.cfg.on,
    }


@router.get("/shows/{show_id}")
def show_detail(show_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    show = db.get(Show, show_id)
    if show is None:
        raise HTTPException(404, "Show not found")
    rows = db.execute(
        select(Episode, Card, CardVersion.layout_source, CardVersion.flags)
        .outerjoin(Card, Card.episode_id == Episode.id)
        .outerjoin(CardVersion, CardVersion.id == Card.current_version_id)
        .where(Episode.show_id == show.id)
        .order_by(Episode.season, Episode.number)
    )
    pairs = _with_sources(rows)
    waiting = waiting_among((e.id, e.show_id, e.season, e.title) for e, _ in pairs)
    # Where each card is, when cards go to other servers too (one pill per server on the show page)
    others, on_others = links.show_states(db, show, [e for e, _ in pairs])
    cover = aura.Cover(db, [show.id])
    on_main = links.main_states(db, [c for _, c in pairs if c is not None], cover) if others else {}
    seasons: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ep, st in pairs:
        row = _ep_out(ep, st, waiting, cover, show)
        if others:
            row["applied_version_id"] = st.applied_version_id if st else None
            row["main"] = links.main_artist_state(cover, ep, st, show) or (on_main.get(st.id) if st else None)
            row["others"] = on_others.get(ep.id, [])
        seasons[ep.season].append(row)
    ordered = sorted(seasons.items(), key=lambda kv: (kv[0] == 0, kv[0]))  # specials last
    return {
        "show": {
            "id": show.id,
            "title": show.title,
            "year": show.year,
            "poster": show.poster_path,
            "genres": show.genres,
            "tmdb_id": show.tmdb_id,
            "tvdb_id": show.tvdb_id,
            "library_title": show.library.title,
            "skipped": show.skipped,
        },
        "seasons": [{"season": n, "episodes": eps, "skipped": n in (show.skipped_seasons or [])} for n, eps in ordered],
        "placement": placement.show_info(db, show),
        "servers": others,  # the other servers (empty with the main server alone)
        "aura": _show_aura(db, show, cover, pairs),
        # Cards "Restore originals" puts an original back for, on any server (not the ones waiting for a pick)
        "restorable": sum(not cover.to_pick(c.episode, c, show) for c in worker.restorable(db, [c for _, c in pairs if c is not None])),
    }


def _show_aura(db: Session, show: Show, cover: aura.Cover, pairs: list[tuple[Episode, Card | None]]) -> dict[str, Any] | None:
    """The show page's part from AURA. None when AURA is off or has nothing for the show."""
    if not cover.cfg.on or not (show.aura_off or show.aura_sets or any(e.id in cover.rows for e, _ in pairs)):
        return None
    eps = [e for e, _ in pairs]
    cards = sum(1 for e in eps if cover.artist(e, show) is not None)
    return {
        "off": show.aura_off,
        "creator": aura.creator_of(cover, show, eps),
        "sets": len(show.aura_sets or []),
        "suggest_style": cover.cfg.suggest_style and cards > 0,
        "put_back": len(worker.over_artists(db, show)) if show.aura_off else 0,  # what "Use AURA again" can put back
    }


# -- images ------------------------------------------------------------------


@router.get("/plex/image")
def plex_image(
    path: str,
    w: int | None = Query(default=None, ge=16, le=1920),
    h: int | None = Query(default=None, ge=16, le=1920),
    db: Session = Depends(get_db),
) -> Response:
    server = _require_server(db)
    client = servers.client_for(db, server)
    if not client.image_ref_ok(path):
        raise HTTPException(400, "Not an artwork path")
    resp = client.image(path, w, h)
    return Response(
        content=resp.content,
        media_type=resp.content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


# -- history -----------------------------------------------------------------


# Groups for the History filter.
EVENT_KINDS: dict[str, tuple[str, ...]] = {
    "plex": (
        "card_applied", "card_restored", "plex_changed", "plex_taken_over", "card_apply_failed", "card_restore_failed",
        "original_backed_up", "card_auto_approved", "plex_check", "server_kept_theirs", "server_keep_undone",
        "artist_took_over", "artist_kept", "artist_gone", "artist_on_server",
    ),
    "review": (
        "artist_ask", "own_card_picked", "artist_waited", "card_approved", "card_unapproved", "card_edited", "card_version_restored", "show_approved",
        "card_laid_out", "card_failed", "still_deleted", "stills_fetched", "show_skipped", "show_unskipped",
    ),
    "sync": ("sync_started", "sync_finished", "sync_failed"),
}


def _event_query(db: Session, show_id: int | None, kind: str | None):
    stmt = select(Event)
    if kind in EVENT_KINDS:
        stmt = stmt.where(Event.action.in_(EVENT_KINDS[kind]))
    if show_id is not None:
        ep_ids = select(Episode.id).where(Episode.show_id == show_id)
        card_ids = select(Card.id).join(Episode, Episode.id == Card.episode_id).where(Episode.show_id == show_id)
        stmt = stmt.where(
            ((Event.entity_type == "card") & Event.entity_id.in_(card_ids))
            | ((Event.entity_type == "episode") & Event.entity_id.in_(ep_ids))
            | ((Event.entity_type == "show") & (Event.entity_id == show_id))
        )
    return stmt


def _event_rows(db: Session, rows: list[Event]) -> list[dict[str, Any]]:
    """Events with the show and episode they're about (and the card, for a thumbnail)."""
    card_ids = {e.entity_id for e in rows if e.entity_type == "card" and e.entity_id}
    ep_ids = {e.entity_id for e in rows if e.entity_type == "episode" and e.entity_id}
    cards = {c.id: c for c in db.scalars(select(Card).where(Card.id.in_(card_ids)))} if card_ids else {}
    ep_ids |= {c.episode_id for c in cards.values()}
    eps = {e.id: e for e in db.scalars(select(Episode).where(Episode.id.in_(ep_ids)))} if ep_ids else {}
    show_ids = {e.show_id for e in eps.values()} | {e.entity_id for e in rows if e.entity_type == "show" and e.entity_id}
    shows = {s.id: s for s in db.scalars(select(Show).where(Show.id.in_(show_ids)))} if show_ids else {}
    out = []
    for e in rows:
        card = cards.get(e.entity_id) if e.entity_type == "card" else None
        ep = eps.get(card.episode_id) if card else (eps.get(e.entity_id) if e.entity_type == "episode" else None)
        show = shows.get(ep.show_id) if ep else (shows.get(e.entity_id) if e.entity_type == "show" else None)
        out.append(
            {
                "id": e.id,
                "ts": iso(e.ts),
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "action": e.action,
                "details": {k: addresses.hide(v) if isinstance(v, str) else v for k, v in (e.details or {}).items()},
                "show": {"id": show.id, "title": show.title} if show else None,
                "episode": {"id": ep.id, "title": ep.title, "season": ep.season, "number": ep.number} if ep else None,
                "card_id": card.id if card else None,
            }
        )
    return out


@router.get("/events")
def list_events(
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = None,
    show_id: int | None = None,
    kind: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = _event_query(db, show_id, kind).order_by(Event.id.desc()).limit(limit)
    if before_id is not None:
        stmt = stmt.where(Event.id < before_id)
    rows = list(db.scalars(stmt))
    return {"events": _event_rows(db, rows), "next_before_id": rows[-1].id if len(rows) == limit else None}


@router.get("/events.csv")
def events_csv(show_id: int | None = None, kind: str | None = Query(default=None, max_length=20), db: Session = Depends(get_db)):
    """The history as a spreadsheet (newest first, up to 20,000 rows)."""
    import csv
    import io
    import json

    rows = _event_rows(db, list(db.scalars(_event_query(db, show_id, kind).order_by(Event.id.desc()).limit(20000))))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "action", "show", "season", "episode", "episode title", "version", "details"])
    for r in rows:
        ep = r["episode"] or {}
        d = r["details"] or {}
        w.writerow([
            r["ts"], r["action"], (r["show"] or {}).get("title", ""), ep.get("season", ""), ep.get("number", ""),
            ep.get("title", ""), d.get("version", ""), json.dumps(d, ensure_ascii=False),
        ])
    return Response(
        buf.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="frametxt-history.csv"'},
    )
