"""Single sign-on: the one sign-in provider the owner can connect with OIDC (Settings → Sign-in and security).

The details are settings under `oidc.`, the client secret encrypted. The settings file leaves all of them out
(data_io.py), so importing one can't change how people sign in."""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import socket
from dataclasses import dataclass
from time import monotonic
from typing import Literal
from urllib.parse import SplitResult, urlsplit

import requests
from sqlalchemy import delete
from sqlalchemy.orm import Session
from urllib3.exceptions import HTTPError

from . import auth, crypto, settings_store
from .models import SignInAttempt

log = logging.getLogger("frametxt.oidc")

PREFIX = "oidc."
NAME_KEY = "oidc.name"  # on the sign-in button
ISSUER_KEY = "oidc.issuer"
CLIENT_ID_KEY = "oidc.client_id"
CLIENT_SECRET_KEY = "oidc.client_secret"  # secret
ADDRESS_KEY = "oidc.address"  # FrameTxt's own address, where the provider sends the browser back

RETURN_PATH = "/api/auth/oidc/callback"

TIMEOUT = 10.0  # without hearing anything
DEADLINE = 20.0  # for the whole answer
MAX_ANSWER = 512 * 1024  # a discovery document is a few kilobytes


# What went wrong with a sign-in at the provider. The pages turn it into a sentence (PROBLEMS in
# SettingsSingleSignOn.tsx for linking, in SignIn.tsx for signing in); one they don't know gets the `provider` sentence.
Problem = Literal[
    "busy", "cancelled", "expired", "signed_out", "refused", "details", "secret", "untrusted", "unreachable", "provider"
]


class BadDetails(ValueError):
    """Something typed in Settings can't be used; the message says what, in plain words."""


class ProviderError(Exception):
    """The provider can't be used right now, or a sign-in there didn't work out. Both the message and the technical
    reason are logged, so `why` never holds a secret, a code or a token. A page asking the API shows the message; a
    browser coming back from the provider only takes `code` along."""

    def __init__(self, message: str, why: object, code: Problem = "provider", *, logged: bool = True) -> None:
        super().__init__(message)
        self.code = code
        if logged:
            log.warning("Single sign-on: %s (%s)", message, why)


# -- addresses ------------------------------------------------------------------------


def _split(url: str) -> SplitResult | None:
    """A web address with a host and nothing hidden in it (a username, a query), or None."""
    if not url or re.search(r"[\s\x00-\x1f\\]", url):
        return None
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises when it isn't a number
        (parts.hostname or "").encode("idna")  # raises for a name no server can have (an empty or endless part)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if "@" in parts.netloc or "?" in url or "#" in url:
        return None
    return parts


def clean_address(typed: str) -> str:
    """FrameTxt's own address as scheme://host[:port], or BadDetails."""
    parts = _split(typed.strip())
    if parts is None or parts.path not in ("", "/"):
        raise BadDetails("FrameTxt's address should look like https://frametxt.example.com, with nothing after it.")
    # The host as browsers write it, so the return address matches what the page showed.
    host = f"[{ipaddress.ip_address(parts.hostname)}]" if ":" in parts.hostname else parts.hostname.encode("idna").decode()
    usual = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port not in (None, usual) else "")


def _lookup(host: str) -> list[str]:
    try:
        return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, None)})
    except (OSError, UnicodeError):
        return []


def _is_local(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if addr.version == 6:
        if addr.sixtofour or addr.teredo:
            return False  # these lead to a public IPv4 address, though Python calls them private
        addr = addr.ipv4_mapped or addr
    return addr.is_private or addr.is_loopback or (addr.version == 4 and addr in auth.SHARED)


def _close_by(host: str) -> bool:
    """Whether every address the host has is on this machine or a private network."""
    try:
        found = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            found = [ipaddress.ip_address(a.split("%")[0]) for a in _lookup(host)]
        except ValueError:
            return False
    return bool(found) and all(_is_local(a) for a in found)


def is_insecure(issuer: str) -> bool:
    return urlsplit(issuer).scheme == "http"


def check_issuer(typed: str) -> str:
    """The issuer address exactly as typed (providers compare it letter by letter), or BadDetails.
    May ask DNS, so call it with no database transaction open."""
    issuer = typed.strip()
    parts = _split(issuer)
    if parts is None:
        raise BadDetails("The issuer address should look like https://id.example.com.")
    if parts.scheme == "http" and not _close_by(parts.hostname):
        raise BadDetails("Use an https:// issuer address. http:// only works for a provider on your own network.")
    return issuer


# -- the saved details ----------------------------------------------------------------


@dataclass(frozen=True)
class Provider:
    name: str
    issuer: str
    client_id: str
    address: str

    @property
    def return_address(self) -> str:
        """Always from the saved address: a request's own headers can say anything."""
        return self.address + RETURN_PATH

    def same_app(self, other: Provider) -> bool:
        """Whether an account linked at one still counts at the other: some providers give each app its own IDs."""
        return (self.issuer, self.client_id) == (other.issuer, other.client_id)


def saved(db: Session) -> Provider | None:
    issuer = settings_store.get(db, ISSUER_KEY)
    if not issuer:
        return None
    return Provider(
        name=settings_store.get(db, NAME_KEY) or "",
        issuer=issuer,
        client_id=settings_store.get(db, CLIENT_ID_KEY) or "",
        address=settings_store.get(db, ADDRESS_KEY) or "",
    )


def client_secret(db: Session) -> str | None:
    """None when there's none, or none that can be read: after secret.key was replaced, it has to be typed again."""
    try:
        return settings_store.get(db, CLIENT_SECRET_KEY) or None
    except crypto.SecretUnreadable:
        return None


def end_attempts(db: Session) -> None:
    """No sign-in under way can finish any more."""
    db.execute(delete(SignInAttempt))


def save(db: Session, provider: Provider, client_secret: str | None) -> None:
    """`client_secret` None keeps the saved one. A sign-in under way with the old details can't finish."""
    end_attempts(db)
    settings_store.put(db, NAME_KEY, provider.name)
    settings_store.put(db, ISSUER_KEY, provider.issuer)
    settings_store.put(db, CLIENT_ID_KEY, provider.client_id)
    settings_store.put(db, ADDRESS_KEY, provider.address)
    if client_secret is not None:
        settings_store.put(db, CLIENT_SECRET_KEY, client_secret, secret=True)


def forget(db: Session) -> None:
    """The provider's details, secret included, and every sign-in under way."""
    end_attempts(db)
    for key in (NAME_KEY, ISSUER_KEY, CLIENT_ID_KEY, CLIENT_SECRET_KEY, ADDRESS_KEY):
        settings_store.delete(db, key)


# -- asking the provider --------------------------------------------------------------


@dataclass(frozen=True)
class Endpoints:
    authorize: str
    token: str
    keys: str
    secret_in_form: bool  # how the token endpoint wants the client secret: in the form, or as HTTP Basic


def host_of(issuer: str) -> str:
    return urlsplit(issuer).netloc


def _unreachable(host: str, why: object) -> ProviderError:
    return ProviderError(f"Couldn't reach {host}. Check the address, and that the provider is running.", why, "unreachable")


def _not_a_provider(host: str, why: object) -> ProviderError:
    return ProviderError(f"What's at {host} doesn't answer like a sign-in provider. Check the issuer address.", why)


def ask(url: str, host: str, *, form: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    """The provider's answer; `form` is posted. Redirects aren't followed: only the address the owner typed is trusted."""
    give_up = monotonic() + DEADLINE
    try:
        with requests.request(
            "GET" if form is None else "POST", url, data=form, headers={"Accept": "application/json", **(headers or {})},
            timeout=TIMEOUT, allow_redirects=False, stream=True,
        ) as resp:
            status = resp.status_code
            body = bytearray()
            for chunk in resp.iter_content(1):  # a bigger piece would wait until it's full, however long that takes
                body += chunk
                if monotonic() > give_up:
                    raise _unreachable(host, f"{url}: took longer than {DEADLINE:g} s")
                if len(body) > MAX_ANSWER:
                    raise _not_a_provider(host, f"{url}: too long")
    except requests.exceptions.SSLError as exc:
        raise ProviderError(f"FrameTxt doesn't trust the certificate at {host}.", exc) from exc
    except (requests.RequestException, HTTPError) as exc:  # a few of urllib3's own errors come through as they are
        raise _unreachable(host, exc) from exc
    if status in (502, 503, 504):  # a reverse proxy answering for a provider that's down
        raise _unreachable(host, f"{url}: {status}")
    if 300 <= status < 400:
        raise ProviderError(f"{host} sends FrameTxt to another address. Enter that address instead.", f"{url}: {status}")
    return status, bytes(body)


def fetch(url: str, host: str) -> object:
    """The JSON at `url`."""
    status, body = ask(url, host)
    try:
        if status != 200:
            raise ValueError(f"status {status}")
        return json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise _not_a_provider(host, f"{url}: {exc}") from exc


def _endpoint(issuer: str, url: object) -> str | None:
    """An address from the provider's document, held to the same rule as the issuer: encrypted, or plain only
    when the issuer is too and it's close by."""
    parts = _split(url.split("?")[0]) if isinstance(url, str) and url.isprintable() else None
    if parts is None or (parts.scheme == "http" and not (is_insecure(issuer) and _close_by(parts.hostname))):
        return None
    return url


def discover(issuer: str) -> Endpoints:
    """Where the provider signs people in, from its discovery document. Call it with no database transaction open."""
    host = host_of(issuer)
    doc = fetch(issuer.rstrip("/") + "/.well-known/openid-configuration", host)
    if not isinstance(doc, dict) or not isinstance(doc.get("issuer"), str):
        raise _not_a_provider(host, "no issuer in the discovery document")
    if doc["issuer"] != issuer:
        raise ProviderError(
            f"The provider at {host} uses a different issuer address. Copy it exactly as your provider shows it, "
            "with or without a / at the end.", f"typed {issuer!r}, provider says {doc['issuer'][:300]!r}",
        )
    found = {f: _endpoint(issuer, doc.get(f)) for f in ("authorization_endpoint", "token_endpoint", "jwks_uri")}
    missing = [f for f, url in found.items() if url is None]
    if missing:
        raise _not_a_provider(host, f"missing or unsafe in the discovery document: {', '.join(missing)}")
    ways = doc.get("token_endpoint_auth_methods_supported")
    # Basic is the standard's default, and some providers accept only that unless the app was set up differently.
    in_form = isinstance(ways, list) and "client_secret_post" in ways and "client_secret_basic" not in ways
    return Endpoints(found["authorization_endpoint"], found["token_endpoint"], found["jwks_uri"], in_form)
