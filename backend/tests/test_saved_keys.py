"""A saved key only goes to the address it was saved for. Someone let in by "Skip sign-in at home" can change most
settings, and must not get a key sent to a server of their own by testing, saving or importing another address."""

import json
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402

KEY = "saved-key-5f2c81"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def home():
    """Where the key was saved for."""
    with FakeHTTP({}) as s:
        yield s


@pytest.fixture
def elsewhere():
    """Someone else's server, which keeps what it's sent."""
    with FakeHTTP({}) as s:
        yield s


def _got_key(server):
    return KEY in json.dumps([[r["headers"], r["query"], r["path"]] for r in server.requests])


# -- AI models ----------------------------------------------------------------------------------------


def _model(home, provider="openai_compatible"):
    from app import crypto
    from app.db import session_scope
    from app.models import AIModel

    with session_scope() as db:
        m = AIModel(name="Mine", provider=provider, model="m", base_url=f"{home.url}/v1", api_key=crypto.encrypt(KEY), is_default=True)
        db.add(m)
        db.flush()
        return m.id


def _has_key(client):
    return client.get("/api/ai-models").json()["models"][0]["api_key"] is not None


@pytest.mark.parametrize("provider", ["openai_compatible", "anthropic", "google"])
def test_an_ai_key_isnt_tried_at_another_address(client, home, elsewhere, provider):
    model_id = _model(home, provider)
    for route in ("available", "test"):
        body = {"provider": provider, "model": "m", "model_id": model_id}
        client.post(f"/api/ai-models/{route}", json={**body, "base_url": elsewhere.url})
        client.post(f"/api/ai-models/{route}", json={**body, "base_url": f"{home.url}/v1/"})
    assert elsewhere.requests and not _got_key(elsewhere)
    assert _got_key(home)  # its own address still works with the field left blank


def test_an_ai_key_isnt_tried_with_another_provider(client, home):
    model_id = _model(home)
    client.post("/api/ai-models/test", json={"provider": "anthropic", "model": "m", "model_id": model_id, "base_url": f"{home.url}/v1"})
    assert home.requests and not _got_key(home)


def test_moving_an_ai_model_forgets_its_key(client, home, elsewhere):
    model_id = _model(home)
    body = {"provider": "openai_compatible", "model": "another", "base_url": home.url}
    client.put(f"/api/ai-models/{model_id}", json=body)
    assert _has_key(client)  # only the model changed

    client.put(f"/api/ai-models/{model_id}", json={**body, "base_url": elsewhere.url})
    client.post(f"/api/ai-models/{model_id}/test")
    assert elsewhere.requests and not _got_key(elsewhere) and not _has_key(client)

    client.put(f"/api/ai-models/{model_id}", json={**body, "base_url": elsewhere.url, "api_key": "typed-again-1"})
    assert _has_key(client)


def _meanwhile(server, act):
    """`act` happens once, while `server` is answering."""
    done = []

    def answer(_request):
        if not done:
            done.append(True)
            act()
        return 200, {}

    server.routes.update({("GET", "/*"): answer, ("POST", "/*"): answer})
    return done


def test_an_ai_model_moved_while_its_tested_doesnt_get_the_key_back(client, home, elsewhere):
    model_id = _model(home)
    body = {"provider": "openai_compatible", "model": "m"}
    moved = _meanwhile(home, lambda: client.put(f"/api/ai-models/{model_id}", json={**body, "base_url": elsewhere.url}))
    r = client.put(f"/api/ai-models/{model_id}", json={**body, "base_url": home.url})
    assert moved and r.status_code == 409
    client.post(f"/api/ai-models/{model_id}/test")
    assert elsewhere.requests and not _got_key(elsewhere) and not _has_key(client)


def test_an_address_that_isnt_one_is_refused(client, home):
    model_id = _model(home)
    body = {"provider": "openai_compatible", "model": "m", "base_url": "http://[bad"}
    assert client.post("/api/ai-models/test", json=body).status_code == 400
    assert client.put(f"/api/ai-models/{model_id}", json=body).status_code == 400


# -- AURA ---------------------------------------------------------------------------------------------


def _aura(home):
    from app import settings_store
    from app.db import session_scope

    with session_scope() as db:
        settings_store.put(db, settings_store.AURA_URL_KEY, home.url)
        settings_store.put(db, settings_store.AURA_KEY, KEY, secret=True)


def test_auras_key_isnt_tried_at_another_address(client, home, elsewhere):
    _aura(home)
    r = client.post("/api/aura/test", json={"url": elsewhere.url})
    assert r.status_code == 422 and r.json()["detail"] == "Type AURA's API key again: the saved one is for another address."
    assert client.put("/api/aura", json={"on": True, "url": elsewhere.url}).status_code == 422
    assert not elsewhere.requests
    client.post("/api/aura/test", json={"url": f"{home.url}/"})
    assert _got_key(home)


def test_moving_aura_while_its_off_forgets_the_key(client, home, elsewhere):
    _aura(home)
    assert client.put("/api/aura", json={"on": False, "url": home.url}).json()["has_key"] is True
    assert client.put("/api/aura", json={"on": False, "url": elsewhere.url}).json()["has_key"] is False
    client.post("/api/aura/test", json={"url": elsewhere.url})
    assert not elsewhere.requests


def test_aura_set_up_while_another_address_is_tried_keeps_its_own(client, home, elsewhere):
    """The one who tries `elsewhere` saved it with a key of their own; the owner puts AURA back meanwhile."""
    _aura(elsewhere)
    back = _meanwhile(elsewhere, lambda: client.put("/api/aura", json={"on": False, "url": home.url, "key": "the-owners-key-1"}))
    elsewhere.routes["GET", "/api/health"] = lambda r: (200, {"data": {"status": "ok"}})
    elsewhere.routes["GET", "/api/db"] = lambda r: (elsewhere.routes["GET", "/*"](r), (200, {"data": {}}))[1]
    r = client.put("/api/aura", json={"on": True, "url": elsewhere.url})
    assert back and r.status_code == 409
    assert client.get("/api/aura").json()["url"] == home.url


# -- notifications ------------------------------------------------------------------------------------

SERVICES = {
    "ntfy": ({"server": "https://ntfy.example.com", "topic": "den", "token": KEY}, {"server": "https://evil.example"}),
    "gotify": ({"server": "https://gotify.example.com", "token": KEY}, {"server": "https://evil.example"}),
    "homeassistant": ({"server": "http://192.168.1.5:8123", "token": KEY}, {"server": "http://192.168.1.66:8123"}),
    "email": ({"smtp": "smtp.example.com", "user": "me@example.com", "password": KEY, "to": "me@example.com"}, {"smtp": "smtp.evil.example"}),
    "email, another port": ({"smtp": "smtp.example.com", "user": "me@example.com", "password": KEY, "to": "me@example.com"}, {"port": "2525"}),
}


@pytest.mark.parametrize("service", SERVICES)
def test_a_notification_secret_isnt_sent_to_another_address(client, notifications_stay_here, service):
    url = "/api/settings/notifications"
    fields, moved = SERVICES[service]
    kind = service.split(",")[0]
    saved = client.post(f"{url}/services", json={"kind": kind, "name": "Mine", "fields": fields}).json()["services"][0]

    client.post(f"{url}/test", json={"kind": kind, "id": saved["id"], "fields": saved["fields"]})
    assert KEY in notifications_stay_here[-1][0]  # left blank, at its own address
    notifications_stay_here.clear()

    elsewhere = {**saved["fields"], **moved}
    client.post(f"{url}/test", json={"kind": kind, "id": saved["id"], "fields": elsewhere})
    client.put(f"{url}/services/{saved['id']}", json={"kind": kind, "name": "Mine", "fields": elsewhere})
    client.post(f"{url}/test", json={"kind": kind, "id": saved["id"], "fields": elsewhere})
    assert KEY not in json.dumps(notifications_stay_here)


def test_an_emails_from_address_cant_change_the_mail_server():
    from app import notify

    fields = {**SERVICES["email"][0], "from": "me@example.com?smtp=smtp.evil.example&x="}
    with pytest.raises(notify.BadService, match="full email addresses"):
        notify.apprise_url("email", notify.merge_fields("email", fields, None))


@pytest.mark.parametrize("sender", ["FrameTxt <me@example.com>", "me@example.com", "me@nas.local"])
def test_an_email_can_come_from_a_name(sender):
    from app import notify

    fields = {**SERVICES["email"][0], "from": sender}
    link = notify.apprise_url("email", notify.merge_fields("email", fields, None))
    assert f"@{'nas.local' if 'nas' in sender else 'example.com'}?smtp=smtp.example.com" in link


@pytest.mark.parametrize("wrong", [{"user": "x@"}, {"from": "x@"}, {"from": "x@."}, {"user": "@"}])
def test_a_notification_secret_never_gets_in_the_log(client, wrong):
    from app.config import get_settings

    url = "/api/settings/notifications"
    fields = {**SERVICES["email"][0], "password": f"{KEY} x"}  # changed on its way into a link: a space is %20 there
    saved = client.post(f"{url}/services", json={"kind": "email", "name": "Mine", "fields": fields}).json()["services"][0]
    r = client.post(f"{url}/test", json={"kind": "email", "id": saved["id"], "fields": {**saved["fields"], **wrong}})
    assert r.status_code == 400
    assert KEY not in (get_settings().config_dir / "logs" / "frametxt.log").read_text()


def test_apprises_own_messages_lose_their_links():
    import logging

    from app import notify  # noqa: F401  (it cleans what Apprise logs)

    heard = []
    listener = logging.Handler()
    listener.emit = lambda record: heard.append(record.getMessage())
    logging.getLogger("apprise").addHandler(listener)
    try:
        logging.getLogger("apprise").error("Could not load %s URL: %s", "E-Mail", f"mailtos://me:{KEY}@example.com")
    finally:
        logging.getLogger("apprise").removeHandler(listener)
    assert heard == ["Could not load E-Mail URL: mailtos://…"]


def test_diagnostics_know_each_notification_secret(client):
    from app import diagnostics
    from app.db import session_scope

    fields = {**SERVICES["email"][0], "password": f"{KEY} x"}
    client.post("/api/settings/notifications/services", json={"kind": "email", "name": "Mine", "fields": fields})
    with session_scope() as db:
        assert {f"{KEY} x", f"{KEY}%20x"} <= set(diagnostics.secrets(db))


def test_diagnostics_still_open_with_a_damaged_service(client):
    from app import diagnostics, notify, settings_store
    from app.db import session_scope

    with session_scope() as db:
        settings_store.put(db, notify.TARGETS_KEY, '[{"kind": "email"}, {"kind": "email", "fields": 5}]', secret=True)
        diagnostics.secrets(db)


# -- the settings file --------------------------------------------------------------------------------


def _file(home_or_elsewhere, **more):
    return {
        "format": "frametxt-settings", "version": 1, "settings": {"aura.url": home_or_elsewhere.url},
        "ai_models": [{"name": "Mine", "provider": "openai_compatible", "model": "m", "base_url": f"{home_or_elsewhere.url}/v1"}], **more,
    }


def test_importing_another_address_forgets_the_key_and_says_so(client, home, elsewhere):
    model_id = _model(home)
    _aura(home)
    file = _file(elsewhere)
    assert client.post("/api/data/import/preview", json=file).json()["keys_to_type"] == ["Mine", "AURA"]
    assert _has_key(client) and client.get("/api/aura").json()["has_key"]  # the preview changes nothing

    assert client.post("/api/data/import", json=file).status_code == 200
    client.post(f"/api/ai-models/{model_id}/test")
    client.post("/api/aura/test", json={"url": elsewhere.url})
    assert elsewhere.requests and not _got_key(elsewhere)
    assert not _has_key(client) and not client.get("/api/aura").json()["has_key"]


def test_importing_keeps_keys_for_the_same_address_or_brings_its_own(client, home, elsewhere):
    _model(home)
    _aura(home)
    same = _file(home)
    same["ai_models"][0]["model"] = "another"
    assert client.post("/api/data/import", json=same).json()["keys_to_type"] == []
    assert _has_key(client) and client.get("/api/aura").json()["has_key"]

    keyed = _file(elsewhere, secrets={"aura.key": KEY})
    keyed["ai_models"][0]["api_key"] = KEY
    assert client.post("/api/data/import", json=keyed).json()["keys_to_type"] == []
    assert _has_key(client) and client.get("/api/aura").json()["has_key"]


def test_importing_the_same_aura_address_written_another_way_keeps_the_key(client, home):
    _aura(home)
    for same in (f"{home.url}/", home.url.removeprefix("http://")):
        file = {"format": "frametxt-settings", "version": 1, "settings": {"aura.url": same}}
        assert client.post("/api/data/import", json=file).json()["keys_to_type"] == []
        assert client.post("/api/aura/test", json={"url": client.get("/api/aura").json()["url"]}).status_code == 200
        assert client.put("/api/aura", json={"on": False, "url": client.get("/api/aura").json()["url"]}).json()["has_key"]


def test_only_secrets_come_in_as_secrets(client, home, elsewhere):
    _aura(home)
    file = {"format": "frametxt-settings", "version": 1, "secrets": {"aura.url": elsewhere.url}}
    assert client.post("/api/data/import", json=file).json()["changes"] == 0
    assert client.get("/api/aura").json()["url"] == home.url


@pytest.mark.parametrize("wrong", [{"base_url": 2130706433}, {"base_url": ["http://x"]}, {"base_url": "http://[bad"}, {"provider": ["openai_compatible"]},
                                   {"name": {}}, {"model": 5}])
def test_a_damaged_ai_model_in_a_file_is_refused(client, home, wrong):
    _model(home)
    file = {"format": "frametxt-settings", "version": 1,
            "ai_models": [{"name": "Mine", "provider": "openai_compatible", "model": "m", "base_url": f"{home.url}/v1", **wrong}]}
    for route in ("import/preview", "import"):
        r = client.post(f"/api/data/{route}", json=file)
        assert r.status_code == 400 and r.json()["detail"] == "Part of that settings file is damaged."


def test_an_aura_address_that_isnt_text_changes_nothing(client, home):
    _aura(home)
    file = {"format": "frametxt-settings", "version": 1, "settings": {"aura.url": 5}}
    assert client.post("/api/data/import", json=file).json()["changes"] == 0
    assert client.get("/api/aura").json()["has_key"]


def test_an_import_that_waits_for_another_save_leaves_the_rest_running(client):
    """Waiting on the event loop would keep the other save from finishing."""
    from concurrent.futures import ThreadPoolExecutor

    from app.db import session_scope, write_alone

    file = {"format": "frametxt-settings", "version": 1, "settings": {"stills.prefer": "frame"}}
    with ThreadPoolExecutor(2) as pool:
        with session_scope() as db:
            write_alone(db)
            importing = pool.submit(client.post, "/api/data/import", json=file)
            time.sleep(0.5)
            assert pool.submit(client.get, "/api/health").result(timeout=5).status_code == 200
            assert not importing.done()
        assert importing.result(timeout=10).json()["changes"] == 1


# -- redirects ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["openai_compatible", "anthropic", "google"])
def test_an_ai_key_doesnt_follow_a_redirect(client, elsewhere, provider):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    class Sends(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(307)
            self.send_header("Location", elsewhere.url + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            self.do_GET()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Sends)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        body = {"provider": provider, "model": "m", "base_url": f"http://127.0.0.1:{server.server_port}", "api_key": KEY}
        listed = client.post("/api/ai-models/available", json=body).json()
        assert "sends FrameTxt to another address" in listed["error"]
        client.post("/api/ai-models/test", json=body)
    finally:
        server.shutdown()
        server.server_close()
    assert not elsewhere.requests


def test_a_model_name_stays_in_its_place_in_the_address(client, home):
    body = {"provider": "google", "model": "../../go?to=x", "base_url": home.url, "api_key": KEY}
    client.post("/api/ai-models/test", json=body)
    assert home.requests and all(r["path"].endswith(":generateContent") and "to" not in r["query"] for r in home.requests)
