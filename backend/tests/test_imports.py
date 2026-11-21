"""Every module imports: catches start-up crashes (a wrong name in an import) that the
endpoint tests would only show as a server that never starts."""

import importlib
import pkgutil

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")


def test_every_module_imports():
    import app

    failed = []
    for info in pkgutil.walk_packages(app.__path__, "app."):
        try:
            importlib.import_module(info.name)
        except Exception as exc:  # report them all, not just the first
            failed.append(f"{info.name}: {type(exc).__name__}: {exc}")
    assert not failed, "\n".join(failed)
