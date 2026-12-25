"""A sign-in provider for the tests: answers OIDC requests over real HTTP, and can be told to misbehave.

The discovery document has the fields OpenID Connect Discovery 1.0 (section 3) requires."""

from __future__ import annotations

from fakehttp import FakeHTTP


class FakeProvider:
    def __init__(self) -> None:
        self.http = FakeHTTP({("GET", "/.well-known/openid-configuration"): lambda _req: (self.status, self.discovery())})
        self.status = 200
        self.changes: dict[str, object] = {}  # over the honest discovery document
        self.instead: object = None  # sent in place of the document

    @property
    def issuer(self) -> str:
        return self.http.url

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

    def __enter__(self) -> FakeProvider:
        self.http.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self.http.__exit__(*exc)
