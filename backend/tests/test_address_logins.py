"""A saved address can have a login in it (http://me:password@nas). It's used, but never shown again: a guest at home can
open every page, and people attach the diagnostics file and the log to public bug reports."""

import io
import json
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from fakeplex import TOKEN  # noqa: E402
from test_routes import READS  # noqa: E402

PASSWORD = "harbour" + "-lights-99"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def _login(url, login=f"me:{PASSWORD}"):
    return url.replace("://", f"://{login}@")


def _saved(kind):
    """What's really saved, whatever is shown."""
    from app import notify, settings_store
    from app.db import session_scope
    from app.models import AIModel

    with session_scope() as db:
        if kind == "ai":
            return db.query(AIModel).one().base_url
        if kind == "aura":
            return settings_store.get(db, settings_store.AURA_URL_KEY)
        return notify.targets(db)[0]["fields"]["server"]


def _put_everywhere(client, fake_plex, nas):
    ok = [
        client.post("/api/plex/manual", json={"base_url": _login(fake_plex.url), "token": TOKEN}),
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "m", "base_url": _login(nas), "api_key": "k-123456"}),
        client.put("/api/aura", json={"on": False, "url": _login(nas), "key": "k-123456"}),
        client.put("/api/settings/plex-webhook", json={"base_url": _login("http://frametxt.example.com")}),
        client.put("/api/settings/notifications", json={"link": _login("http://frametxt.example.com")}),
        client.post("/api/settings/notifications/services", json={"kind": "webhook", "fields": {"url": _login(nas) + "/hook/a-secret-path"}}),
        client.post("/api/settings/notifications/services", json={"kind": "gotify", "fields": {"server": _login(nas), "token": "k-123456"}}),
        client.post("/api/settings/notifications/services", json={"kind": "ntfy", "fields": {"server": f"me:{PASSWORD}@nas.example.com", "topic": "t"}}),
        client.post("/api/aura/test", json={"url": _login(nas)}),
    ]
    assert [r.status_code for r in ok] == [200] * len(ok), [r.text for r in ok]
    return ok


def test_no_page_shows_the_login(client, fake_plex):
    """Every page there is, the answers to saving it, and what's kept of it in History and the log."""
    import logging

    answers = _put_everywhere(client, fake_plex, "http://127.0.0.1:9")
    logging.getLogger("frametxt").warning("Trouble at %s", _login("http://nas.example.com"))
    for path in sorted(p for p in READS if "{" not in p and p not in ("/api/plex/image", "/api/plex/servers")):
        answers.append(client.get(path))
    answers += [client.get(p) for p in ("/api/settings/plex-webhook", "/api/data/export", "/api/libraries?refresh=true", "/api/health/report")]
    zipped = [r for r in answers if r.headers["content-type"] == "application/zip"]
    assert zipped and len(client.get("/api/events").json()["events"]) > 1
    for r in zipped:
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            assert [n for n in z.namelist() if PASSWORD in z.read(n).decode()] == []
    assert [str(r.url) for r in answers if PASSWORD in r.text] == []
    assert "a-secret-path" not in client.get("/api/settings/notifications").text


@pytest.mark.parametrize("password", [PASSWORD, "my harbour lights"])
def test_what_was_noted_before_it_was_hidden_is_hidden_too(client, password):
    """2.4.1 and earlier wrote the whole address in History, in the log and in a job's error."""
    from app import applog, settings_store
    from app.db import session_scope
    from app.models import Event, Job

    old = _login("http://nas:32400", f"me:{password}")
    with session_scope() as db:
        db.add(Event(entity_type="plex_server", action="server_connected", details={"name": "Den", "url": old}))
        db.add(Job(type="layout", status="failed", error=f"Can't reach Plex at {old}: ConnectionError"))
        settings_store.put(db, settings_store.AURA_LAST_KEY, json.dumps({"error": f"Can't reach AURA at {old}.", "kind": "unreachable"}))
    with applog.log_path().open("a") as f:
        f.write(f"2026-12-01 10:00:00,000 INFO frametxt.events: server_connected: (url='{old}')\n")
    for path in ("/api/events", "/api/events.csv", "/api/logs", "/api/logs/download", "/api/queue", "/api/aura"):
        text = client.get(path).text
        assert password not in text and "nas" in text, path


def test_old_errors_of_other_servers_are_hidden_too(client):
    from app import data_io, settings_store
    from app.db import session_scope
    from app.models import Card, Episode, EpisodeLink, Job, Library, MediaServer, Show

    why = f"Can't reach Jellyfin at {_login('http://nas:8096')}: ConnectionError"
    with session_scope() as db:
        main, other = (MediaServer(kind=k, role=r, server_uid=k, name=k, base_url="http://nas", token="x") for k, r in (("plex", "main"), ("jellyfin", "extra")))
        db.add_all([main, other])
        db.flush()
        lib = Library(server_id=main.id, remote_key="1", title="TV", enabled=True)
        db.add(lib)
        db.flush()
        show = Show(library_id=lib.id, remote_id="1", title="Den")
        db.add(show)
        db.flush()
        ep = Episode(show_id=show.id, remote_id="2", season=1, number=1, title="One")
        db.add(ep)
        db.flush()
        card = Card(episode_id=ep.id, status="approved")
        db.add(card)
        db.flush()
        db.add(EpisodeLink(server_id=other.id, episode_id=ep.id, remote_id="9", state="failed", error=why))
        db.add(Job(type="apply", card_id=card.id, status="failed", error=why))
        settings_store.put(db, f"servers.{other.id}.sync", json.dumps({"error": why}))
        paths = [f"/api/shows/{show.id}", f"/api/cards/{card.id}", "/api/servers", f"/api/servers/{other.id}/missing"]
    for path in paths:
        text = client.get(path).text
        assert PASSWORD not in text and "•••@nas" in text, path
    with session_scope() as db:
        assert PASSWORD not in json.dumps(data_io.export(db))


def test_uvicorns_own_log_lines_hide_it(client):
    """Its tracebacks go to docker logs through its own handler."""
    import logging

    from app import applog

    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("UVICORN %(message)s"))
    logger = logging.getLogger("uvicorn")
    logger.addHandler(handler)
    try:
        applog.configure()
        try:
            raise ValueError(f"netloc 'me:{PASSWORD}@nas' contains invalid characters")
        except ValueError:
            logger.exception("Trouble at %s", _login("http://nas"))
    finally:
        logger.removeHandler(handler)
    assert "UVICORN Trouble at http://•••@nas" in out.getvalue() and PASSWORD not in out.getvalue()


@pytest.mark.parametrize("address", ["http://me:harbour／lights@nas", "http://[bad", "http://me:pa#ss@nas", "http://•••@nas"])
def test_an_address_that_cant_work_is_refused(client, address):
    """And its login isn't in the answer."""
    ntfy = {"kind": "ntfy", "fields": {"server": address, "topic": "t"}}
    for method, path, body in (
        ("POST", "/api/plex/manual", {"base_url": address, "token": TOKEN}),
        ("POST", "/api/servers/jellyfin/check", {"base_url": address}),
        ("POST", "/api/ai-models", {"provider": "anthropic", "model": "m", "base_url": address}),
        ("POST", "/api/aura/test", {"url": address, "key": "k-123456"}),
        ("POST", "/api/settings/notifications/services", ntfy),
        ("POST", "/api/settings/notifications/test", ntfy),
        ("POST", "/api/settings/notifications/services", {"kind": "webhook", "fields": {"url": address}}),
        ("PUT", "/api/settings/plex-webhook", {"base_url": address}),
        ("PUT", "/api/settings/notifications", {"link": address}),
    ):
        r = client.request(method, path, json=body)
        assert r.status_code in (400, 422), (path, r.text)
        assert "harbour" not in r.text and "pa#ss" not in r.text


def test_a_name_without_a_password_isnt_taken_out_of_everything(client):
    """`frametxt@nas` would hide the word "frametxt" in the whole diagnostics file."""
    client.put("/api/aura", json={"on": False, "url": "http://frametxt@nas", "key": "k-123456"})
    with zipfile.ZipFile(io.BytesIO(client.get("/api/about/diagnostics").content)) as z:
        assert "http://•••@nas" in z.read("settings.json").decode() and "frametxt" in z.read("frametxt.log").decode()


@pytest.mark.parametrize("text, hidden", [
    ("at http://me:my harbour@nas:1: gone", "at http://•••@nas:1: gone"),
    ("http://nas:32400 told me@example.com", "http://nas:32400 told me@example.com"),
    ("http://nas:32400: ask me@example.com", "http://nas:32400: ask me@example.com"),
    ("http://nas: ask me@example.com", "http://nas: ask me@example.com"),
])
def test_what_is_hidden_in_text(text, hidden):
    from app import addresses

    assert addresses.hide(text) == hidden


def test_a_server_that_doesnt_answer_isnt_named_with_its_login(client):
    for path, body in (("/api/plex/manual", {"token": TOKEN}), ("/api/servers/jellyfin/check", {}), ("/api/servers/tofa/check", {})):
        r = client.post(path, json={"base_url": _login("http://127.0.0.1:9"), **body})
        assert r.status_code >= 400 and "127.0.0.1:9" in r.text and PASSWORD not in r.text


def test_saving_what_a_form_shows_keeps_the_login(client):
    with FakeHTTP({}) as nas:
        _model_body = {"provider": "openai_compatible", "model": "m", "base_url": _login(nas.url), "api_key": "k-123456"}
        model = client.post("/api/ai-models", json=_model_body).json()["model"]
        assert "•••@" in model["base_url"]
        client.put(f"/api/ai-models/{model['id']}", json={**_model_body, "api_key": None, "base_url": model["base_url"]})
        assert _saved("ai") == _login(nas.url) + "/v1" and client.get("/api/ai-models").json()["models"][0]["api_key"]
        client.post("/api/ai-models/available", json={"provider": "openai_compatible", "base_url": model["base_url"], "model_id": model["id"]})

        aura = client.put("/api/aura", json={"on": False, "url": _login(nas.url), "key": "k-123456"}).json()
        aura = client.put("/api/aura", json={"on": False, "url": aura["url"] + "/"}).json()
        assert _saved("aura") == _login(nas.url) and aura["has_key"]

        body = {"kind": "gotify", "fields": {"server": _login(nas.url), "token": "k-123456"}}
        service = client.post("/api/settings/notifications/services", json=body).json()["services"][0]
        client.put(f"/api/settings/notifications/services/{service['id']}", json={**body, "fields": service["fields"]})
        assert _saved("notify") == _login(nas.url)


def test_a_saved_login_isnt_taken_to_another_address(client):
    """The login goes along with the ••• only to where it was saved for."""
    with FakeHTTP({}) as home, FakeHTTP({}) as elsewhere:
        away = _login(elsewhere.url, "•••")
        body = {"provider": "openai_compatible", "model": "m", "base_url": _login(home.url)}
        model_id = client.post("/api/ai-models", json=body).json()["model"]["id"]
        client.put("/api/aura", json={"on": False, "url": _login(home.url), "key": "k-123456"})
        service = {"kind": "gotify", "fields": {"server": _login(home.url), "token": "k-123456"}}
        service_id = client.post("/api/settings/notifications/services", json=service).json()["services"][0]["id"]
        moved = {"kind": "gotify", "fields": {"server": away, "token": "k-123456"}}
        for method, path, sent in (
            ("POST", "/api/ai-models", {**body, "base_url": away}),
            ("POST", "/api/ai-models/test", {**body, "base_url": away, "model_id": model_id}),
            ("PUT", f"/api/ai-models/{model_id}", {**body, "base_url": away}),
            ("POST", "/api/aura/test", {"url": away, "key": "k-123456"}),
            ("PUT", "/api/aura", {"on": False, "url": away, "key": "k-123456"}),
            ("POST", "/api/settings/notifications/test", {**moved, "id": service_id}),
            ("PUT", f"/api/settings/notifications/services/{service_id}", moved),
            ("PUT", "/api/settings/plex-webhook", {"base_url": away}),
        ):
            r = client.request(method, path, json=sent)
            assert r.status_code in (400, 422) and "login" in r.json()["detail"], path
        assert elsewhere.requests == []
        assert _saved("ai") == _login(home.url) + "/v1" and _saved("aura") == _saved("notify") == _login(home.url)


def test_the_settings_file_has_logins_only_with_the_keys(client, fake_plex):
    from app import data_io
    from app.db import session_scope

    _put_everywhere(client, fake_plex, "http://127.0.0.1:9")
    with session_scope() as db:
        without, full = data_io.export(db), data_io.export(db, with_keys=True)
    assert PASSWORD not in json.dumps(without) and without["settings"]["aura.url"] == "http://•••@127.0.0.1:9"
    assert full["settings"]["aura.url"] == _login("http://127.0.0.1:9") and PASSWORD in full["ai_models"][0]["base_url"]
    # Bringing it back changes nothing: the saved logins, and the keys that go with them, stay
    assert client.post("/api/data/import/preview", json=without).json()["changes"] == 0
    assert not any(key.startswith("servers.") for key in without["settings"])
    # At another address, or in another FrameTxt, the login isn't there: it says so, and never saves the •••
    moved = {**without, "settings": {"aura.url": "http://•••@other.example.com"}, "ai_models": [{**without["ai_models"][0], "name": "New"}]}
    assert client.post("/api/data/import/preview", json=moved).json()["logins_to_type"] == ["AURA address", "New"]
    # The preview doesn't show the login it would replace
    without["settings"]["aura.url"] = "http://other.example.com"
    r = client.post("/api/data/import/preview", json=without)
    assert r.json()["changes"] == 1 and r.json()["keys_to_type"] == ["AURA"] and PASSWORD not in r.text


@pytest.mark.parametrize("address, shown", [
    ("http://nas:32400", "http://nas:32400"),
    ("http://me:pw@nas:32400/x", "http://•••@nas:32400/x"),
    ("https://token@nas", "https://•••@nas"),
    ("me:pw@nas", "•••@nas"),
    ("http://me:p@ss@nas", "http://•••@nas"),
    ("http://me:my pass@nas", "http://•••@nas"),
    ("http://me:pa/ss@nas/x", "http://•••@nas/x"),
    ("http://me:pa#ss@nas", "http://•••@nas"),
    ("https://nas/hooks/@me", "https://nas/hooks/@me"),
    ("http://[::1]:80/@me", "http://[::1]:80/@me"),
    ("", ""),
])
def test_what_is_shown_of_an_address(address, shown):
    from app import addresses

    assert addresses.shown(address) == shown
    assert addresses.without_login(address) == shown.replace("•••@", "")
