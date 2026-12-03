"""Signing in: the owner account, the guard on /api, forged requests, guessing, home network, reset."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from fastapi.testclient import TestClient  # noqa: E402

H = {"X-FrameTxt": "1"}
PASSWORD = "harbour-lights-42"


@pytest.fixture
def client():
    import app.main as main
    from app import auth

    auth.reset_limits()
    with TestClient(main.app) as c:
        yield c
    auth.reset_limits()


def _setup(client, username="dexter", password=PASSWORD):
    return client.post("/api/auth/setup", json={"username": username, "password": password}, headers=H)


def test_locked_until_the_account_is_made(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/status").json() == {"setup_needed": True, "signed_in": False, "username": None, "at_home": False}
    res = client.get("/api/status")
    assert res.status_code == 401 and res.json()["kind"] == "auth"
    assert client.get("/api/docs").status_code == 401  # the API docs need signing in too

    # Weak passwords and odd usernames are refused.
    assert _setup(client, password="short").status_code == 422
    assert _setup(client, password="password123").status_code == 422
    assert _setup(client, username="harbourlights", password="HarbourLights").status_code == 422
    assert _setup(client, username="no spaces please").status_code == 422

    res = _setup(client)
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie.replace("Lax", "lax") and "Max-Age" in cookie
    assert client.get("/api/status").status_code == 200  # signed in by making the account
    assert client.get("/api/auth/status").json()["signed_in"] is True

    # A second account can't be made, by anyone.
    other = TestClient(client.app)
    assert _setup(other, username="mallory").status_code == 409


def test_sign_in_out_and_wrong_passwords(client):
    from app.db import session_scope
    from app.models import AuthSession, User

    _setup(client)
    client.post("/api/auth/logout", headers=H)
    assert client.get("/api/status").status_code == 401

    bad = client.post("/api/auth/login", json={"username": "dexter", "password": "nope-nope-nope"}, headers=H)
    assert bad.status_code == 401 and bad.json()["detail"] == "Wrong username or password."
    unknown = client.post("/api/auth/login", json={"username": "nobody", "password": PASSWORD}, headers=H)
    assert unknown.json()["detail"] == bad.json()["detail"]  # doesn't say which part was wrong

    ok = client.post("/api/auth/login", json={"username": "DEXTER", "password": PASSWORD, "remember": False}, headers=H)
    assert ok.status_code == 200 and "Max-Age" not in ok.headers["set-cookie"]  # until the browser closes
    assert client.get("/api/status").status_code == 200

    # Only hashes are stored: no password, no raw token.
    token = client.cookies.get("frametxt_session")
    with session_scope() as db:
        user = db.query(User).one()
        assert PASSWORD not in user.password_hash and user.password_hash.startswith("$argon2id$")
        assert all(token not in s.token_hash for s in db.query(AuthSession))

    client.post("/api/auth/logout", headers=H)
    assert client.get("/api/status").status_code == 401
    client.cookies.set("frametxt_session", token)  # the old cookie is dead after signing out
    assert client.get("/api/status").status_code == 401


def test_guessing_slows_down(client):
    _setup(client)
    client.post("/api/auth/logout", headers=H)
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "dexter", "password": "wrong-guess-x"}, headers=H).status_code == 401
    res = client.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers=H)
    assert res.status_code == 429 and int(res.headers["retry-after"]) > 0  # even the right password waits


def test_forged_requests_are_refused(client):
    _setup(client)
    res = client.post("/api/sync")  # no X-FrameTxt header: what another site's form would send
    assert res.status_code == 403 and res.json()["kind"] == "csrf"
    assert client.post("/api/auth/logout").status_code == 403
    # The webhooks have their own code instead (and work signed out).
    assert client.post("/api/plex/webhook?code=wrong", json={}).status_code in (403, 409)
    assert client.post("/api/servers/webhook?code=wrong", json={}).status_code in (403, 409)


def test_security_headers(client):
    res = client.get("/api/health")
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"


def test_change_password_signs_out_other_browsers(client):
    _setup(client)
    phone = TestClient(client.app)
    phone.post("/api/auth/login", json={"username": "dexter", "password": PASSWORD}, headers={**H, "User-Agent": "Mozilla/5.0 (iPhone) Safari/604.1"})
    assert phone.get("/api/status").status_code == 200

    sessions = client.get("/api/auth/account").json()["sessions"]
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    assert any(s["browser"] == "Safari on iPhone" for s in sessions)

    assert client.post("/api/auth/password", json={"current": "wrong-wrong-1", "new": "a-new-password-9"}, headers=H).status_code == 403
    assert client.post("/api/auth/password", json={"current": PASSWORD, "new": "short"}, headers=H).status_code == 422
    res = client.post("/api/auth/password", json={"current": PASSWORD, "new": "a-new-password-9"}, headers=H)
    assert res.json()["signed_out"] == 1
    assert phone.get("/api/status").status_code == 401
    assert client.get("/api/status").status_code == 200  # this browser stays signed in

    # Signing out one browser from the list, and everyone else.
    phone.post("/api/auth/login", json={"username": "dexter", "password": "a-new-password-9"}, headers=H)
    other = next(s for s in client.get("/api/auth/account").json()["sessions"] if not s["current"])
    assert client.delete(f"/api/auth/sessions/{other['id']}", headers=H).status_code == 200
    assert phone.get("/api/status").status_code == 401
    phone.post("/api/auth/login", json={"username": "dexter", "password": "a-new-password-9"}, headers=H)
    assert client.post("/api/auth/sessions/sign-out-others", headers=H).json()["signed_out"] == 1


def test_skip_sign_in_at_home(client, monkeypatch):
    from app import auth

    _setup(client)
    # Off by default; the test client's address ("testclient") is never home.
    info = client.get("/api/auth/home").json()
    assert info["skip_at_home"] is False and "192.168.0.0/16" in info["home_networks"]
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["0.0.0.0/0"]}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["8.8.8.0/24"]}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["nonsense"]}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["192.168.1.0/24", "100.64.0.0/10"]}, headers=H).status_code == 200

    from app.db import session_scope

    def let_in(peer, headers=None):
        with session_scope() as db:
            return auth.identify(db, None, auth.where(peer, headers or {})) is not None

    assert let_in("192.168.1.20")
    assert let_in("100.100.1.2")  # Tailscale
    assert not let_in("203.0.113.8")
    assert not let_in("127.0.0.1")  # a proxy on the same machine would make everyone look local
    # A proxy that isn't trusted: its address isn't the browser's, so no one skips sign-in through it.
    assert not let_in("192.168.1.5", {"x-forwarded-for": "203.0.113.8"})
    assert not let_in("192.168.1.5", {"x-forwarded-for": "192.168.1.20"})
    # A trusted proxy: the address it reports is used.
    monkeypatch.setenv("FRAMETXT_TRUSTED_PROXIES", "192.168.1.5")
    assert let_in("192.168.1.5", {"x-forwarded-for": "192.168.1.20"})
    assert not let_in("192.168.1.5", {"x-forwarded-for": "203.0.113.8"})
    assert not let_in("192.168.1.5", {"x-forwarded-for": "192.168.1.20, 203.0.113.8"})  # a spoofed first hop is ignored

    client.put("/api/auth/home", json={"skip_at_home": False, "home_networks": ["192.168.1.0/24"]}, headers=H)
    assert not let_in("192.168.1.20")


def test_reset_password_from_the_command_line(client, capsys, monkeypatch):
    import io

    from app import cli

    monkeypatch.setattr("sys.stdin", io.StringIO("a-reset-password-7\n"))
    assert cli.main(["reset-password", "--password-stdin"]) == 1  # no account yet
    _setup(client)
    assert client.get("/api/status").status_code == 200
    monkeypatch.setattr("sys.stdin", io.StringIO("a-reset-password-7\n"))
    assert cli.main(["reset-password", "--password-stdin"]) == 0
    assert "signed out" in capsys.readouterr().out
    assert client.get("/api/status").status_code == 401  # every browser signed out
    ok = client.post("/api/auth/login", json={"username": "dexter", "password": "a-reset-password-7"}, headers=H)
    assert ok.status_code == 200
