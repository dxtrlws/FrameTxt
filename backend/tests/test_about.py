"""Settings → About (configuration, scheduled tasks, update check) and the "What's new" window."""

import pytest

from app import changelog, updates

SAMPLE = """# What's new

<!-- notes for whoever writes it; never shown -->

## 2.1.0

### New
- **Ahead of release.** Hidden until this version is out.

## 2.0.0 · Dec 3, 2026

### New
- **Big thing.** It does
  a lot.
- Second `item`.

### Fixed
- A bug.

## 1.9.0 · Nov 30, 2026

- A line without a section.

## 1.10.0 · Dec 1, 2026

### Changed
- Sorted by version, not by where it sits in the file.
"""


def test_version_key_orders_numbers_not_text():
    assert updates.version_key("1.10.0") > updates.version_key("1.9.9")
    assert updates.version_key("v2.0.0") == (2, 0, 0)
    assert updates.version_key("nonsense") == (0, 0, 0)


def test_parse_changelog():
    entries = changelog.parse(SAMPLE)
    assert [e["version"] for e in entries] == ["2.1.0", "2.0.0", "1.10.0", "1.9.0"]
    big = entries[1]
    assert big["date"] == "Dec 3, 2026"
    assert big["sections"][0] == {"title": "New", "items": ["**Big thing.** It does a lot.", "Second `item`."]}
    assert big["sections"][1] == {"title": "Fixed", "items": ["A bug."]}
    assert entries[3]["sections"] == [{"title": "", "items": ["A line without a section."]}]
    assert entries[0]["date"] is None
    assert "notes for whoever" not in str(entries)


def test_shipped_changelog_has_this_version():
    from app import __version__

    versions = [e["version"] for e in changelog.entries()]
    assert versions, "changelog.md is missing or empty"
    assert updates.version_key(versions[0]) >= updates.version_key(__version__)
    assert __version__ in versions, "Add this version to backend/app/changelog.md (docs/RELEASE.md)"


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setattr(changelog, "entries", lambda: tuple(changelog.parse(SAMPLE)))
    monkeypatch.setattr(changelog, "__version__", "2.0.0")


@pytest.fixture
def db():
    from app.db import init_engine, run_migrations, session_scope

    run_migrations()
    init_engine()
    with session_scope() as s:
        yield s


def test_whats_new_after_an_update(sample, db):
    from app import settings_store

    settings_store.put(db, changelog.SEEN_KEY, "1.9.0")
    got = changelog.whats_new(db)
    assert got["show"] is True
    assert [e["version"] for e in got["entries"]] == ["2.0.0", "1.10.0"]  # not 2.1.0: not released yet
    changelog.mark_seen(db)
    assert changelog.whats_new(db)["show"] is False
    # Going back to an older version never moves "seen" backwards.
    settings_store.put(db, changelog.SEEN_KEY, "2.0.0")
    changelog.__version__ = "1.10.0"  # restored by monkeypatch
    changelog.mark_seen(db)
    assert settings_store.get(db, changelog.SEEN_KEY) == "2.0.0"


def test_fresh_install_starts_with_nothing_new(sample, db):
    changelog.note_fresh_install(db)
    assert changelog.whats_new(db) == {"version": "2.0.0", "since": "2.0.0", "show": False, "entries": []}


def test_update_from_before_whats_new_shows_this_version(sample, db):
    from app.models import MediaServer

    db.add(MediaServer(server_uid="m", name="Living Room", base_url="http://plex", token="t"))
    db.flush()
    changelog.note_fresh_install(db)  # an install in use is left alone
    got = changelog.whats_new(db)
    assert got["since"] is None
    assert [e["version"] for e in got["entries"]] == ["2.0.0"]


RELEASE_BODY = """A security update. Update the image as usual.

### Fixed
- **Skip sign-in at home let everyone in.** Everyone signs in now.
- **A flood of requests could crash FrameTxt.** Requests have a size limit
  now, and sign-in checks run two at a time.

### Changed
- **A safer `docker-compose.yml`.** [Download the new one](https://example.com/compose.yml) or copy the lines.
  - Lines for a reverse proxy are in it too.
  - If you run as root, remove the cap lines.

No database changes.

### Things to know
- The database update runs by itself.

### Update
`docker compose pull && docker compose up -d`
"""


def test_release_notes_keep_new_fixed_changed_points():
    assert updates.release_notes(RELEASE_BODY) == [
        {
            "title": "Fixed",
            "items": [
                "**Skip sign-in at home let everyone in.** Everyone signs in now.",
                "**A flood of requests could crash FrameTxt.** Requests have a size limit now, and sign-in checks run two at a time.",
            ],
        },
        # Sub-points and the paragraph after them stay on GitHub; a link keeps its text.
        {"title": "Changed", "items": ["**A safer `docker-compose.yml`.** Download the new one or copy the lines."]},
    ]
    assert updates.release_notes(None) == [] and updates.release_notes("Just a paragraph.") == []
    assert updates.release_notes("## FIXED\n* **Lower-case heading and star.**") == [
        {"title": "Fixed", "items": ["**Lower-case heading and star.**"]}
    ]


def test_update_check(monkeypatch, db):
    from fakehttp import FakeHTTP

    monkeypatch.setenv("FRAMETXT_UPDATE_CHECK", "1")
    monkeypatch.setattr(updates, "__version__", "1.5.0")
    reply = {"tag_name": "v1.6.0", "html_url": "https://github.com/x/releases/tag/v1.6.0", "published_at": "2026-12-02T10:00:00Z",
             "body": "### New\n- **Releases on About.** The newest releases are on Settings → About."}
    routes = {("GET", "/repos/dxtrlws/FrameTxt/releases/latest"): lambda req: (200, reply)}
    with FakeHTTP(routes) as srv:
        monkeypatch.setattr(updates, "RELEASES_URL", srv.url + "/repos/dxtrlws/FrameTxt/releases/latest")
        assert updates.due(db) is True
        got = updates.check_now()
        assert got["latest"] == "1.6.0" and got["newer"] is True and got["error"] is None
        assert got["next_at"] is not None
        assert got["notes"] == [{"title": "New", "items": ["**Releases on About.** The newest releases are on Settings → About."]}]
        assert got["releases_url"] == updates.RELEASES_PAGE
        assert srv.requests[-1]["headers"]["User-Agent"].startswith("FrameTxt/")
    db.commit()
    assert updates.due(db) is False  # checked today

    with FakeHTTP({}) as srv:  # 404: no releases
        monkeypatch.setattr(updates, "RELEASES_URL", srv.url + "/nothing")
        got = updates.check_now()
        assert got["error"] and got["newer"] is False and got["notes"] == []

    monkeypatch.setenv("FRAMETXT_UPDATE_CHECK", "0")  # turned off for the whole install
    db.commit()
    assert updates.is_on(db) is False and updates.due(db) is False


pytest.importorskip("fastapi")
pytest.importorskip("httpx")


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def test_about_api(client):
    body = client.get("/api/about").json()
    cfg = body["config"]
    assert cfg["database"]["up_to_date"] is True and cfg["database"]["revision"]
    assert cfg["database"]["path"].endswith("frametxt.db")
    assert cfg["log"]["path"].endswith("frametxt.log")
    assert cfg["backups"]["keep"] == {"update": 5, "daily": 7, "manual": 5, "restore": 3, "reset": 3}
    assert cfg["sync_hours"] == 0 and cfg["workers"] == 0  # from conftest
    assert cfg["platform"]["python"] and cfg["platform"]["sqlite"]
    keys = [t["key"] for t in body["tasks"]]
    assert keys == ["sync", "check", "auto_layout", "backup", "webhook", "updates"]
    tasks = {t["key"]: t for t in body["tasks"]}
    assert tasks["sync"]["state"] == "off"  # FRAMETXT_SYNC_HOURS=0
    assert tasks["webhook"]["on"] is False
    assert tasks["updates"]["on"] is False and body["update"]["locked_off"] is True


def test_update_check_switch(client, monkeypatch):
    monkeypatch.setenv("FRAMETXT_UPDATE_CHECK", "1")
    assert client.put("/api/about/update-check", json={"on": False}).json()["on"] is False
    assert client.get("/api/about").json()["update"]["on"] is False
    assert client.put("/api/about/update-check", json={"on": True}).json()["on"] is True


def test_whats_new_api(client):
    from app import __version__

    # A new install (no Plex server yet) has nothing to show...
    assert client.get("/api/whats-new").json()["show"] is False
    # ...until it's updated past the version it last showed.
    from app import settings_store
    from app.db import session_scope

    with session_scope() as s:
        settings_store.put(s, changelog.SEEN_KEY, "0.0.1")
    got = client.get("/api/whats-new").json()
    assert got["show"] is True and got["entries"][0]["version"] == __version__
    assert client.post("/api/whats-new/seen").json() == {"ok": True}
    assert client.get("/api/whats-new").json()["show"] is False
    log = client.get("/api/changelog").json()["entries"]
    assert all(updates.version_key(e["version"]) <= updates.version_key(__version__) for e in log)


def test_redact_hides_secrets_and_tokens_in_addresses():
    from app import diagnostics

    text = (
        "GET http://plex:32400/library?X-Plex-Token=plexsecret99&x=1 "
        "Authorization: Bearer abcdefghijklmnop key sk-ant-0123456789abcdefXYZ tmdb=my-tmdb-key-123 short=abc"
    )
    out = diagnostics.redact(text, ["my-tmdb-key-123"])
    for gone in ("plexsecret99", "abcdefghijklmnop", "sk-ant-0123456789abcdefXYZ", "my-tmdb-key-123"):
        assert gone not in out
    assert "X-Plex-Token=(hidden)&x=1" in out and "short=abc" in out


def test_diagnostics_zip_leaves_out_every_secret(client, monkeypatch):
    import io
    import zipfile

    from app import applog, crypto, diagnostics, settings_store
    from app.db import session_scope
    from app.models import AIModel, MediaServer

    tmdb, plex, ai, hook = "tmdb-key-0123456789", "plex-token-abcdef", "ai-key-zyxwvu98765", "hook-code-55555"
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, tmdb, secret=True)
        settings_store.put(db, settings_store.WEBHOOK_CODE_KEY, hook, secret=True)
        settings_store.put(db, settings_store.STILLS_PREFER_KEY, "plex")
        db.add(MediaServer(server_uid="diag", name="Den", base_url="http://den:32400", token=crypto.encrypt(plex)))
        db.add(AIModel(name="Mine", provider="anthropic", model="some-model", api_key=crypto.encrypt(ai)))
    # Secrets that leaked into the log by mistake are taken out too.
    monkeypatch.setattr(applog, "full_text", lambda: f"sent with {plex} and {tmdb}\nwebhook?code={hook}\nai {ai}\n")

    r = client.get("/api/about/diagnostics")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "frametxt-diagnostics-" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert sorted(z.namelist()) == ["README.txt", "about.json", "frametxt.log", "servers.json", "settings.json"]
        everything = "\n".join(z.read(n).decode() for n in z.namelist())
        settings = z.read("settings.json").decode()
        servers = z.read("servers.json").decode()
    for secret in (tmdb, plex, ai, hook):
        assert secret not in everything
    assert f'"{settings_store.TMDB_KEY}": "{diagnostics.HIDDEN}"' in settings
    assert f'"{settings_store.STILLS_PREFER_KEY}": "plex"' in settings
    assert "http://den:32400" in servers and '"has_key": true' in servers
