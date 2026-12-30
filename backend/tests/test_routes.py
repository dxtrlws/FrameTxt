"""What every route has to get right, checked over the whole list of them. Which ones ask for the password is in
test_password_asked.py."""

import asyncio
import inspect
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from fastapi.routing import iter_route_contexts  # noqa: E402
from reading import SAVES  # noqa: E402
from roles import MAY  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# GET routes that change nothing in the database, and don't answer with what's in a secret setting (at most a key's last
# four characters). The check in conftest only sees what some test reaches, so read a new route's code before adding it.
READS = {line.strip() for line in """
    /api/about
    /api/about/diagnostics
    /api/ai-models
    /api/art/{asset_id}
    /api/aura
    /api/auth/account
    /api/auth/home
    /api/auth/oidc
    /api/auth/sign-ins
    /api/auth/status
    /api/cards/{card_id}
    /api/cards/{card_id}/export.zip
    /api/cards/{card_id}/export/layer/{index}.png
    /api/cards/{card_id}/export/layers
    /api/cards/{card_id}/render
    /api/cards/{card_id}/versions/{version_id}
    /api/changelog
    /api/data
    /api/data/backups/{name}
    /api/docs
    /api/episodes/{episode_id}/original
    /api/episodes/{episode_id}/video
    /api/episodes/{episode_id}/video/frame
    /api/events
    /api/events.csv
    /api/fonts
    /api/fonts/faces
    /api/fonts/file
    /api/fonts/library
    /api/health
    /api/kometa
    /api/label-icons/{asset_id}
    /api/logs
    /api/logs/download
    /api/new-episodes
    /api/openapi.json
    /api/plex/image
    /api/plex/servers
    /api/plex/summary
    /api/previews/{name}
    /api/queue
    /api/ready
    /api/review
    /api/servers
    /api/servers/{server_id:int}/missing
    /api/servers/{server_id:int}/shows
    /api/settings/capabilities
    /api/settings/display
    /api/settings/local-thumbs
    /api/settings/media
    /api/settings/notifications
    /api/settings/placement
    /api/settings/schedules
    /api/settings/stills
    /api/settings/title-style
    /api/settings/title-style/sample.jpg
    /api/settings/tmdb
    /api/shows
    /api/shows/{show_id}
    /api/shows/{show_id}/layout/count
    /api/shows/{show_id}/style/match
    /api/status
    /api/stills/{still_id}/canvas
    /api/stills/{still_id}/image
    /api/storage
    /api/storage/backups
    /api/sync
    /api/whats-new
    /docs/oauth2-redirect
    /redoc
""".splitlines() if line.strip()}


def routes():
    import app.main as main

    return list(iter_route_contexts(main.app.routes))


def test_no_route_is_async():
    """Database and picture work in an `async def` route stops every other request until it's done. FastAPI runs a
    plain `def` in a thread; one that needs the request body takes it from `body.whole_body`."""
    ours = [r for r in routes() if r.endpoint.__module__.startswith("app.")]  # not FastAPI's own docs pages
    assert sorted(r.path for r in ours if inspect.iscoroutinefunction(r.endpoint)) == []


@pytest.mark.parametrize("path", ["/api/plex/webhook", "/api/servers/webhook"])
def test_a_webhook_call_without_the_code_is_refused_before_its_body_is_read(path):
    """These are open to anyone who can reach FrameTxt, and take up to 10 MB."""
    import app.main as main
    from app.db import run_migrations

    run_migrations()
    sent = []

    async def body_is_read():
        raise AssertionError("read the body")

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": path, "raw_path": path.encode(), "query_string": b"code=wrong",
             "headers": [], "http_version": "1.1", "scheme": "http", "root_path": "", "client": None, "server": None}
    asyncio.run(main.app(scope, body_is_read, send))
    assert sent[0]["status"] == 403


def test_every_get_route_says_whether_it_only_reads():
    """A GET skips the `X-FrameTxt` check, so any link or picture on another site can call one. New: put it in READS,
    or make it a POST. If it has to be a GET that saves something or gives out a key, put it in SAVES (reading.py),
    with why that's safe."""
    listed, gets = READS | SAVES.keys(), {r.path for r in routes() if "GET" in (r.methods or ())}
    assert sorted(gets - listed) == [], "New: put these in READS here or SAVES in reading.py"
    assert sorted(listed - gets) == [], "Gone: take these out"
    assert not READS & SAVES.keys()


def test_a_change_is_saved_before_the_answer():
    """A page asks again right after a click: it has to see what the click did. The answer goes out through this small
    layer, which looks at the database just before."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import settings_store
    from app.db import DB, run_migrations, session_scope

    run_migrations()
    app, seen = FastAPI(), []

    @app.post("/api/change")
    def change(db=DB):
        settings_store.put(db, "x", "new")

    async def looks_first(scope, receive, send):
        async def look(message):
            if message["type"] == "http.response.start":
                with session_scope() as db:
                    seen.append(settings_store.get(db, "x"))
            await send(message)

        await app(scope, receive, look)

    TestClient(looks_first).post("/api/change")
    assert seen == ["new"]


def test_every_route_saves_before_it_answers():
    """`db: Session = DB`, not `Depends(get_db)`."""
    from app.db import get_db

    def under(dependant):
        for d in dependant.dependencies:
            yield d
            yield from under(d)

    ours = [r for r in routes() if r.endpoint.__module__.startswith("app.")]
    sessions = [(r.path, d.scope) for r in ours for d in under(r.dependant) if d.call is get_db]
    assert len(sessions) > 100
    assert sorted(path for path, scope in sessions if scope != "function") == []


def test_a_get_that_saves_something_is_caught(reading_saves_nothing):
    """The check in conftest that keeps READS true, on a route that isn't in SAVES."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import settings_store
    from app.db import DB, run_migrations

    run_migrations()
    app = FastAPI()

    @app.get("/api/looks-harmless")
    def looks_harmless(db=DB):
        settings_store.put(db, "x", "1")

    TestClient(app).get("/api/looks-harmless")
    assert reading_saves_nothing == {"/api/looks-harmless"}
    reading_saves_nothing.clear()


def test_a_route_that_looks_at_the_servers_first_is_caught(roles_stay_put):
    """The check in conftest, on a route like the ones Make main could cross."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import servers, settings_store
    from app.db import DB, run_migrations, write_alone, write_alone_afresh

    run_migrations()
    app = FastAPI()

    @app.post("/api/first")
    def looks_first(db=DB):
        servers.current_server(db)
        settings_store.put(db, "x", "1")

    @app.post("/api/late")
    def alone_too_late(db=DB):
        server = servers.current_server(db)
        write_alone(db)
        settings_store.put(db, "x", str(server))

    @app.post("/api/alone")
    def alone(db=DB):
        write_alone(db)
        servers.current_server(db)
        settings_store.put(db, "x", "2")

    @app.post("/api/afresh")
    def alone_afresh(db=DB):
        servers.current_server(db)
        write_alone_afresh(db)
        settings_store.put(db, "x", "3")

    client = TestClient(app)
    for path in ("/api/alone", "/api/afresh"):
        assert client.post(path).status_code == 200
    assert roles_stay_put == set()
    for path in ("/api/first", "/api/late"):
        assert client.post(path).status_code == 200
    assert roles_stay_put == {f"{__name__}.looks_first", f"{__name__}.alone_too_late"}
    roles_stay_put.clear()


def test_routes_that_may_look_first_are_still_there():
    assert MAY.keys() <= {f"{r.endpoint.__module__}.{r.endpoint.__name__}" for r in routes()}


def _at_once(call, times=12):
    with ThreadPoolExecutor(times) as pool:
        return {r.status_code for r in pool.map(lambda _: call(), range(times))}


def test_the_first_webhook_calls_can_come_together(monkeypatch):
    """A season arrives as many calls in a row, each in its own thread."""
    from fastapi.testclient import TestClient

    import app.main as main
    from app import api_webhook, settings_store
    from app.db import session_scope

    monkeypatch.setattr(api_webhook, "_sync_soon", lambda _reason: None)
    with TestClient(main.app, headers={"X-FrameTxt": "1"}, raise_server_exceptions=False) as c:
        code = c.get("/api/settings/plex-webhook").json()["code"]
        for _ in range(8):
            with session_scope() as db:
                settings_store.delete(db, settings_store.WEBHOOK_LAST_KEY)
            assert _at_once(lambda: c.post(f"/api/servers/webhook?code={code}", json={"NotificationType": "ItemAdded"})) == {200}


def test_a_font_can_be_uploaded_twice_at_once():
    from fastapi.testclient import TestClient

    import app.main as main

    font = next(ROOT.glob("fonts/**/*.ttf")).read_bytes()
    with TestClient(main.app, headers={"X-FrameTxt": "1"}, raise_server_exceptions=False) as c:
        for _ in range(8):
            assert _at_once(lambda: c.post("/api/fonts/upload?name=a.ttf&family=Mine", content=font)) == {200}


def test_the_first_health_report_may_send_a_message(monkeypatch, notifications_stay_here):
    """Why it's in SAVES: with no check made yet it makes one, and a problem it finds is noted and sent."""
    from fastapi.testclient import TestClient

    import app.main as main
    from app import health

    with TestClient(main.app, headers={"X-FrameTxt": "1"}) as c:
        c.post("/api/settings/notifications/services", json={"kind": "ntfy", "fields": {"topic": "a-topic"}})
        monkeypatch.setattr(health, "_last", None)
        assert c.get("/api/health/report").status_code == 200
        assert notifications_stay_here
