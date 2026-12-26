"""Saved addresses that may have a login in them, like http://me:password@nas.

The login is used, but whoever can open a page must not read it there: pages get `shown`, and a form that sends that back
unchanged keeps the saved login (`kept`). Text, like an error or the log, goes through `hide`."""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

HIDDEN = "•••"
_SCHEME = r"(\b[a-zA-Z][a-zA-Z0-9+.-]{0,20}://)"
_IN_TEXT = (
    re.compile(_SCHEME + r"[^\s/?#]+@"),
    # A password with spaces in it. "http://nas:32400 …" isn't one, whatever comes after it.
    re.compile(_SCHEME + r"[^\s/?#:@'\"]+:(?!\d+\b)[^\s/?#@'\"][^\n/?#@'\"]{0,200}@"),
    re.compile(r"(\bnetloc ')[^'\n]+@"),  # Python's own error about an address it can't read
)


class BadAddress(ValueError):
    """The message says what to do."""


class LoginNeeded(BadAddress):
    """A form sent the hidden login along with an address it wasn't saved for."""

    def __init__(self) -> None:
        super().__init__(f"Type the login in this address again, in place of {HIDDEN}.")


def _parts(address: str) -> tuple[str, str, str]:
    """(scheme with ://, login, the rest). The login is "" when there's none."""
    scheme, sep, rest = address.partition("://")
    if not sep:
        scheme, rest = "", address
    host = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if "@" not in host and "@" in rest:
        try:
            urlsplit(f"//{host}").port  # noqa: B018 - raises when it isn't a number
            return scheme + sep, "", rest
        except ValueError:  # not a port, so a password with a / ? or # in it
            host = rest
    login, at, _ = host.rpartition("@")
    return scheme + sep, login, rest[len(login) + len(at):]


def shown(address: str) -> str:
    """The address for a page, a message or the log, with its login hidden."""
    scheme, login, rest = _parts(address)
    return f"{scheme}{HIDDEN}@{rest}" if login else address


def without_login(address: str) -> str:
    scheme, _login, rest = _parts(address)
    return scheme + rest


def kept(typed: str, saved: str | None) -> str:
    """What a form means by `typed`, when it was given `shown(saved)`: the saved login only ever goes back to where it
    was saved for. Raises BadAddress when it would go anywhere else, or when nothing could be asked at that address."""
    if f"{HIDDEN}@" not in typed:
        scheme, sep, rest = typed.strip().partition("://")
        try:
            urlsplit(f"{scheme}://{rest}" if sep else f"//{typed.strip()}").port  # noqa: B018 - raises for what isn't an address
        except ValueError:
            raise BadAddress("That address doesn't look right.") from None  # its own words repeat the login
        return typed
    if saved and typed.strip().rstrip("/") == shown(saved).rstrip("/"):
        return saved
    raise LoginNeeded


def hide(text: str) -> str:
    """`text` with the login taken out of every address in it."""
    for pattern in _IN_TEXT:
        text = pattern.sub(rf"\1{HIDDEN}@", text)
    return text


def passwords(address: str) -> set[str]:
    """The password in the address, as it's written there and as it's meant."""
    password = _parts(address)[1].partition(":")[2]
    return {password, unquote(password)} - {""}
