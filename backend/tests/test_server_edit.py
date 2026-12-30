"""Editing a connected server (Settings → Media servers → Edit): its name, address, sign-in and libraries."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from adding import add_server
from fakehttp import FakeHTTP  # noqa: E402
from fakejellyfin import FakeJellyfin  # noqa: E402
from fakeplex import TOKEN as PLEX_TOKEN  # noqa: E402
from fakeplex import FakePlex  # noqa: E402
from faketofa import TOKEN as TOFA_TOKEN  # noqa: E402
from faketofa import FakeTofa  # noqa: E402

PASSWORD = "harbour-lights-42"


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import auth, sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    auth.reset_limits()
    with TestClient(main.app, headers={"X-FrameTxt": "1"}) as c:
        assert c.post("/api/auth/setup", json={"username": "dexter", "password": PASSWORD}).status_code == 200
        yield c
    auth.reset_limits()


@pytest.fixture
def plex(client, fake_plex):
    """The main server."""
    assert client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN}).status_code == 200
    return client.get("/api/servers").json()["main"]


@pytest.fixture
def jellyfin(client, plex):
    """Another server, signed in to with a password: (its row, the fake)."""
    with FakeJellyfin() as fake:
        r = add_server(client, "/api/servers/jellyfin/password", {"base_url": fake.url, "username": "admin", "password": "secret"})
        assert r.status_code == 200, r.text
        yield r.json()["server"], fake


def _row(client, server_id):
    got = client.get("/api/servers").json()
    return next(s for s in [got["main"], *got["extras"]] if s["id"] == server_id)


def _saved(server_id):
    """(address, token) as they're saved."""
    from app import crypto
    from app.db import session_scope
    from app.models import MediaServer

    with session_scope() as db:
        s = db.get(MediaServer, server_id)
        return s.base_url, crypto.decrypt(s.token)


def _works(client, server_id):
    """The saved sign-in still opens the server."""
    return client.post(f"/api/servers/{server_id}/test", json={}).status_code == 200


# -- the name ---------------------------------------------------------------------------------------------


def test_the_owners_name_is_kept_when_signing_in_again(client, plex, fake_plex):
    own = plex["name"]
    r = client.put(f"/api/servers/{plex['id']}", json={"name": "  Living room "})
    assert r.status_code == 200 and r.json()["server"]["name"] == "Living room" and r.json()["server"]["own_name"] == own

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    assert _row(client, plex["id"])["name"] == "Living room"

    client.put(f"/api/servers/{plex['id']}", json={"name": " "})
    assert _row(client, plex["id"])["name"] == own


def test_another_servers_name_too(client, jellyfin):
    row, fake = jellyfin
    client.put(f"/api/servers/{row['id']}", json={"name": "Attic"})
    add_server(client, "/api/servers/jellyfin/password", {"base_url": fake.url, "username": "admin", "password": "secret"})
    assert _row(client, row["id"])["name"] == "Attic"


# -- the main server's libraries --------------------------------------------------------------------------


def test_the_main_servers_libraries(client, plex):
    lib = plex["libraries"][0]
    r = client.put(f"/api/servers/{plex['id']}", json={"libraries": [{"id": lib["id"], "enabled": True, "spoiler_safe": True}]})
    assert r.status_code == 200
    now = next(x for x in client.get("/api/libraries").json()["libraries"] if x["id"] == lib["id"])
    assert now["enabled"] and now["spoiler_safe"]


def test_another_servers_library_isnt_the_mains(client, plex, jellyfin):
    row, _ = jellyfin
    theirs = row["libraries"][0]["id"]
    r = client.put(f"/api/servers/{plex['id']}", json={"name": "Nope", "libraries": [{"id": theirs, "enabled": False}]})
    assert r.status_code == 404
    assert _row(client, plex["id"])["name"] == plex["name"], "all of it or none"


# -- address and sign-in ----------------------------------------------------------------------------------


def _key(key):
    return {"method": "key", "key": key}


def _change(client, server_id, password=PASSWORD, **body):
    return client.put(f"/api/servers/{server_id}/connection", json={"password": password, **body})


def test_a_new_address(client, plex):
    with FakePlex() as moved:
        r = _change(client, plex["id"], base_url=moved.url, sign_in=_key(PLEX_TOKEN), name="Moved")
        assert r.status_code == 200, r.text
        assert r.json()["server"]["base_url"] == moved.url and r.json()["server"]["name"] == "Moved"
        assert _saved(plex["id"]) == (moved.url, PLEX_TOKEN)


def test_a_new_address_needs_the_key_again(client, plex):
    with FakeHTTP({}) as elsewhere:
        for r in (
            client.post(f"/api/servers/{plex['id']}/test", json={"base_url": elsewhere.url}),
            _change(client, plex["id"], base_url=elsewhere.url),
        ):
            assert r.status_code == 422 and "again" in r.json()["detail"]
        assert not elsewhere.requests, "nothing is asked there without a key"
    assert _saved(plex["id"])[1] == PLEX_TOKEN


def test_the_password_is_asked_first(client, plex):
    with FakePlex() as moved:
        asked = len(moved.requests)
        r = _change(client, plex["id"], password="not-mine", base_url=moved.url, sign_in=_key(PLEX_TOKEN))
        assert r.status_code == 403 and len(moved.requests) == asked
    assert _row(client, plex["id"])["base_url"] == plex["base_url"]


def test_the_name_route_cant_change_the_address(client, plex):
    r = client.put(f"/api/servers/{plex['id']}", json={"name": "A", "base_url": "http://elsewhere.example"})
    assert r.status_code == 422
    assert _row(client, plex["id"])["base_url"] == plex["base_url"]


def test_a_different_server_at_the_address_is_refused(client, plex):
    with FakePlex() as other:
        other.machine_id = "someone-elses"
        for r in (
            client.post(f"/api/servers/{plex['id']}/test", json={"base_url": other.url, "sign_in": _key(PLEX_TOKEN)}),
            _change(client, plex["id"], base_url=other.url, sign_in=_key(PLEX_TOKEN)),
        ):
            assert r.status_code == 409 and "different" in r.json()["detail"] and "Add" in r.json()["detail"]
        assert {path.split("?")[0] for path in other.requests} == {"/identity"}, "which doesn't get the token"
    assert _row(client, plex["id"])["base_url"] == plex["base_url"]


def test_a_different_server_isnt_sent_the_password(client, jellyfin):
    row, _ = jellyfin
    info = {"Id": "another", "ServerName": "Other", "ProductName": "Jellyfin Server", "Version": "12.4.0"}
    with FakeHTTP({("GET", "/System/Info/Public"): lambda _request: (200, info)}) as other:
        how = {"method": "password", "username": "admin", "password": "hunter-two-22"}
        assert _change(client, row["id"], base_url=other.url, sign_in=how).status_code == 409
        assert other.requests and "hunter-two-22" not in json.dumps([str(r) for r in other.requests])


def test_a_refused_sign_in_changes_nothing(client, plex, fake_plex):
    r = _change(client, plex["id"], sign_in=_key("wrong-token"), name="New name")
    assert r.status_code >= 400
    assert _saved(plex["id"]) == (fake_plex.url, PLEX_TOKEN) and _row(client, plex["id"])["name"] == plex["name"]


def test_a_method_the_server_doesnt_have(client, plex, jellyfin):
    row, _ = jellyfin
    assert _change(client, plex["id"], sign_in={"method": "quick", "secret": "s"}).status_code == 422
    assert _change(client, row["id"], sign_in={"method": "plex"}).status_code == 422
    with FakeTofa() as tofa:
        added = add_server(client, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN}).json()["server"]
        assert _change(client, added["id"], sign_in={"method": "password", "username": "a", "password": "b"}).status_code == 422
        assert _change(client, added["id"], sign_in=_key(TOFA_TOKEN)).status_code == 200


# -- signing in with a password or Quick Connect ----------------------------------------------------------


def test_testing_a_password_leaves_the_saved_sign_in_alone(client, jellyfin):
    """Jellyfin signs out the last sign-in from the same device, so the one that's tested is another device."""
    row, fake = jellyfin
    before = _saved(row["id"])
    how = {"method": "password", "username": "admin", "password": "secret"}
    r = client.post(f"/api/servers/{row['id']}/test", json={"sign_in": how})
    assert r.status_code == 200, r.text
    assert _saved(row["id"]) == before and _works(client, row["id"])
    assert len(fake.signed_in) == 1, "and it's signed out again"


@pytest.mark.parametrize("username, password", [("admin", "wrong"), ("kid", "secret")])
def test_a_password_that_wont_do_leaves_the_saved_sign_in_alone(client, jellyfin, username, password):
    row, fake = jellyfin
    how = {"method": "password", "username": username, "password": password}
    assert client.post(f"/api/servers/{row['id']}/test", json={"sign_in": how}).status_code >= 400
    assert _change(client, row["id"], sign_in=how).status_code >= 400
    assert _works(client, row["id"]) and len(fake.signed_in) == 1


def test_signing_in_with_a_password(client, jellyfin):
    row, _ = jellyfin
    before = _saved(row["id"])
    assert _change(client, row["id"], sign_in={"method": "password", "username": "admin", "password": "secret"}).status_code == 200
    assert _saved(row["id"])[1] != before[1] and _works(client, row["id"])


def test_a_refused_save_leaves_the_saved_sign_in_alone(client, jellyfin):
    """Signing in again ends the one in use, so what else is refused (or asked, like replacing cards) comes first."""
    row, _ = jellyfin
    before = _saved(row["id"])
    how = {"method": "password", "username": "admin", "password": "secret"}
    lib = {"id": row["libraries"][0]["id"], "source_id": 9999}
    assert _change(client, row["id"], sign_in=how, name="Attic", libraries=[lib]).status_code == 404
    assert _saved(row["id"]) == before and _works(client, row["id"]) and _row(client, row["id"])["name"] == row["name"]


def test_quick_connect(client, jellyfin):
    row, fake = jellyfin
    before = _saved(row["id"])
    how = {"method": "quick", "secret": "qc-secret"}
    waiting = client.post(f"/api/servers/{row['id']}/test", json={"sign_in": how})
    assert waiting.status_code == 200 and waiting.json()["approved"] is False
    assert _change(client, row["id"], sign_in=how).status_code == 409

    fake.quick_connect["approved"] = True
    assert client.post(f"/api/servers/{row['id']}/test", json={"sign_in": how}).json()["approved"] is True
    assert _saved(row["id"]) == before and _works(client, row["id"]), "testing doesn't use the code up"
    assert _change(client, row["id"], sign_in=how).status_code == 200
    assert _saved(row["id"])[1] != before[1] and _works(client, row["id"])


# -- signing in with Plex ---------------------------------------------------------------------------------


def _on_account(monkeypatch, uid, *uris):
    from app import settings_store
    from app.db import session_scope
    from app.plex import account

    here = account.ServerResource("Fake Plex", uid, PLEX_TOKEN, True, "1.41.0", [account.Connection(u, True, False) for u in uris])
    monkeypatch.setattr(account.PlexAccount, "servers", lambda self, token: [here])
    with session_scope() as db:
        settings_store.put(db, settings_store.ACCOUNT_TOKEN_KEY, "account-token", secret=True)


def test_signing_in_with_plex(client, plex, fake_plex, monkeypatch):
    assert _change(client, plex["id"], sign_in={"method": "plex"}).status_code == 409  # not signed in with Plex
    with FakePlex() as moved:
        _on_account(monkeypatch, moved.machine_id, moved.url)
        assert _change(client, plex["id"], base_url=moved.url, sign_in={"method": "plex"}).status_code == 200
        assert _saved(plex["id"]) == (moved.url, PLEX_TOKEN)


def test_plexs_token_only_goes_where_plex_says_the_server_is(client, plex, fake_plex, monkeypatch):
    _on_account(monkeypatch, fake_plex.machine_id, fake_plex.url)
    with FakePlex() as elsewhere:
        r = client.post(f"/api/servers/{plex['id']}/test", json={"base_url": elsewhere.url, "sign_in": {"method": "plex"}})
        assert r.status_code == 422 and "token" in r.json()["detail"]
        assert {path.split("?")[0] for path in elsewhere.requests} == {"/identity"}


# -- Test connection --------------------------------------------------------------------------------------


def test_testing_without_changing_anything(client, plex):
    r = client.post(f"/api/servers/{plex['id']}/test", json={"base_url": plex["base_url"]})
    assert r.status_code == 200 and r.json()["version"]


def test_testing_says_why_it_failed(client, plex, fake_plex):
    r = client.post(f"/api/servers/{plex['id']}/test", json={"base_url": "http://127.0.0.1:9", "sign_in": _key(PLEX_TOKEN)})
    assert r.status_code >= 400 and "reach" in str(r.json())


def test_an_address_with_a_login_stays_hidden(client, plex, fake_plex):
    word = "hush"
    secret = fake_plex.url.replace("http://", f"http://me:{word}@")
    r = _change(client, plex["id"], base_url=secret, sign_in=_key(PLEX_TOKEN))
    assert r.status_code == 200 and word not in r.text
    shown = r.json()["server"]["base_url"]
    assert word not in shown and client.post(f"/api/servers/{plex['id']}/test", json={"base_url": shown}).status_code == 200
    assert _saved(plex["id"])[0] == secret


# -- the media folder path --------------------------------------------------------------------------------


def _media_path(client):
    return client.get("/api/settings/media").json()["plex_prefix"]


def test_the_media_folder_path_is_the_main_servers(client, plex):
    assert plex["media_path"] is None
    r = client.put(f"/api/servers/{plex['id']}", json={"media_path": " /data/tv ", "name": "Living room"})
    assert r.json()["server"]["media_path"] == "/data/tv" == _media_path(client)

    client.put("/api/settings/media", json={"plex_prefix": "/srv/tv", "frames": True})  # Settings → TMDB and stills
    assert client.get("/api/servers").json()["main"]["media_path"] == "/srv/tv"
    client.put(f"/api/servers/{plex['id']}", json={"name": "Attic"})
    assert _media_path(client) == "/srv/tv", "not sent, so not changed"
    client.put(f"/api/servers/{plex['id']}", json={"media_path": ""})
    assert _media_path(client) is None


def test_another_server_has_no_media_folder_to_change(client, jellyfin):
    row, _ = jellyfin
    assert client.put(f"/api/servers/{row['id']}", json={"media_path": "/data/tv"}).status_code == 422


def test_detecting_the_path_sets_it_for_the_main_server(client, plex, monkeypatch):
    from app import api_settings
    from app.db import session_scope
    from app.models import Episode

    lib = plex["libraries"][0]
    client.put(f"/api/servers/{plex['id']}", json={"libraries": [{"id": lib["id"], "enabled": True}]})
    client.post("/api/sync")
    with session_scope() as db:
        db.query(Episode).first().file_path = "/data/tv/Harbor Lights/Season 01/a.mkv"
    monkeypatch.setattr(api_settings.media, "detect_prefix", lambda paths, root: "/data/tv")
    assert client.post("/api/settings/media/detect").status_code == 200
    assert client.get("/api/servers").json()["main"]["media_path"] == "/data/tv"


def test_a_settings_file_carries_the_path(client, plex):
    client.put(f"/api/servers/{plex['id']}", json={"media_path": "/data/tv"})
    file = client.post("/api/data/export", json={"password": PASSWORD}).json()
    assert file["settings"]["media.plex_prefix"] == "/data/tv"

    client.put(f"/api/servers/{plex['id']}", json={"media_path": "/elsewhere"})
    from app import data_io
    from app.db import session_scope

    with session_scope() as db:
        assert [(s["from"], s["to"]) for s in data_io.plan(db, file)["settings"] if s["key"] == "media.plex_prefix"] == [("/elsewhere", "/data/tv")]
        data_io.apply(db, file)
    assert _media_path(client) == "/data/tv"


def test_a_path_from_before_the_first_server_is_used_by_it(client, fake_plex):
    client.put("/api/settings/media", json={"plex_prefix": "/data/tv", "frames": True})
    assert _media_path(client) == "/data/tv"
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN})
    assert client.get("/api/servers").json()["main"]["media_path"] == "/data/tv" == _media_path(client)
