"""Settings → Sign-in and security → Single sign-on (OIDC): the sign-in provider's details, linking the
owner's account there, and signing in with it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from threading import BoundedSemaphore
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import auth, events, oidc, oidc_flow
from .api_auth import (
    confirm_password,
    let_in,
    note_refused,
    over_https,
    set_cookie,
    where,
    who_is_here,
)
from .db import get_db, session_scope, write_alone
from .models import User, utcnow

router = APIRouter(prefix="/api/auth/oidc", max_body_size=64 * 1024)

# The only pages the browser is sent on to when it's back from the provider.
SECURITY_PAGE = "/settings/security"
SETUP_PAGE = f"{SECURITY_PAGE}/single-sign-on"


def _info(db: Session) -> dict[str, Any]:
    p = oidc.saved(db)
    identity = oidc_flow.linked(db, p)
    return {
        "saved": p is not None,
        "name": p.name if p else "",
        "issuer": p.issuer if p else "",
        "client_id": p.client_id if p else "",
        "has_secret": oidc.client_secret(db) is not None,
        "address": p.address if p else "",
        "return_address": p.return_address if p else "",
        "return_path": oidc.RETURN_PATH,
        "insecure": p is not None and oidc.is_insecure(p.issuer),
        "linked": {"label": identity.label, "since": auth.iso(identity.linked_at)} if identity else None,
    }


@router.get("")
def read(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _info(db)


class Details(BaseModel):
    password: str = Field(max_length=1000)
    name: str = Field(max_length=200)
    issuer: str = Field(max_length=500)
    client_id: str = Field(max_length=500)
    client_secret: str = Field(default="", max_length=1000)
    address: str = Field(max_length=500)


@router.put("")
def save(body: Details, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    name, client_id, secret = body.name.strip(), body.client_id.strip(), body.client_secret.strip()
    if not name or not client_id:
        raise HTTPException(422, "Fill in the name on the button and the client ID.")
    try:
        provider = oidc.Provider(name, oidc.check_issuer(body.issuer), client_id, oidc.clean_address(body.address))
    except oidc.BadDetails as exc:
        raise HTTPException(422, str(exc)) from exc
    user = confirm_password(request, db, body.password)
    if not secret and oidc.client_secret(db) is None:
        raise HTTPException(422, "Fill in the client secret.")
    before = oidc.saved(db)
    if before is not None and not before.same_app(provider):
        _end_link(request, db, user, before)  # who it is at one provider says nothing about another
    oidc.save(db, provider, secret or None)  # empty keeps the saved one
    events.log(db, "user", "single_sign_on_saved", user.id, name=provider.name, issuer=provider.issuer)
    db.commit()
    return _info(db)


def _end_link(request: Request, db: Session, user: User, provider: oidc.Provider) -> None:
    """Ends the link, if there is one, and signs out the browsers that came in with it, except this one. Without a
    link there can still be one: the browser that ended the last link stayed signed in."""
    unlinked = oidc_flow.unlink(db, user.id)
    n = auth.end_other_sessions(db, user.id, request.state.visitor.session_id, signed_in_with="provider")
    if unlinked or n:
        events.log(db, "user", "single_sign_on_unlinked", user.id, name=provider.name, issuer=provider.issuer, signed_out=n)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=1000)


@router.post("/disconnect")
def disconnect(body: PasswordOnly, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ends the link and forgets the provider's details."""
    user = confirm_password(request, db, body.password)
    provider = oidc.saved(db)
    if provider is None:
        raise HTTPException(409, "There's no provider to disconnect.")
    _end_link(request, db, user, provider)
    oidc.forget(db)
    events.log(db, "user", "single_sign_on_disconnected", user.id, name=provider.name, issuer=provider.issuer)
    db.commit()
    return _info(db)


class TestBody(BaseModel):
    issuer: str = Field(max_length=500)


@router.post("/test")
def test(body: TestBody) -> dict[str, Any]:
    """Whether the provider answers at this issuer address. Changes nothing, and never touches the database."""
    try:
        issuer = oidc.check_issuer(body.issuer)
        oidc.discover(issuer)
    except oidc.BadDetails as exc:
        raise HTTPException(422, str(exc)) from exc
    except oidc.ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"host": oidc.host_of(issuer), "insecure": oidc.is_insecure(issuer)}


def _send_there(request: Request, response: Response, url: str, browser: str) -> dict[str, str]:
    response.set_cookie(
        oidc_flow.COOKIE, browser, max_age=int(oidc_flow.LIFETIME.total_seconds()), httponly=True, samesite="lax",
        secure=over_https(request), path=oidc.RETURN_PATH,
    )
    return {"url": url}


@router.post("/link")
def start_linking(body: PasswordOnly, request: Request, response: Response) -> dict[str, str]:
    """Where to send the owner's browser to sign in at the saved provider. `come_back` finishes it."""
    started_at = utcnow()
    with session_scope() as db:
        user = confirm_password(request, db, body.password)
        provider = oidc.saved(db)
        if provider is None or oidc.client_secret(db) is None:
            raise HTTPException(409, "Save your provider's details first, with the client secret.")
    try:
        endpoints = oidc.discover(provider.issuer)
    except oidc.ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    with session_scope() as db:
        url, browser = oidc_flow.start(db, provider, endpoints, started_at, user_id=user.id)
    return _send_there(request, response, url, browser)


# Anyone can start a sign-in, and each waits for the provider: a few at a time, so they can't take every thread.
# Coming back has its own places, so pressing the button a lot can't hold up someone who's already been there.
_STARTING = BoundedSemaphore(4)
_RETURNING = BoundedSemaphore(4)


def _turned_away(request: Request, message: str, why: str, code: oidc.Problem) -> oidc.ProviderError:
    """For what strangers can cause as often as they like: in the log once per address, not once per try."""
    return oidc.ProviderError(message, why, code, logged=auth.note_blocked(where(request).ip, code))


@contextmanager
def _one_of_a_few(request: Request, places: BoundedSemaphore) -> Iterator[None]:
    if not places.acquire(blocking=False):
        raise _turned_away(request, "Too many sign-ins at once.", "each one waits for the provider", "busy")
    try:
        yield
    finally:
        places.release()


class StartBody(BaseModel):
    remember: bool = True


@router.post("/start", response_model=None)
def start_signing_in(body: StartBody, request: Request, response: Response) -> dict[str, str] | JSONResponse:
    """Where to send a browser that wants to sign in. Open to everyone, so a problem is only a short code, like the
    ones `come_back` sends: the details name the provider's address."""
    with session_scope() as db:
        provider = oidc.saved(db)
        if provider is None or oidc_flow.linked(db, provider) is None:
            raise HTTPException(409, "There's no provider to sign in with.")
    try:
        if not auth.may_start(where(request).ip):
            raise _turned_away(request, "Too many sign-ins from one address.", f"more than {auth.STARTS}", "busy")
        with _one_of_a_few(request, _STARTING):
            endpoints = oidc.discover(provider.issuer)
    except oidc.ProviderError as exc:
        return JSONResponse(status_code=502, content={"detail": "Signing in with the provider didn't work.", "kind": exc.code})
    with session_scope() as db:
        url, browser = oidc_flow.start(db, provider, endpoints, utcnow(), persistent=body.remember)
    return _send_there(request, response, url, browser)


@router.get("/callback")
def come_back(request: Request, state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    """The provider sends the browser here. Open without signing in, so everything it brings is checked, and it only
    ever goes on to a page of FrameTxt; a problem goes along as a short code, never in the provider's words."""
    token, persistent, busy = None, False, False
    signing_in = oidc_flow.is_signing_in(state)
    try:
        # The place comes before the attempt is used up, so someone turned away can try again.
        with _one_of_a_few(request, _RETURNING) if signing_in else nullcontext():
            attempt, provider, secret = _take_attempt(request, state, error)
            identity = oidc_flow.identify(provider, secret, attempt, code)
        if attempt.user_id is None:
            token, persistent = _sign_in(request, provider, identity, attempt), attempt.persistent
            page = "/"
        else:
            _link(request, provider, identity, attempt)
            page = SECURITY_PAGE
    except oidc.ProviderError as exc:
        page = f"/?sign-in={exc.code}" if signing_in else f"{SETUP_PAGE}?problem={exc.code}"
        busy = exc.code == "busy"
    response = RedirectResponse(page, status_code=303, headers={"Cache-Control": "no-store"})
    if not busy:  # else the attempt is still good
        response.delete_cookie(oidc_flow.COOKIE, path=oidc.RETURN_PATH)
    if token is not None:
        set_cookie(request, response, token, persistent)
    return response


def _is_the_owner(request: Request, db: Session, attempt: oidc_flow.Attempt) -> bool:
    """Whether this browser still belongs to the owner whose password was checked when the attempt started."""
    who = who_is_here(request, db)
    return who is not None and who.user_id == attempt.user_id and oidc_flow.still_allowed(db, attempt)


def _not_the_owner() -> oidc.ProviderError:
    return oidc.ProviderError("The account wasn't linked.", "the owner who started it was signed out, or the password changed", "signed_out")


def _take_attempt(request: Request, state: str, error: str) -> tuple[oidc_flow.Attempt, oidc.Provider, str]:
    """The attempt this browser is back from, used up now, once it's worth asking the provider who signed in."""
    with session_scope() as db:
        attempt = oidc_flow.take(db, state, request.cookies.get(oidc_flow.COOKIE, ""))
        provider, secret = oidc.saved(db), oidc.client_secret(db)
        allowed = attempt is not None and (attempt.user_id is None or _is_the_owner(request, db, attempt))
    if attempt is None or provider is None:
        raise _turned_away(request, "That sign-in can't be finished.", "too late, already used, or started in another browser", "expired")
    if error:
        cancelled = error == "access_denied"
        raise oidc.ProviderError("The provider didn't sign anyone in.", "cancelled or refused there" if cancelled else "it reported an error",
                                 "cancelled" if cancelled else "provider")
    if not allowed:
        raise _not_the_owner()
    if secret is None:
        raise oidc.ProviderError("The provider can't be asked who signed in.", "no client secret that can be read", "secret")
    return attempt, provider, secret


def _check_unchanged(db: Session, provider: oidc.Provider) -> None:
    """The provider may have taken a while to answer: its details can't have changed since it was asked."""
    now = oidc.saved(db)
    if now is None or not now.same_app(provider):
        raise oidc.ProviderError("That sign-in can't be finished.", "the provider's details changed meanwhile", "expired")


def _link(request: Request, provider: oidc.Provider, identity: oidc_flow.Identity, attempt: oidc_flow.Attempt) -> None:
    with session_scope() as db:
        write_alone(db)
        _check_unchanged(db, provider)
        if not _is_the_owner(request, db, attempt):
            raise _not_the_owner()
        oidc_flow.link(db, attempt.user_id, identity)
        events.log(db, "user", "single_sign_on_linked", attempt.user_id, name=provider.name, issuer=provider.issuer)


def _sign_in(request: Request, provider: oidc.Provider, identity: oidc_flow.Identity, attempt: oidc_flow.Attempt) -> str:
    """A session for the owner, if it's their linked identity that signed in: the value for its cookie."""
    with session_scope() as db:
        write_alone(db)  # or the link could end between looking at it and starting the session
        _check_unchanged(db, provider)
        linked = oidc_flow.linked(db, provider)
        if linked is None:
            raise oidc.ProviderError("That sign-in can't be finished.", "no account is linked any more", "expired")
        if linked.subject == identity.subject:
            user = db.get(User, linked.user_id)
            return let_in(request, db, user, persistent=attempt.persistent, signed_in_with="provider",
                          provider_name=provider.name)
        note_refused(request, db, identity.label, provider.name)
    raise oidc.ProviderError("Another account was refused.", "it isn't the linked one", "refused")
