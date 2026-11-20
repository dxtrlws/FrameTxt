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
