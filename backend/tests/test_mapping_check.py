"""A server whose library mapping needs checking gets no cards until someone has looked at it."""

import pytest
from faketofa import uid
from test_library_mapping import (  # noqa: F401
    FOUR_K,
    TV,
    _card,
    _extra,
    _main_libs,
    _map,
    _own,
    _render,
    _send,
    _shows,
    plex,
    tofa,
)
from test_several_servers import client  # noqa: F401
from test_tofa import _drain


@pytest.fixture
def held(client, plex, tofa):  # noqa: F811
    """Tofa's 4K library got its cards from the main server's, which is gone."""
    _map(client, four_k={"source_id": _main_libs(client)[FOUR_K]})
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    client.post("/api/sync")
    return tofa


def _row(client, card_id):  # noqa: F811
    return client.get(f"/api/cards/{card_id}").json()["card"]


def _episode(client, card_id):  # noqa: F811
    return client.get(f"/api/cards/{card_id}").json()["episode"]["id"]


def test_a_mapped_library_that_goes_away_holds_its_server(client, plex, held):  # noqa: F811
    assert _extra(client)["held"]
    assert [s["held"] for s in client.get("/api/status").json()["extras"]] == [True]
    assert client.get("/api/servers").json()["main"].get("held") in (None, False)
    assert any(e["action"] == "server_mapping_needs_check" for e in client.get("/api/events").json()["events"])


def test_a_library_thats_off_holds_nothing(client, plex, tofa):  # noqa: F811
    _map(client, four_k={"source_id": _main_libs(client)[FOUR_K], "enabled": False})
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    assert not _extra(client)["held"]


def test_nothing_is_sent_there(client, plex, held):  # noqa: F811
    """By hand, in bulk or by itself. The main server gets its cards all the same."""
    one, two = _card(client, TV), _card(client, TV, 2)
    _send(client, one)
    assert _row(client, one)["status"] == "applied" and plex.uploads
    server = _extra(client)["id"]
    by_hand = client.post(f"/api/servers/{server}/send", json={"episode_id": _episode(client, one)})
    assert by_hand.status_code == 409 and "mapping" in by_hand.json()["detail"]
    assert client.post(f"/api/servers/{server}/send").status_code == 409

    client.post(f"/api/cards/{two}/approve")
    assert client.post("/api/ready/send").json()["queued"] == 1
    _drain()
    client.post("/api/sync")
    _drain()
    assert _row(client, one)["status"] == "applied"
    assert _row(client, two)["status"] == "applied" and _own(held, TV) and _own(held, TV, 2)


def test_it_stays_held_until_the_library_is_chosen(client, plex, held):  # noqa: F811
    server = _extra(client)["id"]
    r = client.put(f"/api/servers/{server}", json={"checked": True})
    assert r.status_code == 409 and "4K TV Shows" in r.json()["detail"]
    _map(client, tv={"source_id": _main_libs(client)[TV]})
    assert _extra(client)["held"], "the one that lost its library is still open"
    assert _map(client, four_k={"source_id": None}).status_code == 200
    assert not _extra(client)["held"]


def test_what_waited_isnt_sent_by_itself(client, plex, held):  # noqa: F811
    one, two = _card(client, TV), _card(client, TV, 2)
    _send(client, one)
    _send(client, two)
    _map(client, four_k={"enabled": False})
    assert not _extra(client)["held"] and _extra(client)["counts"]["to_send"] == 2
    for _ in range(2):
        client.post("/api/sync")
        _drain()
    assert _own(held, TV) and _extra(client)["counts"]["to_send"] == 2
    assert client.post(f"/api/servers/{_extra(client)['id']}/send").json()["queued"] == 2
    _drain()
    assert _shows(held, TV) == _render(client, one) and _shows(held, TV, 2) == _render(client, two)


def test_a_newer_version_that_waited_counts_too(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    one = _card(client, TV)
    _map(client, four_k={"source_id": libs[FOUR_K]})
    client.post("/api/sync")
    _send(client, one)
    first = _shows(tofa, TV)
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    client.post(f"/api/episodes/{_episode(client, one)}/layout", json={"force": True})
    _drain()
    _send(client, one)
    assert _shows(tofa, TV) == first != _render(client, one)
    _map(client, four_k={"enabled": False})
    assert _extra(client)["counts"]["to_send"] == 1
    client.post(f"/api/servers/{_extra(client)['id']}/send")
    _drain()
    assert _shows(tofa, TV) == _render(client, one)


def test_syncs_still_read_it_and_restore_works(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    one = _card(client, TV)
    _map(client, four_k={"source_id": libs[FOUR_K]})
    client.post("/api/sync")
    _send(client, one)
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    before = _extra(client)["last_sync_at"]
    tofa.episodes = [e for e in tofa.episodes if e["id"] != uid(103)]
    client.post("/api/sync")
    assert _extra(client)["held"] and _extra(client)["last_sync_at"] >= before
    client.post(f"/api/cards/{one}/restore")
    _drain()
    assert _own(tofa, TV)


def test_a_card_sent_from_review_meanwhile_still_goes_there(client, plex, held):  # noqa: F811
    """Its picture on Tofa was replaced, so the card was in Review. Sent from there, it reached the main server only."""
    from app.db import session_scope
    from app.models import Card, EpisodeLink

    card = _card(client, TV)
    _send(client, card)
    with session_scope() as db:
        for link in db.query(EpisodeLink).filter(EpisodeLink.remote_id.endswith(uid(101))):
            link.state = "stale"
        db.get(Card, card).status = "stale"
    _send(client, card)
    assert _row(client, card)["status"] == "applied"
    server = _extra(client)["id"]
    _map(client, four_k={"source_id": _main_libs(client)[TV]}, replace=0)
    assert _extra(client)["counts"]["to_send"] == 1
    client.post(f"/api/servers/{server}/send")
    _drain()
    assert _shows(held, TV) == _render(client, card)
