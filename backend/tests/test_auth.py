"""Signing in: the owner account, the guard on /api, forged requests, guessing, home network, reset."""

import ipaddress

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
    assert client.get("/api/auth/status").json() == {"setup_needed": True, "signed_in": False, "username": None, "at_home": False, "provider": None}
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
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["0.0.0.0/0"], "password": PASSWORD}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["8.8.8.0/24"], "password": PASSWORD}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["nonsense"], "password": PASSWORD}, headers=H).status_code == 422
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["192.168.1.0/24", "100.64.0.0/10"], "password": PASSWORD}, headers=H).status_code == 200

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

    client.put("/api/auth/home", json={"skip_at_home": False, "home_networks": ["192.168.1.0/24"], "password": PASSWORD}, headers=H)
    assert not let_in("192.168.1.20")


def test_changing_who_skips_sign_in_needs_the_password(client, monkeypatch):
    """A guest it let in could otherwise open it to more networks, or keep it on after the owner turned it off."""
    from app import auth

    _setup(client)
    networks = ["192.168.1.0/24"]
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": networks, "password": PASSWORD}, headers=H).status_code == 200
    monkeypatch.setattr(auth, "container_gateways", lambda: set())
    guest = TestClient(client.app, client=("192.168.1.42", 5000))
    assert guest.get("/api/auth/status").json()["at_home"] is True
    before = client.get("/api/auth/home").json()

    changes = [{"skip_at_home": False, "home_networks": networks}, {"skip_at_home": True, "home_networks": [*networks, "10.0.0.0/8"]}]
    for who in (client, guest):
        for change in changes:
            assert who.put("/api/auth/home", json=change, headers=H).status_code == 422
            wrong = who.put("/api/auth/home", json={**change, "password": "not-my-password"}, headers=H)
            assert wrong.status_code == 403 and wrong.json()["detail"] == "Your current password isn't right."
    # Wrong ones count as guesses, from the guest's own address; a network that isn't one doesn't.
    typo = {"skip_at_home": True, "home_networks": ["nonsense"], "password": "not-my-password"}
    assert guest.put("/api/auth/home", json=typo, headers=H).status_code == 422
    tries = [guest.put("/api/auth/home", json={**changes[0], "password": "not-my-password"}, headers=H).status_code for _ in range(auth.FREE_TRIES + 1)]
    assert set(tries) == {403, 429} and tries[-1] == 429
    assert guest.put("/api/auth/home", json={**changes[0], "password": PASSWORD}, headers=H).status_code == 429
    assert client.get("/api/auth/home").json() == before

    # A guest who keeps guessing can't hold back the owner, signed in from somewhere else.
    assert client.put("/api/auth/home", json={**changes[0], "password": PASSWORD}, headers=H).json()["skip_at_home"] is False
    assert guest.get("/api/auth/home").status_code == 401


def test_only_what_is_sent_changes(client):
    """A page left open doesn't know what was changed since, and mustn't turn it back."""
    _setup(client)

    def save(**change):
        r = client.put("/api/auth/home", json={**change, "password": PASSWORD}, headers=H)
        return r.status_code, r.json().get("skip_at_home"), r.json().get("home_networks")

    assert save(home_networks=["192.168.1.0/24"]) == (200, False, ["192.168.1.0/24"])
    assert save(skip_at_home=True) == (200, True, ["192.168.1.0/24"])
    assert save(home_networks=["10.0.0.0/8"]) == (200, True, ["10.0.0.0/8"])
    assert save(home_networks=[])[0] == 422  # nobody would be home
    assert save(skip_at_home=False) == (200, False, ["10.0.0.0/8"])


def test_docker_gateway_is_not_home(tmp_path, monkeypatch):
    """Docker's port mapping makes every request arrive from the container's gateway (172.17.0.1
    here), so that address proves nothing: it is not home, even when a range would cover it."""
    from app import auth

    route = tmp_path / "route"
    # /proc/net/route stores addresses little-endian: 172.17.0.1 is 010011AC.
    route.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t010011AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
        "eth0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
    )
    monkeypatch.setattr(auth, "ROUTE_TABLE", str(route))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    assert auth.container_gateways() == {ipaddress.IPv4Address("172.17.0.1")}
    assert not auth.is_home(["172.16.0.0/12"], auth.Where("172.17.0.1", False))
    assert auth.is_home(["172.16.0.0/12"], auth.Where("172.17.0.9", False))  # another container: a listed range
    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    assert auth.container_gateways() == set()  # not Linux, or no route table: nothing to exclude


def test_docker_ipv6_gateway_is_not_home(tmp_path, monkeypatch):
    """A Docker network with IPv6 has a gateway like fd00:dead:beef::1. /proc/net/route lists only IPv4,
    so the IPv6 gateway comes from /proc/net/ipv6_route (no header; addresses in network order)."""
    from app import auth

    zero = "0" * 32
    route6 = tmp_path / "ipv6_route"
    route6.write_text(
        f"{zero} 00 {zero} 00 fd00deadbeef00000000000000000001 00000400 00000001 00000000 00000003 eth0\n"
        f"fd00deadbeef00000000000000000000 40 {zero} 00 {zero} 00000100 00000001 00000000 00000001 eth0\n"
        f"{zero} 00 {zero} 00 {zero} ffffffff 00000001 00000000 00200200 lo\n"  # unreachable default: no next hop
    )
    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(route6))
    assert auth.container_gateways() == {ipaddress.IPv6Address("fd00:dead:beef::1")}
    assert not auth.is_home(["fc00::/7"], auth.Where("fd00:dead:beef::1", False))
    assert auth.is_home(["fc00::/7"], auth.Where("fd00:dead:beef::9", False))  # another address: a listed range


def test_docker_desktop_network_is_not_home(monkeypatch, tmp_path):
    """Docker Desktop (Mac, Windows) passes every connection to a published port in from its VM network
    (192.168.65.1), inside the default home 192.168.0.0/16. Found by the names it gives containers."""
    from app import auth

    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    names = {"gateway.docker.internal": ["192.168.65.1"], "host.docker.internal": ["192.168.65.254"]}
    monkeypatch.setattr(auth, "_resolve", lambda name: names.get(name, []))
    auth.docker_desktop_networks.cache_clear()
    assert auth.docker_desktop_networks() == (ipaddress.ip_network("192.168.65.0/24"),)
    assert not auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.65.1", False))
    assert auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.1.20", False))  # a real home address still is

    # A range changed in Docker Desktop's settings is found the same way.
    names = {"gateway.docker.internal": ["192.168.70.1"]}
    auth.docker_desktop_networks.cache_clear()
    assert not auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.70.1", False))
    assert auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.65.1", False))  # not Docker Desktop's here


def test_docker_desktop_kernel_without_the_names(monkeypatch, tmp_path):
    """If the names don't answer (another DNS server), Docker Desktop's kernel still gives it away."""
    from app import auth

    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "_kernel_release", lambda: "7.0.14-linuxkit")
    auth.docker_desktop_networks.cache_clear()
    assert not auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.65.1", False))
    monkeypatch.setattr(auth, "_kernel_release", lambda: "6.8.0-49-generic")  # Linux: a LAN in that range is home
    auth.docker_desktop_networks.cache_clear()
    assert auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.65.20", False))


def test_skip_sign_in_at_home_on_docker_desktop(client, monkeypatch, tmp_path):
    """The bypass this closes: on Docker Desktop with Skip sign-in at home on, a browser with no cookie
    was let in, because every request arrived from 192.168.65.1."""
    from app import auth
    from app.db import session_scope

    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "_resolve", lambda name: ["192.168.65.1"] if name == "gateway.docker.internal" else [])
    auth.docker_desktop_networks.cache_clear()
    _setup(client)
    assert client.put("/api/auth/home", json={"skip_at_home": True, "home_networks": ["192.168.0.0/16"], "password": PASSWORD}, headers=H).status_code == 200
    with session_scope() as db:
        assert auth.identify(db, None, auth.where("192.168.65.1", {})) is None
        assert auth.identify(db, None, auth.where("192.168.1.20", {})) is not None


def test_default_home_networks_leave_out_docker_ranges(monkeypatch, tmp_path):
    from app import auth

    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    assert not auth.is_home(list(auth.DEFAULT_HOME), auth.Where("172.17.0.9", False))
    assert not auth.is_home(list(auth.DEFAULT_HOME), auth.Where("fd00:dead:beef::9", False))  # Docker IPv6
    assert auth.is_home(list(auth.DEFAULT_HOME), auth.Where("192.168.1.20", False))


def test_guessing_from_outside_does_not_lock_the_owner_out_at_home(client):
    from app import auth

    _setup(client)
    for _ in range(auth.FREE_TRIES + 1):  # a guesser, from one outside address, against the owner's name
        auth.record_failure("203.0.113.8", "dexter")
    assert auth.wait_seconds("198.51.100.4", "dexter") > 0  # outside: the name is locked
    assert auth.wait_seconds("192.168.1.20", "dexter", own_tries_only=True) == 0  # at home: not locked by the name
    assert auth.wait_seconds("203.0.113.8", "dexter", own_tries_only=True) > 0  # the guesser's own address still waits
    auth.clear_failures("198.51.100.4", "dexter")  # a sign-in that works clears the name too
    assert auth.wait_seconds("198.51.100.4", "dexter") == 0


def test_home_skips_the_name_limit_only_when_home_is_trusted(client, monkeypatch, tmp_path):
    """With Skip sign-in at home off, the home networks are only defaults nobody chose. A device on them
    that changes its address for each guess must still hit the per-username limit."""
    from app import auth
    from app.db import session_scope

    monkeypatch.setattr(auth, "ROUTE_TABLE", str(tmp_path / "no-such-file"))
    monkeypatch.setattr(auth, "ROUTE6_TABLE", str(tmp_path / "no-such-file"))
    _setup(client)

    def login_from(peer):
        with session_scope() as db:
            return auth.wait_seconds(peer, "dexter", own_tries_only=auth.trusted_home(db, auth.where(peer, {})))

    for i in range(auth.FREE_TRIES + 1):  # one wrong guess from each of several LAN addresses
        auth.record_failure(f"192.168.1.{100 + i}", "dexter")
    assert login_from("192.168.1.200") > 0  # off (the default): the name is locked, even from a LAN address
    home = {"skip_at_home": True, "home_networks": ["192.168.1.0/24"], "password": PASSWORD}
    assert client.put("/api/auth/home", json=home, headers=H).status_code == 200  # signed in: the locked name doesn't matter
    assert login_from("192.168.1.200") == 0  # on: a browser at home isn't held back by the name
    assert login_from("203.0.113.8") > 0  # outside: still locked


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


# -- signed-in devices: new browsers, recent sign-ins ------------------------------------------

PHONE = {"user-agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile Firefox/133.0"}
MAC = {"user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0 Safari/537.36"}


def _browser(client, ip, agent):
    return TestClient(client.app, client=(ip, 50000), headers={**H, **agent})


def _login(c, password=PASSWORD, username="dexter"):
    return c.post("/api/auth/login", json={"username": username, "password": password})


def test_a_new_browser_from_outside_waits_for_yes_it_was_me(client):
    _setup(client)
    home = _browser(client, "192.168.1.20", MAC)
    assert _login(home).status_code == 200
    away = _browser(client, "198.51.100.23", PHONE)
    assert _login(away).status_code == 200

    rows = {s["browser"]: s for s in home.get("/api/auth/account").json()["sessions"]}
    mac, phone = rows["Chrome on Mac"], rows["Firefox on Android"]
    assert mac["home"] and mac["device"] == "computer" and not mac["new"] and mac["current"]
    assert not phone["home"] and phone["device"] == "phone" and phone["new"]
    assert phone["persistent"] and phone["expires_at"]
    assert home.get("/api/status").json()["new_browsers"] == 1

    # The new browser can't vouch for itself, and isn't nagged about itself.
    me = next(s for s in away.get("/api/auth/account").json()["sessions"] if s["current"])
    assert me["new"] is False and away.get("/api/status").json()["new_browsers"] == 0
    assert away.post(f"/api/auth/sessions/{me['id']}/confirm").status_code == 403

    assert home.post(f"/api/auth/sessions/{phone['id']}/confirm").status_code == 200
    assert home.get("/api/status").json()["new_browsers"] == 0

    # The same browser from the same address signing in again isn't new; from another address it is.
    assert _login(_browser(client, "198.51.100.23", PHONE)).status_code == 200
    assert _login(_browser(client, "203.0.113.50", PHONE)).status_code == 200
    news = [s for s in home.get("/api/auth/account").json()["sessions"] if s["new"]]
    assert [s["ip"] for s in news] == ["203.0.113.50"]

    # "No": signing it out takes it off the list.
    assert home.delete(f"/api/auth/sessions/{news[0]['id']}").status_code == 200
    assert home.get("/api/status").json()["new_browsers"] == 0


def test_recent_sign_ins(client):
    from app import auth

    _setup(client)
    home = _browser(client, "192.168.1.20", MAC)
    _login(home)
    guesser = _browser(client, "45.155.205.17", MAC)
    for _ in range(auth.FREE_TRIES):
        assert _login(guesser, password="wrong-wrong-wrong", username="admin").status_code == 401
    for _ in range(3):  # made to wait: noted once, however many times it tries
        assert _login(guesser, password="wrong-wrong-wrong", username="admin").status_code == 429
    away = _browser(client, "198.51.100.23", PHONE)
    assert _login(away, password="not-it-either").status_code == 401
    assert _login(away).status_code == 200

    got = home.get("/api/auth/sign-ins").json()
    assert got["days"] == 30
    rows = [(r["kind"], r["tries"], r["ip"], r["home"], r["username"]) for r in got["sign_ins"]]
    assert rows == [
        ("signed_in", 1, "198.51.100.23", False, None),
        ("wrong_password", 1, "198.51.100.23", False, None),
        ("made_to_wait", 1, "45.155.205.17", False, "admin"),
        ("wrong_password", auth.FREE_TRIES, "45.155.205.17", False, "admin"),
        ("signed_in", 1, "192.168.1.20", True, None),
        ("account_created", 1, "testclient", False, None),
    ]
    assert got["sign_ins"][0]["browser"] == "Firefox on Android"


def test_device_kinds():
    from app import auth

    assert auth.device_kind(PHONE["user-agent"]) == "phone"
    assert auth.device_kind("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Mobile Safari/604.1") == "phone"
    assert auth.device_kind("Mozilla/5.0 (iPad; CPU OS 18_0) Safari/604.1") == "tablet"
    assert auth.device_kind("Mozilla/5.0 (Linux; Android 14; SM-X710) Chrome/131.0 Safari/537.36") == "tablet"
    assert auth.device_kind(MAC["user-agent"]) == "computer"
    assert auth.device_kind(None) == "computer"


def test_a_new_browser_from_outside_sends_a_message(client, notifications_stay_here):
    _setup(client)
    home = _browser(client, "192.168.1.20", MAC)
    assert _login(home).status_code == 200
    home.post("/api/settings/notifications/services", json={"kind": "ntfy", "fields": {"topic": "frametxt-test"}})
    assert _login(_browser(client, "198.51.100.23", PHONE)).status_code == 200
    (sent,) = notifications_stay_here
    assert sent[1] == "Was this you?"
    assert sent[2].startswith("Firefox on Android signed in from 198.51.100.23, outside your home network.")
    # From home: nothing. Once it's confirmed, the same browser from the same address: nothing either.
    assert _login(_browser(client, "192.168.1.21", PHONE)).status_code == 200
    phone = next(s for s in home.get("/api/auth/account").json()["sessions"] if s["new"])
    assert home.post(f"/api/auth/sessions/{phone['id']}/confirm").status_code == 200
    assert _login(_browser(client, "198.51.100.23", PHONE)).status_code == 200
    assert len(notifications_stay_here) == 1


def test_signing_in_never_waits_for_a_name_lookup(client, monkeypatch):
    """It would wait with the database locked: Docker Desktop's names are looked up when FrameTxt starts."""
    from app import auth

    _setup(client)
    asked = []
    monkeypatch.setattr(auth, "_resolve", lambda name: asked.append(name) or [])
    assert _login(_browser(client, "198.51.100.23", PHONE)).status_code == 200
    assert asked == []
