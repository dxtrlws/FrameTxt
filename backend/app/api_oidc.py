"""Settings → Sign-in and security → Single sign-on (OIDC): the sign-in provider's details, and linking the
owner's account there."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import auth, events, oidc, oidc_flow
from .api_auth import confirm_password, over_https, who_is_here
from .db import get_db, session_scope
from .models import utcnow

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
    oidc.save(db, provider, secret or None)  # empty keeps the saved one
    events.log(db, "user", "single_sign_on_saved", user.id, name=provider.name, issuer=provider.issuer)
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


class LinkBody(BaseModel):
    password: str = Field(max_length=1000)


@router.post("/link")
def start_linking(body: LinkBody, request: Request, response: Response) -> dict[str, str]:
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
        url, browser = oidc_flow.start(db, provider, endpoints, user.id, started_at)
    response.set_cookie(
        oidc_flow.COOKIE, browser, max_age=int(oidc_flow.LIFETIME.total_seconds()), httponly=True, samesite="lax",
        secure=over_https(request), path=oidc.RETURN_PATH,
    )
    return {"url": url}


@router.get("/callback")
def come_back(request: Request, state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    """The provider sends the browser here. Open without signing in, so everything it brings is checked, and it only
    ever goes on to a page of FrameTxt; a problem goes along as a short code, never in the provider's words."""
    try:
        _finish_linking(request, state, code, error)
        page = SECURITY_PAGE
    except oidc.ProviderError as exc:
        page = f"{SETUP_PAGE}?problem={exc.code}"
    response = RedirectResponse(page, status_code=303, headers={"Cache-Control": "no-store"})
    response.delete_cookie(oidc_flow.COOKIE, path=oidc.RETURN_PATH)
    return response


def _is_the_owner(request: Request, db: Session, attempt: oidc_flow.Attempt) -> bool:
    """Whether this browser still belongs to the owner whose password was checked when the attempt started."""
    who = who_is_here(request, db)
    return who is not None and who.user_id == attempt.user_id and oidc_flow.still_allowed(db, attempt)


def _not_the_owner() -> oidc.ProviderError:
    return oidc.ProviderError("The account wasn't linked.", "the owner who started it was signed out, or the password changed", "signed_out")


def _finish_linking(request: Request, state: str, code: str, error: str) -> None:
    with session_scope() as db:
        attempt = oidc_flow.take(db, state, request.cookies.get(oidc_flow.COOKIE, ""))
        provider, secret = oidc.saved(db), oidc.client_secret(db)
        allowed = attempt is not None and _is_the_owner(request, db, attempt)
    if attempt is None or provider is None:
        raise oidc.ProviderError("That sign-in can't be finished.", "too late, already used, or started in another browser", "expired")
    if error:
        cancelled = error == "access_denied"
        raise oidc.ProviderError("The provider didn't sign anyone in.", "cancelled or refused there" if cancelled else "it reported an error",
                                 "cancelled" if cancelled else "provider")
    if not allowed:
        raise _not_the_owner()
    if secret is None:
        raise oidc.ProviderError("The account wasn't linked.", "no client secret that can be read", "secret")
    identity = oidc_flow.identify(provider, secret, attempt, code)
    with session_scope() as db:
        now = oidc.saved(db)
        if now is None or (now.issuer, now.client_id) != (provider.issuer, provider.client_id):
            raise oidc.ProviderError("The account wasn't linked.", "the provider's details changed meanwhile", "expired")
        if not _is_the_owner(request, db, attempt):  # the provider may have taken a while to answer
            raise _not_the_owner()
        oidc_flow.link(db, attempt.user_id, identity)
        events.log(db, "user", "single_sign_on_linked", attempt.user_id, name=provider.name, issuer=provider.issuer)
