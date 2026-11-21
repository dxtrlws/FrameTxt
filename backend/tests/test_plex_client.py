from datetime import date

import pytest
from fakeplex import MACHINE_ID, TOKEN

from app.plex import client as client_mod
from app.plex.client import PlexClient, PlexError
from app.plex.parse import parse_guids


def test_guids_new_and_legacy():
    assert parse_guids({"Guid": [{"id": "tmdb://1"}, {"id": "tvdb://2"}]}) == {"tmdb": "1", "tvdb": "2"}
    assert parse_guids({"guid": "com.plexapp.agents.thetvdb://7002?lang=en"}) == {"tvdb": "7002"}
    assert parse_guids({"guid": "com.plexapp.agents.themoviedb://99/1/2?lang=en"}) == {"tmdb": "99"}
    assert parse_guids({}) == {}


def test_identity_and_name(fake_plex):
    c = PlexClient(fake_plex.url, TOKEN, "test-client")
    assert c.identity().machine_id == MACHINE_ID
    assert c.server_name() == "Fake Plex"


def test_bad_token_is_unauthorized(fake_plex):
    c = PlexClient(fake_plex.url, "wrong", "test-client")
    c.identity()  # identity doesn't need a token
    with pytest.raises(PlexError) as err:
        c.server_name()
    assert err.value.kind == "unauthorized"


def test_unreachable():
    c = PlexClient("http://127.0.0.1:9", TOKEN, "test-client", timeout=1)
    with pytest.raises(PlexError) as err:
        c.identity()
    assert err.value.kind == "unreachable"


def test_tv_sections_only(fake_plex):
    c = PlexClient(fake_plex.url, TOKEN, "test-client")
    secs = c.tv_sections()
    assert [(s.key, s.title) for s in secs] == [("1", "TV Shows")]


def test_shows_and_episodes_with_paging(fake_plex, monkeypatch):
    monkeypatch.setattr(client_mod, "PAGE_SIZE", 2)  # force several pages
    c = PlexClient(fake_plex.url, TOKEN, "test-client")
    shows = list(c.shows("1"))
    assert [s.title for s in shows] == ["Harbor Lights", "The Quiet Year"]
    assert shows[0].tmdb_id == 5001 and shows[0].tvdb_id == 7001 and shows[0].imdb_id == "tt0000001"
    assert shows[0].genres == ["Drama"]
    assert shows[1].tvdb_id == 7002 and shows[1].tmdb_id is None

    eps = list(c.episodes("1"))
    assert len(eps) == len(fake_plex.episodes)
    first = eps[0]
    assert (first.show_rating_key, first.season, first.number, first.title) == ("100", 1, 1, "Low Tide")
    assert first.air_date == date(2021, 1, 1)
    assert sum(1 for e in eps if e.has_kometa_overlay) == 1
    pages = [r for r in fake_plex.requests if "type=4" in r]
    assert len(pages) >= 4


def test_image_resized(fake_plex):
    c = PlexClient(fake_plex.url, TOKEN, "test-client")
    resp = c.image("/library/metadata/101/thumb/1", 320, 180)
    assert resp.headers["Content-Type"] == "image/jpeg"
    assert any(r.startswith("/photo/:/transcode") for r in fake_plex.requests)
