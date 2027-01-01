"""Schema and sync-to-database tests (need SQLAlchemy + Alembic, i.e. run them in Docker)."""

from datetime import timedelta

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("alembic")

from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app import db as dbmod  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    Card,
    Episode,
    Library,
    MediaServer,
    Show,
    utcnow,
)
from app.plex.parse import EpisodeInfo, ShowInfo  # noqa: E402
from app.sync import SyncCounts, prune, upsert_library  # noqa: E402


@pytest.fixture
def database(tmp_path):
    url = f"sqlite:///{tmp_path / 'test.db'}"
    dbmod.run_migrations(url)
    dbmod.init_engine(url)
    yield url


def test_migration_matches_models(database):
    engine = dbmod.get_engine()
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == [], diff


def test_wal_mode(database):
    with dbmod.get_engine().connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


def _seed_library(db) -> int:
    server = MediaServer(name="Fake", base_url="http://x", token="t", server_uid="m")
    db.add(server)
    db.flush()
    lib = Library(server_id=server.id, remote_key="1", title="TV Shows", enabled=True)
    db.add(lib)
    db.flush()
    return lib.id


def _show(key, title):
    return ShowInfo(remote_id=key, title=title, sort_title=None, year=2020)


def _ep(key, show_key, season, number, title="Real Title", labels=()):
    return EpisodeInfo(
        remote_id=key, show_remote_id=show_key, season=season, number=number, title=title,
        air_date=None, thumb_ref=f"/library/metadata/{key}/thumb/1", labels=list(labels),
    )


def test_upsert_and_prune(database):
    with dbmod.session_scope() as db:
        lib_id = _seed_library(db)

    first = utcnow()
    counts = SyncCounts()
    with dbmod.session_scope() as db:
        upsert_library(
            db, lib_id,
            [_show("1", "A"), _show("2", "B")],
            [_ep("11", "1", 1, 1), _ep("12", "1", 1, 2, "TBA"), _ep("21", "2", 1, 1, labels=["Overlay"]), _ep("99", "missing", 1, 1)],
            first, counts,
        )
        prune(db, [lib_id], first, counts)
    assert (counts.shows, counts.episodes, counts.new_episodes) == (2, 3, 3)
    assert counts.waiting_titles == 1 and counts.kometa_overlays == 1

    # Second sync: show B and episode 12 are gone from Plex; episode 11 has a card so... it stays anyway.
    second = first + timedelta(minutes=5)
    counts2 = SyncCounts()
    with dbmod.session_scope() as db:
        ep21 = db.scalars(select(Episode).where(Episode.remote_id == "21")).one()
        db.add(Card(episode_id=ep21.id, status="applied"))
    with dbmod.session_scope() as db:
        upsert_library(db, lib_id, [_show("1", "A renamed")], [_ep("11", "1", 1, 1, "New name")], second, counts2)
        prune(db, [lib_id], second, counts2)

    with dbmod.session_scope() as db:
        keys = set(db.scalars(select(Episode.remote_id)))
        assert keys == {"11", "21"}  # 12 removed; 21 kept because it has a card
        assert db.scalar(select(func.count(Show.id))) == 2  # B kept: it still has a carded episode
        a = db.scalars(select(Show).where(Show.remote_id == "1")).one()
        assert a.title == "A renamed"
        assert a.episodes[0].title == "New name"
    assert counts2.new_episodes == 0 and counts2.removed_episodes == 1


def test_settings_store_encrypts(database):
    from app import settings_store
    from app.models import Setting

    with dbmod.session_scope() as db:
        settings_store.put(db, "secret.thing", "hunter2", secret=True)
    with dbmod.session_scope() as db:
        row = db.get(Setting, "secret.thing")
        assert row.encrypted and "hunter2" not in row.value
        assert settings_store.get(db, "secret.thing") == "hunter2"
        cid = settings_store.client_identifier(db)
        assert cid.startswith("frametxt-") and settings_store.client_identifier(db) == cid


def test_test_copies_share_a_plex_id(database, monkeypatch):
    """On Plex only: Jellyfin signs out the last FrameTxt with the same ID."""
    from app import crypto, servers, settings_store
    from app.models import MediaServer

    def sent(db, kind):
        server = MediaServer(kind=kind, name="x", base_url="http://nas.test", token=crypto.encrypt("t"), server_uid="u")
        client = servers.client_for(db, server)
        return str((client.plex if kind == "plex" else client).session.headers)

    monkeypatch.setenv("FRAMETXT_PLEX_CLIENT_ID", "frametxt-test-1")
    with dbmod.session_scope() as db:
        own = settings_store.client_identifier(db)
        assert "frametxt-test-1" in sent(db, "plex")
        assert own in sent(db, "jellyfin") and own in sent(db, "emby")
        monkeypatch.setenv("FRAMETXT_PLEX_CLIENT_ID", " ")
        assert own in sent(db, "plex")


def test_two_workers_making_the_same_theme(database):
    """Two layout workers start on a new show at once: the second reuses the first one's theme."""
    from app.models import Theme as ThemeRow
    from app.theme import ensure_theme

    with dbmod.session_scope() as db:
        lib_id = _seed_library(db)
        upsert_library(db, lib_id, [_show("1", "A")], [], utcnow(), SyncCounts())
    with dbmod.session_scope() as first:
        show = first.scalars(select(Show)).one()
        assert show.theme is None  # worker 1 looked: no theme yet
        with dbmod.session_scope() as second:  # worker 2 makes it meanwhile
            ensure_theme(second, second.get(Show, show.id), None)
        row = ensure_theme(first, show, None)  # worker 1 must not crash
        assert row.show_id == show.id
    with dbmod.session_scope() as db:
        assert db.scalar(select(func.count(ThemeRow.id))) == 1


@pytest.mark.parametrize("start", ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", "0026", "0027", "0028", "0029", "0030", "0031", "0032"])
def test_upgrading_keeps_cards(tmp_path, start):
    """An older database with a card in it keeps every row when upgraded. Migrations rebuild tables
    (SQLite batch mode); with foreign keys on, dropping the old episode or card table cascaded and
    deleted every card, card version and still (v1.1.0 on a v1.0.0 database)."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, start)

    con = sqlite3.connect(path)

    def insert(table, **values):
        for _, name, typ, notnull, default, pk in con.execute(f"pragma table_info({table})"):
            if pk or name in values or not notnull or default is not None:
                continue
            t = (typ or "").upper()
            values[name] = (
                0 if any(k in t for k in ("INT", "BOOL", "FLOAT")) else
                "2026-11-21 00:00:00" if "DATE" in t else "{}" if "JSON" in t else "x"
            )
        cols = ",".join(values)
        return con.execute(f"insert into {table} ({cols}) values ({','.join('?' * len(values))})", list(values.values())).lastrowid

    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    since_0008 = "media_server" in tables
    server = insert("media_server" if since_0008 else "plex_server")
    lib = insert("library", server_id=server)
    show = insert("show", library_id=lib)
    ep = insert("episode", show_id=show, **({"remote_id": "101"} if since_0008 else {"rating_key": "101"}))
    insert("theme", show_id=show)
    if "still" in tables:
        picture = insert("asset", kind="still", path="still/aa/a.jpg", sha256="a" * 64)
        insert("still", episode_id=ep, source="tmdb", asset_id=picture)
    card = insert("card", episode_id=ep, status="applied")
    if "card_version" in tables:
        insert("card_version", card_id=card, version_no=1)
    insert("job", card_id=card, type="layout", status="succeeded")
    if "auth_session" in tables:
        user = insert("app_user", username="owner", password_hash="x")
        insert("auth_session", user_id=user, token_hash="t" * 64, expires_at="2027-01-01 00:00:00")
    con.commit()

    renamed = {"plex_server": "media_server"}  # 0008

    def counts(after=False):
        return {t: con.execute(f"select count(*) from {renamed.get(t, t) if after else t}").fetchone()[0] for t in sorted(tables)}

    before = counts()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    con = sqlite3.connect(path)
    assert counts(after=True) == before
    assert con.execute("pragma foreign_key_check").fetchall() == []
    # 0008: the server is a Plex media server, the ids kept their values, and the library still points at it
    assert con.execute("select kind from media_server").fetchone() == ("plex",)
    assert con.execute("select remote_id from episode").fetchone() == ("101",)
    assert {r[2] for r in con.execute("pragma foreign_key_list(library)")} == {"media_server", "library"}
    # 0009: the existing server is the main one; no other servers yet
    assert con.execute("select role from media_server").fetchone() == ("main",)
    assert con.execute("select count(*) from episode_link").fetchone() == (0,)
    # 0010: a deleted card's id (and its version's) isn't given out again, and the rebuilt tables kept
    # their foreign keys, unique constraints and indexes
    for table in ("show", "episode", "asset", "still", "card", "card_version"):
        assert "AUTOINCREMENT" in con.execute("select sql from sqlite_master where name=?", (table,)).fetchone()[0]
    assert [r[2] for r in con.execute("pragma foreign_key_list(card)")] == ["episode"]
    assert any(r[1] == "ix_episode_show_season_number" for r in con.execute("pragma index_list(episode)"))
    con.execute("pragma foreign_keys=on")
    con.execute("delete from card")
    assert con.execute("select count(*) from card_version").fetchone() == (0,)  # still cascades
    new = con.execute("insert into card (episode_id, status, style_overrides) values (?, 'none', '{}')", (ep,)).lastrowid
    assert new > card
    # 0011: an episode can be linked to several items on another server, an item to one episode
    other = insert("media_server", kind="tofa", role="extra")
    link = "insert into episode_link (episode_id, server_id, remote_id, state, locked, last_seen_at) values (?, ?, ?, '', 0, '2026-12-04')"
    con.execute(link, (ep, other, "tv-copy"))
    con.execute(link, (ep, other, "4k-copy"))
    with pytest.raises(sqlite3.IntegrityError):
        con.execute(link, (ep, other, "tv-copy"))
    # 0012: what a send changed in Plex labels, on the card and on each link (empty until a send changes some)
    assert con.execute("select label_changes from card").fetchone() == (None,)
    assert "label_changes" in {r[1] for r in con.execute("pragma table_info(episode_link)")}
    # 0013: browsers signed in before the update count as confirmed (no heads-up about them)
    if "auth_session" in tables:
        assert con.execute("select confirmed from auth_session").fetchone() == (1,)
    assert "confirmed" in {r[1] for r in con.execute("pragma table_info(auth_session)")}
    # 0014: shows (and seasons) can be skipped; every show starts not skipped
    assert con.execute("select skipped, skipped_seasons from show").fetchone() == (0, None)
    # 0015: when a sync first found each episode; ones from before don't count as new
    assert con.execute("select first_seen_at from episode where id = ?", (ep,)).fetchone() == (None,)
    # 0018: the original kept from another server can be the artist's card; none is until a send says so
    assert con.execute("select distinct in_original from episode_link").fetchall() == [(0,)]
    # 0019: not known whether an original from before was an app's upload
    assert con.execute("select original_uploaded from episode where id = ?", (ep,)).fetchone() == (None,)
    # 0029: a still from before hasn't been cut, so its own fingerprint is the original's, and it's still to be looked at
    if "still" in tables and start < "0029":
        assert con.execute("select original_sha256, original_sha1, bars_checked, replaced from still").fetchall() == [("a" * 64, None, 0, 0)]
    # 0020: the owner and the signed-in browsers are as they were, and nobody is linked at a sign-in provider yet
    if "auth_session" in tables:
        assert con.execute("select username, password_hash from app_user").fetchall() == [("owner", "x")]
        assert con.execute("select user_id, token_hash, expires_at from auth_session").fetchall() == [(user, "t" * 64, "2027-01-01 00:00:00")]
        assert con.execute("select signed_in_with from auth_session").fetchall() == [("password",)]
        # 0021: and none of them came in through a provider with a name
        assert con.execute("select provider_name from auth_session").fetchall() == [(None,)]
    for table in ("linked_identity", "sign_in_attempt"):
        assert con.execute(f"select count(*) from {table}").fetchone() == (0,)
        assert [r[2] for r in con.execute(f"pragma foreign_key_list({table})")] == ["app_user"]


def test_upgrading_knows_which_stills_were_uploaded(tmp_path):
    """An upload FrameTxt had already from TMDB kept "tmdb" as its source. Uploads are never cut, so 0029 has to know."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0028")
    con = sqlite3.connect(path)
    for still in (1, 2):
        con.execute("insert into still (id, episode_id, source, chosen, created_at) values (?, 1, 'tmdb', 0, '2026-12-01')", (still,))
    con.execute("insert into event (ts, entity_type, entity_id, action, details) values "
                "('2026-12-01', 'episode', 1, 'still_uploaded', '{\"still_id\": 2, \"width\": 1920}')")
    con.commit()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    assert sqlite3.connect(path).execute("select id, source from still order by id").fetchall() == [(1, "tmdb"), (2, "upload")]


def test_the_first_sync_after_an_upgrade_sends_nothing(tmp_path):
    """See test_library_mapping.py's test_a_sync_that_only_reads for what "done" does."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0022")  # 2.4.2
    con = sqlite3.connect(path)
    for server_id, role in ((1, "main"), (2, "extra")):
        con.execute("insert into media_server (id, kind, role, name, base_url, token, created_at) values (?, 'plex', ?, 'P', 'http://x', 't', '2026-12-01')", (server_id, role))
    con.commit()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    con = sqlite3.connect(path)
    assert con.execute("select mapping_check from media_server order by id").fetchall() == [("",), ("done",)]


def test_upgrading_gives_the_media_folder_path_to_the_main_server(tmp_path):
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0024")
    con = sqlite3.connect(path)
    now = "2026-12-01 00:00:00"
    for server_id, role in ((1, "extra"), (2, "main")):
        con.execute("insert into media_server (id, kind, role, name, base_url, token, created_at) values (?, 'plex', ?, 'P', 'http://x', 't', ?)", (server_id, role, now))
    con.execute("insert into setting (key, value, encrypted, updated_at) values ('media.plex_prefix', '/data/tv', 0, ?)", (now,))
    con.commit()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    con = sqlite3.connect(path)
    assert con.execute("select id, media_path from media_server order by id").fetchall() == [(1, None), (2, "/data/tv")]
    assert con.execute("select count(*) from setting").fetchone() == (0,)


def test_upgrading_keeps_what_was_approved(tmp_path):
    """0030: a card ready to send stays so. One that waits in Review only counts as approved in the version that was sent."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0029")
    con = sqlite3.connect(path)
    for n, (status, sent) in enumerate((("approved", None), ("approved", 5), ("applying", 5), ("applied", 9), ("needs_review", 5), ("needs_review", None), ("stale", 9), ("stale", 5), ("taken_over", 5), ("stale", 0))):
        con.execute(
            "insert into card (episode_id, status, current_version_id, applied_version_id, style_overrides) values (?, ?, 9, ?, '{}')", (n, status, sent)
        )
    # The one that was replaced again: another server has its newer version, so that was approved.
    con.execute("insert into episode_link (episode_id, server_id, remote_id, state, locked, sent_version_id, last_seen_at) values (8, 2, 'x', 'sent', 0, 9, '2026-12-04')")
    con.commit()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    con = sqlite3.connect(path)
    assert [r[0] for r in con.execute("select approved_version_id from card order by id")] == [9, 9, 9, 9, 5, None, 9, 5, 9, 0]


@pytest.mark.parametrize(("kind", "again"), [("jellyfin", True), ("emby", True), ("plex", False)])
def test_upgrading_looks_at_artists_cards_again(tmp_path, kind, again):
    """0032: only where the main server can't say where a picture is from. What was known stays until then."""
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    path = tmp_path / "old.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(dbmod.__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0031")
    con = sqlite3.connect(path)
    now = "2026-12-01 00:00:00"

    def insert(table, **values):
        for _, name, typ, notnull, default, _pk in con.execute(f"pragma table_info({table})"):
            if name not in values and notnull and default is None:
                values[name] = 0 if any(k in typ.upper() for k in ("INT", "BOOL", "FLOAT")) else now if "DATE" in typ.upper() else "{}" if "JSON" in typ.upper() else "x"
        con.execute(f"insert into {table} ({','.join(values)}) values ({','.join('?' * len(values))})", list(values.values()))

    insert("media_server", id=1, kind=kind, role="main")
    insert("library", id=1, server_id=1)
    insert("show", id=1, library_id=1)
    insert("episode", id=1, show_id=1)
    insert("episode", id=2, show_id=1, remote_id="2")
    insert("artist_card", id=1, episode_id=1, on_server=1, judged_thumb="t", judged_image="i@2026-12-01T00:00:00", in_original=1, image_id="i", modified_at="2026-12-01 00:00:00.000000")
    insert("artist_card", id=2, episode_id=2, image_id="newer")
    insert("media_server", id=2, kind=kind, role="extra", name="Was main")
    insert("media_server", id=4, kind=kind, role="extra", name="Renamed since")
    insert("event", id=2, entity_type="plex_server", entity_id=4, action="server_connected")
    insert("media_server", id=3, kind=kind, role="extra", name="Never main")
    insert("event", id=1, entity_type="plex_server", entity_id=1, action="main_server_changed", details='{"old": "Was main"}')
    insert("episode_link", id=3, episode_id=1, server_id=3, remote_id="1", artist_there=1, judged_image="i@2026-12-01T00:00:00", in_original=1)
    insert("episode_link", id=4, episode_id=1, server_id=4, remote_id="1", artist_there=1, judged_image="i@2026-12-01T00:00:00", in_original=1)
    for episode in (1, 2):
        insert("episode_link", id=episode, episode_id=episode, server_id=2, remote_id=str(episode), artist_there=1, judged_image="i@2026-12-01T00:00:00", in_original=1)
    con.commit()
    con.close()
    dbmod.run_migrations(f"sqlite:///{path}")
    con = sqlite3.connect(path)
    image = "i@2026-12-01T00:00:00"
    assert con.execute("select on_server, judged_thumb, judged_image, in_original from artist_card where id = 1").fetchone() == ((1, "t", None, None) if again else (1, "t", image, 1))
    assert con.execute("select in_original from episode_link order by id").fetchall() == [(None if again else 1,)] * 2 + [(1,), (None if again else 1,)]
    assert con.execute("select artist_there, judged_image from episode_link order by id").fetchall() == [(1, None if again else image), (1, image), (1, image), (1, None if again else image)], "a newer version can't be compared"
