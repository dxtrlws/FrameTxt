"""A sign-in provider for the tests: answers OIDC requests over real HTTP, and can be told to misbehave.

The discovery document has the fields OpenID Connect Discovery 1.0 (section 3) requires. The token endpoint is as
strict as a real one: each code works once, for the app, return address and PKCE challenge it was made for."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from functools import lru_cache
from html import escape
from urllib.parse import parse_qs, parse_qsl, unquote_plus, urlencode, urlsplit

from fakehttp import FakeHTTP
from joserfc import jws
from joserfc.jwk import RSAKey

CLIENT_ID = "k3Jx9vQ2"
CLIENT_SECRET = "client-secret-7f3a9c"


@lru_cache
def rsa_key(kid: str) -> RSAKey:
    """The same key for the same name in the whole test run: making one is slow."""
    return RSAKey.generate_key(2048, {"kid": kid, "use": "sig", "alg": "RS256"})


class FakeProvider:
    def __init__(self, host: str = "127.0.0.1") -> None:
        self.host = host  # the name it goes by; "localhost" makes it another site than 127.0.0.1 to a browser
        self.http = FakeHTTP({
            ("GET", "/authorize"): self._page,
            ("GET", "/.well-known/openid-configuration"): lambda _req: (self.status, self.discovery()),
            ("GET", "/.well-known/jwks.json"): lambda _req: (200, self._keys()),
            ("POST", "/api/oidc/token"): self._token,
        })
        self.status = 200
        self.changes: dict[str, object] = {}  # over the honest discovery document
        self.instead: object = None  # sent in place of the document
        self.account = {"sub": "user-1", "email": "dexter@example.com", "preferred_username": "dexter", "name": "Dexter"}
        self.claims: dict[str, object] = {}  # over the honest claims; None leaves one out
        self.key = rsa_key("key-1")
        self.published: list[list[object]] = [[self.key]]  # what each request for the keys gets; the last one repeats
        self.forge: Callable[[dict], object] | None = None  # makes the ID token from the claims instead
        self.token_answer: tuple[int, object] | None = None  # sent in place of the tokens
        self._codes: dict[str, dict] = {}

    @property
    def issuer(self) -> str:
        return self.http.url.replace("127.0.0.1", self.host)

    def discovery(self) -> object:
        if self.instead is not None:
            return self.instead
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/authorize",
            "token_endpoint": f"{self.issuer}/api/oidc/token",
            "jwks_uri": f"{self.issuer}/.well-known/jwks.json",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            **self.changes,
        }

    def _keys(self) -> object:
        now = self.published.pop(0) if len(self.published) > 1 else self.published[0]
        return {"keys": [k.as_dict(private=False) if hasattr(k, "as_dict") else k for k in now]}

    def _page(self, req: dict) -> tuple[int, bytes]:
        """The provider's own page, for a real browser: whom to sign in as."""
        url = f"{self.issuer}/authorize?{urlencode(req['query'])}"
        cancel = f"{req['query']['redirect_uri']}?{urlencode({'error': 'access_denied', 'state': req['query']['state']})}"
        ways = {
            "Continue as Dexter": self.sign_in(url),
            "Continue as Sam": self.sign_in(url, {**self.account, "sub": "user-2", "email": "sam@example.com"}),
            "Cancel": cancel,
        }
        links = "".join(f'<p><a href="{escape(to)}">{name}</a></p>' for name, to in ways.items())
        return 200, f"<!doctype html><title>Pocket ID</title><h1>Pocket ID</h1>{links}".encode()

    def sign_in(self, url: str, account: dict[str, object] | None = None) -> str:
        """Someone signs in on the provider's page at `url`: the address their browser is sent back to."""
        asked = dict(parse_qsl(urlsplit(url).query))
        assert asked["response_type"] == "code" and "openid" in asked["scope"].split()
        code = secrets.token_urlsafe(16)
        self._codes[code] = {**asked, "account": dict(account or self.account)}
        return f"{asked['redirect_uri']}?{urlencode({'code': code, 'state': asked['state']})}"

    def forget_codes(self) -> None:
        self._codes.clear()

    def _client(self, req: dict, form: dict[str, str]) -> tuple[str, str]:
        kind, _, value = req["headers"].get("Authorization", "").partition(" ")
        if kind == "Basic":
            name, _, secret = base64.b64decode(value).decode().partition(":")
            return unquote_plus(name), unquote_plus(secret)
        return form.get("client_id", ""), form.get("client_secret", "")

    def _token(self, req: dict) -> tuple[int, object]:
        if self.token_answer is not None:
            return self.token_answer
        form = {k: v[0] for k, v in parse_qs(req["raw"].decode()).items()}
        if self._client(req, form) != (CLIENT_ID, CLIENT_SECRET):
            return 401, {"error": "invalid_client"}
        asked = self._codes.pop(form.get("code", ""), None)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).decode().rstrip("=")
        if (
            asked is None or form.get("grant_type") != "authorization_code" or form.get("redirect_uri") != asked["redirect_uri"]
            or asked["client_id"] != CLIENT_ID or asked["code_challenge_method"] != "S256" or asked["code_challenge"] != challenge
        ):
            return 400, {"error": "invalid_grant", "error_description": f"code {form.get('code')} is no good"}
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": CLIENT_ID, "iat": now, "exp": now + 3600, "nonce": asked["nonce"], **asked["account"], **self.claims}
        claims = {k: v for k, v in claims.items() if v is not None}
        token = self.forge(claims) if self.forge else self.signed(claims)
        return 200, {"access_token": "access-token-5d1e", "token_type": "Bearer", "id_token": token}

    def signed(self, claims: dict, key: RSAKey | None = None, **header: object) -> str:
        key = key or self.key
        body = json.dumps(claims).encode()  # as JSON escapes, so any text can be in a claim
        return jws.serialize_compact({"alg": "RS256", "kid": key.kid, **header}, body, key)

    def __enter__(self) -> FakeProvider:
        self.http.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self.http.__exit__(*exc)
