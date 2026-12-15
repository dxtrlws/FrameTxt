"""Request body caps and the Argon2 cap: nothing signed out can fill memory."""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

H = {"X-FrameTxt": "1", "Content-Type": "application/json"}


@pytest.fixture
def client(monkeypatch):
    from app import auth
    from app.main import app

    monkeypatch.setattr(auth, "ENFORCE", True)
    auth.reset_limits()
    with TestClient(app) as c:
        yield c


def test_big_sign_in_body_is_refused_before_it_is_read(client):
    body = b'{"username":"a","password":"' + b"A" * (200 * 1024) + b'"}'
    r = client.post("/api/auth/login", content=body, headers=H)
    assert r.status_code == 413


def test_big_chunked_sign_in_body_is_refused(client):
    def chunks():
        yield b'{"username":"a","password":"'
        for _ in range(200):
            yield b"A" * 1024
        yield b'"}'

    r = client.post("/api/auth/login", content=chunks(), headers=H)  # no Content-Length: chunked
    assert r.status_code == 413


def test_normal_sign_in_still_works(client):
    r = client.post("/api/auth/setup", json={"username": "owner", "password": "correct horse battery"}, headers=H)
    assert r.status_code == 200
    r = client.post("/api/auth/login", json={"username": "owner", "password": "correct horse battery"}, headers=H)
    assert r.status_code == 200


def test_signed_in_routes_take_bigger_bodies():
    from app.main import app

    with TestClient(app) as c:  # the guard is off here (conftest), like a signed-in browser
        r = c.post("/api/shows/999/style/label-icon", content=b"x" * (2 * 1024 * 1024), headers={"X-FrameTxt": "1"})
        assert r.status_code == 404  # reached the route (no such show), not refused for size
        r = c.post("/api/shows/999/style/label-icon", content=b"x" * (31 * 1024 * 1024), headers={"X-FrameTxt": "1"})
        assert r.status_code == 413


def test_at_most_two_password_checks_at_once(monkeypatch):
    from app import auth

    running, most, lock = 0, 0, threading.Lock()

    def slow_verify(_stored, _password):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return False

    class SlowHasher:
        verify = staticmethod(slow_verify)

    monkeypatch.setattr(auth, "_hasher", SlowHasher())
    threads = [threading.Thread(target=auth.verify_password, args=("x", "y")) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most == 2


def test_cloudflare_header_counts_as_a_proxy():
    from app import auth

    spot = auth.where("192.168.1.20", {"cf-connecting-ip": "203.0.113.9"})
    assert spot.via_untrusted_proxy
    assert not auth.is_home(["192.168.0.0/16"], spot)
