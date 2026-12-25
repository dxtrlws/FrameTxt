"""Single sign-on: sending a browser to the sign-in provider, and checking who comes back. It's the same trip for
linking the owner's account and for signing in.

The authorization code flow with PKCE, a state and a nonce. Each attempt is a row that works once, for ten minutes,
in the browser that started it (a cookie). FrameTxt then swaps the code for an ID token itself, checks the token's
signature with the provider's public keys (joserfc), and every claim that matters here."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import time
from urllib.parse import quote_plus, urlencode

from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import ECKey, KeySet, OKPKey, RSAKey, import_key
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import oidc
from .auth import digest
from .models import LinkedIdentity, SignInAttempt, User, utcnow
from .oidc import Endpoints, Provider, ProviderError

COOKIE = "frametxt_sign_in"  # which browser an attempt belongs to
LIFETIME = timedelta(minutes=10)
MAX_WAITING = 500  # sign-ins under way at once; anyone can start one, so the oldest make room
# Public-key signatures only: "none" is no signature, and with HS256 anyone who has the client secret could sign.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA", "Ed25519")
SIGNING_IN = "in."  # how the state of a sign-in starts
LEEWAY = 60  # seconds the provider's clock may differ
# The errors a token endpoint can give (RFC 6749, 5.2). Anything else isn't repeated, not even in the log.
TOKEN_ERRORS = ("invalid_request", "invalid_client", "invalid_grant", "unauthorized_client", "unsupported_grant_type", "invalid_scope")


@dataclass(frozen=True)
class Attempt:
    user_id: int | None  # whose account to link; None: signing in
    persistent: bool
    started_at: datetime
    nonce: str
    verifier: str


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    label: str | None


# -- going there ----------------------------------------------------------------------


def start(db: Session, provider: Provider, endpoints: Endpoints, started_at: datetime, *,
          user_id: int | None = None, persistent: bool = False) -> tuple[str, str]:
    """A new attempt: the provider's address to send the browser to, and the value for its cookie. With `user_id` it
    links that owner's account, and `started_at` is from before their password was checked (see `still_allowed`)."""
    state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    if user_id is None:
        state = SIGNING_IN + state
    db.execute(delete(SignInAttempt).where(SignInAttempt.expires_at <= utcnow()))
    db.add(SignInAttempt(
        user_id=user_id, persistent=persistent, state_hash=digest(state), browser_hash=digest(browser), nonce=nonce, verifier=verifier,
        expires_at=started_at + LIFETIME,
    ))
    db.flush()
    signing_in = SignInAttempt.user_id.is_(None)
    newest = select(SignInAttempt.id).where(signing_in).order_by(SignInAttempt.id.desc()).limit(MAX_WAITING)
    db.execute(delete(SignInAttempt).where(signing_in, SignInAttempt.id.not_in(newest)))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({
        "response_type": "code", "client_id": provider.client_id, "redirect_uri": provider.return_address,
        "scope": "openid profile email", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{endpoints.authorize}{'&' if '?' in endpoints.authorize else '?'}{query}", browser


# -- coming back ----------------------------------------------------------------------


def take(db: Session, state: str, browser: str) -> Attempt | None:
    """The attempt this browser started, used up from now on; None when there's none, or it took too long.
    Commit before asking the provider anything, so the same address opened twice can't finish twice."""
    row = db.execute(
        delete(SignInAttempt)
        .where(SignInAttempt.state_hash == digest(state), SignInAttempt.browser_hash == digest(browser))
        .returning(SignInAttempt.user_id, SignInAttempt.persistent, SignInAttempt.nonce, SignInAttempt.verifier, SignInAttempt.expires_at)
    ).first()
    if row is None or row.expires_at <= utcnow():
        return None
    return Attempt(row.user_id, row.persistent, row.expires_at - LIFETIME, row.nonce, row.verifier)


def is_signing_in(state: str) -> bool:
    """Which page a browser belongs on, also when its attempt is gone. Never proof of anything: anyone can write it."""
    return state.startswith(SIGNING_IN)


def still_allowed(db: Session, attempt: Attempt) -> bool:
    """Whether the password that was checked is still the owner's. Changing it has to stop whoever knew the old one,
    also in a browser that needs no session ("Skip sign-in at home")."""
    user = db.get(User, attempt.user_id)
    return user is not None and user.password_changed_at < attempt.started_at


def identify(provider: Provider, client_secret: str, attempt: Attempt, code: str) -> Identity:
    """Who signed in at the provider, or ProviderError. Call it with no database transaction open."""
    endpoints = oidc.discover(provider.issuer)
    token = _swap(provider, endpoints, client_secret, attempt, code)
    return _identity(provider, _checked(provider, _signed_claims(provider, endpoints, token), attempt))


def _swap(provider: Provider, endpoints: Endpoints, client_secret: str, attempt: Attempt, code: str) -> str:
    """The ID token for the code the browser brought back."""
    host = oidc.host_of(provider.issuer)
    form = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": provider.return_address,
        "code_verifier": attempt.verifier,
    }
    headers = {}
    if endpoints.secret_in_form:
        form |= {"client_id": provider.client_id, "client_secret": client_secret}
    else:
        both = f"{quote_plus(provider.client_id)}:{quote_plus(client_secret)}"  # RFC 6749, 2.3.1
        headers["Authorization"] = "Basic " + base64.b64encode(both.encode()).decode()
    status, body = oidc.ask(endpoints.token, host, form=form, headers=headers)
    try:
        answer = json.loads(body)
    except (ValueError, RecursionError):
        answer = None
    if not isinstance(answer, dict):
        answer = {}
    if status != 200:
        error = answer.get("error")
        why = f"token endpoint: status {status}, {error if error in TOKEN_ERRORS else 'no known error'}"
        if status == 401 or error in ("invalid_client", "unauthorized_client"):
            raise ProviderError("The provider didn't accept the client ID or secret.", why, "details")
        raise ProviderError("The provider didn't finish the sign-in.", why)
    token = answer.get("id_token")
    if not isinstance(token, str):
        raise ProviderError("The provider didn't finish the sign-in.", "token endpoint: no ID token in the answer")
    return token


def _untrusted(why: str) -> ProviderError:
    return ProviderError("The provider's answer couldn't be checked, so it wasn't used.", why, "untrusted")


def _public_keys(endpoints: Endpoints, host: str) -> KeySet:
    """The keys the provider signs with. One FrameTxt can't use is left out: providers publish others next to them."""
    doc = oidc.fetch(endpoints.keys, host)
    listed = doc.get("keys") if isinstance(doc, dict) else None
    keys = []
    for data in listed if isinstance(listed, list) else []:
        if not isinstance(data, dict):
            continue
        try:
            key = import_key(data)
        except (JoseError, ValueError, TypeError, KeyError):  # KeyError: a curve joserfc doesn't know
            continue
        if isinstance(key, (RSAKey, ECKey, OKPKey)) and key.get("use") != "enc":
            keys.append(key)
    return KeySet(keys)


def _signed_claims(provider: Provider, endpoints: Endpoints, token: str) -> dict[str, object]:
    host = oidc.host_of(provider.issuer)

    def read() -> dict[str, object]:
        return jwt.decode(token, _public_keys(endpoints, host), algorithms=ALGORITHMS).claims

    try:
        try:
            return read()
        except InvalidKeyIdError:
            return read()  # the provider may have just changed its keys: fetch them once more
    except (JoseError, ValueError, TypeError, RecursionError) as exc:
        raise _untrusted(f"ID token: {type(exc).__name__}") from exc


def _checked(provider: Provider, claims: dict[str, object], attempt: Attempt) -> dict[str, object]:
    """The claims of a token with a good signature, once they're for this provider, this app and this attempt."""
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    expires, nonce, subject = claims.get("exp"), claims.get("nonce"), claims.get("sub")
    if claims.get("iss") != provider.issuer:
        raise _untrusted("ID token: from another issuer")
    if provider.client_id not in audiences:
        raise _untrusted("ID token: for another app")
    if claims.get("azp", provider.client_id) != provider.client_id or (len(audiences) > 1 and "azp" not in claims):
        raise _untrusted("ID token: given to another app")
    if not isinstance(expires, (int, float)) or not expires > time() - LEEWAY:
        raise _untrusted("ID token: expired, or doesn't say when it does")
    if nonce != attempt.nonce:
        raise _untrusted("ID token: for another sign-in")
    if not isinstance(subject, str) or not 0 < len(subject) <= 255 or not subject.isprintable():
        raise _untrusted("ID token: doesn't say who signed in")
    return claims


def _identity(provider: Provider, claims: dict[str, object]) -> Identity:
    """Issuer and subject say who it is. An email or username can change hands, so it's only shown."""
    label = None
    for claim in ("email", "preferred_username", "name"):
        value = claims.get(claim)
        if isinstance(value, str) and value.strip() and value.isprintable():
            label = value.strip()[:200]
            break
    return Identity(provider.issuer, str(claims["sub"]), label)


# -- the link -------------------------------------------------------------------------


def link(db: Session, user_id: int, identity: Identity) -> None:
    """There's one linked identity: a new one takes the place of the old."""
    db.execute(delete(LinkedIdentity).where(LinkedIdentity.user_id == user_id))
    db.add(LinkedIdentity(user_id=user_id, issuer=identity.issuer, subject=identity.subject, label=identity.label))


def unlink(db: Session, user_id: int) -> bool:
    """The owner's account at the provider can't open FrameTxt any more, nor can a sign-in under way. Whether there
    was a link. Sessions that came in with it are ended by the caller, who knows which one to keep."""
    db.execute(delete(SignInAttempt))
    return bool(db.execute(delete(LinkedIdentity).where(LinkedIdentity.user_id == user_id)).rowcount)


def linked(db: Session, provider: Provider | None) -> LinkedIdentity | None:
    """The owner's linked identity at this provider. One at another issuer doesn't count: the same subject there
    can be someone else."""
    if provider is None:
        return None
    return db.scalars(select(LinkedIdentity).where(LinkedIdentity.issuer == provider.issuer)).first()
