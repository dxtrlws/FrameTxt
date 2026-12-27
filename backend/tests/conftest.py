from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from quiet import QUIET  # noqa: E402


@pytest.fixture(autouse=True)
def frametxt_dirs(tmp_path, monkeypatch):
    """Every test gets its own /config and /assets."""
    monkeypatch.setenv("FRAMETXT_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("FRAMETXT_ASSETS", str(tmp_path / "assets"))
    monkeypatch.setenv("FRAMETXT_STATIC", str(tmp_path / "static"))
    for name, value in QUIET.items():
        monkeypatch.setenv(name, value)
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
def reading_saves_nothing():
    """Fails any test in which a GET route changes the database, unless it's in `reading.SAVES`."""
    try:
        import fastapi  # noqa: F401
    except ImportError:
        yield set()
        return
    from reading import watch

    with watch() as caught:
        yield caught
    assert not caught, "These GET routes saved something: make them a POST, or see reading.SAVES"


@pytest.fixture(autouse=True)
def roles_stay_put():
    """Fails any test in which a route looks at the servers and then writes without `write_alone`, unless it's in `roles.MAY`."""
    try:
        import fastapi  # noqa: F401
    except ImportError:
        yield set()
        return
    from roles import watch

    with watch() as caught:
        yield caught
    assert not caught, "Make main can change the roles in between: start these routes with db.write_alone, or see roles.MAY"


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
    The ones that are about it, or ask for the password, leave it on."""
    if request.module.__name__.endswith(("test_auth", "test_backups_data", "test_oidc", "test_password_asked", "test_server_edit", "test_make_main")):
        yield
        return
    try:
        from app import auth
    except ImportError:  # argon2 missing
        yield
        return
    monkeypatch.setattr(auth, "ENFORCE", False)
    yield
