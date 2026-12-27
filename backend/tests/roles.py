"""The check that a route which looks at the servers and then writes about them starts with `db.write_alone` (conftest runs
it in every test). Without it, Make main can change which server is the main one in between. Only what some test reaches."""

import re
from contextlib import contextmanager
from contextvars import ContextVar

# Routes that may, by function, and why the main server changing in between does no harm.
MAY = {
    "app.api_kometa.put_kometa": "only asks whether any server is a Plex, the main one or not",
}

_reads = re.compile(r"\b(?:FROM|JOIN) media_server\b")
_writes = re.compile(r"\s*(?:INSERT INTO|UPDATE|DELETE FROM) (?:media_server|library|episode_link|setting)\b")
_request: ContextVar[dict | None] = ContextVar("request", default=None)  # the changing request under way, in its thread too


@contextmanager
def watch():
    """Collects the routes, outside MAY, that read `media_server` and then write about servers in the same transaction
    without having it to themselves."""
    from fastapi import FastAPI
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from app import sync

    caught: set[str] = set()
    call, run_sync = FastAPI.__call__, sync.run_sync

    async def noting_the_request(self, scope, receive, send):
        changing = scope["type"] == "http" and scope["method"] != "GET"
        token = _request.set(scope if changing else None)
        try:
            await call(self, scope, receive, send)
        finally:
            _request.reset(token)

    def not_the_routes(job_id):
        """Tests run a sync in the request that starts it; the app doesn't, and Make main waits for syncs."""
        token = _request.set(None)
        try:
            run_sync(job_id)
        finally:
            _request.reset(token)

    def on_statement(conn, _cursor, statement, *_):
        request, seen = _request.get(), conn.info
        if request is None:
            return
        if statement.startswith("BEGIN IMMEDIATE"):
            seen["alone"] = True
        elif seen.get("alone"):
            return
        elif _writes.match(statement):
            route = request.get("endpoint")
            name = f"{route.__module__}.{route.__name__}" if route else request["path"]
            if seen.get("looked") and name not in MAY:
                caught.add(name)
        elif _reads.search(statement):
            seen["looked"] = True

    def on_end(conn):
        conn.info.pop("alone", None)
        conn.info.pop("looked", None)

    listeners = [("before_cursor_execute", on_statement), ("commit", on_end), ("rollback", on_end)]
    FastAPI.__call__, sync.run_sync = noting_the_request, not_the_routes
    for name, listener in listeners:
        event.listen(Engine, name, listener)
    try:
        yield caught
    finally:
        for name, listener in listeners:
            event.remove(Engine, name, listener)
        FastAPI.__call__, sync.run_sync = call, run_sync
