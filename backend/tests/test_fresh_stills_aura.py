"""Fresh TMDB stills on a card that was sent, when an artist's card arrives while it waits."""

import pytest
from fakeplex import jpeg
from test_aura import (  # noqa: F401  (fixtures re-used)
    _connect,
    _drain,
    _eps,
    _noise,
    _on,
    _send,
    _show,
    client,
    fake_aura,
)
from test_fresh_stills import TMDB, Detector

from app import pipeline, settings_store
from app.db import session_scope


@pytest.mark.parametrize("mode", ["wins", "ask"])
@pytest.mark.parametrize("stills", [[jpeg(50)], []])
def test_an_artists_card_that_arrives_while_a_sent_card_waits_stays(client, fake_plex, fake_aura, monkeypatch, mode, stills):  # noqa: F811
    tmdb = TMDB()
    monkeypatch.setattr(pipeline, "TMDB", lambda _key: tmdb)
    monkeypatch.setattr(pipeline, "get_detector", Detector)
    _connect(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    show = _show(client)[0]["id"]
    client.post(f"/api/shows/{show}/layout", json={})
    _drain()
    fake_aura.show([(1, 1)], downloaded="2027-06-01T00:00:00Z")
    _on(client, fake_aura, mode=mode)
    _send(client, _eps(client)[1, 1]["card_id"])
    tmdb.stills = stills
    assert client.post(f"/api/shows/{show}/layout", json={"refresh_tmdb": True}).json()["queued"]
    theirs = _noise(3)
    fake_plex.change_thumb("101", theirs)
    client.post("/api/sync")
    _drain()
    client.post(f"/api/shows/{show}/approve", json={})
    client.post(f"/api/shows/{show}/apply", json={})
    _drain()
    assert fake_plex.uploads[fake_plex.episode("101")["thumb"]] == theirs
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == ("artist" if mode == "wins" else "stale")


def test_a_waiting_cards_own_picture_under_a_new_path_isnt_an_artists(client, fake_plex, fake_aura, monkeypatch):  # noqa: F811
    """The picture there is FrameTxt's own under a new path: the card stays as it was."""
    tmdb = TMDB()
    monkeypatch.setattr(pipeline, "TMDB", lambda _key: tmdb)
    _connect(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    show = _show(client)[0]["id"]
    client.post(f"/api/shows/{show}/layout", json={})
    _drain()
    fake_aura.show([(1, 1)], downloaded="2027-06-01T00:00:00Z")
    _on(client, fake_aura)
    _send(client, _eps(client)[1, 1]["card_id"])
    client.post(f"/api/shows/{show}/layout", json={"refresh_tmdb": True})
    fake_plex.change_thumb("101", fake_plex.uploads[fake_plex.episode("101")["thumb"]])
    client.post("/api/sync")
    _drain()
    client.post("/api/sync")
    assert _eps(client)[1, 1]["status"] == "applied" and _eps(client)[1, 1]["artist"] is None
