"""Signing in: make the owner account, sign in and out, change the password, signed-in
browsers, and "Skip sign-in at home"."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth, events, notify, oidc, oidc_flow, settings_store
from .db import get_db
from .models import AuthSession, Event, User, utcnow

router = APIRouter(prefix="/api/auth", max_body_size=64 * 1024)  # signed out: a username and a password


def where(request: Request) -> auth.Where:
    return auth.where(request.client.host if request.client else None, request.headers)


def set_cookie(request: Request, response: Response, token: str, persistent: bool) -> None:
    response.set_cookie(
        auth.COOKIE,
        token,
        max_age=int(auth.LONG.total_seconds()) if persistent else None,
        httponly=True,
        samesite="lax",
        secure=over_https(request),
        path="/",
    )


def over_https(request: Request) -> bool:
    return auth.is_https(request.url.scheme, request.client.host if request.client else None, request.headers)


def who_is_here(request: Request, db: Session) -> auth.Visitor | None:
    """Who's signed in. A route behind `main.guard` has it in `request.state.visitor` already; an open one asks here."""
    return auth.identify(db, request.cookies.get(auth.COOKIE), where(request))


def _visitor(request: Request) -> auth.Visitor:
    who = getattr(request.state, "visitor", None)
    if who is None:
        raise HTTPException(401, "Sign in first.")
    return who


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = auth.owner(db)
    who = who_is_here(request, db) if user else None
    provider = oidc.saved(db)
    linked = oidc_flow.linked(db, provider) is not None
    return {
        "setup_needed": user is None,
        "signed_in": who is not None,
        "username": who.username if who else None,
        "at_home": who is not None and who.session_id is None,
        # For the sign-in page's button. Anyone can read this, so nothing else about the provider.
        "provider": {"name": provider.name, "address": provider.address} if linked else None,
    }


class Credentials(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=1000)
    remember: bool = True


@router.post("/setup")
def setup(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Make the owner account. Only works while there's no account yet."""
    if auth.owner(db) is not None:
        raise HTTPException(409, "FrameTxt already has an account. Sign in instead.")
    username = body.username.strip()
    problem = auth.username_problem(username) or auth.password_problem(body.password, username)
    if problem:
        raise HTTPException(422, problem)
    user = User(username=username, password_hash=auth.hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "FrameTxt already has an account. Sign in instead.") from exc
    spot = where(request)
    token, _ = auth.start_session(db, user, persistent=body.remember, user_agent=request.headers.get("user-agent"), ip=spot.ip)
    events.log(db, "user", "account_created", user.id, username=username, ip=spot.ip)
    db.commit()
    set_cookie(request, response, token, body.remember)
    return {"username": user.username}


def let_in(request: Request, db: Session, user: User, *, persistent: bool, signed_in_with: auth.SignedInWith,
           provider_name: str | None = None) -> str:
    """Start (and commit) a session for the owner, however they proved who they are: the value for `set_cookie`.
    The provider's name is kept as it is now: it can be renamed or disconnected later."""
    spot, agent = where(request), request.headers.get("user-agent")
    auth.clean_expired(db)
    confirmed = not auth.needs_confirming(db, user.id, spot, agent)
    token, _ = auth.start_session(db, user, persistent=persistent, user_agent=agent, ip=spot.ip, confirmed=confirmed,
                                  signed_in_with=signed_in_with, provider_name=provider_name)
    events.log(db, "user", "signed_in", user.id, ip=spot.ip, browser=auth.describe_agent(agent), new=not confirmed,
               signed_in_with=signed_in_with, provider=provider_name)
    db.commit()
    if not confirmed:
        notify.send("new_browser", "Was this you?",
                    f"{auth.describe_agent(agent)} signed in from {spot.ip}, outside your home network.",
                    page="/settings/security", link_label="Open Sign-in and security", tone="warning")
    return token


def note_refused(request: Request, db: Session, identity: oidc_flow.Identity, provider_name: str) -> None:
    """Someone signed in at the provider with an account that isn't the owner's. The label is only what it's called
    there, so a digest of its ID tells two that look the same apart."""
    events.log(db, "user", "sign_in_refused", None, username=(identity.label or "")[:64], ip=where(request).ip,
               browser=auth.describe_agent(request.headers.get("user-agent")), provider=provider_name,
               account=auth.digest(identity.subject)[:12])


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    spot = where(request)
    agent = request.headers.get("user-agent")
    wait = auth.wait_seconds(spot.ip, body.username, own_tries_only=auth.trusted_home(db, spot))
    if wait:
        if auth.note_blocked(spot.ip):
            events.log(db, "user", "sign_in_blocked", None, username=body.username.strip()[:64], ip=spot.ip,
                       browser=auth.describe_agent(agent))
            db.commit()
        raise HTTPException(429, f"Too many wrong tries. Wait {wait} seconds and try again.", headers={"Retry-After": str(wait)})
    user = auth.check_login(db, body.username, body.password)
    if user is None:
        auth.record_failure(spot.ip, body.username)
        events.log(db, "user", "sign_in_failed", None, username=body.username.strip()[:64], ip=spot.ip,
                   browser=auth.describe_agent(agent))
        db.commit()
        raise HTTPException(401, "Wrong username or password.")
    auth.clear_failures(spot.ip, body.username)
    token = let_in(request, db, user, persistent=body.remember, signed_in_with="password")
    set_cookie(request, response, token, body.remember)
    return {"username": user.username}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, bool]:
    auth.end_session(db, request.cookies.get(auth.COOKIE))
    db.commit()
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


def confirm_password(request: Request, db: Session, password: str) -> User:
    """The owner, once they typed their password again: for changes to how people sign in, and what replaces the
    whole database or shows the keys. Someone let in by "Skip sign-in at home" has to know it too. Wrong ones count
    as guesses, like on the sign-in page; but someone else's never hold back a browser that's signed in, or a guest could
    keep the owner from shutting them out. Nobody else writes from then on (`auth.still_holds`), so commit soon."""
    who = _visitor(request)
    user = db.get(User, who.user_id)
    spot = where(request)
    wait = auth.wait_seconds(spot.ip, user.username, own_tries_only=who.session_id is not None or auth.trusted_home(db, spot))
    if wait:
        raise HTTPException(429, f"Too many wrong tries. Wait {wait} seconds and try again.")
    if not auth.verify_password(user.password_hash, password) or not auth.still_holds(db, user):
        auth.record_failure(spot.ip, user.username)
        raise HTTPException(403, "Your current password isn't right.")
    return user


class WithPassword(BaseModel):
    password: str = Field(max_length=1000)


class PasswordBody(BaseModel):
    current: str = Field(max_length=1000)
    new: str = Field(max_length=1000)


@router.post("/password")
def change_password(body: PasswordBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Change the password; every other browser is signed out."""
    who = _visitor(request)
    user = confirm_password(request, db, body.current)
    spot = where(request)
    problem = auth.password_problem(body.new, user.username)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = auth.hash_password(body.new)
    user.password_changed_at = utcnow()
    others = auth.end_other_sessions(db, user.id, who.session_id)
    events.log(db, "user", "password_changed", user.id, ip=spot.ip, signed_out=others)
    db.commit()
    return {"signed_out": others}


@router.get("/account")
def account(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    who = _visitor(request)
    user = db.get(User, who.user_id)
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at > utcnow()).order_by(AuthSession.last_seen_at.desc()))
    return {
        "username": user.username,
        "password_changed_at": auth.iso(user.password_changed_at),
        "sessions": [
            {
                "id": s.id,
                "browser": auth.describe_agent(s.user_agent),
                "device": auth.device_kind(s.user_agent),
                "ip": s.ip,
                "home": auth.at_home(db, s.ip),
                "created_at": auth.iso(s.created_at),
                "last_seen_at": auth.iso(s.last_seen_at),
                "expires_at": auth.iso(s.expires_at),
                "persistent": s.persistent,
                "signed_in_with": s.signed_in_with,
                "provider": s.provider_name,
                "current": s.id == who.session_id,
                # "New" until confirmed; a browser can't vouch for itself, so it's never "New" to itself
                "new": not s.confirmed and s.id != who.session_id,
            }
            for s in rows
        ],
        "keep_days": auth.LONG.days,
        "idle_hours": int(auth.SHORT.total_seconds() // 3600),
    }


@router.delete("/sessions/{session_id}")
def sign_out_session(session_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, bool]:
    who = _visitor(request)
    row = db.get(AuthSession, session_id)
    if row is None or row.user_id != who.user_id:
        raise HTTPException(404, "That browser isn't signed in.")
    db.delete(row)
    events.log(db, "user", "signed_out_browser", who.user_id, browser=auth.describe_agent(row.user_agent), ip=row.ip)
    db.commit()
    return {"ok": True}


@router.post("/sessions/{session_id}/confirm")
def confirm_session(session_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, bool]:
    """ "Yes, it was me" for a browser that signed in from outside the home network."""
    who = _visitor(request)
    row = db.get(AuthSession, session_id)
    if row is None or row.user_id != who.user_id:
        raise HTTPException(404, "That browser isn't signed in.")
    if row.id == who.session_id:
        raise HTTPException(403, "Say it was you from another browser, or from your home network.")
    row.confirmed = True
    events.log(db, "user", "confirmed_browser", who.user_id, browser=auth.describe_agent(row.user_agent), ip=row.ip)
    db.commit()
    return {"ok": True}


SIGN_IN_KINDS = {"signed_in": "signed_in", "sign_in_failed": "wrong_password", "sign_in_blocked": "made_to_wait",
                 "account_created": "account_created"}
REFUSED_KINDS = {"sign_in_refused": "refused"}
RUNS = ("wrong_password", "refused")  # several in a row are one line
RECENT_DAYS = 30


def _recent(db: Session, kinds: dict[str, str], lines: int) -> list[tuple[Event, int]]:
    """The newest events of these kinds, one per line, and how many tries each line stands for."""
    found = db.scalars(
        select(Event)
        .where(Event.entity_type == "user", Event.action.in_(kinds), Event.ts >= utcnow() - timedelta(days=RECENT_DAYS))
        .order_by(Event.ts.desc(), Event.id.desc())
        .limit(500)
    )
    out: list[tuple[Event, int]] = []
    last_run = None
    for e in found:
        d = e.details or {}
        who = d.get("account") or str(d.get("username") or "").lower()
        run = (e.action, d.get("ip"), who, d.get("provider")) if kinds[e.action] in RUNS else None
        if run and run == last_run:
            out[-1] = (out[-1][0], out[-1][1] + 1)
            continue
        if len(out) >= lines:
            break
        last_run = run
        out.append((e, 1))
    return out


@router.get("/sign-ins")
def recent_sign_ins(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The last 30 days of sign-ins, wrong passwords and refused accounts (a run of the same from one address is
    one line), and addresses made to wait, newest first."""
    owner = _visitor(request).username.lower()
    # Anyone with an account at the provider can be refused as often as they like: those have lines of their own, so
    # they can't push the rest out or split a run of wrong passwords.
    lines = _recent(db, SIGN_IN_KINDS, 50) + _recent(db, REFUSED_KINDS, 20)
    rows: list[dict[str, Any]] = []
    for e, tries in sorted(lines, key=lambda line: (line[0].ts, line[0].id), reverse=True):
        d = e.details or {}
        name = str(d.get("username") or "")
        refused = e.action in REFUSED_KINDS
        rows.append({
            "at": auth.iso(e.ts),
            "kind": (SIGN_IN_KINDS | REFUSED_KINDS)[e.action],
            "tries": tries,
            "browser": d.get("browser"),
            "ip": d.get("ip"),
            "home": auth.at_home(db, d.get("ip")),
            # The name tried, when it isn't the owner's (a guesser trying "admin"); a refused account's always
            "username": name if name and (refused or name.lower() != owner) else None,
            "signed_in_with": d.get("signed_in_with"),  # only on `signed_in`; None from before single sign-on
            "provider": d.get("provider"),  # what it was called then
        })
    return {"days": RECENT_DAYS, "sign_ins": rows}


@router.post("/sessions/sign-out-others")
def sign_out_others(request: Request, db: Session = Depends(get_db)) -> dict[str, int]:
    who = _visitor(request)
    n = auth.end_other_sessions(db, who.user_id, who.session_id)
    events.log(db, "user", "signed_out_others", who.user_id, count=n)
    db.commit()
    return {"signed_out": n}


def _home_info(request: Request, db: Session) -> dict[str, Any]:
    on, nets = auth.home_settings(db)
    spot = where(request)
    return {
        "skip_at_home": on,
        "home_networks": nets,
        "default_networks": list(auth.DEFAULT_HOME),
        "this_ip": spot.ip,
        "this_is_home": auth.is_home(nets, spot),
        "via_untrusted_proxy": spot.via_untrusted_proxy,
    }


@router.get("/home")
def home(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    _visitor(request)
    return _home_info(request, db)


def _shared(net) -> bool:
    return net.version == 4 and net.subnet_of(auth.SHARED)


class HomeBody(WithPassword):
    """What's left out stays as it is: a page left open may not know the newest."""
    skip_at_home: bool | None = None
    home_networks: list[str] | None = Field(default=None, max_length=32)  # [] while it's off: the defaults


@router.put("/home")
def save_home(body: HomeBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Who gets in without signing in, so any change asks for the password, turning it off included."""
    try:
        nets = auth.parse_networks(body.home_networks or [])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    skip = auth.home_settings(db)[0] if body.skip_at_home is None else body.skip_at_home
    if skip and body.home_networks is not None and not nets:
        raise HTTPException(422, "Add at least one home network.")
    if any(n.prefixlen == 0 for n in nets):
        raise HTTPException(422, "That would count the whole internet as home.")
    if any(not (n.is_private or _shared(n)) for n in nets):
        raise HTTPException(422, "Home networks must be private addresses (like 192.168.x.x), not public ones.")
    user = confirm_password(request, db, body.password)
    if body.skip_at_home is not None:
        settings_store.put(db, auth.SKIP_AT_HOME_KEY, "1" if body.skip_at_home else "0")
    if body.home_networks is not None:
        settings_store.put(db, auth.HOME_NETWORKS_KEY, ",".join(str(n) for n in nets) or ",".join(auth.DEFAULT_HOME))
    on, networks = auth.home_settings(db)
    events.log(db, "user", "home_sign_in_changed", user.id, skip_at_home=on, networks=networks)
    db.commit()
    return _home_info(request, db)
