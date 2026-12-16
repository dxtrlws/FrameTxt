"""Settings → Appearance: time zone, date style and clock, and log times that carry their UTC offset."""

from datetime import datetime

import pytest

from app import applog, display


@pytest.fixture
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def test_display_defaults_follow_the_server(client):
    got = client.get("/api/settings/display").json()
    assert got["timezone"] == "" and got["date"] == "mdy" and got["clock"] == "12"
    assert display.valid_zone(got["server_timezone"])
    assert client.get("/api/status").json()["display"] == got


def test_display_saves_and_checks_values(client):
    saved = client.put("/api/settings/display", json={"timezone": "Europe/London", "date": "iso", "clock": "24"}).json()
    assert saved["timezone"] == "Europe/London" and saved["date"] == "iso" and saved["clock"] == "24"

    # Only the fields sent change; "" goes back to the server's time zone.
    again = client.put("/api/settings/display", json={"timezone": ""}).json()
    assert again["timezone"] == "" and again["date"] == "iso" and again["clock"] == "24"

    for bad in ({"timezone": "not a zone; drop table"}, {"date": "ymd"}, {"clock": "13"}):
        r = client.put("/api/settings/display", json=bad)
        assert r.status_code == 422, bad
    assert client.get("/api/settings/display").json()["date"] == "iso"


def test_zone_names():
    for ok in ("UTC", "America/New_York", "America/Argentina/Buenos_Aires", "Etc/GMT+5"):
        assert display.valid_zone(ok), ok
    for bad in ("", "New York", "../etc/passwd", "A/" + "b" * 80):
        assert not display.valid_zone(bad), bad


def test_log_times_have_an_offset():
    iso = applog._iso("2026-12-15 16:00:01,234")
    parsed = datetime.fromisoformat(iso)
    assert parsed.tzinfo is not None and iso.startswith("2026-12-15T16:00:01.234")
    assert applog._iso("not a time") == "not a time"
