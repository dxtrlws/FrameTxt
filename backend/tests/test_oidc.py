"""Single sign-on: setting up the sign-in provider in Settings → Sign-in and security."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from fakeoidc import FakeProvider  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

H = {"X-FrameTxt": "1"}
PASSWORD = "harbour-lights-42"
SECRET = "client-secret-7f3a9c"
URL = "/api/auth/oidc"


@pytest.fixture
def client():
    """FrameTxt with its owner signed in."""
    import app.main as main
    from app import auth

    auth.reset_limits()
    with TestClient(main.app) as c:
        assert c.post("/api/auth/setup", json={"username": "dexter", "password": PASSWORD}, headers=H).status_code == 200
        yield c
    auth.reset_limits()


@pytest.fixture
def provider():
    with FakeProvider() as p:
        yield p


def details(**changes):
    return {
        "password": PASSWORD, "name": "Pocket ID", "issuer": "https://id.example.com", "client_id": "k3Jx9vQ2",
        "client_secret": SECRET, "address": "https://frametxt.example.com", **changes,
    }


def save(client, **changes):
    return client.put(URL, json=details(**changes), headers=H)


def test_details_are_saved_and_found_again(client):
    assert client.get(URL).json()["saved"] is False

    assert save(client).status_code == 200
    now = client.get(URL)
    assert now.json() == {
        "saved": True, "name": "Pocket ID", "issuer": "https://id.example.com", "client_id": "k3Jx9vQ2", "has_secret": True,
        "address": "https://frametxt.example.com", "return_address": "https://frametxt.example.com/api/auth/oidc/callback",
        "return_path": "/api/auth/oidc/callback", "insecure": False,
    }


# -- who may change it -------------------------------------------------------------------------------


def test_saving_needs_the_owners_password_and_guesses_slow_down(client):
    wrong = save(client, password="not-my-password")
    assert wrong.status_code == 403 and "password isn't right" in wrong.json()["detail"]
    assert client.get(URL).json()["saved"] is False
    for _ in range(4):
        assert save(client, password="not-my-password").status_code == 403
    assert save(client).status_code == 429  # even the right one waits now, as when changing the password


def test_a_browser_let_in_at_home_still_needs_the_password(client, monkeypatch):
    from app import auth

    home = {"skip_at_home": True, "home_networks": ["192.168.0.0/16"]}
    assert client.put("/api/auth/home", json=home, headers=H).status_code == 200
    monkeypatch.setattr(auth, "container_gateways", lambda: set())
    guest = TestClient(client.app, client=("192.168.1.42", 5000))
    assert guest.get("/api/auth/status").json()["at_home"] is True

    assert save(guest, password="a-guess-from-the-sofa").status_code == 403
    assert client.get(URL).json()["saved"] is False
    assert save(guest).status_code == 200


def test_signed_out_browsers_see_and_change_nothing(client, provider):
    save(client)
    stranger = TestClient(client.app)
    assert stranger.get(URL).status_code == 401
    assert save(stranger).status_code == 401
    assert stranger.post(f"{URL}/test", json={"issuer": provider.issuer}, headers=H).status_code == 401
    assert provider.http.requests == []


# -- the details -------------------------------------------------------------------------------------


def _log_file():
    from app.config import get_settings

    return (get_settings().config_dir / "logs" / "frametxt.log").read_text()


def test_the_client_secret_never_comes_back(client):
    from app.db import get_engine

    assert SECRET not in save(client).text
    assert SECRET not in client.get(URL).text
    assert SECRET not in _log_file()
    assert SECRET not in client.get("/api/data/export?keys=true").text
    with get_engine().connect() as conn:
        assert SECRET not in str(conn.exec_driver_sql("SELECT * FROM setting").all())


@pytest.mark.parametrize("wrong", ["a field missing", "too long"])
def test_a_refused_request_doesnt_repeat_what_was_typed(client, wrong):
    body = details(client_secret=SECRET * 100) if wrong == "too long" else details()
    if wrong == "a field missing":
        del body["name"]
    r = client.put(URL, json=body, headers=H)
    assert r.status_code == 422
    assert SECRET not in r.text and PASSWORD not in r.text


def test_a_secret_that_cant_be_read_has_to_be_typed_again(client):
    from app import crypto
    from app.config import get_settings

    save(client)
    get_settings().secret_key_path.unlink()  # someone replaced secret.key
    crypto._fernet.cache_clear()
    assert client.get(URL).json()["has_secret"] is False
    assert save(client, client_secret="").status_code == 422
    assert save(client).json()["has_secret"] is True


def test_a_client_secret_is_required_once(client):
    r = save(client, client_secret="  ")
    assert r.status_code == 422 and "client secret" in r.json()["detail"]
    assert client.get(URL).json()["saved"] is False
    save(client)
    r = save(client, client_secret="", name="My Pocket ID")  # left empty: the saved one stays
    assert r.status_code == 200 and r.json()["name"] == "My Pocket ID" and r.json()["has_secret"] is True


@pytest.mark.parametrize("field", ["name", "client_id"])
def test_empty_details_are_refused(client, field):
    assert save(client, **{field: "   "}).status_code == 422
    assert client.get(URL).json()["saved"] is False


@pytest.mark.parametrize(("typed", "kept"), [
    ("https://FrameTxt.example.com/", "https://frametxt.example.com"),
    (" http://192.168.1.5:8789 ", "http://192.168.1.5:8789"),
    ("https://frametxt.example.com:443", "https://frametxt.example.com"),
    ("http://[FD00:0:0::5]:8789", "http://[fd00::5]:8789"),
    ("https://bücher.example", "https://xn--bcher-kva.example"),
])
def test_frametxts_address_is_tidied(client, typed, kept):
    r = client.put(URL, json=details(address=typed), headers={**H, "Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert r.status_code == 200
    assert r.json()["address"] == kept and r.json()["return_address"] == kept + "/api/auth/oidc/callback"


@pytest.mark.parametrize("address", [
    "", "frametxt.example.com", "ftp://frametxt.example.com", "https://", "https://frametxt.example.com/library",
    "https://frametxt.example.com?x=1", "https://dexter:pw@frametxt.example.com", "https://frametxt.example.com:notaport",
    "https://frame txt.example.com", "javascript:alert(1)", "https://frametxt..example.com",
])
def test_an_address_the_provider_cant_return_to_is_refused(client, address):
    r = save(client, address=address)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert client.get(URL).json()["saved"] is False


# -- the issuer: encrypted, unless it's close by -----------------------------------------------------


@pytest.fixture
def names(monkeypatch):
    """What names resolve to; the tests never ask real DNS."""
    from app import oidc

    known: dict[str, list[str]] = {}
    monkeypatch.setattr(oidc, "_lookup", lambda host: known.get(host, []))
    return known


@pytest.mark.parametrize("issuer", ["http://192.168.1.20:1411", "http://127.0.0.1:1411", "http://[fd00::20]:1411", "http://100.64.3.2"])
def test_http_close_by_is_allowed_with_a_warning(client, issuer):
    r = save(client, issuer=issuer)
    assert r.status_code == 200 and r.json()["insecure"] is True


def test_http_by_name_is_allowed_only_when_every_address_is_close_by(client, names):
    names["pocket-id"] = ["172.18.0.4"]
    names["id.example.com"] = ["93.184.215.14"]
    names["both.example.com"] = ["192.168.1.20", "93.184.215.14"]
    assert save(client, issuer="http://pocket-id:1411").json()["insecure"] is True
    for host in ("id.example.com", "both.example.com", "unknown.example.com"):
        r = save(client, issuer=f"http://{host}")
        assert r.status_code == 422 and "https://" in r.json()["detail"], host
    assert client.get(URL).json()["issuer"] == "http://pocket-id:1411"


@pytest.mark.parametrize("issuer", ["http://93.184.215.14", "http://[2606:2800:21f:cb07::1]", "http://[::ffff:93.184.215.14]",
    "http://[2002:5db8:d70e::1]", "http://[2001:0:5db8:d70e::1]",  # a public IPv4 address inside an IPv6 one
])
def test_http_on_a_public_address_is_refused(client, issuer):
    r = save(client, issuer=issuer)
    assert r.status_code == 422 and "https://" in r.json()["detail"]


@pytest.mark.parametrize("issuer", [
    "", "id.example.com", "ftp://id.example.com", "https://", "https://id.example.com?x=1", "https://id.example.com#x",
    "https://user:pw@id.example.com", "https://id.example.com:notaport", "file:///etc/passwd",
    "https://id..example.com", "https://" + "a" * 64 + ".example.com",
])
def test_an_issuer_that_isnt_one_is_refused(client, issuer):
    r = save(client, issuer=issuer)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_the_issuer_is_kept_as_typed(client):
    """Providers compare it letter by letter: Authentik's ends with a slash, Pocket ID's doesn't."""
    typed = "https://auth.example.com/application/o/frametxt/"
    assert save(client, issuer=f" {typed} ").json()["issuer"] == typed


# -- the settings file ---------------------------------------------------------------------------------


@pytest.mark.parametrize("keys", ["", "?keys=true"])
def test_the_settings_file_leaves_single_sign_on_out(client, keys):
    save(client)
    text = client.get(f"/api/data/export{keys}").text
    for part in ("oidc", "id.example.com", "k3Jx9vQ2", SECRET, "frametxt.example.com"):
        assert part not in text


def test_importing_a_file_cant_change_single_sign_on(client):
    save(client)
    before = client.get(URL).json()
    file = {
        "format": "frametxt-settings", "version": 1,
        "settings": {"oidc.issuer": "https://evil.example", "oidc.client_id": "theirs", "oidc.address": "https://evil.example"},
        "secrets": {"oidc.client_secret": "theirs"},
    }
    assert client.post("/api/data/import/preview", json=file, headers=H).json()["changes"] == 0
    assert client.post("/api/data/import", json=file, headers=H).json()["changes"] == 0
    assert client.get(URL).json() == before


# -- Test ----------------------------------------------------------------------------------------------


def try_it(client, issuer):
    return client.post(f"{URL}/test", json={"issuer": issuer}, headers=H)


def test_finds_the_provider(client, provider):
    r = try_it(client, provider.issuer)
    assert r.status_code == 200
    assert r.json() == {"host": provider.issuer.removeprefix("http://"), "insecure": True}
    assert client.get(URL).json()["saved"] is False  # only looks


def test_an_issuer_ending_in_a_slash_is_found_too(client, provider):
    provider.changes = {"issuer": provider.issuer + "/"}
    assert try_it(client, provider.issuer + "/").status_code == 200


def fails(client, issuer, words):
    r = try_it(client, issuer)
    assert r.status_code == 502, r.text
    assert words in r.json()["detail"]
    return r.json()["detail"]


def test_a_provider_with_another_issuer_is_refused(client, provider):
    provider.changes = {"issuer": "https://someone-else.example"}
    said = fails(client, provider.issuer, "exactly as your provider shows it")
    assert "someone-else" not in said and "https://someone-else.example" in _log_file()


def test_nobody_answering_gets_a_plain_reason_and_the_log_the_technical_one(client):
    with FakeProvider() as gone:
        issuer = gone.issuer
    said = fails(client, issuer, "Couldn't reach")
    assert "Connection" not in said and "refused" in _log_file()


@pytest.mark.parametrize("answer", ["<html>", ["not", "a", "document"], {"issuer": "x"}])
def test_something_else_at_the_address_is_refused(client, provider, answer):
    provider.instead = answer
    fails(client, provider.issuer, "")


def test_a_page_that_isnt_there_is_refused(client, provider):
    provider.status = 404
    fails(client, provider.issuer, "doesn't answer like a sign-in provider")


@pytest.mark.parametrize("field", ["authorization_endpoint", "token_endpoint", "jwks_uri"])
@pytest.mark.parametrize("value", [None, 7, "javascript:alert(1)", "http://93.184.215.14/x"])
def test_a_provider_pointing_somewhere_unsafe_is_refused(client, provider, field, value):
    provider.changes = {field: value}
    fails(client, provider.issuer, "doesn't answer like a sign-in provider")


def test_redirects_arent_followed(client, provider, names):
    provider.status = 302
    fails(client, provider.issuer, "another address")
    assert len(provider.http.requests) == 1


def test_an_untrusted_certificate_says_so(client, monkeypatch):
    import requests

    def untrusted(*_a, **_k):
        raise requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED: self-signed certificate")

    monkeypatch.setattr(requests, "get", untrusted)
    said = fails(client, "https://id.example.com", "certificate")
    assert "VERIFY" not in said and "CERTIFICATE_VERIFY_FAILED" in _log_file()


def test_the_same_rules_for_addresses_apply_to_test(client):
    assert try_it(client, "http://93.184.215.14").status_code == 422
    assert try_it(client, "id.example.com").status_code == 422


def _connections_in_use():
    from app.db import get_engine

    return get_engine().pool.checkedout()


def test_the_database_is_free_while_waiting_for_the_provider(client, provider):
    in_use = []

    def slow(_req):
        in_use.append(_connections_in_use())
        return 200, provider.discovery()

    provider.http.routes[("GET", "/.well-known/openid-configuration")] = slow
    assert try_it(client, provider.issuer).status_code == 200
    assert in_use == [0]


def test_the_database_is_free_while_looking_up_a_name(client, monkeypatch):
    from app import oidc

    in_use = []
    monkeypatch.setattr(oidc, "_lookup", lambda _host: in_use.append(_connections_in_use()) or ["172.18.0.4"])
    assert save(client, issuer="http://pocket-id:1411").status_code == 200
    assert in_use and set(in_use) == {0}


def test_an_answer_nested_too_deep_is_refused(client, provider):
    provider.instead = b"[" * 200_000
    fails(client, provider.issuer, "doesn't answer like a sign-in provider")
