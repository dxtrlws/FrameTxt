"""Settings → Backups and data: going back to a backup, Start over, the settings file and Restore all.

FrameTxt restarts itself to put a backup in place; FRAMETXT_RESTART=0 (conftest) skips that, and the tests
"restart" by opening a new TestClient, whose start-up does what was asked (backups.apply_pending)."""

import json
import sqlite3
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")


@contextmanager
def started():
    """FrameTxt running, as after a (re)start."""
    from fastapi.testclient import TestClient

    import app.main as main
    from app import db

    db.init_engine()  # a fresh engine, as a new process would have
    with TestClient(main.app) as c:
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

        assert c.post(f"/api/data/backups/{name}/restore").json() == {"restarting": True}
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
        c.post(f"/api/data/backups/{before.path.name}/restore")
    with started():
        assert _get("stills.prefer") == "frame"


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
        r = c.post(f"/api/data/backups/{newer.name}/restore")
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
        c.post("/api/auth/setup", json={"username": "dexter", "password": "a long enough password"})
        assert c.get("/api/auth/status").json()["setup_needed"] is False
        assert c.post("/api/data/start-over", json={"confirm": "yes"}).status_code == 400
        assert not backups.pending_path().exists()
        assert c.post("/api/data/start-over", json={"confirm": " Start Over "}).json() == {"restarting": True}

    with started() as c:
        assert c.get("/api/auth/status").json()["setup_needed"] is True
        assert _get("stills.prefer") is None
        reset = [b for b in backups.listing() if b.kind == "reset"]
        assert len(reset) == 1  # the database before, to go back to after setup

    with started() as c:
        c.post(f"/api/data/backups/{reset[0].path.name}/restore")
    with started():
        assert _get("stills.prefer") == "plex"


# -- the settings file ----------------------------------------------------------------------------


def test_export_leaves_keys_out_unless_asked():
    from app import crypto
    from app.db import session_scope
    from app.models import AIModel

    with started() as c:
        _put("tmdb.key", "tmdb-secret-123456", secret=True)
        _put("stills.prefer", "frame")
        _put("updates.last", '{"checked": "now"}')
        with session_scope() as db:
            db.add(AIModel(name="Mine", provider="anthropic", model="m", api_key=crypto.encrypt("ai-secret-98765"), is_default=True))

        r = c.get("/api/data/export")
        assert r.headers["content-disposition"].startswith('attachment; filename="frametxt-settings-')
        plain = r.json()
        assert "tmdb-secret-123456" not in r.text and "ai-secret-98765" not in r.text
        assert plain["settings"]["stills.prefer"] == "frame" and "updates.last" not in plain["settings"]
        assert "tmdb.key" not in plain["settings"] and "secrets" not in plain
        assert plain["ai_models"][0]["name"] == "Mine" and "api_key" not in plain["ai_models"][0]

        keyed = c.get("/api/data/export?keys=true").json()
        assert keyed["secrets"]["tmdb.key"] == "tmdb-secret-123456"
        assert keyed["ai_models"][0]["api_key"] == "ai-secret-98765"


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
