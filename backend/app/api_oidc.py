"""Settings → Sign-in and security → Single sign-on (OIDC): the sign-in provider's details."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import events, oidc
from .api_auth import confirm_password
from .db import get_db

router = APIRouter(prefix="/api/auth/oidc", max_body_size=64 * 1024)


def _info(db: Session) -> dict[str, Any]:
    p = oidc.saved(db)
    return {
        "saved": p is not None,
        "name": p.name if p else "",
        "issuer": p.issuer if p else "",
        "client_id": p.client_id if p else "",
        "has_secret": oidc.has_secret(db),
        "address": p.address if p else "",
        "return_address": p.return_address if p else "",
        "return_path": oidc.RETURN_PATH,
        "insecure": p is not None and oidc.is_insecure(p.issuer),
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
    if not secret and not oidc.has_secret(db):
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
