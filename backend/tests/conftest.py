from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def frametxt_dirs(tmp_path, monkeypatch):
    """Every test gets its own /config and /assets."""
    monkeypatch.setenv("FRAMETXT_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("FRAMETXT_ASSETS", str(tmp_path / "assets"))
    monkeypatch.setenv("FRAMETXT_STATIC", str(tmp_path / "static"))
    monkeypatch.setenv("FRAMETXT_SYNC_HOURS", "0")
    monkeypatch.setenv("FRAMETXT_WORKERS", "0")  # tests run jobs themselves
    monkeypatch.setenv("FRAMETXT_UPDATE_CHECK", "0")  # never ask GitHub; test_about turns it back on
    monkeypatch.setenv("FRAMETXT_HEALTH_CHECK", "0")  # no half-hourly health check thread
    monkeypatch.setenv("FRAMETXT_RESTART", "0")  # going back to a backup never restarts the test run
    monkeypatch.setenv("FRAMETXT_FACE_MODEL", str(tmp_path / "no-face-model.onnx"))
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        from app import crypto

        crypto._fernet.cache_clear()
    except ImportError:  # cryptography missing
        pass
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def fake_plex():
    from fakeplex import FakePlex

    with FakePlex() as plex:
        yield plex


@pytest.fixture(autouse=True)
def notifications_stay_here(monkeypatch):
    """Messages never leave a test: they're collected in `sent` and go out on the calling thread."""
    from app import notify

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(notify, "BACKGROUND", False)
    monkeypatch.setattr(notify, "deliver", lambda url, title, body, tone="info": sent.append((url, title, body)) and None)
    yield sent


@pytest.fixture(autouse=True)
def no_docker_desktop_lookup(monkeypatch):
    """`auth.docker_desktop_networks` asks DNS and the kernel; tests never do. A test that needs Docker Desktop
    sets `_resolve` / `_kernel_release` itself and clears the cache."""
    try:
        from app import auth
    except ImportError:  # argon2 missing
        yield
        return
    monkeypatch.setattr(auth, "_resolve", lambda _name: [])
    monkeypatch.setattr(auth, "_kernel_release", lambda: "")
    auth.docker_desktop_networks.cache_clear()
    yield
    auth.docker_desktop_networks.cache_clear()


@pytest.fixture(autouse=True)
def signed_in_everywhere(monkeypatch, request):
    """Most tests are about cards, not signing in: the sign-in guard is off for them.
    test_auth.py and test_oidc.py leave it on."""
    if request.module.__name__.endswith(("test_auth", "test_oidc")):
        yield
        return
    try:
        from app import auth
    except ImportError:  # argon2 missing
        yield
        return
    monkeypatch.setattr(auth, "ENFORCE", False)
    yield
