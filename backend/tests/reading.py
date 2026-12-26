"""Which GET routes save something, and the check that no other one does (conftest runs it in every test)."""

import re
from contextlib import contextmanager
from contextvars import ContextVar

# What each saves, and why another site gains nothing by opening it (a GET skips the `X-FrameTxt` check). Cached pictures
# don't count.
SAVES = {
    "/api/auth/oidc/callback": "signs in, links the account or notes a refusal, only for an attempt this browser started (`state`); "
                                "a provider can only send people back with a GET",
    "/api/data/export": "a line in History",
    "/api/health/report": "makes the first check, which can note a problem and send a message about it, once",
    "/api/libraries": "with ?refresh=true, brings the list in line with the server",
    "/api/plex/pin/{pin_id}": "the Plex account's token and a line in History, once you've signed in on plex.tv with a PIN made here",
    "/api/settings/plex-webhook": "the webhook code, the first time; the answer has it, for the address to paste, and another "
                                    "site can't read answers",
    "/api/shows/{show_id}/style": "the show's theme, the first time",
}

_saves = re.compile("|".join(re.sub(r"\{\w+\}", "[^/]+", path) for path in SAVES))
_reading: ContextVar[str | None] = ContextVar("reading", default=None)  # the GET under way, in its thread too


@contextmanager
def watch():
    """Collects the GET routes, outside SAVES, that change the database meanwhile."""
    from fastapi import FastAPI
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    caught: set[str] = set()
    call = FastAPI.__call__

    async def noting_the_path(self, scope, receive, send):
        reading = scope["type"] == "http" and scope["method"] == "GET" and not _saves.fullmatch(scope["path"])
        token = _reading.set(scope["path"] if reading else None)
        try:
            await call(self, scope, receive, send)
        finally:
            _reading.reset(token)

    def on_statement(_conn, _cursor, statement, *_):
        path = _reading.get()
        if path and statement.lstrip()[:6].upper() in ("INSERT", "UPDATE", "DELETE") and "auth_session" not in statement:
            caught.add(path)  # auth_session: any request can note when a browser was last seen

    FastAPI.__call__ = noting_the_path
    event.listen(Engine, "before_cursor_execute", on_statement)
    try:
        yield caught
    finally:
        event.remove(Engine, "before_cursor_execute", on_statement)
        FastAPI.__call__ = call
