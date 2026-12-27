"""The check that a route which looks at the servers and then writes about them starts with `db.write_alone` (conftest runs
it in every test). Without it, Make main can change which server is the main one in between.

It sees changing routes (not GETs) that some test takes as far as the write, in one transaction, on the tables in `_writes`.
It doesn't see a server read in one transaction and used in the next, or a write to another table, such as a card or a job."""

import re
from contextlib import contextmanager
from contextvars import ContextVar

# Routes that may, by function, and why the main server changing in between does no harm.
MAY = {
    "app.api_kometa.put_kometa": "only asks whether any server is a Plex, the main one or not",
}

_reads = re.compile(r"\b(?:FROM|JOIN) (?:\w+, )*media_server\b")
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
        if seen.get("alone"):
            return
        begins = statement.startswith("BEGIN IMMEDIATE")
        if seen.get("looked"):
            # Beginning now is too late: what was read may not be true any more (`write_alone_afresh` lets go of it first)
            if begins or _writes.match(statement):
                route = request.get("endpoint")
                name = f"{route.__module__}.{route.__name__}" if route else request["path"]
                if name not in MAY:
                    caught.add(name)
        elif begins:
            seen["alone"] = True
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
