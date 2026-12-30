"""Settings → Storage and backups: going back to a backup, Start over, the settings file and Restore all.

FrameTxt restarts itself to put a backup in place; FRAMETXT_RESTART=0 (conftest) skips that, and the tests
"restart" by opening a new TestClient, whose start-up does what was asked (backups.apply_pending).

The sign-in guard is on here: what replaces the whole database or shows the keys asks for the password."""

import json
import sqlite3
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("argon2")

H = {"X-FrameTxt": "1"}
PASSWORD = "harbour-lights-42"


@contextmanager
def started(*, signed_in=True):
    """FrameTxt running, as after a (re)start, with its owner signed in (the account is made the first time)."""
    from fastapi.testclient import TestClient

    import app.main as main
    from app import auth, db

    auth.reset_limits()  # kept in memory, so a restart forgets them
    db.init_engine()  # a fresh engine, as a new process would have
    with TestClient(main.app, headers=H) as c:
        if signed_in:
            way_in = "setup" if c.get("/api/auth/status").json()["setup_needed"] else "login"
            assert c.post(f"/api/auth/{way_in}", json={"username": "dexter", "password": PASSWORD}).status_code == 200
        yield c
    db.get_engine().dispose()  # nothing keeps the file open, as after the process ends


def _put(key, value, secret=False):
    from app import settings_store
    from app.db import session_scope

    with session_scope() as db:
        settings_store.put(db, key, value, secret=secret)


def _get(key):
    from app import settings_store
    from app.db import session_scope

    with session_scope() as db:
        return settings_store.get(db, key)


def _restore(c, name, **body):
    return c.post(f"/api/data/backups/{name}/restore", json=body or {"password": PASSWORD})


def _show(title="Severance", tmdb_id=95396, *, applied=0):
    """A show with `applied` cards sent to the media server. Returns the show id."""
    from app.db import session_scope
    from app.models import Card, Episode, Library, MediaServer, Show

    with session_scope() as db:
        server = db.query(MediaServer).first() or MediaServer(name="Fake", base_url="http://x", token="t", server_uid="m")
        db.add(server)
        db.flush()
        lib = Library(server_id=server.id, remote_key=f"lib-{title}", title="TV Shows", enabled=True)
        db.add(lib)
        db.flush()
        show = Show(library_id=lib.id, remote_id=f"show-{title}", title=title, year=2022, tmdb_id=tmdb_id)
        db.add(show)
        db.flush()
        for n in range(applied):
            ep = Episode(show_id=show.id, remote_id=f"{title}-ep{n}", season=1, number=n + 1, title=f"Ep {n}")
            db.add(ep)
            db.flush()
            db.add(Card(episode_id=ep.id, status="applied", current_version_id=1, applied_version_id=1))
        return show.id


# -- going back to a backup ---------------------------------------------------------------------


def test_going_back_to_a_backup_restarts_and_puts_it_in_place():
    from app import backups

    with started() as c:
        _put("stills.prefer", "plex")
        name = c.post("/api/storage/backups").json()["made"]["name"]
        _put("stills.prefer", "frame")

        preview = c.get(f"/api/data/backups/{name}").json()
        assert preview["backup"]["name"] == name
        assert preview["settings_changed"] >= 1 and preview["cards_changed"] == 0

        assert _restore(c, name).json() == {"restarting": True}
        assert json.loads(backups.pending_path().read_text()) == {"action": "restore", "name": name}
        assert _get("stills.prefer") == "frame"  # nothing changes until the restart

    with started() as c:
        assert _get("stills.prefer") == "plex"
        assert not backups.pending_path().exists()
        kinds = [b.kind for b in backups.listing()]
        assert "restore" in kinds  # the database as it was just before, to come back to
        acts = [e["action"] for e in c.get("/api/events").json()["events"]]
        assert "database_restored" in acts

    # Going back to "before going back" undoes it.
    before = next(b for b in backups.listing() if b.kind == "restore")
    with started() as c:
        _restore(c, before.path.name)
    with started():
        assert _get("stills.prefer") == "frame"


@pytest.fixture
def restarts(monkeypatch):
    """How often FrameTxt was told to restart."""
    from app import backups

    asked = []
    monkeypatch.setattr(backups, "restart_soon", lambda: asked.append(True))
    return asked


def _nothing_happens(restarts):
    from app import backups

    return not restarts and not backups.pending_path().exists()


def _guest_at_home(c, monkeypatch):
    """A browser that "Skip sign-in at home" lets in: it never typed the password."""
    from fastapi.testclient import TestClient

    from app import auth

    home = {"skip_at_home": True, "home_networks": ["192.168.0.0/16"], "password": PASSWORD}
    assert c.put("/api/auth/home", json=home).status_code == 200
    monkeypatch.setattr(auth, "container_gateways", lambda: set())
    guest = TestClient(c.app, client=("192.168.1.42", 5000), headers=H)
    assert guest.get("/api/auth/status").json()["at_home"] is True
    return guest


def _asks_for_the_password(c, act, nothing_happened):
    """`act(client, **body)` without the password, with a wrong one, and too often."""
    from app import auth

    assert act(c, password=None).status_code == 422 and nothing_happened()
    wrong = act(c, password="not-my-password")
    assert wrong.status_code == 403 and wrong.json()["detail"] == "Your current password isn't right."
    assert [act(c, password="not-my-password").status_code for _ in range(auth.FREE_TRIES - 1)] == [403] * (auth.FREE_TRIES - 1)
    waits = act(c, password=PASSWORD)  # even the right one waits now
    assert waits.status_code == 429 and "Too many wrong tries" in waits.json()["detail"]
    assert nothing_happened()
    auth.reset_limits()


def test_going_back_needs_the_password_however_the_browser_got_in(restarts, monkeypatch):
    from app import backups

    with started() as c:
        name = c.post("/api/storage/backups").json()["made"]["name"]
        guest = _guest_at_home(c, monkeypatch)
        for browser in (c, guest):
            _asks_for_the_password(browser, lambda b, **body: _restore(b, name, **body), lambda: _nothing_happens(restarts))
        assert c.post(f"/api/data/backups/{name}/restore").status_code == 422  # as before 2.4.1: no body at all
        assert _nothing_happens(restarts)
        acts = [e["action"] for e in c.get("/api/events").json()["events"]]
        assert "database_restore_asked" not in acts

        assert _restore(guest, name).json() == {"restarting": True}
        assert restarts and backups.pending_path().exists()


def test_a_backup_from_a_newer_version_or_a_missing_one_is_refused():
    from app import backups

    with started() as c:
        c.post("/api/storage/backups")  # makes the backups folder
        newer = backups.folder() / "frametxt-daily-20990101-000000-zzzz.db"
        con = sqlite3.connect(newer)
        con.execute("create table alembic_version (version_num varchar(32))")
        con.execute("insert into alembic_version values ('zzzz')")
        con.commit()
        con.close()
        r = _restore(c, newer.name)
        assert r.status_code == 409 and "newer version" in r.json()["detail"]
        assert c.get("/api/data/backups/frametxt-manual-20000101-000000.db").status_code == 409
        assert not backups.pending_path().exists()


def test_a_pending_restore_that_fails_leaves_the_database_and_runs_once():
    from app import backups

    with started():
        _put("stills.prefer", "plex")
    backups.pending_path().write_text(json.dumps({"action": "restore", "name": "frametxt-manual-20000101-000000.db"}))
    with started():
        assert _get("stills.prefer") == "plex"
        assert not backups.pending_path().exists()  # never a restart loop


# -- start over ---------------------------------------------------------------------------------


def test_start_over_needs_the_words_then_deletes_everything_after_a_backup():
    from app import backups

    with started() as c:
        _put("stills.prefer", "plex")
        assert c.post("/api/data/start-over", json={"confirm": "yes", "password": PASSWORD}).status_code == 400
        assert not backups.pending_path().exists()
        assert c.post("/api/data/start-over", json={"confirm": " Start Over ", "password": PASSWORD}).json() == {"restarting": True}

    with started(signed_in=False) as c:
        assert c.get("/api/auth/status").json()["setup_needed"] is True
        assert _get("stills.prefer") is None
        reset = [b for b in backups.listing() if b.kind == "reset"]
        assert len(reset) == 1  # the database before, to go back to after setup

    with started() as c:
        _restore(c, reset[0].path.name)
    with started():
        assert _get("stills.prefer") == "plex"


def test_start_over_needs_the_password_however_the_browser_got_in(restarts, monkeypatch):
    from app import backups

    def start_over(browser, **body):
        return browser.post("/api/data/start-over", json={"confirm": "start over", **body})

    with started() as c:
        guest = _guest_at_home(c, monkeypatch)
        for browser in (c, guest):
            _asks_for_the_password(browser, start_over, lambda: _nothing_happens(restarts))
        assert start_over(guest).status_code == 422 and _nothing_happens(restarts)

        assert start_over(guest, password=PASSWORD).json() == {"restarting": True}
        assert restarts and backups.pending_path().exists()


# -- the settings file ----------------------------------------------------------------------------


def _save_keys():
    from app import crypto
    from app.db import session_scope
    from app.models import AIModel

    _put("tmdb.key", "tmdb-secret-123456", secret=True)
    with session_scope() as db:
        db.add(AIModel(name="Mine", provider="anthropic", model="m", api_key=crypto.encrypt("ai-secret-98765"), is_default=True))


def _has_keys(r):
    return "tmdb-secret-123456" in r.text or "ai-secret-98765" in r.text


def test_export_leaves_keys_out_unless_asked():
    with started() as c:
        _save_keys()
        _put("stills.prefer", "frame")
        _put("updates.last", '{"checked": "now"}')

        r = c.get("/api/data/export")
        assert r.headers["content-disposition"].startswith('attachment; filename="frametxt-settings-')
        plain = r.json()
        assert not _has_keys(r)
        assert plain["settings"]["stills.prefer"] == "frame" and "updates.last" not in plain["settings"]
        assert "tmdb.key" not in plain["settings"] and "secrets" not in plain
        assert plain["ai_models"][0]["name"] == "Mine" and "api_key" not in plain["ai_models"][0]

        r = c.post("/api/data/export", json={"password": PASSWORD})
        assert r.headers["content-disposition"].startswith('attachment; filename="frametxt-settings-')
        assert r.headers["cache-control"] == "no-store"
        keyed = r.json()
        assert keyed["secrets"]["tmdb.key"] == "tmdb-secret-123456"
        assert keyed["ai_models"][0]["api_key"] == "ai-secret-98765"


def test_exporting_the_keys_needs_the_password_however_the_browser_got_in(monkeypatch):
    def export(browser, **body):
        r = browser.post("/api/data/export", json=body)
        assert r.status_code == 200 or not _has_keys(r)
        return r

    def exports():
        return [e for e in c.get("/api/events").json()["events"] if e["action"] == "settings_exported"]

    with started() as c:
        _save_keys()
        guest = _guest_at_home(c, monkeypatch)
        for browser in (c, guest):
            _asks_for_the_password(browser, export, lambda: not exports())
        assert export(guest).status_code == 422
        assert _has_keys(export(guest, password=PASSWORD))
        assert not _has_keys(c.get("/api/data/export?keys=true"))  # how it was asked for before 2.4.1


def test_import_shows_what_changes_then_changes_only_that():
    from app.db import session_scope
    from app.models import AIModel, Show

    style = {"title_font": "Inter", "title_color": "#ffcc00", "size": 1.2}
    with started() as c:
        show_id = _show()
        _put("stills.prefer", "tmdb")
        _put("sync.auto_layout", "1")
        with session_scope() as db:
            db.add(AIModel(name="Mine", provider="anthropic", model="old"))
        file = {
            "format": "frametxt-settings", "version": 1, "frametxt": "1.10.0",
            "settings": {
                "stills.prefer": "frame",  # changes
                "sync.auto_layout": "1",  # same
                "tmdb.key": "sneaked-in-plain",  # a secret outside "secrets": ignored
                "queue.paused": "1",  # FrameTxt's own state: ignored
            },
            "secrets": {"tmdb.key": "real-tmdb-key-0000"},
            "ai_models": [{"name": "Mine", "provider": "anthropic", "model": "new", "base_url": None, "is_default": True},
                          {"name": "Other", "provider": "google", "model": "g"}],
            "shows": [{"title": "severance", "year": 2022, "tmdb_id": 95396, "style": style, "scrim_style": "soft"},
                      {"title": "Not Here", "year": 1999, "tmdb_id": 1, "style": style}],
        }
        plan = c.post("/api/data/import/preview", json=file).json()
        assert [s["key"] for s in plan["settings"]] == ["stills.prefer"]
        assert plan["settings"][0] == {"key": "stills.prefer", "label": "Stills: try first", "from": "tmdb", "to": "frame"}
        assert [s["key"] for s in plan["secrets"]] == ["tmdb.key"]
        assert plan["ai_models"] == {"added": ["Other"], "changed": ["Mine"]}
        assert plan["shows"] == {"changed": ["Severance"], "missing": ["Not Here"], "same": 0}
        assert plan["changes"] == 5
        assert _get("stills.prefer") == "tmdb"  # the preview changes nothing

        assert c.post("/api/data/import", json=file).json()["changes"] == 5
        assert _get("stills.prefer") == "frame" and _get("queue.paused") is None
        assert _get("tmdb.key") == "real-tmdb-key-0000"
        with session_scope() as db:
            models = {m.name: m for m in db.query(AIModel)}
            assert models["Mine"].model == "new" and models["Mine"].is_default and not models["Other"].is_default
            theme = db.get(Show, show_id).theme
            assert theme.label_style["style"] == style and theme.title_color == "#ffcc00" and theme.locked
            assert theme.scrim_style == "soft"

        again = c.post("/api/data/import/preview", json=file).json()
        assert again["shows"]["same"] == 1 and again["settings"] == [] and again["secrets"] == []


def test_import_refuses_other_files():
    with started() as c:
        assert c.post("/api/data/import/preview", content=b"not json").status_code == 400
        r = c.post("/api/data/import/preview", json={"format": "something-else"})
        assert r.status_code == 400 and "isn't a FrameTxt settings file" in r.json()["detail"]
        r = c.post("/api/data/import/preview", json={"format": "frametxt-settings", "version": 9})
        assert "newer version" in r.json()["detail"]


# -- Restore all --------------------------------------------------------------------------------


def test_restore_all_queues_every_sent_card():
    from app.db import session_scope
    from app.models import Card, Job

    with started() as c:
        _show(applied=3)
        assert c.get("/api/data").json() == {"sent": 3}
        assert c.post("/api/data/restore-all").json() == {"queued": 3, "skipped": 0}
        with session_scope() as db:
            assert {j.type for j in db.query(Job)} == {"restore"}
            assert {card.status for card in db.query(Card)} != {"applied"}
