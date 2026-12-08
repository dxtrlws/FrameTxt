"""Signing in: make the owner account, sign in and out, change the password, signed-in
browsers, and "Skip sign-in at home"."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth, events, settings_store
from .db import get_db
from .models import AuthSession, User, utcnow

router = APIRouter(prefix="/api/auth")


def _where(request: Request) -> auth.Where:
    return auth.where(request.client.host if request.client else None, request.headers)


def _set_cookie(request: Request, response: Response, token: str, persistent: bool) -> None:
    response.set_cookie(
        auth.COOKIE,
        token,
        max_age=int(auth.LONG.total_seconds()) if persistent else None,
        httponly=True,
        samesite="lax",
        secure=auth.is_https(request.url.scheme, request.client.host if request.client else None, request.headers),
        path="/",
    )


def _visitor(request: Request) -> auth.Visitor:
    who = getattr(request.state, "visitor", None)
    if who is None:
        raise HTTPException(401, "Sign in first.")
    return who


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = auth.owner(db)
    who = auth.identify(db, request.cookies.get(auth.COOKIE), _where(request)) if user else None
    return {
        "setup_needed": user is None,
        "signed_in": who is not None,
        "username": who.username if who else None,
        "at_home": who is not None and who.session_id is None,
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
    spot = _where(request)
    token, _ = auth.start_session(db, user, persistent=body.remember, user_agent=request.headers.get("user-agent"), ip=spot.ip)
    events.log(db, "user", "account_created", user.id, username=username, ip=spot.ip)
    db.commit()
    _set_cookie(request, response, token, body.remember)
    return {"username": user.username}


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    spot = _where(request)
    _, nets = auth.home_settings(db)
    wait = auth.wait_seconds(spot.ip, body.username, at_home=auth.is_home(nets, spot))
    if wait:
        raise HTTPException(429, f"Too many wrong tries. Wait {wait} seconds and try again.", headers={"Retry-After": str(wait)})
    user = auth.check_login(db, body.username, body.password)
    if user is None:
        auth.record_failure(spot.ip, body.username)
        events.log(db, "user", "sign_in_failed", None, username=body.username.strip()[:64], ip=spot.ip)
        db.commit()
        raise HTTPException(401, "Wrong username or password.")
    auth.clear_failures(spot.ip, body.username)
    auth.clean_expired(db)
    token, _ = auth.start_session(db, user, persistent=body.remember, user_agent=request.headers.get("user-agent"), ip=spot.ip)
    events.log(db, "user", "signed_in", user.id, ip=spot.ip, browser=auth.describe_agent(request.headers.get("user-agent")))
    db.commit()
    _set_cookie(request, response, token, body.remember)
    return {"username": user.username}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, bool]:
    auth.end_session(db, request.cookies.get(auth.COOKIE))
    db.commit()
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


class PasswordBody(BaseModel):
    current: str = Field(max_length=1000)
    new: str = Field(max_length=1000)


@router.post("/password")
def change_password(body: PasswordBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Change the password; every other browser is signed out."""
    who = _visitor(request)
    user = db.get(User, who.user_id)
    spot = _where(request)
    _, nets = auth.home_settings(db)
    wait = auth.wait_seconds(spot.ip, user.username, at_home=auth.is_home(nets, spot))
    if wait:
        raise HTTPException(429, f"Too many wrong tries. Wait {wait} seconds and try again.")
    if not auth.verify_password(user.password_hash, body.current):
        auth.record_failure(spot.ip, user.username)
        raise HTTPException(403, "Your current password isn't right.")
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
                "ip": s.ip,
                "created_at": auth.iso(s.created_at),
                "last_seen_at": auth.iso(s.last_seen_at),
                "current": s.id == who.session_id,
            }
            for s in rows
        ],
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


@router.post("/sessions/sign-out-others")
def sign_out_others(request: Request, db: Session = Depends(get_db)) -> dict[str, int]:
    who = _visitor(request)
    n = auth.end_other_sessions(db, who.user_id, who.session_id)
    events.log(db, "user", "signed_out_others", who.user_id, count=n)
    db.commit()
    return {"signed_out": n}


def _home_info(request: Request, db: Session) -> dict[str, Any]:
    on, nets = auth.home_settings(db)
    spot = _where(request)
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
    """100.64.0.0/10 (used by Tailscale and some ISPs) isn't "private" to Python, but is local."""
    import ipaddress

    cgnat = ipaddress.ip_network("100.64.0.0/10")
    return net.version == 4 and net.subnet_of(cgnat)


class HomeBody(BaseModel):
    skip_at_home: bool
    home_networks: list[str] = Field(default_factory=list, max_length=32)


@router.put("/home")
def save_home(body: HomeBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    who = _visitor(request)
    try:
        nets = auth.parse_networks(body.home_networks)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.skip_at_home and not nets:
        raise HTTPException(422, "Add at least one home network.")
    if any(n.prefixlen == 0 for n in nets):
        raise HTTPException(422, "That would count the whole internet as home.")
    if any(not (n.is_private or _shared(n)) for n in nets):
        raise HTTPException(422, "Home networks must be private addresses (like 192.168.x.x), not public ones.")
    settings_store.put(db, auth.SKIP_AT_HOME_KEY, "1" if body.skip_at_home else "0")
    settings_store.put(db, auth.HOME_NETWORKS_KEY, ",".join(str(n) for n in nets) or ",".join(auth.DEFAULT_HOME))
    events.log(db, "user", "home_sign_in_changed", who.user_id, skip_at_home=body.skip_at_home, networks=[str(n) for n in nets])
    db.commit()
    return _home_info(request, db)
