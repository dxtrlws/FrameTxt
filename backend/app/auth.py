"""Signing in to FrameTxt: the owner account, signed-in browsers, and who counts as "at home".

- Passwords are kept only as Argon2id hashes.
- A browser gets a random token in an HttpOnly cookie; the database keeps only its SHA-256.
- Every /api route needs a signed-in browser (see `main.guard`), except a few listed in OPEN.
- Requests that change something must carry the `X-FrameTxt` header. Another site can't add
  a custom header without a CORS preflight, which FrameTxt never allows.
- Failed sign-ins slow down per address and per username (the username part not for a browser at home,
  and only when "Skip sign-in at home" is on).
- "Skip sign-in at home" (off by default) trusts only the real peer address, or the address a
  proxy reports when that proxy is listed in FRAMETXT_TRUSTED_PROXIES.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import platform
import re
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import settings_store
from .db import write_alone
from .models import AuthSession, User, utcnow

ENFORCE = True  # most tests turn this off (conftest.signed_in_everywhere)

COOKIE = "frametxt_session"
CSRF_HEADER = "x-frametxt"
LONG = timedelta(days=30)  # "Keep me signed in"
SHORT = timedelta(hours=12)  # otherwise: until the browser closes, or 12 hours without use
TOUCH_EVERY = timedelta(minutes=5)
SignedInWith = Literal["password", "provider"]

MIN_PASSWORD = 10
MAX_PASSWORD = 256  # hashing very long input is slow on purpose; no one needs more
USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
COMMON = {
    "password", "password1", "password123", "1234567890", "12345678910", "qwertyuiop", "letmein123",
    "iloveyou12", "administrator", "changeme123", "frametxt123", "plexplexplex", "welcome123",
}

PREFIX = "auth."
SKIP_AT_HOME_KEY = "auth.skip_at_home"  # "1" or "0" (default)
HOME_NETWORKS_KEY = "auth.home_networks"  # comma-separated networks
# Docker's bridge networks live in 172.16.0.0/12 (172.17.0.0/16 by default), and its IPv6 networks in
# fc00::/7 (fd00::/8 addresses), so neither range is home by default: a request that Docker passes in from
# the internet would look like one from the house. Add one in Settings if your own network is in it.
DEFAULT_HOME = ("10.0.0.0/8", "192.168.0.0/16")

_hasher = PasswordHasher()  # Argon2id with the library's current recommended cost
# Each hash or check takes 64 MiB for a moment. FastAPI runs up to 40 requests at once, so a burst of
# sign-ins could take gigabytes before the guess limiter has seen a single failure; two at a time is plenty.
_HASHING = threading.BoundedSemaphore(2)
_DUMMY = _hasher.hash("frametxt-no-such-user")  # verify against this so a wrong username takes as long


# -- passwords ------------------------------------------------------------------------


def hash_password(password: str) -> str:
    with _HASHING:
        return _hasher.hash(password)


def verify_password(stored: str, password: str) -> bool:
    with _HASHING:
        try:
            return _hasher.verify(stored, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False


def password_problem(password: str, username: str = "") -> str | None:
    """Why a new password can't be used, in plain words; None when it's fine."""
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters."
    if username and password.lower() == username.lower():
        return "Don't use your username as the password."
    if password.lower() in COMMON or len(set(password)) < 4:
        return "That password is too easy to guess."
    return None


def username_problem(username: str) -> str | None:
    if not USERNAME_RE.match(username):
        return "Use 1 to 64 letters, numbers, dots, dashes, underscores or @."
    return None


# -- the account ----------------------------------------------------------------------


def owner(db: Session) -> User | None:
    return db.scalars(select(User).order_by(User.id)).first()


def find_user(db: Session, username: str) -> User | None:
    return db.scalars(select(User).where(func.lower(User.username) == username.strip().lower())).first()


def still_holds(db: Session, user: User) -> bool:
    """Call once the user's password was checked, before changing anything: checking takes a moment, and the password
    may have been changed or reset meanwhile. From here on nobody else writes until this session commits."""
    checked = user.password_hash
    db.rollback()  # nothing's been changed yet; this ends the reading
    write_alone(db)
    db.refresh(user)
    return user.password_hash == checked


def check_login(db: Session, username: str, password: str) -> User | None:
    """The user, if that's their password. Nobody else writes from then on, so commit soon."""
    user = find_user(db, username) if len(password) <= MAX_PASSWORD else None
    if user is None:
        verify_password(_DUMMY, password[:MAX_PASSWORD])
        return None
    if not verify_password(user.password_hash, password) or not still_holds(db, user):
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


# -- sessions -------------------------------------------------------------------------


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(
    db: Session, user: User, *, persistent: bool, user_agent: str | None, ip: str | None, confirmed: bool = True,
    signed_in_with: SignedInWith = "password", provider_name: str | None = None,
) -> tuple[str, AuthSession]:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    row = AuthSession(
        user_id=user.id,
        token_hash=digest(token),
        persistent=persistent,
        user_agent=(user_agent or "")[:300] or None,
        ip=ip,
        created_at=now,
        last_seen_at=now,
        expires_at=now + (LONG if persistent else SHORT),
        confirmed=confirmed,
        signed_in_with=signed_in_with,
        provider_name=provider_name,
    )
    db.add(row)
    db.flush()
    return token, row


def find_session(db: Session, token: str | None) -> AuthSession | None:
    """The live session for a cookie token (and keeps it alive); None if unknown or expired."""
    if not token or len(token) > 200:
        return None
    row = db.scalars(select(AuthSession).where(AuthSession.token_hash == digest(token))).first()
    if row is None:
        return None
    now = utcnow()
    if row.expires_at <= now:
        db.delete(row)
        return None
    if now - row.last_seen_at >= TOUCH_EVERY:
        row.last_seen_at = now
        row.expires_at = now + (LONG if row.persistent else SHORT)
    return row


def end_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == digest(token)))


def end_other_sessions(db: Session, user_id: int, keep_id: int | None, *, signed_in_with: SignedInWith | None = None) -> int:
    """Every session but `keep_id`; with `signed_in_with`, only those that came in that way. Returns how many."""
    stmt = delete(AuthSession).where(AuthSession.user_id == user_id)
    if signed_in_with is not None:
        stmt = stmt.where(AuthSession.signed_in_with == signed_in_with)
    if keep_id is not None:
        stmt = stmt.where(AuthSession.id != keep_id)
    return db.execute(stmt).rowcount or 0


def clean_expired(db: Session) -> None:
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= utcnow()))


# -- slowing down guesses -------------------------------------------------------------

FREE_TRIES = 5
WINDOW = 15 * 60
MAX_WAIT = 15 * 60

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}


def _keys(ip: str | None, username: str) -> list[str]:
    return [f"ip:{ip or '?'}", f"user:{username.strip().lower()}"]


def wait_seconds(ip: str | None, username: str, *, own_tries_only: bool = False) -> int:
    """How long before another try is allowed (0 = now). With `own_tries_only` the username key doesn't apply:
    at home (see `trusted_home`) and for a browser that's signed in, someone else guessing the owner's name
    can't lock the owner out. The address key still applies to whoever is guessing."""
    now = time.monotonic()
    worst = 0.0
    with _lock:
        for key in _keys(ip, username):
            if own_tries_only and key.startswith("user:"):
                continue
            fails = [t for t in _fails.get(key, []) if now - t < WINDOW]
            _fails[key] = fails
            if len(fails) >= FREE_TRIES:
                delay = min(MAX_WAIT, 30 * 2 ** (len(fails) - FREE_TRIES))
                worst = max(worst, fails[-1] + delay - now)
    return max(0, int(worst + 0.999))


def record_failure(ip: str | None, username: str) -> None:
    now = time.monotonic()
    with _lock:
        for key in _keys(ip, username):
            _fails.setdefault(key, []).append(now)


def clear_failures(ip: str | None, username: str) -> None:
    with _lock:
        for key in _keys(ip, username):
            _fails.pop(key, None)


def reset_limits() -> None:
    with _lock:
        _fails.clear()
        _blocked_noted.clear()
        _starts.clear()


_blocked_noted: dict[str, float] = {}

STARTS = 30  # sign-ins with the provider one address can start in a window
_starts: dict[str, list[float]] = {}


def may_start(ip: str | None) -> bool:
    """Whether an address can start another sign-in with the provider (and counts it). Anyone can press that button,
    and each press asks the provider something and leaves a row in the database."""
    now = time.monotonic()
    with _lock:
        for key in [k for k, times in _starts.items() if now - times[-1] >= WINDOW]:
            del _starts[key]
        times = [t for t in _starts.get(ip or "?", []) if now - t < WINDOW]
        if len(times) >= STARTS:
            return False
        _starts[ip or "?"] = [*times, now]
        return True


def note_blocked(ip: str | None, what: str = "password") -> bool:
    """True the first time an address is turned away for this in a window, so one that keeps trying adds one line to
    Recent sign-ins or the log, not one per try."""
    now = time.monotonic()
    key = f"{what}:{ip or '?'}"
    with _lock:
        if now - _blocked_noted.get(key, -WINDOW) < WINDOW:
            return False
        _blocked_noted[key] = now
        return True


# -- where a browser is ---------------------------------------------------------------

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
SHARED = ipaddress.ip_network("100.64.0.0/10")  # Tailscale and some ISPs: local, though not "private" to Python
PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip")


def parse_networks(text: str | list[str] | tuple[str, ...]) -> list[Network]:
    """Networks from "a, b/24"; raises ValueError naming the first one that isn't valid."""
    items = text.split(",") if isinstance(text, str) else list(text)
    out: list[Network] = []
    for raw in items:
        item = raw.strip()
        if not item:
            continue
        try:
            out.append(ipaddress.ip_network(item, strict=False))
        except ValueError as exc:
            raise ValueError(f"“{item}” isn't an address or network like 192.168.1.0/24.") from exc
    return out


def trusted_proxies() -> list[Network]:
    raw = os.environ.get("FRAMETXT_TRUSTED_PROXIES", "127.0.0.1,::1")
    try:
        return parse_networks(raw)
    except ValueError:
        return parse_networks("127.0.0.1,::1")


def _ip(text: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address((text or "").strip().strip("[]"))
    except ValueError:
        return None


def _within(addr, networks: list[Network]) -> bool:
    return addr is not None and any(addr.version == n.version and addr in n for n in networks)


@dataclass
class Where:
    ip: str | None  # the browser's address as best FrameTxt can tell
    via_untrusted_proxy: bool  # proxy headers from a proxy that isn't listed: the address can't be trusted


def where(peer: str | None, headers) -> Where:
    """The browser's address. Proxy headers count only when the peer is a trusted proxy."""
    trusted = trusted_proxies()
    peer_ip = _ip(peer)
    has_proxy_headers = any(headers.get(h) for h in PROXY_HEADERS)
    if not has_proxy_headers:
        return Where(peer, False)
    if not _within(peer_ip, trusted):
        return Where(peer, True)
    hops = [h.strip() for h in (headers.get("x-forwarded-for") or "").split(",") if h.strip()]
    for hop in reversed(hops):  # the right-most address a trusted proxy didn't add
        addr = _ip(hop)
        if addr is None:
            return Where(peer, True)
        if not _within(addr, trusted):
            return Where(str(addr), False)
    real = _ip(headers.get("x-real-ip"))
    if real is not None:
        return Where(str(real), False)
    return Where(peer, not hops)


def is_https(scheme: str, peer: str | None, headers) -> bool:
    if scheme == "https":
        return True
    return _within(_ip(peer), trusted_proxies()) and (headers.get("x-forwarded-proto") or "").lower() == "https"


def home_settings(db: Session) -> tuple[bool, list[str]]:
    on = settings_store.get(db, SKIP_AT_HOME_KEY) == "1"
    raw = settings_store.get(db, HOME_NETWORKS_KEY)
    nets = [n.strip() for n in raw.split(",") if n.strip()] if raw else list(DEFAULT_HOME)
    return on, nets


ROUTE_TABLE = "/proc/net/route"  # Linux: this machine's routing tables (tests point them elsewhere)
ROUTE6_TABLE = "/proc/net/ipv6_route"
_ZERO6 = "0" * 32


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def container_gateways() -> set[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """The default gateway(s) of this machine, IPv4 and IPv6. In Docker's bridge mode, a request that Docker's
    proxy passes in through a published port arrives from this address, whoever sent it, so it proves nothing
    about where they are."""
    out: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    for line in _read(ROUTE_TABLE).splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 3 and fields[1] == "00000000" and fields[2] != "00000000":
            try:
                out.add(ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1]))  # little-endian hex
            except ValueError:
                continue
    # ipv6_route has no header: destination, its prefix length, source, its prefix length, next hop, ...
    # (addresses as 32 hex digits in network order). A default route is ::/0 with a next hop.
    for line in _read(ROUTE6_TABLE).splitlines():
        fields = line.split()
        if len(fields) >= 5 and fields[0] == _ZERO6 and fields[1] == "00" and fields[4] != _ZERO6:
            try:
                out.add(ipaddress.IPv6Address(bytes.fromhex(fields[4])))
            except ValueError:
                continue
    return out


# Docker Desktop (Mac, Windows) runs containers in a small VM with its own network, 192.168.65.0/24 unless changed
# in its settings. It passes every connection to a published port in from that network (192.168.65.1), whoever
# sent it, and that address is inside 192.168.0.0/16, a default home network.
DOCKER_DESKTOP_NAMES = ("gateway.docker.internal", "host.docker.internal")
DOCKER_DESKTOP_DEFAULT = "192.168.65.0/24"


def _resolve(name: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(name, None, socket.AF_INET)})
    except OSError:
        return []


def _kernel_release() -> str:
    return platform.release()


@lru_cache(maxsize=1)
def docker_desktop_networks() -> tuple[Network, ...]:
    """Docker Desktop's VM network, found from the names it gives containers (so a changed range is found too),
    and its default range when the kernel is Docker Desktop's (LinuxKit) even if the names don't answer. Like
    `container_gateways`, an address there proves nothing about where a browser is. Looked up once, when FrameTxt
    starts (a sign-in would wait for DNS with the database locked): the range only changes when Docker Desktop
    restarts, which restarts the container too."""
    nets: set[Network] = {
        ipaddress.ip_network(f"{addr}/24", strict=False) for name in DOCKER_DESKTOP_NAMES for addr in _resolve(name)
    }
    if "linuxkit" in _kernel_release().lower():
        nets.add(ipaddress.ip_network(DOCKER_DESKTOP_DEFAULT))
    return tuple(sorted(nets, key=str))


def is_home(networks: list[str], spot: Where) -> bool:
    """Loopback never counts: a proxy on the same machine would make everyone look local. Neither does
    this machine's own gateway (see `container_gateways`), or Docker Desktop's network (see
    `docker_desktop_networks`)."""
    if spot.via_untrusted_proxy:
        return False
    addr = _ip(spot.ip)
    if addr is None or addr.is_loopback or addr in container_gateways():
        return False
    if _within(addr, list(docker_desktop_networks())):
        return False
    try:
        return _within(addr, parse_networks(networks))
    except ValueError:
        return False


def trusted_home(db: Session, spot: Where) -> bool:
    """At home, and the owner trusts home (Skip sign-in at home is on). With it off, the home networks are
    only the defaults nobody chose, and any device on them could change its address for each wrong guess,
    so the per-username limit on sign-in stays."""
    on, nets = home_settings(db)
    return on and is_home(nets, spot)


# -- who is asking --------------------------------------------------------------------


@dataclass
class Visitor:
    user_id: int
    username: str
    session_id: int | None  # None when let in by "Skip sign-in at home"


def identify(db: Session, token: str | None, spot: Where) -> Visitor | None:
    session = find_session(db, token)
    if session is not None:
        user = db.get(User, session.user_id)
        if user is not None:
            return Visitor(user.id, user.username, session.id)
    on, nets = home_settings(db)
    if on and is_home(nets, spot):
        user = owner(db)
        if user is not None:
            return Visitor(user.id, user.username, None)
    return None


def at_home(db: Session, ip: str | None) -> bool:
    """Whether a stored address is on the home network (for showing where a browser signed in from)."""
    _, nets = home_settings(db)
    return is_home(nets, Where(ip, False))


def needs_confirming(db: Session, user_id: int, spot: Where, user_agent: str | None) -> bool:
    """A new sign-in from outside the home network waits for "Yes, it was me", unless the same browser
    signed in from the same address before and was confirmed."""
    _, nets = home_settings(db)
    if is_home(nets, spot):
        return False
    ua = (user_agent or "")[:300] or None
    seen = db.scalars(
        select(AuthSession.id).where(
            AuthSession.user_id == user_id,
            AuthSession.confirmed.is_(True),
            AuthSession.ip == spot.ip,
            AuthSession.user_agent == ua,
        )
    ).first()
    return seen is None


def unconfirmed(db: Session, user_id: int, current_session: int | None) -> list[AuthSession]:
    """Browsers waiting for "Yes, it was me", other than the one asking: a browser can't vouch for itself."""
    rows = db.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user_id, AuthSession.confirmed.is_(False), AuthSession.expires_at > utcnow()
        ).order_by(AuthSession.created_at.desc())
    )
    return [r for r in rows if r.id != current_session]


def device_kind(ua: str | None) -> str:
    """"phone", "tablet" or "computer", for the icon in the list of signed-in browsers."""
    ua = ua or ""
    if "iPad" in ua or ("Android" in ua and "Mobile" not in ua):
        return "tablet"
    if any(k in ua for k in ("iPhone", "Android", "Mobile")):
        return "phone"
    return "computer"


def describe_agent(ua: str | None) -> str:
    """'Chrome on Windows' from a User-Agent string (good enough for a list of browsers)."""
    ua = ua or ""
    browser = next(
        (name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if key in ua),
        "A browser",
    )
    system = next(
        (name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")) if key in ua),
        None,
    )
    return f"{browser} on {system}" if system else browser


def iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") + "Z" if value else None
