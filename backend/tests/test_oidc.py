"""Single sign-on: setting up the sign-in provider in Settings → Sign-in and security, and linking the owner's
account there."""

import base64
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Semaphore, Thread
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from fakeoidc import CLIENT_ID, CLIENT_SECRET, FakeProvider, rsa_key  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from joserfc import jws, jwt  # noqa: E402
from joserfc.jwk import ECKey, OKPKey  # noqa: E402

H = {"X-FrameTxt": "1"}
PASSWORD = "harbour-lights-42"
SECRET = CLIENT_SECRET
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
        "password": PASSWORD, "name": "Pocket ID", "issuer": "https://id.example.com", "client_id": CLIENT_ID,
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
        "address": "https://frametxt.example.com",
        "return_path": "/api/auth/oidc/callback", "insecure": False, "linked": None,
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

    home = {"skip_at_home": True, "home_networks": ["192.168.0.0/16"], "password": PASSWORD}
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
    assert SECRET not in exported(client, keys=True)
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
    assert r.json()["address"] == kept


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


def exported(client, keys):
    """The settings file, with the keys in it or not."""
    if keys:
        r = client.post("/api/data/export", json={"password": PASSWORD}, headers=H)
    else:
        r = client.get("/api/data/export")
    assert r.json()["with_keys"] is keys
    return r.text


@pytest.mark.parametrize("keys", [False, True])
def test_the_settings_file_leaves_single_sign_on_out(client, keys):
    save(client)
    text = exported(client, keys)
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


@pytest.mark.parametrize("keys", [False, True])
def test_the_settings_file_leaves_skip_sign_in_at_home_out(client, keys):
    home = {"skip_at_home": True, "home_networks": ["192.168.77.0/24"], "password": PASSWORD}
    assert client.put("/api/auth/home", json=home, headers=H).status_code == 200
    text = exported(client, keys)
    for part in ("skip_at_home", "home_networks", "192.168.77.0"):
        assert part not in text


def test_importing_a_file_cant_let_browsers_skip_signing_in(client):
    before = client.get("/api/auth/home").json()
    file = {  # also what a file saved by an older version has in it
        "format": "frametxt-settings", "version": 1,
        "settings": {"auth.skip_at_home": "1", "auth.home_networks": "0.0.0.0/0", "stills.prefer": "frame"},
        "secrets": {"auth.skip_at_home": "1"},
    }
    assert client.post("/api/data/import/preview", json=file, headers=H).json()["changes"] == 1  # the rest still loads
    assert client.post("/api/data/import", json=file, headers=H).json()["changes"] == 1
    assert client.get("/api/auth/home").json() == before and before["skip_at_home"] is False
    assert TestClient(client.app, client=("203.0.113.9", 5000)).get("/api/settings").status_code == 401


# -- Test ----------------------------------------------------------------------------------------------


def try_it(client, issuer):
    return client.post(f"{URL}/test", json={"issuer": issuer}, headers=H)


def test_finds_the_provider(client, provider):
    r = try_it(client, provider.issuer)
    assert r.status_code == 200
    assert r.json() == {"host": provider.issuer.removeprefix("http://")}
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

    monkeypatch.setattr(requests, "request", untrusted)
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


# -- linking the owner's identity --------------------------------------------------------------------


def start(client, password=PASSWORD):
    """Press Save and connect: the provider's address the browser is sent to."""
    r = client.post(f"{URL}/link", json={"password": password}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["url"]


def come_back(client, address):
    """The provider sends the browser back: the FrameTxt page it ends up on."""
    assert address.startswith("https://frametxt.example.com/api/auth/oidc/callback?")
    r = client.get(address.removeprefix("https://frametxt.example.com"), follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def linked(client):
    return client.get(URL).json()["linked"]


LINKED = "/settings/security"


def problem(code):
    return f"/settings/security/single-sign-on?problem={code}"


@pytest.fixture
def ready(client, provider):
    """The provider's details are saved, and nobody is linked yet."""
    assert save(client, issuer=provider.issuer).status_code == 200
    return client


def test_the_owner_connects_their_account(ready, provider):
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    now = linked(ready)
    assert now["label"] == "dexter@example.com" and now["since"].endswith("Z")


def test_a_signed_out_browser_cant_start(ready, provider):
    stranger = TestClient(ready.app)
    assert stranger.post(f"{URL}/link", json={"password": PASSWORD}, headers=H).status_code == 401
    assert provider.http.requests == []


def test_starting_needs_the_password(ready, provider):
    r = ready.post(f"{URL}/link", json={"password": "not-my-password"}, headers=H)
    assert r.status_code == 403 and "set-cookie" not in r.headers
    assert provider.http.requests == []


def test_starting_needs_saved_details(client):
    r = client.post(f"{URL}/link", json={"password": PASSWORD}, headers=H)
    assert r.status_code == 409 and "details first" in r.json()["detail"]


def test_starting_while_the_provider_is_down_says_so(ready, provider):
    provider.status = 503
    r = ready.post(f"{URL}/link", json={"password": PASSWORD}, headers=H)
    assert r.status_code == 502 and "Couldn't reach" in r.json()["detail"]


def test_what_the_provider_is_asked(ready, provider):
    provider.changes = {"authorization_endpoint": f"{provider.issuer}/authorize?tenant=home"}
    first, second = (urlsplit(start(ready)) for _ in range(2))
    asked, again = dict(parse_qsl(first.query)), dict(parse_qsl(second.query))
    assert f"{first.scheme}://{first.netloc}{first.path}" == f"{provider.issuer}/authorize"
    changing = {k: asked.pop(k) for k in ("state", "nonce", "code_challenge")}
    assert asked == {
        "tenant": "home", "response_type": "code", "client_id": CLIENT_ID, "scope": "openid profile email",
        "redirect_uri": "https://frametxt.example.com/api/auth/oidc/callback", "code_challenge_method": "S256",
    }
    assert all(len(v) >= 43 and v != again[k] for k, v in changing.items())


@pytest.mark.parametrize("https", [False, True])
def test_the_cookie_that_remembers_the_browser(ready, https):
    browser = TestClient(ready.app, base_url="https://frametxt.example.com") if https else ready
    if https:
        assert browser.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H).status_code == 200
    cookie = browser.post(f"{URL}/link", json={"password": PASSWORD}, headers=H).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=600" in cookie and "path=/api/auth/oidc/callback" in cookie
    assert ("secure" in cookie) is https


@pytest.mark.parametrize("ways", [None, ["client_secret_basic"], ["client_secret_basic", "client_secret_post"], ["client_secret_post"]])
def test_the_client_secret_goes_the_way_the_provider_wants(ready, provider, ways):
    provider.changes = {"token_endpoint_auth_methods_supported": ways}
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    asked = next(r for r in provider.http.requests if r["method"] == "POST")
    in_form = ways == ["client_secret_post"]  # with both, Basic: some providers allow an app only that unless told otherwise
    assert (SECRET.encode() in asked["raw"]) is in_form and ("Authorization" in asked["headers"]) is not in_form


# -- each attempt works once, for a while, in one browser ----------------------------------------------


def test_an_attempt_works_once(ready, provider):
    back = provider.sign_in(start(ready))
    cookies = dict(ready.cookies)
    assert come_back(ready, back) == LINKED
    ready.cookies.update(cookies)  # even if the browser kept its cookie
    assert come_back(ready, back) == problem("expired")
    assert len([r for r in provider.http.requests if r["method"] == "POST"]) == 1


def test_an_attempt_that_failed_is_used_up_too(ready, provider):
    back = provider.sign_in(start(ready))
    cookies = dict(ready.cookies)
    state = dict(parse_qsl(urlsplit(back).query))["state"]
    assert come_back(ready, f"https://frametxt.example.com/api/auth/oidc/callback?error=access_denied&state={state}") == problem("cancelled")
    ready.cookies.update(cookies)
    assert come_back(ready, back) == problem("expired")
    assert linked(ready) is None


@pytest.mark.parametrize(("minutes", "ends"), [(9, "linked"), (11, "expired")])
def test_an_attempt_lasts_ten_minutes(ready, provider, monkeypatch, minutes, ends):
    from app import oidc_flow
    from app.models import utcnow

    back = provider.sign_in(start(ready))
    monkeypatch.setattr(oidc_flow, "utcnow", lambda: utcnow() + timedelta(minutes=minutes))
    assert come_back(ready, back) == (LINKED if ends == "linked" else problem("expired"))
    assert (linked(ready) is not None) is (ends == "linked")


def test_an_attempt_only_finishes_in_the_browser_that_started_it(ready, provider):
    back = provider.sign_in(start(ready))
    other = TestClient(ready.app)
    assert other.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H).status_code == 200
    assert come_back(other, back) == problem("expired")  # no cookie
    start(other)
    assert come_back(other, back) == problem("expired")  # the cookie of its own attempt
    assert linked(ready) is None
    assert come_back(ready, back) == LINKED  # and nobody else can use up the owner's


@pytest.mark.parametrize("state", ["", "made-up", None])
def test_a_wrong_state_is_refused(ready, provider, state):
    back = provider.sign_in(start(ready))
    asked = dict(parse_qsl(urlsplit(back).query))
    wrong = f"state={state}&" if state is not None else ""
    assert come_back(ready, f"https://frametxt.example.com/api/auth/oidc/callback?{wrong}code={asked['code']}") == problem("expired")
    assert linked(ready) is None


def test_saving_other_details_ends_an_attempt(ready, provider):
    back = provider.sign_in(start(ready))
    save(ready, issuer=provider.issuer, client_id="another-app")
    assert come_back(ready, back) == problem("expired")


def test_details_changed_while_the_provider_answers_link_nobody(ready, provider):
    back = provider.sign_in(start(ready))
    honest = provider.signed

    def meanwhile(claims):
        assert save(ready, client_id="another-app", issuer=provider.issuer).status_code == 200
        return honest(claims)

    provider.forge = meanwhile
    assert come_back(ready, back) == problem("expired")
    assert linked(ready) is None


# -- only for the owner who started it -----------------------------------------------------------------


def test_signing_out_meanwhile_ends_in_no_link(ready, provider):
    back = provider.sign_in(start(ready))
    ready.post("/api/auth/logout", headers=H)
    assert come_back(ready, back) == problem("signed_out")
    ready.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H)
    assert linked(ready) is None


def _change_password(client):
    assert client.post("/api/auth/password", json={"current": PASSWORD, "new": "another-harbour-43"}, headers=H).status_code == 200


def _sign_out(client):
    assert client.post("/api/auth/logout", headers=H).status_code == 200


def test_changing_the_password_ends_an_attempt(ready, provider):
    back = provider.sign_in(start(ready))
    _change_password(ready)  # this browser stays signed in
    assert come_back(ready, back) == problem("signed_out")
    assert _identity() == []


@pytest.mark.parametrize("meanwhile", [_change_password, _sign_out])
def test_so_does_doing_it_while_the_provider_answers(ready, provider, meanwhile):
    back = provider.sign_in(start(ready))
    honest = provider.signed
    provider.forge = lambda claims: meanwhile(ready) or honest(claims)
    assert come_back(ready, back) == problem("signed_out")
    assert _identity() == []


def test_somebody_elses_session_cant_finish_it(ready, provider):
    from app import auth
    from app.db import session_scope
    from app.models import User

    back = provider.sign_in(start(ready))
    with session_scope() as db:
        other = User(username="other", password_hash="x")
        db.add(other)
        db.flush()
        token, _ = auth.start_session(db, other, persistent=False, user_agent=None, ip=None)
    mine = ready.cookies.get(auth.COOKIE)
    ready.cookies.delete(auth.COOKIE)
    ready.cookies.set(auth.COOKIE, token)
    assert come_back(ready, back) == problem("signed_out")
    ready.cookies.delete(auth.COOKIE)
    ready.cookies.set(auth.COOKIE, mine)
    assert linked(ready) is None


# -- tokens that aren't believed -----------------------------------------------------------------------


def _b64(value):
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _hmac_token(claims, secret):
    body = f"{_b64({'alg': 'HS256', 'kid': 'key-1'})}.{_b64(claims)}"
    return f"{body}.{_b64(hmac.new(secret, body.encode(), 'sha256').digest())}"


def _tampered(provider, claims):
    head, _, sign = provider.signed(claims).split(".")
    return f"{head}.{_b64({**claims, 'sub': 'somebody-else'})}.{sign}"


FORGERIES = {
    "signed with another key": lambda p, c: p.signed(c, rsa_key("someone-elses"), kid="key-1"),
    "signed with a key it brings along": lambda p, c: p.signed(c, rsa_key("someone-elses"), kid="key-1", jwk=rsa_key("someone-elses").as_dict(private=False)),
    "changed after signing": _tampered,
    "unsigned": lambda p, c: f"{_b64({'alg': 'none'})}.{_b64(c)}.",
    "unsigned, naming a key": lambda p, c: f"{_b64({'alg': 'none', 'kid': 'key-1'})}.{_b64(c)}.",
    "signed with the client secret": lambda p, c: _hmac_token(c, SECRET.encode()),
    "signed with the public key as a secret": lambda p, c: _hmac_token(c, p.key.as_pem(private=False)),
    "not a token": lambda p, c: "not-a-token",
    "empty": lambda p, c: "",
    "a header that isn't one": lambda p, c: f"{_b64([1])}.{_b64(c)}.x",
    "a key name that isn't one": lambda p, c: f"{_b64({'alg': 'RS256', 'kid': ['key-1']})}.{_b64(c)}.x",
    "claims that aren't": lambda p, c: jws.serialize_compact({"alg": "RS256", "kid": p.key.kid}, b"[1]", p.key),
}


@pytest.mark.parametrize("how", FORGERIES)
def test_a_token_that_isnt_signed_by_the_provider_is_refused(ready, provider, how):
    provider.forge = lambda claims: FORGERIES[how](provider, claims)
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")
    assert linked(ready) is None


def test_a_shared_secret_the_provider_publishes_is_refused_too(ready, provider):
    provider.published = [[{"kty": "oct", "kid": "key-1", "k": _b64(b"a-secret-everyone-can-read")}]]
    provider.forge = lambda claims: _hmac_token(claims, b"a-secret-everyone-can-read")
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")


def _expires(claims):
    """`exp` as seconds from now, worked out when the test runs."""
    return {**claims, "exp": int(time.time()) + claims["exp_in"], "exp_in": None} if "exp_in" in claims else claims


@pytest.mark.parametrize("claims", [
    {"iss": "https://id.example.com"}, {"iss": None},
    {"aud": "another-app"}, {"aud": None}, {"aud": []}, {"aud": ["another-app"]}, {"aud": [CLIENT_ID, "another-app"]},
    {"aud": [CLIENT_ID, "another-app"], "azp": "another-app"}, {"azp": "another-app"},
    {"exp_in": -3600}, {"exp": None}, {"exp": "tomorrow"}, {"exp": True},
    {"nonce": "another-one"}, {"nonce": None}, {"nonce": 7},
    {"sub": None}, {"sub": ""}, {"sub": 7}, {"sub": "x" * 256},
    {"nonce": "\ud800"}, {"sub": "\ud800"},
])
def test_a_token_for_something_else_is_refused(ready, provider, claims):
    provider.claims = _expires(claims)
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")
    assert linked(ready) is None


def test_a_token_from_an_earlier_sign_in_is_refused(ready, provider):
    seen = []
    honest = provider.signed
    provider.forge = lambda claims: seen.append(honest(claims)) or seen[0]
    provider.account["sub"] = "somebody-else"
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")
    assert len(seen) == 2


@pytest.mark.parametrize("claims", [{"aud": [CLIENT_ID]}, {"aud": [CLIENT_ID, "another-app"], "azp": CLIENT_ID}, {"exp_in": -30}])
def test_what_honest_providers_also_send(ready, provider, claims):
    provider.claims = _expires(claims)
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED


# -- the provider's keys -------------------------------------------------------------------------------


def _key_requests(provider):
    return len([r for r in provider.http.requests if r["path"] == "/.well-known/jwks.json"])


def test_changed_keys_are_fetched_again_once(ready, provider):
    provider.key = rsa_key("key-2")
    provider.published = [[rsa_key("key-1")], [rsa_key("key-1"), rsa_key("key-2")]]
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    assert _key_requests(provider) == 2


def test_a_key_the_provider_never_lists_is_refused(ready, provider):
    provider.key = rsa_key("key-2")
    provider.published = [[rsa_key("key-1")]]
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")
    assert _key_requests(provider) == 2


@pytest.mark.parametrize("others", [
    [{"kty": "AKP", "kid": "new-kind"}], [{"kty": "RSA", "kid": "half"}], ["not a key"], [{"kid": "no kind"}],
    [{"kty": "EC", "kid": "odd-curve", "crv": "brainpoolP256r1", "x": "AA", "y": "AA"}],
    [{"kty": "OKP", "kid": "odd-curve", "crv": "Ed1", "x": "AA"}],
    [{**rsa_key("for-encrypting").as_dict(private=False), "use": "enc"}],
])
def test_keys_frametxt_cant_use_are_passed_over(ready, provider, others):
    provider.published = [[*others, provider.key]]
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED


@pytest.mark.parametrize(("alg", "make"), [
    ("ES256", lambda: ECKey.generate_key("P-256", {"kid": "ec"})), ("EdDSA", lambda: OKPKey.generate_key("Ed25519", {"kid": "ed"})),
])
def test_other_public_key_signatures_work(ready, provider, alg, make):
    key = make()
    provider.published = [[provider.key, key]]
    provider.forge = lambda claims: jwt.encode({"alg": alg, "kid": key.kid}, claims, key, algorithms=[alg])
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED


def test_a_provider_with_one_unnamed_key(ready, provider):
    plain = {k: v for k, v in provider.key.as_dict(private=False).items() if k != "kid"}
    provider.published = [[plain]]
    provider.forge = lambda claims: jwt.encode({"alg": "RS256"}, claims, provider.key)
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED


# -- when it doesn't work out --------------------------------------------------------------------------


@pytest.mark.parametrize(("error", "code"), [("access_denied", "cancelled"), ("server_error", "provider"), ("<script>", "provider")])
def test_a_problem_at_the_provider_comes_back_as_a_short_code(ready, provider, error, code):
    state = dict(parse_qsl(urlsplit(start(ready)).query))["state"]
    more = urlencode({"error": error, "error_description": "Call 555-0100 to unlock", "state": state, "next": "https://evil.example"})
    assert come_back(ready, f"https://frametxt.example.com/api/auth/oidc/callback?{more}") == problem(code)
    assert "555-0100" not in _log_file_without_requests() and "<script>" not in _log_file_without_requests()


@pytest.mark.parametrize(("answer", "code"), [
    ((401, {"error": "invalid_client"}), "details"), ((400, {"error": "invalid_client"}), "details"),
    ((400, {"error": "invalid_grant"}), "provider"), ((400, {"error": ["x"]}), "provider"), ((500, b"<html>"), "provider"),
    ((302, {}), "provider"), ((200, {"access_token": "x"}), "provider"), ((200, ["x"]), "provider"), ((200, b"["  * 200_000), "provider"),
], ids=lambda v: str(v)[:40])
def test_a_token_endpoint_that_doesnt_help(ready, provider, answer, code):
    provider.token_answer = answer
    assert come_back(ready, provider.sign_in(start(ready))) == problem(code)
    assert linked(ready) is None


def test_the_provider_going_down_meanwhile(ready, provider):
    back = provider.sign_in(start(ready))
    provider.status = 503
    assert come_back(ready, back) == problem("unreachable")


def test_a_secret_that_cant_be_read_meanwhile(ready, provider):
    from app import crypto
    from app.config import get_settings

    back = provider.sign_in(start(ready))
    get_settings().secret_key_path.unlink()
    crypto._fernet.cache_clear()
    assert come_back(ready, back) == problem("secret")


# -- the link ------------------------------------------------------------------------------------------


def _identity():
    from app.db import get_engine

    with get_engine().connect() as conn:
        return conn.exec_driver_sql("SELECT issuer, subject, label FROM linked_identity").all()


def test_the_identity_is_the_issuer_and_subject(ready, provider):
    come_back(ready, provider.sign_in(start(ready)))
    assert _identity() == [(provider.issuer, "user-1", "dexter@example.com")]


def test_linking_again_takes_the_place_of_the_old_link(ready, provider):
    come_back(ready, provider.sign_in(start(ready)))
    provider.account = {"sub": "user-2", "preferred_username": "dex"}
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    assert _identity() == [(provider.issuer, "user-2", "dex")]


def test_a_failed_try_keeps_the_old_link(ready, provider):
    come_back(ready, provider.sign_in(start(ready)))
    provider.claims = {"nonce": "another-one"}
    assert come_back(ready, provider.sign_in(start(ready))) == problem("untrusted")
    assert linked(ready)["label"] == "dexter@example.com"


def test_a_link_at_another_issuer_doesnt_count(ready, provider):
    come_back(ready, provider.sign_in(start(ready)))
    save(ready)  # https://id.example.com
    assert linked(ready) is None


@pytest.mark.parametrize(("account", "label"), [
    ({"name": "Dexter"}, "Dexter"), ({}, None), ({"email": 7, "name": " "}, None), ({"email": "a\u202eb", "name": "Dexter"}, "Dexter"),
], ids=str)
def test_the_label_is_whatever_can_be_shown(ready, provider, account, label):
    provider.account = {"sub": "user-1", **account}
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    assert linked(ready)["label"] == label


# -- what stays private --------------------------------------------------------------------------------


def _log_file_without_requests():
    """The test client (httpx) logs the addresses it asks for; FrameTxt's own server doesn't."""
    return "\n".join(line for line in _log_file().splitlines() if " httpx: " not in line)


@pytest.mark.parametrize("how", ["linked", "refused", "bad token"])
def test_secrets_codes_and_tokens_stay_out_of_the_log(ready, provider, how):
    import logging

    logging.getLogger().setLevel(logging.DEBUG)
    try:
        tokens = []
        provider.forge = lambda claims: tokens.append(provider.signed({**claims, "aud": CLIENT_ID if how == "linked" else "x"})) or tokens[0]
        url = start(ready)
        back = provider.sign_in(url)
        if how == "refused":
            provider.forget_codes()
        come_back(ready, back)
    finally:
        logging.getLogger().setLevel(logging.INFO)
    asked, brought = dict(parse_qsl(urlsplit(url).query)), dict(parse_qsl(urlsplit(back).query))
    sent = dict(parse_qsl(next(r["raw"] for r in provider.http.requests if r["method"] == "POST").decode()))
    text = _log_file_without_requests()
    assert "oidc" in text and "single_sign_on" in text
    for private in (SECRET, PASSWORD, "access-token-5d1e", asked["state"], asked["nonce"], brought["code"], sent["code_verifier"], *tokens):
        assert private not in text


def test_a_database_error_doesnt_show_what_was_being_saved(client):
    from sqlalchemy.exc import IntegrityError

    from app.db import session_scope
    from app.models import SignInAttempt, utcnow

    with pytest.raises(IntegrityError) as failed, session_scope() as db:
        db.add(SignInAttempt(user_id=999, state_hash="s", browser_hash="b", nonce="n", verifier="the-verifier", expires_at=utcnow()))
    assert "the-verifier" not in str(failed.value)


@pytest.mark.parametrize("path", ["/\ud800", "/a\x7fb"])
def test_an_address_that_cant_be_one_is_refused(client, provider, path):
    provider.changes = {"authorization_endpoint": provider.issuer + path}
    fails(client, provider.issuer, "doesn't answer like a sign-in provider")


def test_the_database_is_free_during_the_whole_exchange(ready, provider):
    in_use = []
    for route, answer in list(provider.http.routes.items()):
        provider.http.routes[route] = lambda req, answer=answer: in_use.append(_connections_in_use()) or answer(req)
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    assert in_use == [0] * 4  # the document twice, the token, the keys


# -- signing in with it --------------------------------------------------------------------------------

AWAY = "203.0.113.9"
DOCUMENT = "/.well-known/openid-configuration"


def refused_with(code):
    return f"/?sign-in={code}"


def browser(client, ip=AWAY):
    """Somebody's browser that isn't signed in."""
    return TestClient(client.app, client=(ip, 5000), headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0"})


def go(visitor, remember=True):
    """Press "Sign in with Pocket ID": the provider's address the browser is sent to."""
    r = visitor.post(f"{URL}/start", json={"remember": remember}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["url"]


def signed_in(visitor):
    return visitor.get("/api/auth/status").json()["signed_in"]


def _sessions(client):
    return client.get("/api/auth/account").json()["sessions"]


@pytest.fixture
def connected(ready, provider):
    """The owner's account at the provider is linked."""
    assert come_back(ready, provider.sign_in(start(ready))) == LINKED
    return ready


@pytest.fixture
def messages(connected, notifications_stay_here):
    service = {"kind": "ntfy", "fields": {"topic": "frametxt-test"}}
    assert connected.post("/api/settings/notifications/services", json=service, headers=H).status_code == 200
    return notifications_stay_here


def test_the_owner_signs_in_with_the_provider(connected, provider):
    visitor = browser(connected)
    assert visitor.get("/api/status").status_code == 401
    assert come_back(visitor, provider.sign_in(go(visitor))) == "/"
    assert signed_in(visitor) and visitor.get("/api/status").status_code == 200


def test_the_button_shows_only_once_an_account_is_linked(ready, provider):
    visitor = browser(ready)
    assert visitor.get("/api/auth/status").json()["provider"] is None
    assert visitor.post(f"{URL}/start", json={}, headers=H).status_code == 409
    come_back(ready, provider.sign_in(start(ready)))
    shown = {"name": "Pocket ID", "address": "https://frametxt.example.com"}
    assert visitor.get("/api/auth/status").json() == {
        "setup_needed": False, "signed_in": False, "username": None, "at_home": False, "provider": shown,
    }
    provider.status = 503
    assert visitor.get("/api/auth/status").json()["provider"] == shown


def _move(client, provider):
    r = save(client, issuer=provider.issuer, client_secret="", address="https://frames.example.org")
    assert r.status_code == 200, r.text
    return r.json()


def test_moving_frametxt_keeps_the_link(connected, provider):
    before = connected.get(URL).json()["linked"]
    assert before is not None and _move(connected, provider)["linked"] == before


def test_only_the_saved_address_counts(connected, provider):
    _move(connected, provider)
    visitor = browser(connected)
    visitor.headers.update({"Host": "evil.example", "X-Forwarded-Host": "evil.example", "Origin": "https://evil.example"})
    assert visitor.get("/api/auth/status").json()["provider"]["address"] == "https://frames.example.org"
    asked = dict(parse_qsl(urlsplit(go(visitor)).query))
    assert asked["redirect_uri"] == "https://frames.example.org/api/auth/oidc/callback"


def test_starting_needs_frametxts_own_request_header(connected):
    assert browser(connected).post(f"{URL}/start", json={}).status_code == 403


@pytest.mark.parametrize("remember", [True, False])
def test_a_session_lasts_as_long_as_with_the_password(connected, provider, remember):
    def cookie(response):
        sent = next(c for c in response.headers.get_list("set-cookie") if c.startswith("frametxt_session="))
        return [part.strip().lower() for part in sent.split(";")[1:]]

    def lasts(visitor):
        s = next(s for s in _sessions(visitor) if s["current"])
        return s["persistent"], datetime.fromisoformat(s["expires_at"]) - datetime.fromisoformat(s["created_at"])

    one, other = browser(connected), browser(connected)
    back = provider.sign_in(go(one, remember)).removeprefix("https://frametxt.example.com")
    with_provider = cookie(one.get(back, follow_redirects=False))
    body = {"username": "dexter", "password": PASSWORD, "remember": remember}
    assert with_provider == cookie(other.post("/api/auth/login", json=body, headers=H))
    assert any(part.startswith("max-age") for part in with_provider) is remember
    assert lasts(one) == lasts(other)


def test_each_session_knows_how_it_signed_in(connected, provider):
    visitor = browser(connected)
    come_back(visitor, provider.sign_in(go(visitor)))
    assert {s["current"]: s["signed_in_with"] for s in _sessions(visitor)} == {True: "provider", False: "password"}


@pytest.mark.parametrize("sub", ["somebody-else", "USER-1", "user-1 "])
def test_another_account_is_refused_even_with_the_owners_name(connected, provider, sub):
    provider.account["sub"] = sub  # the same email, username and name
    visitor = browser(connected)
    assert come_back(visitor, provider.sign_in(go(visitor))) == refused_with("refused")
    assert not signed_in(visitor) and len(_sessions(connected)) == 1


def test_the_owner_still_gets_in_under_another_name(connected, provider):
    provider.account = {"sub": "user-1", "email": "new@example.com", "preferred_username": "dex"}
    visitor = browser(connected)
    assert come_back(visitor, provider.sign_in(go(visitor))) == "/"


def test_a_refused_account_goes_into_history_without_a_message(connected, provider, messages):
    provider.account = {"sub": "user-2", "email": "sam@example.com"}
    visitor = browser(connected)
    come_back(visitor, provider.sign_in(go(visitor)))
    event = next(e for e in connected.get("/api/events").json()["events"] if e["action"] == "sign_in_refused")
    assert event["details"]["username"] == "sam@example.com" and event["details"]["ip"] == AWAY
    assert messages == []


def test_a_new_browser_outside_home_is_asked_about(connected, provider, messages):
    visitor = browser(connected)
    come_back(visitor, provider.sign_in(go(visitor)))
    assert [s["new"] for s in _sessions(connected) if s["ip"] == AWAY] == [True]
    (sent,) = messages
    assert sent[1] == "Was this you?" and AWAY in sent[2]
    at_home = browser(connected, ip="192.168.1.20")
    come_back(at_home, provider.sign_in(go(at_home)))
    assert len(messages) == 1


def test_signing_out_ends_only_frametxts_session(connected, provider):
    visitor = browser(connected)
    come_back(visitor, provider.sign_in(go(visitor)))
    asked = len(provider.http.requests)
    assert visitor.post("/api/auth/logout", headers=H).json() == {"ok": True}
    assert not signed_in(visitor) and signed_in(connected) and len(provider.http.requests) == asked


# -- how each browser signed in ------------------------------------------------------------------------


def _sign_ins(client):
    return client.get("/api/auth/sign-ins").json()["sign_ins"]


def _ways(rows):
    return [(r["signed_in_with"], r["provider"]) for r in rows]


def _enter(connected, provider, ip=AWAY):
    visitor = browser(connected, ip=ip)
    come_back(visitor, provider.sign_in(go(visitor)))
    return visitor


def _refuse(connected, provider, email, ip=AWAY):
    owner, provider.account = provider.account, {"sub": f"other-{email[:20]}", "email": email}
    _enter(connected, provider, ip)
    provider.account = owner


def test_both_lists_name_the_provider(connected, provider):
    visitor = _enter(connected, provider)
    assert {s["current"]: (s["signed_in_with"], s["provider"]) for s in _sessions(visitor)} == {
        True: ("provider", "Pocket ID"), False: ("password", None),
    }
    login = {"username": "dexter", "password": PASSWORD}
    assert browser(connected).post("/api/auth/login", json=login, headers=H).status_code == 200
    rows = _sign_ins(connected)
    assert [r["kind"] for r in rows] == ["signed_in", "signed_in", "account_created"]
    assert _ways(rows) == [("password", None), ("provider", "Pocket ID"), (None, None)]


def test_both_lists_keep_the_name_it_had_then(connected, provider):
    visitor = _enter(connected, provider)
    _refuse(connected, provider, "sam@example.com")
    assert save(connected, issuer=provider.issuer, client_secret="", name="Home ID").status_code == 200
    _enter(connected, provider)
    assert [r["provider"] for r in _sign_ins(visitor)] == ["Home ID", "Pocket ID", "Pocket ID", None]
    assert sorted(s["provider"] or "" for s in _sessions(visitor)) == ["", "Home ID", "Pocket ID"]

    assert visitor.post(f"{URL}/disconnect", json={"password": PASSWORD}, headers=H).status_code == 200
    assert [r["provider"] for r in _sign_ins(visitor)] == ["Home ID", "Pocket ID", "Pocket ID", None]
    assert next(s["provider"] for s in _sessions(visitor) if s["current"]) == "Pocket ID"


def test_refused_accounts_are_in_recent_sign_ins(connected, provider, messages):
    for _ in range(3):
        _refuse(connected, provider, "sam@example.com")
    _refuse(connected, provider, "sam@example.com", ip="203.0.113.99")  # another address
    _refuse(connected, provider, "kim@example.com", ip="203.0.113.99")  # another account
    rows = [r for r in _sign_ins(connected) if r["kind"] == "refused"]
    assert [(r["username"], r["ip"], r["tries"], r["provider"]) for r in rows] == [
        ("kim@example.com", "203.0.113.99", 1, "Pocket ID"),
        ("sam@example.com", "203.0.113.99", 1, "Pocket ID"),
        ("sam@example.com", AWAY, 3, "Pocket ID"),
    ]
    assert messages == []


def test_a_refused_account_is_named_even_when_its_called_like_the_owner(connected, provider):
    _refuse(connected, provider, "dexter")
    assert _sign_ins(connected)[0]["username"] == "dexter"


@pytest.mark.parametrize(("email", "shown"), [("s" * 300 + "@example.com", "s" * 64), ("<b>sam</b>", "<b>sam</b>"), ("sam\u202e\n", None)])
def test_a_refused_name_is_short_and_plain(connected, provider, email, shown):
    _refuse(connected, provider, email)
    assert _sign_ins(connected)[0]["username"] == shown


def _log_events(*actions_and_details):
    from app import events
    from app.db import session_scope

    with session_scope() as db:
        for action, more in actions_and_details:
            events.log(db, "user", action, None, **{"ip": AWAY, **more})


def test_refusals_take_no_lines_from_real_sign_ins(connected):
    def real():
        return [r for r in _sign_ins(connected) if r["kind"] != "refused"]

    _log_events(*[("signed_in", {"browser": "Chrome on Mac"})] * 60)
    before = real()
    assert len(before) == 50
    _log_events(*[("sign_in_refused", {"username": f"guest{i % 2}", "account": f"{i % 2}"}) for i in range(600)])
    assert real() == before
    rows = _sign_ins(connected)
    assert rows[0]["kind"] == "refused" and len(rows) == 70  # two accounts taking turns: no run, so they're capped


def test_a_refusal_doesnt_split_a_run_of_wrong_passwords(connected):
    wrong, refused = ("sign_in_failed", {"username": "dexter"}), ("sign_in_refused", {"username": "sam", "account": "a"})
    _log_events(wrong, wrong, refused, wrong, wrong, refused, wrong)
    assert [(r["kind"], r["tries"]) for r in _sign_ins(connected)[:2]] == [("wrong_password", 5), ("refused", 2)]


@pytest.mark.parametrize("claims", [{}, {"name": "Sam"}, {"email": "s" * 80 + "@example.com"}])
def test_two_accounts_that_look_the_same_are_two_lines(connected, provider, claims):
    for sub in ("user-2", "user-3", "user-3"):
        provider.account = {"sub": sub, **claims}
        _enter(connected, provider)
    assert [r["tries"] for r in _sign_ins(connected) if r["kind"] == "refused"] == [2, 1]
    assert "user-3" not in connected.get("/api/events").text  # its ID there isn't kept as it is


def test_sign_ins_from_before_the_update_dont_say_how(connected):
    _log_events(("signed_in", {"browser": "Firefox on Android", "new": False}))
    row = _sign_ins(connected)[0]
    assert (row["kind"], row["signed_in_with"], row["provider"], row["browser"]) == ("signed_in", None, None, "Firefox on Android")


# -- when signing in doesn't work out ------------------------------------------------------------------


def test_a_provider_that_is_down_says_so_without_its_address(connected, provider):
    provider.http.__exit__()
    r = browser(connected).post(f"{URL}/start", json={}, headers=H)
    assert r.status_code == 502 and r.json()["kind"] == "unreachable"
    assert "127.0.0.1" not in r.text


@pytest.mark.parametrize("status", [502, 503, 504])  # what a reverse proxy answers for it
def test_a_provider_down_behind_a_proxy(connected, provider, status):
    visitor = browser(connected)
    back = provider.sign_in(go(visitor))
    provider.status = status
    assert visitor.post(f"{URL}/start", json={}, headers=H).json()["kind"] == "unreachable"
    assert come_back(visitor, back) == refused_with("unreachable")


@pytest.mark.parametrize(("error", "code"), [("access_denied", "cancelled"), ("server_error", "provider")])
def test_cancelling_goes_back_to_the_sign_in_page(connected, error, code):
    visitor = browser(connected)
    state = dict(parse_qsl(urlsplit(go(visitor)).query))["state"]
    back = f"https://frametxt.example.com/api/auth/oidc/callback?{urlencode({'error': error, 'state': state})}"
    assert come_back(visitor, back) == refused_with(code)
    assert not signed_in(visitor)


def test_a_sign_in_works_once_and_only_in_its_own_browser(connected, provider):
    visitor, other = browser(connected), browser(connected)
    back = provider.sign_in(go(visitor))
    cookies = dict(visitor.cookies)
    assert come_back(other, back) == refused_with("expired") and not signed_in(other)
    assert come_back(visitor, back) == "/"
    visitor.post("/api/auth/logout", headers=H)
    visitor.cookies.update(cookies)
    assert come_back(visitor, back) == refused_with("expired") and not signed_in(visitor)


def test_a_sign_in_that_took_too_long(connected, provider, monkeypatch):
    from app import oidc_flow
    from app.models import utcnow

    visitor = browser(connected)
    back = provider.sign_in(go(visitor))
    monkeypatch.setattr(oidc_flow, "utcnow", lambda: utcnow() + timedelta(minutes=11))
    assert come_back(visitor, back) == refused_with("expired") and not signed_in(visitor)


@pytest.mark.parametrize("claims", [{"nonce": "another-one"}, {"aud": "another-app"}, {"exp_in": -3600}], ids=str)
def test_the_same_tokens_are_refused_when_signing_in(connected, provider, claims):
    provider.claims = _expires(claims)
    visitor = browser(connected)
    assert come_back(visitor, provider.sign_in(go(visitor))) == refused_with("untrusted") and not signed_in(visitor)


def test_a_sign_in_never_changes_who_is_linked(connected, provider):
    """Anyone can start one; also when it comes back in the owner's own browser."""
    back = provider.sign_in(go(connected), {"sub": "user-2"})
    assert come_back(connected, back) == refused_with("refused")
    assert _identity() == [(provider.issuer, "user-1", "dexter@example.com")]


def test_linking_doesnt_sign_a_browser_in(connected, provider):
    back = provider.sign_in(start(connected))
    connected.post("/api/auth/logout", headers=H)
    assert come_back(connected, back) == problem("signed_out") and not signed_in(connected)


def test_a_link_gone_meanwhile_lets_nobody_in(connected, provider):
    from app.db import get_engine

    visitor = browser(connected)
    back = provider.sign_in(go(visitor))
    with get_engine().begin() as conn:
        conn.exec_driver_sql("DELETE FROM linked_identity")
    assert come_back(visitor, back) == refused_with("expired") and not signed_in(visitor)


def test_a_flood_of_sign_ins_doesnt_tie_up_frametxt(connected, provider):
    """Anyone can press the button, and each press waits for the provider: only a few at a time. The owner, already
    back from the provider, isn't held up by them."""
    owner, honest = browser(connected), provider.http.routes["GET", DOCUMENT]
    back = provider.sign_in(go(owner))
    waiting, answer = Semaphore(0), Event()

    def slow(req):
        waiting.release()
        answer.wait(10)
        return honest(req)

    provider.http.routes["GET", DOCUMENT] = slow
    with ThreadPoolExecutor(4) as pool:
        pressed = [pool.submit(go, browser(connected, ip=f"203.0.113.{n}")) for n in range(1, 5)]
        try:
            assert all(waiting.acquire(timeout=10) for _ in pressed)
            r = browser(connected).post(f"{URL}/start", json={}, headers=H)
            assert r.status_code == 502 and r.json()["kind"] == "busy"
            provider.http.routes["GET", DOCUMENT] = honest
            assert come_back(owner, back) == "/"
        finally:
            answer.set()
        assert all(p.result() for p in pressed)


def test_a_sign_in_turned_away_as_busy_isnt_used_up(connected, provider):
    owner, honest = browser(connected), provider.http.routes["GET", DOCUMENT]
    back = provider.sign_in(go(owner))
    others = [(b, provider.sign_in(go(b))) for b in (browser(connected, ip=f"203.0.113.{n}") for n in range(1, 5))]
    waiting, answer = Semaphore(0), Event()

    def slow(req):
        waiting.release()
        answer.wait(10)
        return honest(req)

    provider.http.routes["GET", DOCUMENT] = slow
    cookies = dict(owner.cookies)
    with ThreadPoolExecutor(4) as pool:
        returning = [pool.submit(come_back, *other) for other in others]
        try:
            assert all(waiting.acquire(timeout=10) for _ in returning)
            assert come_back(owner, back) == refused_with("busy")
        finally:
            answer.set()
        assert [r.result() for r in returning] == ["/"] * 4
    owner.cookies.update(cookies)
    assert come_back(owner, back) == "/"


def test_one_address_can_only_start_so_many(connected, provider):
    from app import auth
    from app.db import get_engine

    stranger = browser(connected)
    for _ in range(auth.STARTS):
        go(stranger)
    asked = len(provider.http.requests)
    assert stranger.post(f"{URL}/start", json={}, headers=H).json()["kind"] == "busy"
    assert len(provider.http.requests) == asked
    go(browser(connected, ip="198.51.100.7"))  # another address isn't held up
    with get_engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM sign_in_attempt").scalar() == auth.STARTS + 1


def test_only_so_many_sign_ins_are_remembered(connected, provider, monkeypatch):
    from app import oidc_flow

    monkeypatch.setattr(oidc_flow, "MAX_WAITING", 3)
    link = provider.sign_in(start(connected))
    visitors = [browser(connected) for _ in range(4)]
    backs = [provider.sign_in(go(v)) for v in visitors]
    assert [come_back(v, b) for v, b in zip(visitors, backs, strict=True)] == [refused_with("expired"), "/", "/", "/"]
    assert come_back(connected, link) == LINKED  # the owner's linking isn't counted


def test_made_up_returns_dont_fill_the_log(connected):
    before = _log_file().count("can't be finished")
    for n in range(20):
        come_back(browser(connected), f"https://frametxt.example.com/api/auth/oidc/callback?state=in.{n}")
    assert _log_file().count("can't be finished") == before + 1


def test_a_provider_that_trickles_is_given_up_on(connected, monkeypatch):
    from app import oidc

    class Trickle(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            for _ in range(100):
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except OSError:
                    return
                time.sleep(0.05)

        def log_message(self, *_a):
            pass

    monkeypatch.setattr(oidc, "DEADLINE", 0.5)
    with ThreadingHTTPServer(("127.0.0.1", 0), Trickle) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        began = time.monotonic()
        fails(connected, f"http://127.0.0.1:{server.server_address[1]}", "Couldn't reach")
        assert time.monotonic() - began < 3
        server.shutdown()


# -- changing, disconnecting, taking back control ------------------------------------------------------


def disconnect(client, password=PASSWORD):
    return client.post(f"{URL}/disconnect", json={"password": password}, headers=H)


def _by_password(client):
    visitor = browser(client)
    assert visitor.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H).status_code == 200
    return visitor


def _by_provider(client, provider):
    visitor = browser(client)
    assert come_back(visitor, provider.sign_in(go(visitor))) == "/"
    return visitor


def _change(**changes):
    def change(client, provider):
        r = save(client, **{"issuer": provider.issuer, "client_secret": "", **changes})
        assert r.status_code == 200, r.text
    return change


@pytest.mark.parametrize("change", [
    lambda client, _provider: disconnect(client).raise_for_status(),
    _change(issuer="https://id.example.com"),
    _change(client_id="another-app"),
], ids=["disconnect", "issuer", "client ID"])
def test_ending_the_link_signs_out_who_came_in_with_it(connected, provider, change):
    here, phone, laptop = _by_provider(connected, provider), _by_provider(connected, provider), _by_password(connected)
    waiting = browser(connected)
    back = provider.sign_in(go(waiting))
    change(here, provider)
    assert linked(here) is None and _identity() == []
    assert signed_in(here) and signed_in(laptop) and signed_in(connected) and not signed_in(phone)
    assert waiting.get("/api/auth/status").json()["provider"] is None
    assert waiting.post(f"{URL}/start", json={}, headers=H).status_code == 409
    assert come_back(waiting, back) == refused_with("expired") and not signed_in(waiting)


@pytest.mark.parametrize("changes", [{"client_secret": "a-new-secret"}, {"name": "Home ID"}], ids=str)
def test_a_new_secret_or_name_keeps_the_link(connected, provider, changes):
    phone, before = _by_provider(connected, provider), linked(connected)
    _change(**changes)(connected, provider)
    assert linked(connected) == before and signed_in(phone)


def test_going_back_to_the_old_provider_doesnt_bring_the_link_back(connected, provider):
    _change(issuer="https://id.example.com")(connected, provider)
    _change()(connected, provider)
    assert linked(connected) is None


def test_a_new_password_keeps_the_link(connected, provider):
    phone, before = _by_provider(connected, provider), linked(connected)
    _change_password(connected)
    assert linked(connected) == before and signed_in(connected) and not signed_in(phone)
    _by_provider(connected, provider)


def test_disconnecting_forgets_the_provider(connected):
    r = disconnect(connected)
    assert r.status_code == 200
    now = connected.get(URL).json()
    assert r.json() == now and now["saved"] is False and now["has_secret"] is False and now["issuer"] == now["client_id"] == ""


def test_disconnecting_needs_the_password_and_guesses_slow_down(connected):
    from app import auth

    assert browser(connected).post(f"{URL}/disconnect", json={"password": PASSWORD}, headers=H).status_code == 401
    assert [disconnect(connected, "wrong").status_code for _ in range(auth.FREE_TRIES)] == [403] * auth.FREE_TRIES
    assert disconnect(connected).status_code == 429
    assert linked(connected)


def test_disconnecting_when_there_is_nothing_to(client):
    assert disconnect(client).status_code == 409


def test_disconnecting_wins_from_a_sign_in_at_the_same_moment(connected, provider, monkeypatch):
    from app import oidc_flow

    visitor, honest, threads = browser(connected), oidc_flow.linked, []
    back = provider.sign_in(go(visitor))

    def meanwhile(db, saved):
        found = honest(db, saved)
        if not threads:  # the sign-in just saw that the account is linked
            threads.append(Thread(target=disconnect, args=(connected,)))
            threads[0].start()
            threads[0].join(1)
        return found

    monkeypatch.setattr(oidc_flow, "linked", meanwhile)
    come_back(visitor, back)
    threads[0].join(10)
    assert linked(connected) is None and not signed_in(visitor)


def test_reset_password_ends_the_link_and_keeps_the_details(connected, provider, capsys, monkeypatch):
    import io

    from app import cli

    phone = _by_provider(connected, provider)
    waiting = browser(connected)
    back = provider.sign_in(go(waiting))
    monkeypatch.setattr("sys.stdin", io.StringIO("a-reset-password-7\n"))
    assert cli.main(["reset-password", "--password-stdin"]) == 0
    assert "Pocket ID can't open FrameTxt any more" in capsys.readouterr().out
    assert not signed_in(connected) and not signed_in(phone)
    assert come_back(waiting, back) == refused_with("expired") and not signed_in(waiting)

    body = {"username": "dexter", "password": "a-reset-password-7"}
    assert connected.post("/api/auth/login", json=body, headers=H).status_code == 200
    now = connected.get(URL).json()
    assert now["linked"] is None and now["saved"] and now["has_secret"]
    assert come_back(connected, provider.sign_in(start(connected, "a-reset-password-7"))) == LINKED  # nothing typed in again


def test_reset_password_doesnt_mention_a_provider_nobody_linked(ready, capsys, monkeypatch):
    import io

    from app import cli

    monkeypatch.setattr("sys.stdin", io.StringIO("a-reset-password-7\n"))
    assert cli.main(["reset-password", "--password-stdin"]) == 0
    assert "Pocket ID" not in capsys.readouterr().out


def test_a_database_backup_brings_the_link_back(provider):
    import app.main as main
    from app import auth, db

    auth.reset_limits()
    with TestClient(main.app) as c:
        c.post("/api/auth/setup", json={"username": "dexter", "password": PASSWORD}, headers=H)
        save(c, issuer=provider.issuer)
        assert come_back(c, provider.sign_in(start(c))) == LINKED
        before, cookies = c.get(URL).json(), dict(c.cookies)
        name = c.post("/api/storage/backups", headers=H).json()["made"]["name"]
        assert disconnect(c).status_code == 200
        assert c.post(f"/api/data/backups/{name}/restore", json={"password": PASSWORD}, headers=H).json() == {"restarting": True}
    db.get_engine().dispose()
    db.init_engine()
    with TestClient(main.app, cookies=cookies) as c:  # FrameTxt started again
        assert c.get(URL).json() == before and before["linked"]
        _by_provider(c, provider)


def test_a_browser_that_stayed_goes_when_another_disconnects(connected, provider):
    phone = _by_provider(connected, provider)
    _change(client_id="another-app")(phone, provider)  # ends the link; the phone is the browser in use
    assert signed_in(phone)
    assert disconnect(connected).status_code == 200
    assert signed_in(connected) and not signed_in(phone)


@pytest.mark.parametrize(("act", "status"), [
    (lambda c: browser(c).post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H), 401),
    (disconnect, 403),
    (lambda c: c.post("/api/auth/password", json={"current": PASSWORD, "new": "another-harbour-43"}, headers=H), 403),
], ids=["sign in", "disconnect", "change the password"])
def test_a_password_reset_while_the_old_one_is_checked_wins(connected, monkeypatch, act, status):
    from app import auth, cli

    honest, reset = auth.verify_password, []

    def meanwhile(stored, typed):
        right = honest(stored, typed)
        if not reset:
            reset.append(cli.reset_password(None, "a-reset-password-7"))
        return right

    monkeypatch.setattr(auth, "verify_password", meanwhile)
    assert act(connected).status_code == status and reset == [0]
    body = {"username": "dexter", "password": "a-reset-password-7"}
    assert connected.post("/api/auth/login", json=body, headers=H).status_code == 200
    assert connected.get(URL).json()["saved"] is True and len(_sessions(connected)) == 1
